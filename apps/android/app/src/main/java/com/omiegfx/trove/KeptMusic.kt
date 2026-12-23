package com.omiegfx.trove

import android.text.format.Formatter
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.io.File
import java.io.IOException
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import okhttp3.Request

/** Music kept on the phone: albums, playlists, favourites and single songs. A song in several of them is one file,
 *  named after its id, and goes when nothing here holds it any more. */
class KeptMusic(private val root: File, private val scope: CoroutineScope) {
    @Serializable data class Group(val key: String, val title: String, val under: String, val songs: List<Song>, val album: Album? = null, val playlist: Playlist? = null) {
        val covers get() = playlist?.covers?.takeIf { it.isNotEmpty() } ?: songs.filter { it.cover != null }.distinctBy { it.albumId }.take(1).map { CoverRef(it.albumId, it.cover!!) }
    }
    val groups = mutableStateListOf<Group>()
    /** The files here, by song. */
    val files = mutableStateMapOf<Int, File>()
    private val sizes = HashMap<Int, Long>()
    /** Songs that can't be had, and why. */
    val failed = mutableStateMapOf<Int, String>()
    /** Why nothing more is coming for now. */
    var stopped by mutableStateOf<String?>(null); private set
    private val jobs = HashMap<Int, Job>()
    private var client: TroveClient? = null
    private val writing = Mutex()
    private var checked = 0L
    private val list = File(root, "kept.json")
    private val covers = File(root, "covers")

    init {
        runCatching { TroveJson.decodeFromString<List<Group>>(list.readText()) }.getOrNull()?.let(groups::addAll)
        root.listFiles()?.forEach { f -> val id = f.name.substringBefore('.').toIntOrNull(); if (id != null) { files[id] = f; sizes[id] = f.length() } else if (f.name.startsWith("part-")) f.delete() }
    }

    fun group(key: String) = groups.firstOrNull { it.key == key }
    fun file(id: Int): File? = files[id]
    fun cover(album: Int): File? = File(covers, "$album").takeIf { groups.isNotEmpty() && it.exists() }
    fun done(g: Group) = g.songs.count { it.id in files }
    fun size(g: Group) = g.songs.distinctBy { it.id }.sumOf { if (it.id in files) sizes[it.id] ?: 0 else 0 }
    val total get() = if (files.isEmpty()) 0 else sizes.values.sum()
    /** Every song that's here, for playing them all. */
    val here get() = groups.flatMap { it.songs }.distinctBy { it.id }.filter { it.id in files }
    val busy get() = stopped == null && groups.any { g -> g.songs.any { it.id !in files && it.id !in failed } }

    fun keep(g: Group, client: TroveClient) {
        this.client = client; stopped = null; put(g); g.songs.forEach { failed.remove(it.id) }; next()
    }
    private fun put(g: Group) { val at = groups.indexOfFirst { it.key == g.key }; if (at < 0) groups.add(g) else groups[at] = g; note(); sweep() }
    fun keepSong(s: Song, client: TroveClient) = keep((group(SINGLES) ?: Group(SINGLES, "Songs", "One at a time", emptyList())).let { g -> g.copy(songs = g.songs.filter { it.id != s.id } + s) }, client)
    fun removeSong(id: Int) { val g = group(SINGLES) ?: return; val left = g.songs.filter { it.id != id }; if (left.isEmpty()) remove(SINGLES) else put(g.copy(songs = left)) }
    fun remove(key: String) { groups.removeAll { it.key == key }; note(); sweep() }
    /** The list may have changed on the server since. */
    fun update(g: Group) { val old = group(g.key) ?: return; if (old != g) { put(g); next() } }

    /** Goes on with what was left, and brings what's kept up to date with the server. */
    fun carryOn(c: TroveClient) {
        client = c; stopped = null; failed.clear(); next()
        if (System.currentTimeMillis() - checked < 600_000) return
        checked = System.currentTimeMillis()
        scope.launch {
            for (g in groups.toList()) try {
                when { g.key == LOVED -> update(loved(allLoved(c))); g.playlist != null -> update(of(c.playlist(g.playlist.id))) }
            } catch (e: TroveError) { if (e.temporary) return@launch; if (e.code == 404) remove(g.key) }
        }
    }
    fun stop() { client = null; jobs.values.toList().forEach { it.cancel() } }

    private fun note() { val now = groups.toList(); scope.launch(Dispatchers.IO) { writing.withLock { runCatching { root.mkdirs(); val t = File(root, "part-list"); t.writeText(TroveJson.encodeToString(now)); t.renameTo(list) } } } }
    private fun sweep() {
        val wanted = groups.flatMapTo(HashSet()) { g -> g.songs.map { it.id } }; val albums = groups.flatMapTo(HashSet()) { g -> g.songs.map { "${it.albumId}" } }
        jobs.filterKeys { it !in wanted }.values.toList().forEach { it.cancel() }
        val gone = files.keys.filter { it !in wanted }.mapNotNull { sizes.remove(it); files.remove(it) }
        scope.launch(Dispatchers.IO) { gone.forEach { it.delete() }; covers.listFiles()?.forEach { if (it.name !in albums) it.delete() } }
    }
    private fun next() {
        val c = client ?: return
        if (stopped != null) return
        val seen = HashSet<Int>()
        for (g in groups) for (s in g.songs) {
            if (jobs.size >= 3) return
            if (s.id in files || s.id in jobs || s.id in failed || !seen.add(s.id)) continue
            jobs[s.id] = scope.launch(start = CoroutineStart.LAZY) {
                try {
                    val f = fetch(s, c); val size = withContext(Dispatchers.IO) { f.length() }
                    if (groups.any { g -> g.songs.any { it.id == s.id } }) { sizes[s.id] = size; files[s.id] = f } else withContext(Dispatchers.IO) { f.delete() }
                } catch (e: IOException) {
                    if (e is TroveError && !e.temporary) { if (e.code == 403) stopped = e.message else failed[s.id] = e.message ?: "It couldn't be downloaded." }
                    else if (isActive) stopped = if (root.usableSpace < SPARE) "This device is nearly full." else "The connection dropped. Downloads go on when it's back."
                } finally { jobs.remove(s.id); if (client != null) next() }
            }.also { it.start() }
        }
    }
    private suspend fun fetch(s: Song, c: TroveClient): File = withContext(Dispatchers.IO) {
        root.mkdirs(); covers.mkdirs()
        if (root.usableSpace < SPARE) throw IOException("full")
        val to = Songs.converted(s); val part = File(root, "part-${s.id}")
        try {
            get(c, c.songFile(s.id, to, true), part)
            val art = File(covers, "${s.albumId}")
            if (s.cover != null && !art.exists()) { val p = File(root, "part-cover-${s.id}"); try { get(c, c.albumCover(s.albumId, s.cover), p); p.renameTo(art) } catch (e: TroveError) { p.delete() } }
            File(root, "${s.id}.${to ?: s.fmt}").also { if (!part.renameTo(it)) throw IOException("full") }
        } finally { part.delete() }
    }
    private suspend fun get(c: TroveClient, url: String, to: File) = coroutineScope {
        c.http.newCall(Request.Builder().url(url).build()).execute().use { r ->
            if (!r.isSuccessful) throw TroveError(r.code, when (r.code) { 403 -> "Your account isn't allowed to download."; 410 -> "Its file isn't on the server any more."; else -> "The server answered with an error (${r.code})." })
            val size = r.body.contentLength(); var done = 0L
            r.body.byteStream().use { i -> to.outputStream().use { o -> val buf = ByteArray(1 shl 16); while (true) { ensureActive(); val n = i.read(buf); if (n < 0) break; o.write(buf, 0, n); done += n } } }
            if (size >= 0 && done != size) throw TroveError(0, "The connection dropped.")
        }
    }

    companion object {
        const val SINGLES = "songs"; const val LOVED = "loved"; private const val SPARE = 300L shl 20
        fun of(a: Album) = Group("album-${a.id}", a.title, a.artist, a.tracks, album = a)
        fun of(p: Playlist) = Group("playlist-${p.id}", p.name, "Playlist", p.entries.mapNotNull { it.track }, playlist = p)
        fun loved(songs: List<Song>) = Group(LOVED, "Favourites", "Kept up to date", songs)
        suspend fun allLoved(c: TroveClient): List<Song> {
            val all = ArrayList<Song>()
            while (all.size < 20_000) { val p = c.songs("loved", null, true, offset = all.size, limit = 1000); all += p.tracks; if (p.tracks.isEmpty() || all.size >= p.total) break }
            return all.distinctBy { it.id }
        }
    }
}

// MARK: Screens

/** Beside an album, a playlist or the favourites: keep it here, see how far it is, or let it go. */
@Composable fun KeepButton(key: String, title: String, make: suspend (TroveClient) -> KeptMusic.Group) {
    val m = session.music; val g = m.group(key); var ask by remember { mutableStateOf(false) }; var busy by remember { mutableStateOf(false) }; var problem by remember { mutableStateOf<String?>(null) }
    fun go() { val c = session.client ?: return; if (busy) return; busy = true; session.scope.launch { try { m.keep(make(c), c) } catch (e: TroveError) { problem = e.message } finally { busy = false } } }
    if (g == null) IconButton({ go() }, enabled = !busy) { if (busy) CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp) else Icon(Icons.Outlined.Download, "Download") }
    else { val done = m.done(g)
        IconButton({ ask = true }) {
            if (done == g.songs.size) Icon(Icons.Filled.DownloadDone, "Downloaded", tint = MaterialTheme.colorScheme.primary)
            else if (m.stopped != null || g.songs.none { it.id !in m.files && it.id !in m.failed }) Icon(Icons.Filled.ErrorOutline, "Download stopped", tint = MaterialTheme.colorScheme.error)
            else CircularProgressIndicator({ done / g.songs.size.toFloat() }, Modifier.size(22.dp).semantics { contentDescription = "Downloading, $done of ${g.songs.size} songs" }, strokeWidth = 2.dp)
        }
        if (ask) AlertDialog({ ask = false }, title = { Text(title) }, text = { Text(state(m, g)) },
            confirmButton = { if (done < g.songs.size && !m.busy) TextButton({ ask = false; go() }) { Text("Try again") } else TextButton({ ask = false }) { Text("OK") } },
            dismissButton = { TextButton({ ask = false; m.remove(key) }) { Text("Remove from this device") } })
    }
    problem?.let { AlertDialog({ problem = null }, { TextButton({ problem = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

private fun state(m: KeptMusic, g: KeptMusic.Group): String {
    val done = m.done(g); val lost = g.songs.count { it.id in m.failed }
    return when {
        done == g.songs.size -> "On this device, $done ${if (done == 1) "song" else "songs"}."
        m.stopped != null -> "$done of ${g.songs.size} songs. ${m.stopped}"
        lost > 0 -> "$done of ${g.songs.size} songs. $lost couldn't be downloaded: ${g.songs.firstNotNullOf { m.failed[it.id] }}"
        else -> "$done of ${g.songs.size} songs so far."
    }
}

@Composable fun KeptMusicScreen() = Page("Downloaded music") { KeptMusicList() }

/** Also what the Music page shows with no connection. */
@Composable fun KeptMusicList() {
    val nav = LocalNav.current; val m = session.music; val context = LocalContext.current; var removing by remember { mutableStateOf<KeptMusic.Group?>(null) }
    LazyColumn(Modifier.fillMaxSize()) {
        if (session.offline) item { Text("Can't reach your server. This music still plays.", Modifier.padding(16.dp), color = Muted) }
        if (m.files.isNotEmpty()) item { Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
            Button({ session.songs.play(m.here, shuffle = true) }) { Icon(Icons.Filled.Shuffle, null); Text(" Shuffle all") }
            Text("${m.files.size} ${if (m.files.size == 1) "song" else "songs"} · ${Formatter.formatShortFileSize(context, m.total)}", color = Muted)
        } }
        m.stopped?.let { why -> item { ListItem({ Text(why) }, trailingContent = { TextButton({ session.client?.let(m::carryOn) }) { Text("Try again") } }) } }
        items(m.groups.sortedBy { it.title.lowercase() }, key = { it.key }) { g -> val done = m.done(g)
            ListItem({ Text(g.title, maxLines = 1, overflow = TextOverflow.Ellipsis) }, Modifier.clickable { nav.go(when { g.album != null -> Screen.AlbumDetail(g.album.id); g.playlist != null -> Screen.PlaylistPage(g.playlist.id); else -> Screen.KeptSongs(g.key) }) },
                supportingContent = { Column { Text(if (done == g.songs.size) "${g.under} · ${Formatter.formatShortFileSize(context, m.size(g))}" else "$done of ${g.songs.size} songs", maxLines = 1, overflow = TextOverflow.Ellipsis)
                    if (done < g.songs.size) LinearProgressIndicator({ done / g.songs.size.toFloat() }, Modifier.fillMaxWidth().padding(top = 6.dp)) } },
                leadingContent = { Cover(g.covers.firstOrNull()?.let { session.albumArt(it.albumId, it.cover) }, g.title, 1f, Modifier.width(52.dp), 6.dp) },
                trailingContent = { IconButton({ removing = g }) { Icon(Icons.Outlined.Delete, "Remove ${g.title}") } })
        }
        if (m.groups.isEmpty()) item { Empty("No music on this device", "Open an album, a playlist or your favourites and choose the download button.") }
    }
    removing?.let { g -> ConfirmDelete("Remove “${g.title}” from this device?", "It stays on your server.", { removing = null }, "Remove") { m.remove(g.key) } }
}
