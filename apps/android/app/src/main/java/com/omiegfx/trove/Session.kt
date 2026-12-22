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
    val percent = u.percent ?: percent
    return copy(percent = percent, locator = u.locator ?: locator, page = u.page ?: page, audioPositionSeconds = u.audioPositionSeconds ?: audioPositionSeconds,
        status = u.status ?: if (percent >= 97) "finished" else if (percent > 0) "reading" else status, lastReadAt = Instant.ofEpochMilli(at).toString())
}

/** Books kept on the phone: a folder each, comics as single pages, usable once the manifest is written. */
class Downloads(private val root: File, private val scope: CoroutineScope) {
    @Serializable data class Manifest(val item: Item, val audio: AudioInfo? = null, val pageCount: Int? = null, val files: Map<Int, String>, val cover: Boolean, val bytes: Long)
    sealed interface State { data object None : State; data class Running(val fraction: Float) : State; data object Done : State; data class Failed(val message: String) : State }
    val saved = mutableStateMapOf<Int, Manifest>()
    val active = mutableStateMapOf<Int, State>()
    private val jobs = HashMap<Int, Job>()
    private val slots = Semaphore(2)
    private val writing = Mutex()

    init { root.listFiles()?.forEach { d -> runCatching { TroveJson.decodeFromString<Manifest>(File(d, "manifest.json").readText()) }.getOrNull()?.let { saved[it.item.id] = it } } }

    private fun dir(id: Int) = File(root, "$id")
    fun state(id: Int): State = if (id in saved) State.Done else active[id] ?: State.None
    fun file(id: Int, n: Int = 0): File? = saved[id]?.files?.get(n)?.let { File(dir(id), it) }
    fun cover(id: Int): File? = saved[id]?.takeIf { it.cover }?.let { File(dir(id), "cover") }
    val total get() = saved.values.sumOf { it.bytes }

    fun start(item: Item, client: TroveClient) {
        if (item.id in saved || jobs[item.id]?.isActive == true) return
        active[item.id] = State.Running(0f)
        jobs[item.id] = scope.launch {
            try {
                val m = slots.withPermit { fetch(item.id, client) }
                saved[item.id] = m; active.remove(item.id)
            } catch (e: CancellationException) { withContext(Dispatchers.IO + kotlinx.coroutines.NonCancellable) { dir(item.id).deleteRecursively() }; throw e
            } catch (e: IOException) { withContext(Dispatchers.IO) { dir(item.id).deleteRecursively() }; active[item.id] = State.Failed(e.message ?: "The download stopped.") }
        }
    }
    private suspend fun fetch(id: Int, client: TroveClient): Manifest = withContext(Dispatchers.IO) {
        val item = client.item(id); val dir = dir(id).apply { deleteRecursively(); mkdirs() }; val files = HashMap<Int, String>()
        fun progress(f: Float) { scope.launch { if (jobs[id]?.isActive == true && id !in saved) active[id] = State.Running(f) } }
        suspend fun get(url: String, to: File, part: (Float) -> Unit = {}) {
            client.http.newCall(Request.Builder().url(url).build()).execute().use { r ->
                if (!r.isSuccessful) throw TroveError(r.code, "The server answered with an error (${r.code}).")
                val size = r.body.contentLength(); var done = 0L; var told = 0L
                r.body.byteStream().use { i -> to.outputStream().use { o ->
                    val buf = ByteArray(1 shl 16)
                    while (true) { ensureActive(); val n = i.read(buf); if (n < 0) break; o.write(buf, 0, n); done += n; if (size > 0 && done - told > 1 shl 18) { told = done; part(done.toFloat() / size) } }
                } }
                if (size >= 0 && done != size) throw TroveError(0, "The connection dropped.")
            }
        }
        var audio: AudioInfo? = null; var pages: Int? = null
        when (item.readerKind) {
            ReaderKind.AUDIO -> { val a = client.audio(id); audio = a
                val from = if (a.tracks.isEmpty()) listOf(0 to (a.remoteUrl ?: throw TroveError(404, "There's no audio to download."))) else a.tracks.map { it.sequence to client.file(id, sequence = it.sequence) }
                from.forEachIndexed { i, (n, u) -> get(u, File(dir, "audio-$n")) { f -> progress((i + f) / from.size) }; files[n] = "audio-$n"; progress((i + 1f) / from.size) } }
            ReaderKind.COMIC -> { val n = client.pageCount(id); if (n == 0) throw TroveError(404, "This chapter has no pages."); pages = n
                for (p in 0 until n) { get(client.page(id, p), File(dir, "page-$p")); files[p] = "page-$p"; progress((p + 1f) / n) } }
            ReaderKind.EPUB, ReaderKind.PDF -> { val f = if (item.readerKind == ReaderKind.EPUB) item.ebookFormat ?: "epub" else "pdf"; get(client.file(id, f), File(dir, "book.$f"), ::progress); files[0] = "book.$f" }
            null -> throw TroveError(415, "The app can't open this kind of file.")
        }
        val cover = item.hasCover && try { get(client.cover(id), File(dir, "cover")); true } catch (e: IOException) { false }
        val m = Manifest(item, audio, pages, files, cover, dir.listFiles()!!.sumOf { it.length() })
        File(dir, "manifest.json").writeText(TroveJson.encodeToString(m)); m
    }
    /** A download has to open where you are now with no connection, not where you were when you made it. */
    fun keep(id: Int, place: (ReadProgress) -> ReadProgress) {
        val m = saved[id] ?: return; val next = place(m.item.progress ?: ReadProgress())
        if (next == m.item.progress) return
        saved[id] = m.copy(item = m.item.copy(progress = next))
        scope.launch(Dispatchers.IO) { writing.withLock { saved[id]?.let { now -> runCatching { val t = File(dir(id), "manifest.tmp"); t.writeText(TroveJson.encodeToString(now)); t.renameTo(File(dir(id), "manifest.json")) } } } }
    }
    fun remove(id: Int) { jobs.remove(id)?.cancel(); active.remove(id); if (saved.remove(id) != null) scope.launch(Dispatchers.IO) { dir(id).deleteRecursively() } }
    fun stop() { jobs.values.forEach { it.cancel() }; jobs.clear(); active.clear() }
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
    var notice by mutableStateOf<String?>(null)
    /** Goes up when a reader or the player has saved, so screens show your new place. */
    var saves by mutableIntStateOf(0); private set
    lateinit var downloads: Downloads private set
    lateinit var outbox: Outbox private set
    val player = Player(this)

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
    fun refresh(): Job = scope.launch {
        val c = client ?: return@launch
        try { val u = c.me(); user = u; offline = false; prefs.edit().putString("user", TroveJson.encodeToString(u)).apply(); outbox.flush(c) } catch (e: TroveError) { if (e.temporary) offline = true }
    }
    fun signOut(removeDownloads: Boolean, why: String? = null) {
        val base = client?.base ?: return
        player.close(); downloads.stop()
        vault.remove("sign-in"); prefs.edit().remove("user").apply()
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
