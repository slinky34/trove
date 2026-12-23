package com.omiegfx.trove

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

@Composable fun MiniPlayer(modifier: Modifier = Modifier, open: () -> Unit) {
    val p = session.player; val item = p.item ?: return
    Surface(color = MaterialTheme.colorScheme.surfaceContainerHigh) { Column(modifier) {
        LinearProgressIndicator({ if (p.duration > 0) (p.position / p.duration).toFloat() else 0f }, Modifier.fillMaxWidth().height(2.dp), drawStopIndicator = {}, gapSize = 0.dp)
        Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Open the player", onClick = open).padding(start = 12.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(coverOf(item), item.title, 1f, Modifier.width(44.dp), 6.dp)
            Column(Modifier.weight(1f).padding(horizontal = 12.dp)) { Text(item.title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium); Text(p.error ?: p.chapter?.title ?: item.byline, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, color = if (p.error != null) MaterialTheme.colorScheme.error else Muted) }
            TvButton(); PlayPause(); IconButton({ p.close() }) { Icon(Icons.Filled.Close, "Close player") }
        }
    } }
}
@Composable private fun PlayPause(size: Int = 28) { val p = session.player; IconButton({ p.toggle() }, Modifier.size((size + 20).dp)) { if (p.loading && !p.playing) CircularProgressIndicator(Modifier.size(size.dp)) else Icon(if (p.playing) Icons.Filled.Pause else Icons.Filled.PlayArrow, if (p.playing) "Pause" else "Play", Modifier.size(size.dp)) } }

@OptIn(ExperimentalMaterial3Api::class)
@Composable fun PlayerScreen(close: () -> Unit) {
    val p = session.player; var drag by remember { mutableStateOf<Float?>(null) }; var chapters by remember { mutableStateOf(false) }; var speed by remember { mutableStateOf(false) }; var sleep by remember { mutableStateOf(false) }; var marks by remember { mutableStateOf(false) }
    BackHandler(onBack = close)
    val item = p.item; if (item == null) { LaunchedEffect(Unit) { close() }; return }
    val words: @Composable (small: Boolean) -> Unit = { small ->
            Text(item.title, style = if (small) MaterialTheme.typography.titleMedium else MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, textAlign = if (small) TextAlign.Start else TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(item.byline, color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis); p.chapter?.let { Text(it.title, color = MaterialTheme.colorScheme.primary, maxLines = 1, overflow = TextOverflow.Ellipsis) }
            p.error?.let { Text(it, color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center) }
    }
    val buttons: @Composable () -> Unit = {
            Column(Modifier.widthIn(max = 520.dp)) {
                val at = drag?.toDouble() ?: p.position
                Slider(at.toFloat().coerceIn(0f, maxOf(1f, p.duration.toFloat())), { drag = it }, Modifier.semantics { contentDescription = "Position, ${clock(at)} of ${clock(p.duration)}" }, valueRange = 0f..maxOf(1f, p.duration.toFloat()), onValueChangeFinished = { drag?.let { p.seek(it.toDouble()) }; drag = null })
                Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) { Text(clock(at), color = Muted); Text("-" + clock((p.duration - at) / p.rate), color = Muted) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton({ p.previousChapter() }) { Icon(Icons.Filled.SkipPrevious, "Previous chapter") }; IconButton({ p.skip(-15.0) }) { Icon(Icons.Filled.Replay, "Back 15 seconds", Modifier.size(32.dp)) }
                PlayPause(52); IconButton({ p.skip(30.0) }) { Icon(Icons.Filled.Forward30, "Forward 30 seconds", Modifier.size(32.dp)) }; IconButton({ p.nextChapter() }, enabled = p.timeline?.nextChapter(p.position) != null) { Icon(Icons.Filled.SkipNext, "Next chapter") }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Box { TextButton({ speed = true }, Modifier.semantics { contentDescription = "Speed, ${p.rate} times" }) { Text("${p.rate.toString().removeSuffix(".0")}×") }
                    DropdownMenu(speed, { speed = false }) { listOf(.75f, 1f, 1.1f, 1.25f, 1.5f, 1.75f, 2f, 2.5f, 3f).forEach { r -> DropdownMenuItem({ Text("${r.toString().removeSuffix(".0")}×") }, { p.speed(r); speed = false }) } } }
                Box { TextButton({ sleep = true }) { Icon(Icons.Outlined.Bedtime, null); Text(when (p.sleep) { Player.Sleep.OFF -> " Sleep"; Player.Sleep.CHAPTER -> " End of chapter"; Player.Sleep.TIMED -> { p.position; " " + clock((p.sleepAt - System.currentTimeMillis()) / 1000.0) } }) }
                    DropdownMenu(sleep, { sleep = false }) { listOf(5, 15, 30, 45, 60).forEach { m -> DropdownMenuItem({ Text("$m minutes") }, { p.sleepIn(m); sleep = false }) }
                        if (p.chapter != null) DropdownMenuItem({ Text("End of chapter") }, { p.sleepAtChapterEnd(); sleep = false }); if (p.sleep != Player.Sleep.OFF) DropdownMenuItem({ Text("Turn off") }, { p.sleepIn(null); sleep = false }) } }
                if ((p.timeline?.chapters?.size ?: 0) > 1) TextButton({ chapters = true }) { Icon(Icons.AutoMirrored.Filled.List, null); Text(" Chapters") }
                IconButton({ marks = true }, enabled = p.timeline != null) { Icon(Icons.Outlined.BookmarkBorder, "Bookmarks") }
            }
    }
    val down: @Composable () -> Unit = { IconButton(close) { Icon(Icons.Filled.KeyboardArrowDown, "Close") } }
    val bend = LocalFold.current
    Surface(Modifier.fillMaxSize()) { BoxWithConstraints {
        val tall = maxHeight
        // Shut, a phone can go on reporting its fold for a while. The cover screen has no room for two halves.
        val fold = bend?.takeIf { (if (it.across) maxHeight else maxWidth) >= 560.dp }
        if (fold != null || (maxWidth > maxHeight * .85f && maxWidth >= 560.dp)) Halves(first = {
            // Stood half open on a table, the cover is on the upright half and the controls lie flat.
            BoxWithConstraints(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Start + if (fold?.across == true) WindowInsetsSides.End else WindowInsetsSides.Bottom)).padding(24.dp), Alignment.Center) {
                Cover(coverOf(item), item.title, 1f, Modifier.width(minOf(maxWidth, maxHeight, 460.dp)), 16.dp)
            }
            Box(Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Start)).padding(8.dp)) { down() }
        }, second = {
            Column(Modifier.align(Alignment.Center).windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom + WindowInsetsSides.End + if (fold?.across == true) WindowInsetsSides.Start else WindowInsetsSides.Top)).verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 12.dp), Arrangement.spacedBy(10.dp), Alignment.CenterHorizontally) { Box(Modifier.align(Alignment.End)) { TvButton() }; words(false); buttons() }
        })
        // A Flip's cover screen: the art shrinks so that everything you press is in view.
        else if (maxHeight < 560.dp) Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 4.dp), Arrangement.spacedBy(4.dp), Alignment.CenterHorizontally) {
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
                down(); Cover(coverOf(item), item.title, 1f, Modifier.width(64.dp), 8.dp); Column(Modifier.weight(1f)) { words(true) }
            }
            buttons()
        }
        else Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp), Arrangement.spacedBy(14.dp), Alignment.CenterHorizontally) {
            Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) { down(); TvButton() }
            // The art gives way on a short screen, for the same reason.
            Cover(coverOf(item), item.title, 1f, Modifier.widthIn(max = minOf(340.dp, tall * .42f, tall - 525.dp).coerceAtLeast(tall * .24f)).fillMaxWidth(), 16.dp)
            words(false); buttons()
        }
    } }
    if (marks) BookmarkSheet(item) { marks = false }
    if (chapters) ModalBottomSheet({ chapters = false }) {
        val now = p.timeline?.chapterIndex(p.position) ?: 0
        LazyColumn(state = rememberLazyListState(maxOf(0, now - 3))) { itemsIndexed(p.timeline?.chapters ?: emptyList()) { i, c ->
            ListItem({ Text(c.title, fontWeight = if (i == now) FontWeight.Bold else FontWeight.Normal, color = if (i == now) MaterialTheme.colorScheme.primary else Color_unspecified) }, Modifier.clickable { p.seek(c.start); p.resume(); chapters = false }, trailingContent = { Text(clock(c.start)) }) } }
    }
}

/** Bookmarks in what's playing, the same ones as in the web player. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable private fun BookmarkSheet(item: Item, close: () -> Unit) {
    val p = session.player; val scope = rememberCoroutineScope(); var failed by remember { mutableStateOf<String?>(null) }
    val (marks, problem, again) = load(item.id) { session.client!!.bookmarks(item.id).filter { it.seconds != null }.sortedBy { it.seconds } }
    fun change(work: suspend (TroveClient) -> Unit) { scope.launch { try { work(session.client!!); failed = null; again() } catch (e: TroveError) { failed = e.message } } }
    ModalBottomSheet(close) { LazyColumn {
        item { ListItem({ Text("Bookmark ${clock(p.position)}", color = MaterialTheme.colorScheme.primary) }, Modifier.clickable { val at = p.position.toLong()
            change { it.addBookmark(item.id, NewBookmark("audio:$at", (p.chapter?.let { c -> "${c.title} · " } ?: "") + clock(at.toDouble()), if (p.duration > 0) (at / p.duration * 100).coerceIn(0.0, 100.0) else null)) } }, leadingContent = { Icon(Icons.Outlined.BookmarkAdd, null) }) }
        (failed ?: problem)?.let { item { Text(it, Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.error) } }
        items(marks ?: emptyList(), key = { it.id }) { m -> ListItem({ Text(m.title ?: "Bookmark") }, Modifier.clickable { p.seek(m.seconds!!); p.resume(); close() }, supportingContent = { Text(clock(m.seconds!!)) },
            trailingContent = { IconButton({ change { it.deleteBookmark(m.id) } }) { Icon(Icons.Outlined.Delete, "Delete") } }) }
    } }
}
private val Color_unspecified = androidx.compose.ui.graphics.Color.Unspecified
