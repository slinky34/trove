@file:kotlin.OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
package com.omiegfx.trove

import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.*
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.automirrored.outlined.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.media3.common.Player.REPEAT_MODE_ALL
import androidx.media3.common.Player.REPEAT_MODE_OFF
import androidx.media3.common.Player.REPEAT_MODE_ONE
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private fun count(n: Int, what: String) = "%,d".format(n) + " " + what + if (n == 1) "" else "s"
private fun art(id: Int, cover: String?) = session.albumArt(id, cover)
private fun CoverRef?.art() = this?.let { art(it.albumId, it.cover) }
private val sources = mapOf("plex" to "Plex", "spotify" to "Spotify", "apple" to "Apple Music", "deezer" to "Deezer")

/** A long list, fetched a part at a time as it's scrolled. */
private class Pages<T>(val rows: List<T>?, val total: Int, val problem: String?, val again: () -> Unit, val end: () -> Unit)
@Composable private fun <T> pages(vararg keys: Any?, fetch: suspend (Int) -> Pair<Int, List<T>>): Pages<T> {
    var rows by remember(*keys) { mutableStateOf<List<T>?>(null) }; var total by remember(*keys) { mutableIntStateOf(0) }; var problem by remember(*keys) { mutableStateOf<String?>(null) }
    var wanted by remember(*keys) { mutableIntStateOf(1) }; var turn by remember { mutableIntStateOf(0) }
    LaunchedEffect(*keys, wanted, turn) {
        val have = rows?.size ?: 0
        if (rows != null && have >= total) return@LaunchedEffect
        try { val (t, more) = fetch(have); total = if (more.isEmpty()) have else t; rows = (rows ?: emptyList()) + more; problem = null } catch (e: TroveError) { problem = e.message }
    }
    return Pages(rows, total, problem, { turn++ }) { if ((rows?.size ?: 0) < total) wanted = rows!!.size + 1 }
}
@Composable private fun Reached(size: Int, end: () -> Unit) { LaunchedEffect(size) { end() } }

@Composable private fun Heading(text: String) = Text(text, Modifier.padding(horizontal = 16.dp, vertical = 10.dp).semantics { heading() }, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
@Composable private fun AlbumCard(a: Album, modifier: Modifier = Modifier, detail: String = a.artist) {
    val nav = LocalNav.current
    Column(modifier.clickable { nav.go(Screen.AlbumDetail(a.id)) }.semantics(mergeDescendants = true) {}) {
        Cover(art(a.id, a.cover), a.title, 1f, Modifier.clearAndSetSemantics {})
        Text(a.title, Modifier.padding(top = 6.dp), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
        Text(detail, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, color = Muted)
    }
}
@Composable private fun ArtistCard(a: Artist, modifier: Modifier = Modifier) {
    val nav = LocalNav.current
    Column(modifier.clickable { nav.go(Screen.ArtistPage(a.id)) }.semantics(mergeDescendants = true) {}, horizontalAlignment = Alignment.CenterHorizontally) {
        Cover(a.cover.art(), a.name, 1f, Modifier.clearAndSetSemantics {}, 200.dp)
        Text(a.name, Modifier.padding(top = 6.dp), maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
    }
}
private fun LazyListScope.albumShelf(title: String, list: List<Album>, detail: (Album) -> String = { it.artist }) {
    if (list.isEmpty()) return
    item(key = title) { Column(Modifier.padding(bottom = 16.dp)) { Heading(title)
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) { items(list, key = { it.id }) { AlbumCard(it, Modifier.width(140.dp), detail(it)) } } } }
}
/** Four of its covers, or one. */
@Composable private fun PlaylistArt(p: Playlist, modifier: Modifier = Modifier, radius: Dp = 8.dp) {
    if (p.covers.size < 4) { Cover(p.covers.firstOrNull().art(), p.name, 1f, modifier.clearAndSetSemantics {}, radius); return }
    Surface(modifier.aspectRatio(1f).clearAndSetSemantics {}, RoundedCornerShape(radius)) { Column { p.covers.take(4).chunked(2).forEach { two -> Row(Modifier.weight(1f)) { two.forEach { Cover(it.art(), "", 1f, Modifier.weight(1f), 0.dp) } } } } }
}

@Composable private fun SongRow(s: Song, art: Boolean = true, number: String? = null, under: String = s.artist, menu: List<Pair<String, () -> Unit>> = emptyList(), play: () -> Unit) {
    var open by remember { mutableStateOf(false) }; val now = session.songs.song?.id == s.id
    ListItem({ Text(s.title, maxLines = 1, overflow = TextOverflow.Ellipsis, color = if (now) MaterialTheme.colorScheme.primary else Color.Unspecified, fontWeight = if (now) FontWeight.Bold else FontWeight.Normal) },
        Modifier.combinedClickable(onClickLabel = "Play", onLongClickLabel = "More", onLongClick = { open = true }, onClick = play),
        supportingContent = { Text(under, maxLines = 1, overflow = TextOverflow.Ellipsis) },
        leadingContent = { if (art) Cover(art(s.albumId, s.cover), "", 1f, Modifier.width(44.dp), 6.dp) else Text(number ?: "", Modifier.width(28.dp), color = Muted, textAlign = TextAlign.Center) },
        trailingContent = { Row(verticalAlignment = Alignment.CenterVertically) { if (session.music.file(s.id) != null) Icon(Icons.Filled.DownloadDone, "Downloaded", Modifier.padding(end = 6.dp).size(16.dp), Muted); if (session.songs.loved(s)) Icon(Icons.Filled.Favorite, "Favourite", Modifier.size(16.dp), MaterialTheme.colorScheme.primary); Text(clock(s.duration), Modifier.padding(start = 8.dp), color = Muted); IconButton({ open = true }) { Icon(Icons.Filled.MoreVert, "More about ${s.title}") } } })
    if (open) SongMenu(s, menu) { open = false }
}
@Composable private fun MenuLine(icon: ImageVector, text: String, tap: () -> Unit) = ListItem({ Text(text) }, Modifier.clickable(onClick = tap), leadingContent = { Icon(icon, null) }, colors = ListItemDefaults.colors(containerColor = Color.Transparent))
@Composable private fun SongMenu(s: Song, more: List<Pair<String, () -> Unit>> = emptyList(), close: () -> Unit) {
    val nav = LocalNav.current; val context = LocalContext.current; var adding by remember { mutableStateOf(false) }
    if (adding) { AddToPlaylist(listOf(s), close); return }
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) { Column(Modifier.verticalScroll(rememberScrollState()).navigationBarsPadding()) {
        ListItem({ Text(s.title, fontWeight = FontWeight.Bold) }, supportingContent = { Text("${s.artist} · ${s.album}\n${s.quality}") }, leadingContent = { Cover(art(s.albumId, s.cover), "", 1f, Modifier.width(52.dp), 6.dp) }, colors = ListItemDefaults.colors(containerColor = Color.Transparent))
        val loved = session.songs.loved(s)
        MenuLine(if (loved) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder, if (loved) "Remove from favourites" else "Add to favourites") { session.songs.love(s, !loved); close() }
        MenuLine(Icons.AutoMirrored.Outlined.PlaylistPlay, "Play next") { session.songs.add(listOf(s), true); Toast.makeText(context, "Plays next", Toast.LENGTH_SHORT).show(); close() }
        MenuLine(Icons.AutoMirrored.Outlined.QueueMusic, "Add to queue") { session.songs.add(listOf(s), false); Toast.makeText(context, "Added to the queue", Toast.LENGTH_SHORT).show(); close() }
        MenuLine(Icons.AutoMirrored.Outlined.PlaylistAdd, "Add to playlist") { adding = true }
        val single = session.music.group(KeptMusic.SINGLES)?.songs?.any { it.id == s.id } == true
        if (single) MenuLine(Icons.Outlined.Delete, "Remove download") { session.music.removeSong(s.id); close() }
        else if (session.music.file(s.id) == null) MenuLine(Icons.Outlined.Download, "Download") { session.client?.let { session.music.keepSong(s, it) }; close() }
        MenuLine(Icons.Outlined.Album, "Go to album") { nav.player = false; nav.go(Screen.AlbumDetail(s.albumId)); close() }
        MenuLine(Icons.Outlined.Person, "Go to artist") { nav.player = false; nav.go(Screen.ArtistPage(s.artistId)); close() }
        more.forEach { (name, go) -> MenuLine(when (name) { "Move up" -> Icons.Outlined.ArrowUpward; "Move down" -> Icons.Outlined.ArrowDownward; else -> Icons.Outlined.RemoveCircleOutline }, name) { close(); go() } }
    } }
}
@Composable private fun NameDialog(title: String, first: String = "", close: () -> Unit, save: (String) -> Unit) {
    var name by remember { mutableStateOf(first) }
    AlertDialog(close, { TextButton({ save(name.trim()); close() }, enabled = name.isNotBlank()) { Text("Save") } }, dismissButton = { TextButton(close) { Text("Cancel") } }, title = { Text(title) }, text = { OutlinedTextField(name, { name = it.take(255) }, label = { Text("Name") }, singleLine = true) })
}
@Composable private fun AddToPlaylist(songs: List<Song>, close: () -> Unit) {
    val context = LocalContext.current; var naming by remember { mutableStateOf(false) }; val (lists, problem, _) = load(session.songs.changes) { session.client!!.playlists().filter { it.mine } }
    fun put(name: String, work: suspend (TroveClient) -> Unit) { val c = session.client ?: return; close()
        session.scope.launch { val said = try { work(c); session.songs.changes++; "Added to $name" } catch (e: TroveError) { e.message }; Toast.makeText(context, said, Toast.LENGTH_SHORT).show() } }
    if (naming) { NameDialog("New playlist", close = close) { n -> put(n) { it.createPlaylist(n, songs.map { s -> s.id }) } }; return }
    ModalBottomSheet(close) { LazyColumn(Modifier.navigationBarsPadding()) {
        item { MenuLine(Icons.Filled.Add, "New playlist") { naming = true } }
        problem?.let { item { Text(it, Modifier.padding(16.dp), color = MaterialTheme.colorScheme.error) } }
        items(lists ?: emptyList(), key = { it.id }) { p -> ListItem({ Text(p.name) }, Modifier.clickable { put(p.name) { it.addToPlaylist(p.id, songs.map { s -> s.id }) } }, supportingContent = { Text(count(p.songs, "song")) }, leadingContent = { PlaylistArt(p, Modifier.width(44.dp), 6.dp) }, colors = ListItemDefaults.colors(containerColor = Color.Transparent)) }
    } }
}
@Composable private fun PlayButtons(songs: List<Song>, more: @Composable RowScope.() -> Unit = {}) {
    var adding by remember { mutableStateOf(false) }; var menu by remember { mutableStateOf(false) }
    Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        Button({ session.songs.play(songs) }, enabled = songs.isNotEmpty()) { Icon(Icons.Filled.PlayArrow, null); Text(" Play") }
        FilledTonalButton({ session.songs.play(songs, shuffle = true) }, enabled = songs.isNotEmpty()) { Icon(Icons.Filled.Shuffle, null); Text(" Shuffle") }
        Spacer(Modifier.weight(1f)); more()
        Box { IconButton({ menu = true }, enabled = songs.isNotEmpty()) { Icon(Icons.Filled.MoreVert, "More") }
            DropdownMenu(menu, { menu = false }) {
                DropdownMenuItem({ Text("Play next") }, { session.songs.add(songs, true); menu = false }); DropdownMenuItem({ Text("Add to queue") }, { session.songs.add(songs, false); menu = false }); DropdownMenuItem({ Text("Add to playlist") }, { adding = true; menu = false })
            } }
    }
    if (adding) AddToPlaylist(songs) { adding = false }
}
@Composable private fun Find(q: String, hint: String, change: (String) -> Unit) =
    OutlinedTextField(q, change, Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp), placeholder = { Text(hint) }, leadingIcon = { Icon(Icons.Filled.Search, null) }, trailingIcon = { if (q.isNotEmpty()) IconButton({ change("") }) { Icon(Icons.Filled.Close, "Clear") } }, singleLine = true, shape = RoundedCornerShape(50))
/** What's typed, once it's been still for a moment. */
@Composable private fun settled(q: String): String { var s by remember { mutableStateOf(q) }; LaunchedEffect(q) { if (q.isNotBlank()) delay(300); s = q.trim() }; return s }
@Composable private fun <T> Choice(now: T, all: List<Pair<T, String>>, pick: (T) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box { TextButton({ open = true }) { Icon(Icons.AutoMirrored.Filled.Sort, "Order"); Text(" " + all.first { it.first == now }.second) }; DropdownMenu(open, { open = false }) { all.forEach { (k, n) -> DropdownMenuItem({ Text(n) }, { pick(k); open = false }) } } }
}

/** What the Music page showed last, so coming back to it doesn't start empty. */
private var lastMusic: Pair<TroveClient, MusicHome>? = null

/** Music in the search of everything: a few of each, and the way to the rest. */
@Composable fun MusicFoundHere(f: MusicFound, words: String, more: Boolean) = Column {
    val nav = LocalNav.current; val songs = f.tracks.take(5)
    TextButton({ nav.go(Screen.MusicSearch(words)) }, contentPadding = PaddingValues(0.dp)) { Text("Music", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurface); Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, "See all") }
    if (f.artists.isNotEmpty()) LazyRow(Modifier.padding(bottom = 14.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) { items(f.artists.take(8), key = { it.id }) { ArtistCard(it, Modifier.width(96.dp)) } }
    if (f.albums.isNotEmpty()) LazyRow(Modifier.padding(bottom = 6.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) { items(f.albums.take(8), key = { it.id }) { AlbumCard(it, Modifier.width(124.dp)) } }
    songs.forEachIndexed { i, s -> SongRow(s, under = "${s.artist} · ${s.album}") { session.songs.play(songs, i) } }
    if (more) Text("Books, comics and podcasts", Modifier.padding(top = 10.dp).semantics { heading() }, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
}

@Composable fun MusicScreen(words: String = "") {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); var q by rememberSaveable { mutableStateOf(words) }; val asked = settled(q); var pulling by remember { mutableStateOf(false) }
    val (home, problem, again) = load(session.offline, first = lastMusic?.takeIf { it.first === session.client }?.second) { val c = session.client!!; c.musicHome().also { lastMusic = c to it } }
    val (found, lost, _) = load(asked) { if (asked.isEmpty()) null else session.client!!.searchMusic(asked) }
    if (session.offline) { Page("Music") { KeptMusicList() }; return }
    Page("Music") { Column {
        Find(q, "Find a song, album or artist") { q = it }
        if (q.isNotBlank()) {
            val f = found; if (f == null) { Waiting(null, lost) {}; return@Column }
            if (f.artists.isEmpty() && f.albums.isEmpty() && f.tracks.isEmpty()) Empty("No results for “$asked”")
            LazyColumn(Modifier.fillMaxSize()) {
                if (f.artists.isNotEmpty()) item { Heading("Artists"); LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) { items(f.artists, key = { it.id }) { ArtistCard(it, Modifier.width(104.dp)) } } }
                albumShelf("Albums", f.albums)
                if (f.tracks.isNotEmpty()) item { Heading("Songs") }
                itemsIndexed(f.tracks, key = { _, s -> s.id }) { i, s -> SongRow(s) { session.songs.play(f.tracks, i) } }
            }
        } else PullToRefreshBox(pulling, { scope.launch { pulling = true; session.refresh().join(); again(); delay(400); pulling = false } }, Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize()) {
                home?.let { h ->
                    if (h.count.songs == 0) item { Empty("No music yet", "It shows up here once your Trove server has read the music folder.") }
                    else {
                        item { Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), Arrangement.spacedBy(8.dp)) {
                            // A thousand at random, from the whole library.
                            Button({ scope.launch { try { session.songs.play(session.client!!.songs(sort = "random", limit = 1000).tracks) } catch (_: TroveError) {} } }) { Icon(Icons.Filled.Shuffle, null); Text(" Shuffle everything") }
                        } }
                        item { Into(Icons.AutoMirrored.Outlined.QueueMusic, "Playlists") { nav.go(Screen.Playlists) } }
                        item { Into(Icons.Outlined.FavoriteBorder, "Favourites", h.count.loved) { nav.go(Screen.SongList(true)) } }
                        item { Into(Icons.Outlined.Person, "Artists", h.count.artists) { nav.go(Screen.Artists) } }
                        item { Into(Icons.Outlined.Album, "Albums", h.count.albums) { nav.go(Screen.Albums) } }
                        item { Into(Icons.Outlined.MusicNote, "Songs", h.count.songs) { nav.go(Screen.SongList(false)) } }
                        item { Into(Icons.Outlined.Download, "Downloaded", session.music.files.size) { nav.go(Screen.KeptMusic) } }
                        albumShelf("Played lately", h.recent); albumShelf("Added lately", h.added)
                        if (h.artists.isNotEmpty()) item { Column(Modifier.padding(bottom = 16.dp)) { Heading("Your artists"); LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) { items(h.artists, key = { it.id }) { ArtistCard(it, Modifier.width(112.dp)) } } } }
                    }
                }
            }
            Waiting(home, problem, again)
        }
    } }
}
@Composable private fun Into(icon: ImageVector, name: String, n: Int? = null, tap: () -> Unit) =
    ListItem({ Text(name) }, Modifier.clickable(onClick = tap), leadingContent = { Icon(icon, null) }, trailingContent = { Text(n?.let { "%,d".format(it) } ?: "", color = Muted) })

@Composable fun ArtistsScreen() {
    var q by rememberSaveable { mutableStateOf("") }; val asked = settled(q); val p = pages(asked) { at -> session.client!!.artists(asked.ifEmpty { null }, at).let { it.total to it.artists } }
    Page("Artists") { Column {
        Find(q, "Filter artists") { q = it }
        Box(Modifier.weight(1f)) {
            LazyVerticalGrid(GridCells.Adaptive(104.dp), Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
                items(p.rows ?: emptyList(), key = { it.id }) { ArtistCard(it) }
                p.rows?.let { r -> item(span = { GridItemSpan(maxLineSpan) }) { if (r.isEmpty()) Empty("No artists found") else Reached(r.size, p.end) } }
            }
            Waiting(p.rows, p.problem, p.again)
        }
    } }
}
@Composable fun AlbumsScreen() {
    var q by rememberSaveable { mutableStateOf("") }; val asked = settled(q); var sort by rememberSaveable { mutableStateOf("title") }
    val p = pages(asked, sort) { at -> session.client!!.albums(sort, asked.ifEmpty { null }, at).let { it.total to it.albums } }
    Page("Albums", { Choice(sort, listOf("title" to "Title", "artist" to "Artist", "added" to "Recently added", "year" to "Release year")) { sort = it } }) { Column {
        Find(q, "Filter albums") { q = it }
        Box(Modifier.weight(1f)) {
            LazyVerticalGrid(GridCells.Adaptive(136.dp), Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
                items(p.rows ?: emptyList(), key = { it.id }) { AlbumCard(it, detail = if (sort == "year" && it.year != null) "${it.year} · ${it.artist}" else it.artist) }
                p.rows?.let { r -> item(span = { GridItemSpan(maxLineSpan) }) { if (r.isEmpty()) Empty("No albums found") else Reached(r.size, p.end) } }
            }
            Waiting(p.rows, p.problem, p.again)
        }
    } }
}
@Composable fun SongsScreen(loved: Boolean) {
    var q by rememberSaveable { mutableStateOf("") }; val asked = settled(q); var sort by rememberSaveable { mutableStateOf(if (loved) "loved" else "title") }; val scope = rememberCoroutineScope()
    val p = pages(asked, sort, loved) { at -> session.client!!.songs(sort, asked.ifEmpty { null }, loved, offset = at).let { it.total to it.tracks } }
    val rows = p.rows?.filter { !loved || session.songs.loved(it) }
    // From here on: the rest of the list too, not only what's been scrolled to.
    fun play(i: Int) { val list = rows ?: return; session.songs.play(list, i); if (p.rows.size < p.total) scope.launch {
        try { val more = session.client!!.songs(sort, asked.ifEmpty { null }, loved, offset = p.rows.size, limit = 1000).tracks; if (session.songs.queue.list.map { it.song } == list && !session.songs.queue.shuffle) session.songs.add(more, false) } catch (_: TroveError) {} } }
    Page(if (loved) "Favourites" else "Songs", {
        if (loved && !rows.isNullOrEmpty()) KeepButton(KeptMusic.LOVED, "Favourites") { KeptMusic.loved(KeptMusic.allLoved(it)) }
        IconButton({ scope.launch { try { session.songs.play(session.client!!.songs("random", asked.ifEmpty { null }, loved, limit = 1000).tracks) } catch (_: TroveError) {} } }) { Icon(Icons.Filled.Shuffle, "Shuffle") }
        Choice(sort, (if (loved) listOf("loved" to "Newest first") else emptyList()) + listOf("title" to "Title", "artist" to "Artist", "added" to "Recently added")) { sort = it }
    }) { Column {
        Find(q, "Filter songs") { q = it }
        Box(Modifier.weight(1f)) {
            LazyColumn(Modifier.fillMaxSize()) {
                itemsIndexed(rows ?: emptyList(), key = { _, s -> s.id }) { i, s -> SongRow(s, under = "${s.artist} · ${s.album}") { play(i) } }
                if (rows != null) item { if (rows.isEmpty()) Empty(if (loved && q.isEmpty()) "No favourites yet" else "No songs found", if (loved && q.isEmpty()) "Tap the heart while a song plays and it's kept here." else "") else Reached(p.rows.size, p.end) }
            }
            Waiting(rows, p.problem, p.again)
        }
    } }
}

/** Favourites or single songs that are kept on this device. */
@Composable fun KeptSongsScreen(key: String) { val g = session.music.group(key); Page(g?.title ?: "Downloaded") {
    if (g == null) Empty("Nothing here any more") else LazyColumn(Modifier.fillMaxSize()) {
        item { PlayButtons(g.songs) }
        itemsIndexed(g.songs, key = { _, s -> s.id }) { i, s -> SongRow(s, under = "${s.artist} · ${s.album}") { session.songs.play(g.songs, i) } }
    }
} }

/** Cover on one side and the list on the other when there's room, as on an open Fold. */
@Composable private fun Record(head: @Composable (Boolean) -> Unit, list: LazyListScope.() -> Unit) = BoxWithConstraints {
    if (maxWidth >= 640.dp) Halves(share = .4f, first = { Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) { head(true) } }, second = { LazyColumn(Modifier.fillMaxSize(), content = list) })
    else LazyColumn(Modifier.fillMaxSize()) { item { Column { head(false) } }; list() }
}
@Composable fun AlbumScreen(id: Int) {
    val nav = LocalNav.current; val (a, problem, again) = load(id, session.offline) { val key = "album-$id"; try { session.client!!.album(id).also { session.music.update(KeptMusic.of(it)) } } catch (e: TroveError) { session.music.group(key)?.album?.takeIf { e.temporary } ?: throw e } }
    Page(a?.title ?: "Album") {
        a?.let { a -> Record({ wide ->
            val words: @Composable () -> Unit = {
                Text(a.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text(a.artist, Modifier.clickable { nav.go(Screen.ArtistPage(a.artistId)) }.padding(vertical = 4.dp), color = MaterialTheme.colorScheme.primary)
                Text(listOfNotNull(a.year?.toString(), a.genre, count(a.tracks.size, "song"), length(a.duration)).joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = Muted)
            }
            if (wide) Column(Modifier.padding(16.dp)) { Cover(art(a.id, a.cover), a.title, 1f, Modifier.widthIn(max = 360.dp)); Spacer(Modifier.height(12.dp)); words() }
            else Row(Modifier.padding(16.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) { Cover(art(a.id, a.cover), a.title, 1f, Modifier.width(128.dp)); Column { words() } }
            PlayButtons(a.tracks) { KeepButton("album-$id", a.title) { KeptMusic.of(a) } }
        }) {
            val discs = a.tracks.map { it.disc }.distinct().size > 1
            a.tracks.forEachIndexed { i, s ->
                if (discs && (i == 0 || a.tracks[i - 1].disc != s.disc)) item(key = "disc ${s.disc}") { Text("Disc ${s.disc}", Modifier.padding(16.dp, 12.dp).semantics { heading() }, color = Muted, fontWeight = FontWeight.Bold) }
                item(key = s.id) { SongRow(s, art = false, number = s.number?.toString(), under = if (s.artist != a.artist) "${s.artist} · ${s.quality}" else s.quality) { session.songs.play(a.tracks, i) } }
            }
        } }
        Waiting(a, problem, again)
    }
}
@Composable fun ArtistScreen(id: Int) {
    val scope = rememberCoroutineScope(); val (a, problem, again) = load(id) { session.client!!.artist(id) }
    Page(a?.name ?: "Artist") {
        a?.let { a -> LazyColumn(Modifier.fillMaxSize()) {
            item { Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) { Button({ scope.launch { try { session.songs.play(session.client!!.songs("random", artist = a.id, limit = 1000).tracks) } catch (_: TroveError) {} } }) { Icon(Icons.Filled.Shuffle, null); Text(" Shuffle") } } }
            if (a.top.isNotEmpty()) item { Heading("Most played") }
            itemsIndexed(a.top, key = { _, s -> s.id }) { i, s -> SongRow(s, under = s.album) { session.songs.play(a.top, i) } }
            albumShelf("Albums", a.albums) { it.year?.toString() ?: it.artist }; albumShelf("Appears on", a.appearsOn)
        } }
        Waiting(a, problem, again)
    }
}

@Composable fun PlaylistsScreen() {
    val nav = LocalNav.current; val context = LocalContext.current; val scope = rememberCoroutineScope(); var naming by remember { mutableStateOf(false) }
    val (lists, problem, again) = load(session.songs.changes) { session.client!!.playlists() }
    // Joining Plex, Spotify and Last.fm is done on the website.
    val bring = { try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(session.client!!.website("/music/connections")))) } catch (_: android.content.ActivityNotFoundException) {} }
    Page("Playlists", { IconButton({ naming = true }) { Icon(Icons.Filled.Add, "New playlist") } }) {
        LazyColumn(Modifier.fillMaxSize()) {
            if (lists?.isEmpty() == true) item { Empty("No playlists yet", "Make one with the plus button, or bring yours in.") }
            items(lists ?: emptyList(), key = { it.id }) { p ->
                ListItem({ Text(p.name, maxLines = 1, overflow = TextOverflow.Ellipsis) }, Modifier.clickable { nav.go(Screen.PlaylistPage(p.id)) }, leadingContent = { PlaylistArt(p, Modifier.width(56.dp), 6.dp) },
                    supportingContent = { Text(listOfNotNull(count(p.songs, "song"), if (p.waiting > 0) "${p.waiting} not here yet" else null, sources[p.source], if (!p.mine) "By ${p.owner}" else if (p.shared) "Shared" else null).joinToString(" · ")) })
            }
            if (lists != null) item { Into(Icons.AutoMirrored.Outlined.OpenInNew, "Bring in playlists from Plex, Spotify or Apple Music") { bring() } }
        }
        Waiting(lists, problem, again)
    }
    if (naming) NameDialog("New playlist", close = { naming = false }) { n -> scope.launch { try { val p = session.client!!.createPlaylist(n, emptyList()); session.songs.changes++; nav.go(Screen.PlaylistPage(p.id)) } catch (e: TroveError) { Toast.makeText(context, e.message, Toast.LENGTH_LONG).show() } } }
}
@Composable fun PlaylistScreen(id: Int) {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); var note by remember { mutableStateOf<String?>(null) }; var menu by remember { mutableStateOf(false) }; var renaming by remember { mutableStateOf(false) }; var deleting by remember { mutableStateOf(false) }; var busy by remember { mutableStateOf(false) }
    val (loaded, problem, again) = load(id, session.songs.changes) { try { session.client!!.playlist(id).also { session.music.update(KeptMusic.of(it)) } } catch (e: TroveError) { session.music.group("playlist-$id")?.playlist?.takeIf { e.temporary } ?: throw e } }
    // Shown moved or removed at once, before the server has answered.
    var p by remember { mutableStateOf<Playlist?>(null) }; LaunchedEffect(loaded) { p = loaded }
    fun change(work: suspend (TroveClient) -> Unit) { if (busy) return; busy = true; scope.launch { try { work(session.client!!); note = null } catch (e: TroveError) { note = e.message } finally { busy = false; session.songs.changes++ } } }
    Page(p?.name ?: "Playlist", { p?.takeIf { it.mine }?.let { l ->
        Box { IconButton({ menu = true }) { Icon(Icons.Filled.MoreVert, "Change this playlist") }
            DropdownMenu(menu, { menu = false }) {
                DropdownMenuItem({ Text("Rename") }, { renaming = true; menu = false })
                DropdownMenuItem({ Text(if (l.shared) "Stop sharing" else "Share with everyone here") }, { menu = false; change { it.sharePlaylist(id, !l.shared) } })
                if (l.canFollow) DropdownMenuItem({ Text(if (l.follow) "Stop following ${sources[l.source] ?: "it"}" else "Follow it on ${sources[l.source] ?: "its service"}") }, { menu = false; change { it.followPlaylist(id, !l.follow) } })
                if (l.canFollow) DropdownMenuItem({ Text("Look for changes now") }, { menu = false; change { it.checkPlaylist(id) } })
                DropdownMenuItem({ Text("Delete") }, { deleting = true; menu = false })
            } }
    } }) {
        p?.let { l ->
            val here = l.entries.filter { it.track != null }; val songs = here.map { it.track!! }
            fun move(from: Int, to: Int) { val e = l.entries.toMutableList().apply { add(to, removeAt(from)) }; p = l.copy(entries = e); change { it.orderPlaylist(id, e.map { x -> x.id }) } }
            fun remove(entry: Int) { p = l.copy(entries = l.entries.filter { it.id != entry }); change { it.removeFromPlaylist(id, entry) } }
            Record({ wide ->
                val words: @Composable () -> Unit = {
                    Text(l.name, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    l.description?.takeIf { it.isNotEmpty() }?.let { Text(it, maxLines = 4, overflow = TextOverflow.Ellipsis) }
                    Text(listOfNotNull(if (l.mine) null else "By ${l.owner}", sources[l.source], count(l.songs, "song"), if (songs.isEmpty()) null else length(l.duration)).joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = Muted)
                }
                if (wide) Column(Modifier.padding(16.dp)) { PlaylistArt(l, Modifier.widthIn(max = 360.dp)); Spacer(Modifier.height(12.dp)); words() }
                else Row(Modifier.padding(16.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) { PlaylistArt(l, Modifier.width(128.dp)); Column { words() } }
                if (l.waiting > 0) Text(if (l.waiting == 1) "1 song isn't in the library yet. It joins in by itself when added." else "${l.waiting} songs aren't in the library yet. They join in by themselves when added.", Modifier.padding(horizontal = 16.dp), style = MaterialTheme.typography.bodySmall, color = Muted)
                (note ?: l.lastError)?.let { Text(it, Modifier.padding(16.dp, 4.dp), color = MaterialTheme.colorScheme.error) }
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                PlayButtons(songs) { if (songs.isNotEmpty()) KeepButton("playlist-$id", l.name) { KeptMusic.of(l) } }
                if (l.entries.isEmpty()) Empty("Nothing in it yet", "Use the menu beside a song and choose “Add to playlist”.")
            }) {
                itemsIndexed(l.entries, key = { _, e -> e.id }) { i, e ->
                    val s = e.track
                    if (s != null) SongRow(s, menu = if (!l.mine) emptyList() else listOfNotNull(if (i > 0) "Move up" to { move(i, i - 1) } else null, if (i < l.entries.lastIndex) "Move down" to { move(i, i + 1) } else null, "Remove from this playlist" to { remove(e.id) })) { session.songs.play(songs, here.indexOf(e)) }
                    else ListItem({ Text(e.title, maxLines = 1, overflow = TextOverflow.Ellipsis, color = Muted) }, supportingContent = { Text("${e.artist} · ${if (e.waiting) "Not in the library yet" else "Not available"}", maxLines = 1, overflow = TextOverflow.Ellipsis) }, leadingContent = { Cover(null, "", 1f, Modifier.width(44.dp), 6.dp) },
                        trailingContent = { if (l.mine) IconButton({ remove(e.id) }) { Icon(Icons.Outlined.Delete, "Remove ${e.title}") } })
                }
            }
        }
        Waiting(p, problem, again)
    }
    if (renaming) NameDialog("Rename playlist", p?.name ?: "", { renaming = false }) { n -> change { it.renamePlaylist(id, n) } }
    if (deleting) ConfirmDelete("Delete “${p?.name}”?", "The songs stay in your library.", { deleting = false }) { scope.launch { try { session.client!!.deletePlaylist(id); nav.back(); session.songs.changes++ } catch (e: TroveError) { note = e.message } } }
}

// MARK: Playing

@Composable private fun PlaySong(size: Int = 28) { val p = session.songs; IconButton({ p.toggle() }, Modifier.size((size + 20).dp)) { if (p.loading && !p.playing) CircularProgressIndicator(Modifier.size(size.dp)) else Icon(if (p.playing) Icons.Filled.Pause else Icons.Filled.PlayArrow, if (p.playing) "Pause" else "Play", Modifier.size(size.dp)) } }
@Composable fun SongBar(modifier: Modifier = Modifier, open: () -> Unit) {
    val p = session.songs; val s = p.song ?: return
    Surface(color = MaterialTheme.colorScheme.surfaceContainerHigh) { Column(modifier) {
        LinearProgressIndicator({ if (p.duration > 0) (p.position / p.duration).toFloat().coerceIn(0f, 1f) else 0f }, Modifier.fillMaxWidth().height(2.dp), drawStopIndicator = {}, gapSize = 0.dp)
        Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Open the player", onClick = open).padding(start = 12.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(art(s.albumId, s.cover), "", 1f, Modifier.width(44.dp), 6.dp)
            Column(Modifier.weight(1f).padding(horizontal = 12.dp)) { Text(s.title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium); Text(p.error ?: s.artist, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, color = if (p.error != null) MaterialTheme.colorScheme.error else Muted) }
            TvButton(); PlaySong(); IconButton({ p.next() }, enabled = p.hasNext) { Icon(Icons.Filled.SkipNext, "Next") }
        }
    } }
}
@Composable fun SongScreen(close: () -> Unit) {
    val p = session.songs; val nav = LocalNav.current; var drag by remember { mutableStateOf<Float?>(null) }; var queue by remember { mutableStateOf(false) }
    // The song it was opened on, though the next may have started since.
    var menu by remember { mutableStateOf<Song?>(null) }
    BackHandler(onBack = close)
    val s = p.song; if (s == null) { LaunchedEffect(Unit) { close() }; return }
    val words: @Composable (Boolean) -> Unit = { small ->
        Row(Modifier.widthIn(max = 520.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(s.title, style = if (small) MaterialTheme.typography.titleMedium else MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, maxLines = if (small) 1 else 2, overflow = TextOverflow.Ellipsis)
                Text(s.artist, Modifier.clickable { close(); nav.go(Screen.ArtistPage(s.artistId)) }, color = MaterialTheme.colorScheme.primary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (!small) Text(s.album, Modifier.clickable { close(); nav.go(Screen.AlbumDetail(s.albumId)) }, color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                p.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
            val loved = p.loved(s); IconButton({ p.love(s, !loved) }) { Icon(if (loved) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder, if (loved) "Remove from favourites" else "Add to favourites", tint = if (loved) MaterialTheme.colorScheme.primary else LocalContentColor.current) }
        }
    }
    val buttons: @Composable () -> Unit = {
        Column(Modifier.widthIn(max = 520.dp)) {
            val at = drag?.toDouble() ?: p.position; val top = maxOf(1f, p.duration.toFloat())
            Slider(at.toFloat().coerceIn(0f, top), { drag = it }, Modifier.semantics { contentDescription = "Position, ${clock(at)} of ${clock(p.duration)}" }, valueRange = 0f..top, onValueChangeFinished = { drag?.let { p.seek(it.toDouble()) }; drag = null })
            Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) { Text(clock(at), color = Muted); Text(s.quality, color = Muted, style = MaterialTheme.typography.bodySmall); Text(clock(p.duration), color = Muted) }
        }
        val lit = MaterialTheme.colorScheme.primary
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton({ p.shuffle(!p.queue.shuffle) }) { Icon(Icons.Filled.Shuffle, if (p.queue.shuffle) "Shuffle is on" else "Shuffle is off", tint = if (p.queue.shuffle) lit else Muted) }
            IconButton({ p.previous() }) { Icon(Icons.Filled.SkipPrevious, "Previous", Modifier.size(36.dp)) }
            PlaySong(52)
            IconButton({ p.next() }, enabled = p.hasNext) { Icon(Icons.Filled.SkipNext, "Next", Modifier.size(36.dp)) }
            IconButton({ p.repeating(when (p.repeat) { REPEAT_MODE_OFF -> REPEAT_MODE_ALL; REPEAT_MODE_ALL -> REPEAT_MODE_ONE; else -> REPEAT_MODE_OFF }) }) { Icon(if (p.repeat == REPEAT_MODE_ONE) Icons.Filled.RepeatOne else Icons.Filled.Repeat, when (p.repeat) { REPEAT_MODE_OFF -> "Repeat is off"; REPEAT_MODE_ALL -> "Repeating the queue"; else -> "Repeating this song" }, tint = if (p.repeat == REPEAT_MODE_OFF) Muted else lit) }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton({ queue = true }) { Icon(Icons.AutoMirrored.Outlined.QueueMusic, null); Text(" Up next") }
            TextButton({ menu = s }) { Icon(Icons.Filled.MoreHoriz, null); Text(" More") }
        }
    }
    val down: @Composable () -> Unit = { IconButton(close) { Icon(Icons.Filled.KeyboardArrowDown, "Close") } }
    val cover = art(s.albumId, s.cover); val bend = LocalFold.current
    // The same three layouts as the player for books: two halves, a short cover screen, and a phone.
    Surface(Modifier.fillMaxSize()) { BoxWithConstraints {
        val tall = maxHeight; val fold = bend?.takeIf { (if (it.across) maxHeight else maxWidth) >= 560.dp }
        if (fold != null || (maxWidth > maxHeight * .85f && maxWidth >= 560.dp)) Halves(first = {
            BoxWithConstraints(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Start + if (fold?.across == true) WindowInsetsSides.End else WindowInsetsSides.Bottom)).padding(24.dp), Alignment.Center) { Cover(cover, s.album, 1f, Modifier.width(minOf(maxWidth, maxHeight, 460.dp)), 16.dp) }
            Box(Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Start)).padding(8.dp)) { down() }
        }, second = {
            Column(Modifier.align(Alignment.Center).windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom + WindowInsetsSides.End + if (fold?.across == true) WindowInsetsSides.Start else WindowInsetsSides.Top)).verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 12.dp), Arrangement.spacedBy(10.dp), Alignment.CenterHorizontally) { Box(Modifier.align(Alignment.End)) { TvButton() }; words(false); buttons() }
        })
        // A Flip's front screen: about as wide as it's high. Everything below the cover needs some 250 dp.
        else if (maxHeight < 560.dp) BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 12.dp, vertical = 8.dp)) {
            val side = (maxHeight - 250.dp).coerceIn(64.dp, 200.dp); val room = maxHeight
            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).heightIn(min = room), Arrangement.SpaceEvenly, Alignment.CenterHorizontally) {
                Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                    Cover(cover, "", 1f, Modifier.width(side), 12.dp)
                    Column(Modifier.weight(1f)) { Row(Modifier.fillMaxWidth(), Arrangement.End) { TvButton(); down() }; words(side < 110.dp) }
                }
                buttons()
            }
        }
        else Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp), Arrangement.spacedBy(14.dp), Alignment.CenterHorizontally) {
            Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) { down(); TvButton() }
            Cover(cover, s.album, 1f, Modifier.widthIn(max = minOf(360.dp, tall * .45f, tall - 480.dp).coerceAtLeast(tall * .24f)).fillMaxWidth(), 16.dp)
            words(false); buttons()
        }
    } }
    menu?.let { SongMenu(it) { menu = null } }
    if (queue) ModalBottomSheet({ queue = false }) {
        Row(Modifier.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) { Text("Up next", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold); TextButton({ queue = false; p.close() }) { Text("Clear") } }
        LazyColumn(state = rememberLazyListState(maxOf(0, p.queue.index - 1))) { itemsIndexed(p.queue.list, key = { _, e -> e.key }) { i, e ->
            val now = i == p.queue.index
            ListItem({ Text(e.song.title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = if (now) FontWeight.Bold else FontWeight.Normal, color = if (now) MaterialTheme.colorScheme.primary else if (i < p.queue.index) Muted else Color.Unspecified) }, Modifier.clickable(onClickLabel = "Play") { p.jump(e.key) },
                supportingContent = { Text(e.song.artist, maxLines = 1, overflow = TextOverflow.Ellipsis) }, trailingContent = { if (now) Icon(Icons.Filled.GraphicEq, "Playing now") else IconButton({ p.remove(e.key) }) { Icon(Icons.Filled.Close, "Take ${e.song.title} out") } }, colors = ListItemDefaults.colors(containerColor = Color.Transparent))
        } }
    }
}
