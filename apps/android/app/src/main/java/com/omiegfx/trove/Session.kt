package com.omiegfx.trove

import android.app.Application
import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import coil3.ImageLoader
import coil3.SingletonImageLoader
import coil3.network.okhttp.OkHttpNetworkFetcherFactory
import coil3.request.crossfade
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.IOException
import java.security.KeyStore
import java.time.Instant
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

lateinit var session: Session private set

class TroveApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        session = Session(this)
        SingletonImageLoader.setSafe { c ->
            ImageLoader.Builder(c).components { add(OkHttpNetworkFetcherFactory(callFactory = { okhttp3.Call.Factory { r -> (session.client?.http ?: TroveClient.plain).newCall(r) } })) }.crossfade(true).build()
        }
        session.start()
    }
}

/** Keeps the sign-in encrypted with a key that never leaves the phone's secure hardware. */
class Vault(context: Context) {
    private val prefs = context.getSharedPreferences("vault", Context.MODE_PRIVATE)
    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey("trove", null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder("trove", KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
            generateKey()
        }
    }
    fun save(name: String, value: String) {
        val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        prefs.edit().putString(name, Base64.encodeToString(c.iv + c.doFinal(value.toByteArray()), Base64.NO_WRAP)).apply()
    }
    fun load(name: String): String? = runCatching {
        val b = Base64.decode(prefs.getString(name, null) ?: return null, Base64.NO_WRAP)
        val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, b, 0, 12)) }
        String(c.doFinal(b, 12, b.size - 12))
    }.getOrNull()
    fun remove(name: String) = prefs.edit().remove(name).apply()
}

/** Saves your place. What can't be sent waits on disk, unless you've since read further on elsewhere. */
class Outbox(private val file: File) {
    @Serializable data class Entry(val update: ProgressUpdate, val at: Long)
    private val lock = Mutex()
    private var pending: Map<Int, Entry> = runCatching { TroveJson.decodeFromString<Map<Int, Entry>>(file.readText()) }.getOrDefault(emptyMap())

    private fun put(next: Map<Int, Entry>) { pending = next; file.parentFile?.mkdirs(); val t = File(file.path + ".tmp"); t.writeText(TroveJson.encodeToString(next)); t.renameTo(file) }
    /** Saving has two halves: written down at once, then sent. */
    suspend fun keep(id: Int, update: ProgressUpdate, at: Long) = withContext(Dispatchers.IO) { lock.withLock { if ((pending[id]?.at ?: 0) <= at) put(pending + (id to Entry(update, at))) } }
    suspend fun post(id: Int, client: TroveClient) = withContext(Dispatchers.IO) { send(id, client, false) }
    suspend fun flush(client: TroveClient) = withContext(Dispatchers.IO) { pending.keys.toList().forEach { send(it, client, true) } }
    private suspend fun send(id: Int, client: TroveClient, check: Boolean) {
        val e = pending[id] ?: return
        val done = try {
            val theirs = if (check) parseDate(client.progress(id).lastReadAt) else null
            if (theirs == null || theirs <= Instant.ofEpochMilli(e.at)) client.setProgress(id, e.update)
            true
        } catch (x: TroveError) { !x.temporary && x.code != 401 }
        // Only if nothing newer was saved while this one was on its way.
        if (done) lock.withLock { if (pending[id] == e) put(pending - id) }
    }
    fun resume(id: Int, server: ReadProgress?): ReadProgress {
        val p = server ?: ReadProgress(); val e = pending[id] ?: return p
        if ((parseDate(p.lastReadAt) ?: Instant.MIN) > Instant.ofEpochMilli(e.at)) return p
        return p.with(e.update, e.at)
    }
}

/** This place once an update has been saved on top of it, the way the server works it out. */
fun ReadProgress.with(u: ProgressUpdate, at: Long): ReadProgress {
    val percent = u.percent ?: percent; val again = u.page == null && (status == "rereading" || done)
    // The ebook reader (the one with a locator) says "reading" on the last page too.
    val now = when {
        u.status != null && u.status != "reading" -> u.status
        percent >= 97 && (u.status == null || u.locator != null) -> "finished"
        percent <= 0 && u.status == null -> status
        done && again && percent >= 90 -> status
        else -> if (again) "rereading" else "reading"
    }
    return copy(percent = percent, locator = u.locator ?: locator, page = u.page ?: page, audioPositionSeconds = u.audioPositionSeconds ?: audioPositionSeconds,
        status = now, lastReadAt = Instant.ofEpochMilli(at).toString())
}

class Session(val app: Application) {
    enum class Phase { STARTING, SIGNED_OUT, READY }
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val vault = Vault(app)
    private val prefs = app.getSharedPreferences("trove", Context.MODE_PRIVATE)
    var phase by mutableStateOf(Phase.STARTING); private set
    var client by mutableStateOf<TroveClient?>(null); private set
    var user by mutableStateOf<User?>(null); private set
    var offline by mutableStateOf(false); private set
    /** The server is at home, and Android isn't letting the app reach it. */
    var homeBlocked by mutableStateOf(false); private set
    /** Asked once each time the app starts, not on every screen. */
    var askedHome = false
    var notice by mutableStateOf<String?>(null)
    /** Goes up when a reader or the player has saved, so screens show your new place. */
    var saves by mutableIntStateOf(0); private set
    lateinit var downloads: Downloads private set
    lateinit var outbox: Outbox private set
    val player = Player(this)
    val remote = Remote(this)
    /** The server's version, once it has said. */
    var version by mutableStateOf<String?>(null); private set
    /** Home as shelves, or as the book you're reading and tabs of covers. The website uses the same choice. */
    var bookshelf by mutableStateOf(prefs.getBoolean("bookshelf", false)); private set
    private fun keepStyle(on: Boolean) { bookshelf = on; prefs.edit().putBoolean("bookshelf", on).apply() }
    fun chooseStyle(on: Boolean) { val was = bookshelf; val c = client ?: return; keepStyle(on); scope.launch { try { c.setHomeStyle(if (on) "bookshelf" else "dashboard") } catch (e: TroveError) { if (!e.temporary) keepStyle(was) } } }

    fun start() {
        val base = prefs.getString("server", null)?.toHttpUrlOrNull()
        val c = vault.load("sign-in")?.let { runCatching { TroveJson.decodeFromString<Credential>(it) }.getOrNull() }
        if (base == null || c == null) { phase = Phase.SIGNED_OUT; return }
        user = prefs.getString("user", null)?.let { runCatching { TroveJson.decodeFromString<User>(it) }.getOrNull() }
        open(base, c); refresh()
    }
    private fun folder(base: HttpUrl) = File(app.filesDir, "servers/" + "${base.host}-${base.port}${base.encodedPath}".replace(Regex("[^A-Za-z0-9.-]"), "_"))
    private fun open(base: HttpUrl, c: Credential) {
        val dir = folder(base)
        downloads = Downloads(File(dir, "downloads"), scope); outbox = Outbox(File(dir, "progress.json"))
        client = TroveClient(base, c, { vault.save("sign-in", TroveJson.encodeToString(it)) }) { scope.launch { signOut(false, "Your sign-in has ended. Sign in again to carry on.") } }
        // Music left Trove in 1.9. Songs that were downloaded are copies of the server's, and nothing could play or remove them here.
        scope.launch(Dispatchers.IO) { listOf("music", "music.json", "plays.json").forEach { File(dir, it).deleteRecursively() } }
        phase = Phase.READY
    }
    /** Signed in with a password an admin set: nothing opens until they choose their own. */
    var choosing by mutableStateOf<Pair<HttpUrl, Credential>?>(null)
    suspend fun choosePassword(password: String) { val (base, given) = choosing ?: return; val mine = TroveClient.choosePassword(base, given, password); choosing = null; signIn(base, mine) }
    fun signIn(base: HttpUrl, c: Credential) {
        if (c.pair?.mustChangePassword == true) { choosing = base to c; notice = null; return }
        prefs.edit().putString("server", base.toString()).apply()
        vault.save("sign-in", TroveJson.encodeToString(c)); notice = null
        open(base, c); refresh(); scope.launch { Feed.changed(app) }
    }
    private var retry: Job? = null
    private var tries = 0
    fun refresh(): Job = scope.launch {
        val c = client ?: return@launch; val mine = ++tries
        try { val u = c.me(); user = u; offline = false; homeBlocked = false; prefs.edit().putString("user", TroveJson.encodeToString(u)).apply(); downloads.carryOn(c); outbox.flush(c)
            version = c.version(); (c.preferences()["home_style"] as? kotlinx.serialization.json.JsonPrimitive)?.let { keepStyle(it.content == "bookshelf") } } catch (e: TroveError) {
            // The server coming back is noticed without anyone asking.
            // One that began before the home network was allowed may only now have run out of time.
            if (e.temporary && mine == tries) { offline = true; homeBlocked = e.offline && HomeNetwork.blocks(app, c.base.host); retry?.cancel(); retry = scope.launch { kotlinx.coroutines.delay(20_000); if (offline && client === c) refresh() } }
        }
    }
    fun signOut(removeDownloads: Boolean, why: String? = null) {
        val base = client?.base ?: return
        player.close(); remote.forget(); downloads.stop(); version = null
        vault.remove("sign-in"); prefs.edit().remove("user").remove("music").apply()
        client = null; user = null; notice = why; phase = Phase.SIGNED_OUT; scope.launch { Feed.changed(app) }
        scope.launch(Dispatchers.IO) { File(app.cacheDir, "covers").deleteRecursively(); if (removeDownloads) folder(base).deleteRecursively() }
    }
    /** Where to open: the server's place, or a newer one from this phone still waiting to be sent. */
    fun place(id: Int, server: ReadProgress?): ReadProgress = outbox.resume(id, server).also { p -> downloads.keep(id) { p } }
    /** Pass the save before as `after` and this one is sent once that has gone, so an older place can't land last. */
    fun save(id: Int, u: ProgressUpdate, quiet: Boolean = false, after: Job? = null): Job? {
        val c = client ?: return null; val box = outbox; val at = System.currentTimeMillis()
        downloads.keep(id) { it.with(u, at) }
        return scope.launch { box.keep(id, u, at); after?.join(); box.post(id, c); if (!quiet) saves++ }
    }

    // Single sign-on: the browser comes back through MainActivity.
    fun beginSso(base: HttpUrl): String { val v = TroveClient.newVerifier(); vault.save("sso", "$base $v"); return TroveClient.ssoUrl(base, v).also(::log) }
    /** For testing without a browser. The address holds only the public half of the check. */
    private fun log(url: String) { if (app.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0) android.util.Log.d("TroveSso", url) }
    /** A book picked from a widget, waiting for the app to be ready. */
    var wanted by mutableStateOf<Int?>(null)
    /** Goes up when libraries or what's in them change here, so lists load again. */
    var changes by mutableIntStateOf(0)
    var uploadProblem by mutableStateOf<String?>(null)
    var driveProblem by mutableStateOf<String?>(null)
    suspend fun beginDrive(): String { val v = TroveClient.newVerifier(); vault.save("drive", v); return client!!.connectDrive(v).also(::log) }
    fun finishDrive(code: String?, error: String?) {
        val verifier = vault.load("drive") ?: return
        vault.remove("drive")
        if (code == null) { driveProblem = error ?: "Connecting was cancelled."; return }
        scope.launch {
            // The app may have been started by this link, before it was signed in.
            try { snapshotFlow { client }.filterNotNull().first().finishDrive(code, verifier); changes++ } catch (e: TroveError) { driveProblem = e.message }
        }
    }
    fun finishSso(code: String?, error: String?) {
        val (server, verifier) = vault.load("sso")?.split(' ') ?: return
        vault.remove("sso")
        val base = server.toHttpUrlOrNull() ?: return
        if (code == null) { notice = error ?: "Sign-in was cancelled."; return }
        scope.launch { try { signIn(base, TroveClient.finishSso(base, code, verifier)) } catch (e: TroveError) { notice = e.message } }
    }
}
