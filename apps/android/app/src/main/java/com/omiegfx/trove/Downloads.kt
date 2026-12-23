package com.omiegfx.trove

import android.text.format.Formatter
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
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

/** Books kept on the phone: a folder each, comics as single pages, usable once the manifest is written. */
class Downloads(private val root: File, private val scope: CoroutineScope) {
    @Serializable data class Manifest(val item: Item, val audio: AudioInfo? = null, val pageCount: Int? = null, val files: Map<Int, String>, val cover: Boolean, val bytes: Long)
    sealed interface State { data object None : State; data object Waiting : State; data class Running(val fraction: Float) : State; data object Done : State; data class Failed(val message: String) : State }
    /** Something asked for: enough to name it in a list, and to carry on after the app was closed. */
    @Serializable data class Ask(val id: Int, val title: String, val detail: String, val media: MediaType, val series: Int? = null) {
        constructor(i: Item) : this(i.id, i.groupTitle, if (i.mediaType == MediaType.PODCAST && i.seriesId != null) i.title else i.cardDetail, i.mediaType, i.shelfSeriesId)
        companion object {
            /** A book in a series is its own title; a chapter belongs to its story. */
            fun of(e: SeriesEntry, s: SeriesDetail) = if (e.mediaType == MediaType.COMIC) Ask(e.id, s.name, e.label, e.mediaType, s.id) else Ask(e.id, e.title, s.name, e.mediaType)
        }
    }
    /** One file of a download: a track, a page or the book itself. */
    data class Part(val name: String, val size: Long = 0)
    /** What's being fetched right now: which part, and how much of it is here. */
    data class Work(val parts: List<Part>, val at: Int = 0, val fraction: Float = 0f)
    val saved = mutableStateMapOf<Int, Manifest>()
    val active = mutableStateMapOf<Int, State>()
    val work = mutableStateMapOf<Int, Work>()
    /** Everything not finished yet, in the order it was asked for. */
    val asks = mutableStateListOf<Ask>()
    private val jobs = HashMap<Int, Job>()
    private var client: TroveClient? = null
    /** Stopped by the connection, so worth another go by itself. */
    private val dropped = HashSet<Int>()
    private val list get() = File(root, "waiting.json")
    private val writing = Mutex()

    init { root.listFiles()?.forEach { d -> runCatching { TroveJson.decodeFromString<Manifest>(File(d, "manifest.json").readText()) }.getOrNull()?.let { saved[it.item.id] = it } }
        runCatching { TroveJson.decodeFromString<List<Ask>>(list.readText()) }.getOrNull()?.filter { it.id !in saved }?.forEach { asks.add(it); active[it.id] = State.Waiting }
    }

    private fun dir(id: Int) = File(root, "$id")
    fun state(id: Int): State = if (id in saved) State.Done else active[id] ?: State.None
    fun file(id: Int, n: Int = 0): File? = saved[id]?.files?.get(n)?.let { File(dir(id), it) }
    fun cover(id: Int): File? = saved[id]?.takeIf { it.cover }?.let { File(dir(id), "cover") }
    val total get() = saved.values.sumOf { it.bytes }

    fun start(item: Item, client: TroveClient) = start(listOf(Ask(item)), client)

    /** Two at a time, in the order they were asked for. The rest wait. */
    fun start(more: List<Ask>, client: TroveClient) {
        this.client = client
        for (a in more) {
            if (a.id in saved || (active[a.id] !is State.Failed && asks.any { it.id == a.id })) continue
            asks.removeAll { it.id == a.id }; asks.add(a); active[a.id] = State.Waiting; dropped.remove(a.id)
        }
        note(); next()
    }
    /** Goes on with what was left when the app was closed or the connection went. */
    fun carryOn(client: TroveClient) { this.client = client; dropped.forEach { active[it] = State.Waiting }; dropped.clear(); next() }

    private fun note() { runCatching { root.mkdirs(); val t = File(root, "waiting.tmp"); t.writeText(TroveJson.encodeToString(asks.toList())); t.renameTo(list) } }
    private fun next() {
        val c = client ?: return
        for (a in asks.toList()) {
            if (jobs.size >= 2) return
            if (a.id in jobs || active[a.id] != State.Waiting) continue
            active[a.id] = State.Running(0f)
            jobs[a.id] = scope.launch(start = CoroutineStart.LAZY) {
                var problem: String? = null
                try { saved[a.id] = fetch(a.id, c); asks.removeAll { it.id == a.id }; active.remove(a.id) } catch (e: Exception) {
                    withContext(Dispatchers.IO + NonCancellable) { dir(a.id).deleteRecursively() }
                    if (e !is CancellationException && isActive) { problem = if (e is IOException && e !is TroveError) "The connection dropped." else e.message ?: "The download stopped."; if (e is IOException && (e !is TroveError || e.temporary)) dropped.add(a.id) }
                }
                jobs.remove(a.id); work.remove(a.id)
                // Asked for again while it was being cancelled: it waits its turn like any other.
                if (asks.any { it.id == a.id }) active[a.id] = problem?.let { State.Failed(it) } ?: State.Waiting
                if (client != null) { note(); next() }
            }.also { it.start() }
        }
    }
    private suspend fun fetch(id: Int, client: TroveClient): Manifest = withContext(Dispatchers.IO) {
        val item = client.item(id); val dir = dir(id).apply { deleteRecursively(); mkdirs() }; val files = HashMap<Int, String>()
        var parts = emptyList<Part>()
        fun begin(p: List<Part>) { parts = p; scope.launch { if (jobs[id]?.isActive == true) work[id] = Work(p) } }
        /** Part `at` is this far along. */
        fun progress(at: Int, f: Float) { scope.launch { if (jobs[id]?.isActive == true && id !in saved) { active[id] = State.Running((at + f) / parts.size); work[id] = Work(parts, at, f) } } }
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
                begin(from.mapIndexed { i, (n, _) -> Part(if (from.size == 1) "Audio file" else "Part ${i + 1}", item.files.firstOrNull { it.sequence == n && !it.missing }?.sizeBytes ?: 0) })
                from.forEachIndexed { i, (n, u) -> progress(i, 0f); get(u, File(dir, "audio-$n")) { f -> progress(i, f) }; files[n] = "audio-$n" } }
            ReaderKind.COMIC -> { val n = client.pageCount(id); if (n == 0) throw TroveError(404, "This chapter has no pages."); pages = n
                begin((1..n).map { Part("Page $it") })
                for (p in 0 until n) { progress(p, 0f); get(client.page(id, p), File(dir, "page-$p")); files[p] = "page-$p" } }
            ReaderKind.EPUB, ReaderKind.PDF -> { val f = if (item.readerKind == ReaderKind.EPUB) item.ebookFormat ?: "epub" else "pdf"; begin(listOf(Part("${f.uppercase()} file", item.files.firstOrNull { it.fmt == f && !it.missing }?.sizeBytes ?: 0))); get(client.file(id, f), File(dir, "book.$f")) { progress(0, it) }; files[0] = "book.$f" }
            null -> throw TroveError(415, "The app can't open this kind of file.")
        }
        val cover = item.hasCover && try { get(client.cover(id), File(dir, "cover")); true } catch (e: IOException) { false }
        ensureActive()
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
    fun cancel(ids: Collection<Int>) { asks.removeAll { it.id in ids }; ids.forEach { active.remove(it); work.remove(it); dropped.remove(it); jobs[it]?.cancel() }; note(); next() }
    fun remove(id: Int) = remove(listOf(id))
    fun remove(ids: Collection<Int>) { cancel(ids); val gone = ids.filter { saved.remove(it) != null }; if (gone.isNotEmpty()) scope.launch(Dispatchers.IO) { gone.forEach { dir(it).deleteRecursively() } } }
    /** Stops the work but keeps the list for the next sign-in. */
    fun stop() { client = null; jobs.values.toList().forEach { it.cancel() } }
}

// MARK: Screens

/** What a download is doing, in words: "Page 12 of 40". */
fun Downloads.doing(id: Int): String = when (val s = state(id)) {
    is Downloads.State.Failed -> s.message; Downloads.State.Waiting -> "Waiting"; Downloads.State.Done -> "On this device"; Downloads.State.None -> ""
    is Downloads.State.Running -> work[id]?.let { w -> if (w.parts.size > 1) "${w.parts[w.at].name} of ${w.parts.size}" else "${(s.fraction * 100).toInt()}%" } ?: "Starting…"
}

/** A chapter's download in its list: here, on the way, or waiting. */
@Composable fun DownloadMark(id: Int) = when (val s = session.downloads.state(id)) {
    Downloads.State.Done -> Icon(Icons.Filled.DownloadDone, "Downloaded", tint = Muted)
    Downloads.State.Waiting -> Icon(Icons.Outlined.Schedule, "Waiting to download", Modifier.size(20.dp), tint = Muted)
    is Downloads.State.Running -> CircularProgressIndicator({ s.fraction }, Modifier.size(20.dp).semantics { contentDescription = "Downloading" }, strokeWidth = 2.dp)
    is Downloads.State.Failed -> Icon(Icons.Filled.ErrorOutline, "Download failed", tint = MaterialTheme.colorScheme.error)
    Downloads.State.None -> {}
}

@Composable private fun Heading(t: String) = Text(t, Modifier.padding(16.dp, 16.dp, 16.dp, 4.dp).semantics { heading() }, style = MaterialTheme.typography.titleMedium)
@Composable private fun Bar(d: Downloads, id: Int) { (d.state(id) as? Downloads.State.Running)?.let { s -> LinearProgressIndicator({ s.fraction }, Modifier.fillMaxWidth().padding(top = 6.dp)) } }
private val Item.groupTitle get() = if (shelfSeriesId != null) seriesName ?: title else title
private fun count(n: Int, media: MediaType?) = (if (media == MediaType.PODCAST) "episode" else "chapter").let { if (n == 1) "1 $it" else "$n ${it}s" }

@Composable fun DownloadsScreen() {
    val nav = LocalNav.current; val d = session.downloads; val context = LocalContext.current
    fun size(b: Long) = Formatter.formatShortFileSize(context, b)
    // A story is one line, with its chapters inside.
    val coming = d.asks.groupBy { it.series to (if (it.series == null) it.id else 0) }.values.toList()
    val here = d.saved.values.groupBy { it.item.shelfSeriesId to (if (it.item.shelfSeriesId == null) it.item.id else 0) }.values.sortedBy { it.first().item.groupTitle.lowercase() }
    Page("Downloads") { LazyColumn(Modifier.fillMaxSize()) {
        if (coming.isNotEmpty()) item { Heading("Downloading") }
        items(coming, key = { "ask-${it.first().id}" }) { g ->
            val a = g.firstOrNull { d.state(it.id) is Downloads.State.Running } ?: g.first(); val art = a.series?.takeIf { a.media == MediaType.COMIC }?.let { session.client?.seriesCover(it) } ?: session.client?.cover(a.id)
            ListItem({ Text(a.title, maxLines = 2, overflow = TextOverflow.Ellipsis) }, Modifier.clickable { nav.go(if (a.series != null) Screen.DownloadedSeries(a.series, a.title, a.media) else Screen.DownloadParts(a.id, a.title)) },
                supportingContent = { Column { Text((if (a.series != null) a.detail + " · " else "") + d.doing(a.id)); if (g.size > 1) Text("${count(g.size, a.media)} to go", color = Muted); Bar(d, a.id) } },
                leadingContent = { Cover(art, a.title, a.media.coverRatio, Modifier.width(44.dp), 5.dp) },
                trailingContent = { IconButton({ d.cancel(g.map { it.id }) }) { Icon(Icons.Filled.Close, "Cancel ${a.title}") } })
        }
        if (here.isNotEmpty() && coming.isNotEmpty()) item { Heading("On this device") }
        items(here, key = { "saved-${it.first().item.id}" }) { g ->
            val m = g.first(); val series = m.item.shelfSeriesId; val title = m.item.groupTitle; var ask by remember { mutableStateOf(false) }
            ListItem({ Text(title, maxLines = 2) }, Modifier.clickable { if (series != null) nav.go(Screen.DownloadedSeries(series, title, m.item.mediaType)) else nav.open(m.item) },
                supportingContent = { Text((if (series != null) count(g.size, m.item.mediaType) + " · " else "") + size(g.sumOf { it.bytes })) },
                leadingContent = { Cover(coverOf(m.item), m.item.title, m.item.mediaType.coverRatio, Modifier.width(44.dp), 5.dp) },
                trailingContent = { IconButton({ if (g.size > 1) ask = true else d.remove(m.item.id) }) { Icon(Icons.Outlined.Delete, "Remove $title") } })
            if (ask) RemoveAll(count(g.size, m.item.mediaType), { ask = false }) { d.remove(g.map { it.item.id }) }
        }
        if (here.isEmpty() && coming.isEmpty()) item { Empty("No downloads", "Download a book, audiobook, episode or chapter to open it without a connection.") }
    } }
}

@Composable private fun RemoveAll(what: String, close: () -> Unit, go: () -> Unit) = AlertDialog(close, { TextButton({ close(); go() }) { Text("Remove") } }, dismissButton = { TextButton(close) { Text("Cancel") } },
    title = { Text("Remove $what from this device?") }, text = { Text("They stay on your server.") })

/** One story's chapters or one show's episodes: those on the way, then those here. */
@Composable fun DownloadedSeriesScreen(id: Int, name: String, media: MediaType) {
    val show = media == MediaType.PODCAST
    val nav = LocalNav.current; val d = session.downloads; val context = LocalContext.current; var ask by remember { mutableStateOf(false) }
    val coming = d.asks.filter { it.series == id }; val here = d.saved.values.filter { it.item.shelfSeriesId == id }.sortedWith(if (show) compareByDescending { it.item.publishedAt ?: "" } else compareBy({ it.item.seriesIndex ?: Double.MAX_VALUE }, { it.item.title }))
    Page(name, { if (here.isNotEmpty()) IconButton({ ask = true }) { Icon(Icons.Outlined.Delete, if (show) "Remove all episodes" else "Remove all chapters") } }) { LazyColumn(Modifier.fillMaxSize()) {
        item { TextButton({ nav.go(if (show) Screen.Podcast(PodcastFeed(-id, id, name)) else Screen.Series(id)) }, Modifier.padding(horizontal = 4.dp)) { Text(if (show) "See the whole show" else "See the whole story") } }
        if (coming.isNotEmpty()) item { Row(verticalAlignment = Alignment.Bottom) { Box(Modifier.weight(1f)) { Heading("Downloading") }; TextButton({ d.cancel(coming.map { it.id }) }) { Text("Cancel all") } } }
        items(coming, key = { "ask-${it.id}" }) { a -> val failed = d.state(a.id) is Downloads.State.Failed
            ListItem({ Text(a.detail) }, Modifier.clickable { nav.go(Screen.DownloadParts(a.id, "$name, ${a.detail}")) },
                supportingContent = { Column { Text(d.doing(a.id), color = if (failed) MaterialTheme.colorScheme.error else Muted); Bar(d, a.id) } },
                trailingContent = { Row { if (failed) IconButton({ session.client?.let { d.start(listOf(a), it) } }) { Icon(Icons.Filled.Refresh, "Try ${a.detail} again") }; IconButton({ d.cancel(listOf(a.id)) }) { Icon(Icons.Filled.Close, "Cancel ${a.detail}") } } }) }
        if (here.isNotEmpty()) item { Heading("On this device") }
        items(here, key = { "saved-${it.item.id}" }) { m -> ListItem({ Text(m.item.title, maxLines = 2) }, Modifier.clickable { nav.open(m.item) },
            supportingContent = { Text((m.pageCount?.let { "$it pages · " } ?: if (show) listOfNotNull(parseDate(m.item.publishedAt)?.let(::day), m.item.durationSeconds?.takeIf { it > 0 }?.let(::length)).joinToString("") { "$it · " } else "") + Formatter.formatShortFileSize(context, m.bytes)) },
            trailingContent = { IconButton({ d.remove(m.item.id) }) { Icon(Icons.Outlined.Delete, "Remove ${m.item.title}") } }) }
        if (coming.isEmpty() && here.isEmpty()) item { Empty("No downloads", "None of these ${if (show) "episodes" else "chapters"} are on this device.") }
    } }
    if (ask) RemoveAll(count(here.size, media), { ask = false }) { d.remove(here.map { it.item.id }) }
}

/** What's inside one download: its tracks, its pages or its file, each with how far it has got. */
@Composable fun DownloadPartsScreen(id: Int, name: String) {
    val nav = LocalNav.current; val d = session.downloads; val context = LocalContext.current; val s = d.state(id); val w = d.work[id]
    Page(name, { if (s != Downloads.State.None && s != Downloads.State.Done) IconButton({ d.cancel(listOf(id)); nav.back() }) { Icon(Icons.Filled.Close, "Cancel download") } }) { LazyColumn(Modifier.fillMaxSize()) {
        item { Column(Modifier.fillMaxWidth().padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text(if (s == Downloads.State.None) "Not downloaded" else d.doing(id), style = MaterialTheme.typography.titleMedium); Bar(d, id)
            d.saved[id]?.let { m -> Text(Formatter.formatShortFileSize(context, m.bytes), color = Muted); Button({ nav.open(m.item) }) { Text("Open") } }
            if (s is Downloads.State.Failed) d.asks.firstOrNull { it.id == id }?.let { a -> Button({ session.client?.let { d.start(listOf(a), it) } }) { Text("Try again") } }
        } }
        if (w != null) itemsIndexed(w.parts) { i, p -> ListItem({ Text(p.name) },
            supportingContent = if (p.size > 0 || i == w.at) { { Column { if (p.size > 0) Text(Formatter.formatShortFileSize(context, p.size)); if (i == w.at) LinearProgressIndicator({ w.fraction }, Modifier.fillMaxWidth().padding(top = 6.dp)) } } } else null,
            trailingContent = { when { i < w.at -> Icon(Icons.Filled.CheckCircle, "Downloaded", tint = Muted); i == w.at -> Icon(Icons.Outlined.Download, "Downloading", tint = Ruby); else -> Icon(Icons.Outlined.Schedule, "Waiting", tint = Muted) } }) }
    } }
}
