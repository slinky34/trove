package com.omiegfx.trove

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runInterruptible
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonObject
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import java.util.concurrent.TimeUnit

class TroveError(val code: Int, message: String) : IOException(message) {
    val offline get() = code == 0
    val temporary get() = code == 0 || code == 408 || code == 429 || code >= 500
}

/** Either a short-lived pair from signing in, or a personal API key. */
@Serializable data class Credential(val pair: TokenPair? = null, val expiresAt: Long = 0, val apiKey: String? = null)

class TroveClient(val base: HttpUrl, @Volatile private var credential: Credential, private val changed: (Credential) -> Unit, private val signedOut: () -> Unit) {
    /** Attaches the sign-in, and only to this server: podcast art and request covers live elsewhere. */
    private val signer = Interceptor { chain ->
        val r = chain.request()
        if (!sameServer(r.url)) return@Interceptor chain.proceed(r)
        val token = token(null)
        val first = chain.proceed(r.newBuilder().header("Authorization", "Bearer $token").build())
        if (first.code != 401) return@Interceptor first
        first.close()
        chain.proceed(r.newBuilder().header("Authorization", "Bearer ${token(token)}").build())
    }
    val http: OkHttpClient = plain.newBuilder().addInterceptor(signer).build()

    private fun sameServer(u: HttpUrl) = u.scheme == base.scheme && u.host == base.host && u.port == base.port

    /** One refresh at a time. Pass the token that was refused to force a new one. */
    @Synchronized private fun token(rejected: String?): String {
        credential.apiKey?.let { if (rejected != null) { signedOut(); throw TroveError(401, "Your sign-in has ended.") }; return it }
        val pair = credential.pair ?: throw TroveError(401, "You're signed out.")
        val stale = rejected == pair.accessToken || credential.expiresAt < System.currentTimeMillis() + 60_000
        if (!stale) return pair.accessToken
        val fresh = try {
            decode<TokenPair>(run(plain, post(url(base, "/auth/refresh"), TroveJson.encodeToString(Refresh(pair.refreshToken)))))
        } catch (e: TroveError) { if (e.code == 401) signedOut(); throw e }
        credential = Credential(fresh, System.currentTimeMillis() + fresh.expiresIn * 1000)
        changed(credential)
        return fresh.accessToken
    }

    @Serializable private data class Refresh(val refreshToken: String)
    @Serializable private data class ReadBody(val read: Boolean, val itemIds: List<Int>? = null)
    @Serializable private data class StatusBody(val itemIds: List<Int>, val status: String? = null, val rating: Double? = null)
    @Serializable private data class NewRequest(val kind: String, val title: String, val creator: String? = null, val coverUrl: String? = null, val year: String? = null, val payload: JsonElement? = null)

    fun url(path: String, vararg q: Pair<String, Any?>) = url(base, path, *q)
    private suspend inline fun <reified T> get(path: String, vararg q: Pair<String, Any?>): T = decode(call(Request.Builder().url(url(path, *q)).build()))
    private suspend inline fun <reified T> send(method: String, path: String, body: T): String = call(post(url(path), TroveJson.encodeToString(body), method))
    private suspend fun call(r: Request): String = runInterruptible(Dispatchers.IO) { run(http, r) }

    /** The server's own version, like "0.41.0". */
    suspend fun version(): String = get<JsonObject>("/version").let { (it["version"] as? JsonPrimitive)?.content ?: "" }
    /** What's chosen on the website too, like the style of Home. */
    suspend fun preferences(): JsonObject = get("/me/preferences")
    suspend fun setHomeStyle(style: String) { send("PUT", "/me/preferences", JsonObject(preferences() + ("home_style" to JsonPrimitive(style)))) }
    suspend fun me(): User = get("/auth/me")
    suspend fun libraries(): List<Library> = get("/libraries")
    suspend fun item(id: Int): Item = get("/items/$id")
    suspend fun similar(id: Int): List<Item> = get("/items/$id/similar")
    suspend fun items(library: Int? = null, series: Int? = null, q: String? = null, sort: String = "title", order: String = "asc", status: String? = null, collapse: Boolean = true, offset: Int = 0, limit: Int = 60): ItemPage =
        get("/items", "library_id" to library, "series_id" to series, "q" to q, "sort" to sort, "order" to order, "statuses" to status, "collapse_series" to if (collapse) true else null, "offset" to offset, "limit" to limit)
    suspend fun continueItems(most: Int = 20): List<Item> = get<List<Item>>("/dashboard/continue", "limit" to 100).onePerStory().take(most)
    suspend fun newChapters(): List<Item> = get("/dashboard/new-chapters")
    suspend fun wantToRead(): List<Item> = get("/want-to-read")
    suspend fun seriesList(library: Int?, sort: String, read: String?, offset: Int, limit: Int = 60): SeriesPage = get("/series", "library_id" to library, "sort" to sort, "read" to read, "offset" to offset, "limit" to limit)
    suspend fun series(id: Int): SeriesDetail = get("/series/$id")
    suspend fun shelves(): List<Shelf> = get("/shelves")
    suspend fun shelfItems(id: Int): ItemPage = get("/shelves/$id/items", "limit" to 200)
    /** The shows in your podcast libraries. Trove's own list has only the ones it follows by feed, not files you added yourself. */
    suspend fun podcasts(library: Int? = null): List<PodcastFeed> {
        val feeds: List<PodcastFeed> = get("/podcasts/feeds")
        val from = library?.let { listOf(it) } ?: libraries().filter { it.enabled && it.mediaType == MediaType.PODCAST }.map { it.id }
        val shows = ArrayList<SeriesCard>()
        for (l in from) { var at = 0; while (at < 2000) { val p = seriesList(l, "name", null, at, 200); shows += p.items; at += p.items.size; if (p.items.isEmpty() || at >= p.total) break } }
        return shows.distinctBy { it.id }.sortedByDescending { it.newest }.map { s -> feeds.firstOrNull { it.seriesId == s.id }?.copy(episodes = s.itemCount) ?: PodcastFeed(-s.id, s.id, s.name, imageUrl = if (s.hasCover) seriesCover(s.id) else null, episodes = s.itemCount) }
    }
    /** Every episode of a show, newest first. */
    suspend fun episodes(series: Int): List<Item> {
        val all = ArrayList<Item>()
        while (all.size < 5000) { val p = items(series = series, sort = "published", order = "desc", collapse = false, offset = all.size, limit = 200); all += p.items; if (p.items.isEmpty() || all.size >= p.total) break }
        return all.distinctBy { it.id }
    }
    suspend fun audio(id: Int): AudioInfo = get("/items/$id/audio")
    suspend fun pageCount(id: Int): Int = get<PageCount>("/items/$id/pages").count
    suspend fun markSeries(id: Int, read: Boolean, items: List<Int>? = null) { send("POST", "/series/$id/read", ReadBody(read, items)) }
    suspend fun setStatus(id: Int, status: String? = null, rating: Double? = null) { send("POST", "/items/status", StatusBody(listOf(id), status, rating)) }
    suspend fun progress(id: Int): ReadProgress = get("/progress/$id")
    suspend fun setProgress(id: Int, u: ProgressUpdate) { send("PUT", "/progress/$id", u) }
    suspend fun bookmarks(id: Int): List<Bookmark> = get("/items/$id/bookmarks")
    suspend fun addBookmark(id: Int, b: NewBookmark) { send("POST", "/items/$id/bookmarks", b) }
    suspend fun deleteBookmark(id: Int) { call(Request.Builder().url(url("/bookmarks/$id")).delete().build()) }
    suspend fun trackers(): List<Tracker> = get("/tracking")
    /** `path` is "items/7" or "series/4". */
    suspend fun tracking(path: String): TrackingState = get("/$path/tracking")
    suspend fun setTracking(path: String, on: Boolean) { send("PUT", "/$path/tracking", buildJsonObject { put("excluded", !on) }) }
    suspend fun connectTracker(provider: String, fields: Map<String, String>) { send("PUT", "/tracking/$provider", buildJsonObject { putJsonObject("fields") { fields.forEach { (k, v) -> put(k, v) } } }) }
    suspend fun updateTracker(provider: String, sync: Boolean, libraries: List<Int>?) { send("PATCH", "/tracking/$provider", trackerBody(sync, libraries)) }
    suspend fun disconnectTracker(provider: String) { call(Request.Builder().url(url("/tracking/$provider")).delete().build()) }
    suspend fun syncTracker(provider: String): SyncResult = decode(send("POST", "/tracking/$provider/sync", JsonObject(emptyMap())))

    suspend fun myLibraries(): MyLibraries = get("/my/libraries")
    suspend fun createLibrary(name: String, type: MediaType, shared: Boolean) { send("POST", "/my/libraries", buildJsonObject { put("name", name); put("media_type", type.name.lowercase()); put("shared", shared) }) }
    suspend fun renameLibrary(id: Int, name: String) { send("PATCH", "/my/libraries/$id", buildJsonObject { put("name", name) }) }
    suspend fun shareLibrary(id: Int, on: Boolean) { send("PATCH", "/my/libraries/$id", buildJsonObject { put("shared", on) }) }
    suspend fun deleteLibrary(id: Int) = delete("/my/libraries/$id")
    suspend fun deleteMyItem(id: Int) = delete("/my/items/$id")
    suspend fun deleteMySeries(id: Int) = delete("/my/series/$id")
    /** `group` is the series or audiobook the file belongs to. */
    suspend fun upload(library: Int, name: String, group: String, body: RequestBody) {
        call(Request.Builder().url(url("/my/libraries/$library/upload")).header("X-Filename", headerSafe(name)).apply { if (group.isNotEmpty()) header("X-Group", headerSafe(group)) }.post(body).build())
    }
    suspend fun drive(): DriveStatus = get("/drive")
    /** Google's page to open. It ends on a trove:// link holding a code for `finishDrive`. */
    suspend fun connectDrive(verifier: String): String = decode<Address>(send("POST", "/drive/connect", buildJsonObject { put("challenge", challenge(verifier)) })).url
    suspend fun finishDrive(code: String, verifier: String) { send("POST", "/drive/finish", Exchange(code, verifier)) }
    suspend fun disconnectDrive() = delete("/drive")
    suspend fun driveFolders(parent: String): List<DriveEntry> = get("/drive/folders", "parent" to parent)
    suspend fun setDriveFolder(library: Int, folder: String) { send("PUT", "/my/libraries/$library/drive", buildJsonObject { put("folder_id", folder) }) }
    suspend fun watchDrive(library: Int, on: Boolean) { send("PATCH", "/my/libraries/$library/drive", buildJsonObject { put("watch", on) }) }
    suspend fun syncDrive(library: Int) { send("POST", "/my/libraries/$library/drive/sync", JsonObject(emptyMap())) }
    suspend fun removeDriveFolder(library: Int) = delete("/my/libraries/$library/drive")
    private suspend fun delete(path: String) { call(Request.Builder().url(url(path)).delete().build()) }

    // Music. Trove 0.40 and later.
    /** Asked for by name, because versions of the app from before music can't read this kind of library. */
    suspend fun hasMusic(): Boolean = get<JsonArray>("/libraries", "music" to 1).any { l -> (l as JsonObject).let { (it["media_type"] as? JsonPrimitive)?.content == "music" && (it["enabled"] as? JsonPrimitive)?.content != "false" } }
    suspend fun musicHome(): MusicHome = get("/music/home")
    suspend fun artists(q: String? = null, offset: Int = 0, limit: Int = 100): ArtistPage = get("/music/artists", "q" to q, "offset" to offset, "limit" to limit)
    suspend fun artist(id: Int): ArtistDetail = get("/music/artists/$id")
    suspend fun albums(sort: String = "title", q: String? = null, offset: Int = 0, limit: Int = 100): AlbumPage = get("/music/albums", "sort" to sort, "q" to q, "offset" to offset, "limit" to limit)
    suspend fun album(id: Int): Album = get("/music/albums/$id")
    suspend fun songs(sort: String = "title", q: String? = null, loved: Boolean = false, artist: Int? = null, offset: Int = 0, limit: Int = 100): SongPage = get("/music/tracks", "sort" to sort, "q" to q, "loved" to if (loved) true else null, "artist_id" to artist, "offset" to offset, "limit" to limit)
    suspend fun searchMusic(q: String): MusicFound = get("/music/search", "q" to q)
    suspend fun love(id: Int, on: Boolean) { call(Request.Builder().url(url("/music/tracks/$id/love")).method(if (on) "PUT" else "DELETE", if (on) "".toRequestBody() else null).build()) }
    suspend fun sendPlays(plays: List<SongPlay>) { send("POST", "/music/plays", mapOf("plays" to plays)) }
    suspend fun nowPlaying(id: Int) { send("POST", "/music/now", mapOf("track_id" to id)) }
    suspend fun playlists(): List<Playlist> = get("/music/playlists")
    suspend fun playlist(id: Int): Playlist = get("/music/playlists/$id")
    suspend fun createPlaylist(name: String, songs: List<Int>): Playlist = decode(send("POST", "/music/playlists", buildJsonObject { put("name", name); put("track_ids", JsonArray(songs.map { JsonPrimitive(it) })) }))
    suspend fun renamePlaylist(id: Int, name: String) { send("PATCH", "/music/playlists/$id", buildJsonObject { put("name", name) }) }
    suspend fun sharePlaylist(id: Int, on: Boolean) { send("PATCH", "/music/playlists/$id", buildJsonObject { put("shared", on) }) }
    suspend fun followPlaylist(id: Int, on: Boolean) { send("PATCH", "/music/playlists/$id", buildJsonObject { put("follow", on) }) }
    suspend fun checkPlaylist(id: Int) { send("POST", "/music/playlists/$id/check", JsonObject(emptyMap())) }
    suspend fun deletePlaylist(id: Int) = delete("/music/playlists/$id")
    suspend fun addToPlaylist(id: Int, songs: List<Int>) { send("POST", "/music/playlists/$id/tracks", mapOf("track_ids" to songs)) }
    suspend fun removeFromPlaylist(id: Int, entry: Int) = delete("/music/playlists/$id/entries/$entry")
    suspend fun orderPlaylist(id: Int, entries: List<Int>) { send("PUT", "/music/playlists/$id/order", mapOf("entry_ids" to entries)) }
    fun songFile(id: Int, to: String? = null, download: Boolean = false) = url("/music/tracks/$id/stream", "as" to to, "download" to if (download) true else null).toString()
    fun albumCover(id: Int, cover: String) = url("/music/albums/$id/cover", "w" to 600, "v" to cover).toString()
    /** The website's page for joining Plex, Spotify and Last.fm. */
    fun website(page: String) = base.toString().trimEnd('/') + "/#" + page

    // Apple TVs. Trove 0.41 and later.
    suspend fun tvs(since: Long, wait: Int): TvScreens = get("/remote/screens", "since" to since, "wait" to wait)
    suspend fun command(screen: String, c: TvCommand) { send("POST", "/remote/screens/$screen/commands", c) }
    suspend fun waitingTv(code: String): String = get<JsonObject>("/auth/code/$code").let { (it["name"] as? JsonPrimitive)?.content ?: "Apple TV" }
    suspend fun approveTv(code: String, allow: Boolean) { send("POST", "/auth/code/$code", buildJsonObject { put("allow", allow) }) }

    suspend fun requests(): List<MediaRequest> = get("/requests")
    suspend fun searchRequests(kind: RequestKind, q: String): SearchResults = get("/requests/search", "kind" to kind.name, "q" to q)
    suspend fun request(kind: RequestKind, h: SearchHit) { send("POST", "/requests", NewRequest(kind.name, h.title, h.creator, h.cover, h.year, h.payload)) }
    /** It's in the library already: nothing is downloaded. */
    suspend fun markAvailable(id: Int) { send("POST", "/requests/$id/status", buildJsonObject { put("status", "available") }) }
    suspend fun decide(id: Int, approve: Boolean) { send("POST", "/requests/$id/${if (approve) "approve" else "decline"}", JsonObject(emptyMap())) }
    suspend fun withdraw(id: Int) { call(Request.Builder().url(url("/requests/$id")).delete().build()) }

    /** A request the reader page made, passed on as it is. Only for paths `ReaderRules` allows. */
    suspend fun pass(method: String, path: String, body: String?): String = call(Request.Builder().url(url(path)).method(method, body?.toRequestBody("application/json".toMediaType())).build())

    fun cover(id: Int) = url("/items/$id/cover", "w" to 600).toString()
    fun seriesCover(id: Int) = url("/series/$id/cover", "w" to 600).toString()
    fun page(id: Int, page: Int) = url("/items/$id/pages/$page").toString()
    fun file(id: Int, fmt: String? = null, sequence: Int? = null) = url("/items/$id/file", "fmt" to fmt, "sequence" to sequence).toString()

    companion object {
        /** What the newest parts of this app need. */
        const val NEEDS = "0.41.0"
        const val UPDATE = "This needs a newer Trove server. Update your server, then try again."
        fun older(version: String, than: String = NEEDS): Boolean {
            fun parts(v: String) = v.trim().removePrefix("v").split('.').map { it.takeWhile(Char::isDigit).toIntOrNull() ?: 0 }
            val a = parts(version); val b = parts(than)
            for (i in 0..2) { val x = a.getOrElse(i) { 0 }; val y = b.getOrElse(i) { 0 }; if (x != y) return x < y }
            return false
        }
        val plain: OkHttpClient = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS)
            .addNetworkInterceptor { it.proceed(it.request().newBuilder().header("User-Agent", "Trove for Android").build()) }.build()

        /** Home addresses default to http (Trove has no certificate of its own); everything else to https. */
        fun parseAddress(text: String): HttpUrl? {
            var t = text.trim()
            if (t.isEmpty() || ' ' in t) return null
            if ("://" !in t) t = (if (isLocal(t.substringBefore('/').substringBefore(':'))) "http://" else "https://") + t
            val u = t.toHttpUrlOrNull() ?: return null
            if (u.username.isNotEmpty()) return null
            return u.newBuilder().query(null).fragment(null).encodedPath("/" + u.encodedPath.trim('/')).build()
        }
        fun isLocal(host: String): Boolean {
            val h = host.lowercase()
            if (h == "localhost" || h.endsWith(".local") || h.endsWith(".lan") || h.endsWith(".home.arpa")) return true
            val p = h.split('.').mapNotNull { it.toIntOrNull()?.takeIf { n -> n in 0..255 } }
            if (p.size == 4 && h.count { it == '.' } == 3) return p[0] == 10 || p[0] == 127 || (p[0] == 192 && p[1] == 168) || (p[0] == 172 && p[1] in 16..31)
            return '.' !in h
        }
        fun url(base: HttpUrl, path: String, vararg q: Pair<String, Any?>): HttpUrl =
            base.newBuilder().encodedPath(base.encodedPath.trimEnd('/') + "/api/v1" + path).apply { q.forEach { (k, v) -> if (v != null) addQueryParameter(k, v.toString()) } }.build()

        private fun post(url: HttpUrl, json: String, method: String = "POST") = Request.Builder().url(url).method(method, json.toRequestBody("application/json".toMediaType())).build()

        private fun run(http: OkHttpClient, r: Request): String {
            val response: Response = try { http.newCall(r).execute() } catch (e: TroveError) { throw e } catch (e: IOException) { throw TroveError(0, "Can't reach your server.") }
            return response.use {
                val body = try { it.body.string() } catch (e: IOException) { throw TroveError(0, "The connection dropped.") }
                if (!it.isSuccessful) throw TroveError(it.code, detail(body).let { d -> if (it.code == 404 && d == "Not Found") UPDATE else d } ?: "The server answered with an error (${it.code}).")
                body
            }
        }
        private fun detail(body: String): String? = runCatching {
            when (val d = (TroveJson.parseToJsonElement(body) as JsonObject)["detail"]) {
                is JsonPrimitive -> d.content
                is JsonArray -> ((d.first() as JsonObject)["msg"] as JsonPrimitive).content
                else -> null
            }
        }.getOrNull()
        private inline fun <reified T> decode(s: String): T = try { TroveJson.decodeFromString(s) } catch (e: SerializationException) { throw TroveError(200, unreadable(s)) }
        /** An older server answers a page it doesn't have with its website. */
        fun unreadable(s: String) = if (s.trimStart().startsWith("<")) UPDATE else "The server's answer wasn't what the app expected."

        @Serializable private data class Login(val username: String, val password: String)
        @Serializable private data class Exchange(val code: String, val verifier: String)
        @Serializable private data class Address(val url: String)
        @Serializable private data class Status(val setupRequired: Boolean)
        private fun credential(p: TokenPair) = Credential(p, System.currentTimeMillis() + p.expiresIn * 1000)

        /** Confirms there's a Trove at this address before anything secret is typed. */
        suspend fun probe(base: HttpUrl): SsoConfig = withContext(Dispatchers.IO) {
            try { decode<Status>(run(plain, Request.Builder().url(url(base, "/auth/status")).build())) } catch (e: TroveError) { throw if (e.temporary) e else TroveError(404, "There's no Trove server at that address.") }
            runCatching { decode<SsoConfig>(run(plain, Request.Builder().url(url(base, "/auth/oidc/config")).build())) }.getOrDefault(SsoConfig())
        }
        suspend fun signIn(base: HttpUrl, username: String, password: String) = withContext(Dispatchers.IO) { credential(decode(run(plain, post(url(base, "/auth/login"), TroveJson.encodeToString(Login(username, password)))))) }
        /** Replaces the password someone was given, with the sign-in that password got them. */
        suspend fun choosePassword(base: HttpUrl, given: Credential, password: String) = withContext(Dispatchers.IO) {
            credential(decode(run(plain, post(url(base, "/me/password"), buildJsonObject { put("new_password", password) }.toString(), "PUT").newBuilder().header("Authorization", "Bearer ${given.pair!!.accessToken}").build())))
        }
        /** A key is checked by using it. */
        suspend fun signIn(base: HttpUrl, key: String) = withContext(Dispatchers.IO) {
            decode<User>(run(plain, Request.Builder().url(url(base, "/auth/me")).header("Authorization", "Bearer $key").build())); Credential(apiKey = key)
        }
        fun newVerifier(): String = b64(ByteArray(32).also { SecureRandom().nextBytes(it) })
        /** The page to open; its answer is only useful to whoever holds the verifier. */
        fun ssoUrl(base: HttpUrl, verifier: String) = url(base, "/auth/oidc/login", "app_challenge" to challenge(verifier)).toString()
        private fun challenge(verifier: String) = b64(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()))
        fun headerSafe(s: String): String = java.net.URLEncoder.encode(java.text.Normalizer.normalize(s, java.text.Normalizer.Form.NFC), "UTF-8").replace("+", "%20")
        suspend fun finishSso(base: HttpUrl, code: String, verifier: String) = withContext(Dispatchers.IO) { credential(decode(run(plain, post(url(base, "/auth/oidc/exchange"), TroveJson.encodeToString(Exchange(code, verifier)))))) }
        /** "Every library" is a null the server has to be told; left out, it would keep the old choice. */
        fun trackerBody(sync: Boolean, libraries: List<Int>?) = buildJsonObject { put("sync", sync); put("library_ids", libraries?.let { l -> JsonArray(l.map { JsonPrimitive(it) }) } ?: JsonNull) }
        private fun b64(b: ByteArray) = Base64.getUrlEncoder().withoutPadding().encodeToString(b)
    }
}
