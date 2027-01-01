@file:kotlin.OptIn(ExperimentalMaterial3Api::class)
package com.omiegfx.trove

import android.content.Intent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/** Home as the website's bookshelf: what you're reading, then tabs of covers. */
enum class ShelfTab(val title: String, val none: String, val icon: ImageVector) {
    READING("Reading", "Nothing else in progress.", Icons.AutoMirrored.Outlined.MenuBook), RECENT("Recently added", "Nothing added yet.", Icons.Outlined.AutoAwesome),
    SERIES("Series", "No series yet.", Icons.Outlined.Layers), WANT("Want to read", "Nothing on your want-to-read list.", Icons.Outlined.BookmarkBorder)
}
private class ShelfRows(val items: List<Item> = emptyList(), val series: List<SeriesCard> = emptyList()) { val count get() = items.size + series.size }
/** What each tab showed last, so coming back doesn't start empty. */
private val lastShelf = HashMap<ShelfTab, Pair<TroveClient, ShelfRows>>()

@Composable fun Bookshelf(again: Int) {
    val nav = LocalNav.current; var tab by rememberSaveable { mutableStateOf(ShelfTab.READING) }
    val (going, problem, retry) = load(session.saves, session.offline, again, first = lastShelf[ShelfTab.READING]?.takeIf { it.first === session.client }?.second) {
        val c = session.client!!; ShelfRows(c.continueItems(60)).also { lastShelf[ShelfTab.READING] = c to it }
    }
    val (rows, trouble, repeat) = key(tab) { load(session.saves, session.offline, again, first = lastShelf[tab]?.takeIf { it.first === session.client }?.second) {
        val c = session.client!!
        when (tab) {
            ShelfTab.READING -> ShelfRows()
            ShelfTab.RECENT -> ShelfRows(c.items(sort = "added", order = "desc", limit = 96, home = true).items)
            ShelfTab.SERIES -> ShelfRows(series = c.seriesList(null, "added", null, 0, 96, home = true).items)
            ShelfTab.WANT -> ShelfRows(c.wantToRead(home = true))
        }.also { if (tab != ShelfTab.READING) lastShelf[tab] = c to it }
    } }
    val now = going?.items?.firstOrNull(); val shown = if (tab == ShelfTab.READING) going?.let { ShelfRows(it.items.drop(1)) } else rows
    LazyVerticalGrid(GridCells.Adaptive(112.dp), Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        fun line(key: String, body: @Composable () -> Unit) = item(key, { GridItemSpan(maxLineSpan) }) { body() }
        // One piece, so the page doesn't stay on the tabs when what you're reading arrives above them.
        line("top") { Column(verticalArrangement = Arrangement.spacedBy(18.dp)) { if (now != null) NowReading(now); Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(8.dp)) { ShelfTab.entries.forEach { t -> FilterChip(t == tab, { tab = t }, { Text(t.title) }, leadingIcon = { Icon(t.icon, null, Modifier.size(18.dp)) }) } } } }
        if (shown != null) line("count") { Text(when { shown.count > 0 -> "${shown.count} " + if (tab == ShelfTab.SERIES) "series" else if (shown.count == 1) "title" else "titles"; tab == ShelfTab.READING && now == null -> "Nothing in progress yet."; else -> tab.none }, color = Muted) }
        else line("wait") { Box(Modifier.fillMaxWidth().height(220.dp)) { if (tab == ShelfTab.READING) Waiting(null, problem, retry) else Waiting(null, trouble, repeat) } }
        items(shown?.items ?: emptyList(), key = { "$tab-${it.id}" }) { ItemCard(it) }
        items(shown?.series ?: emptyList(), key = { "series-${it.id}" }) { SeriesTile(it) { nav.go(Screen.Series(it.id)) } }
    }
}

@Composable private fun NowReading(i: Item) {
    val nav = LocalNav.current; val percent = i.progress?.percent ?: 0.0
    val audio = i.mediaType.isAudio
    Row(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.secondaryContainer, RoundedCornerShape(18.dp)).padding(14.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
        Cover(coverOf(i), i.cardTitle, i.mediaType.coverRatio, Modifier.width(if (audio) 128.dp else 108.dp).clickable(onClickLabel = "Details") { nav.go(Screen.Detail(i.id)) }, 10.dp)
        Column(Modifier.weight(1f), Arrangement.spacedBy(4.dp)) {
            Text(if (audio) "NOW LISTENING" else "NOW READING", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold)
            Text(i.cardTitle, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (i.comicSeriesId != null && i.seriesName != null) Text(i.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (i.authors.isNotEmpty()) Text(i.authors.take(2).joinToString(", "), color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (i.comicSeriesId == null && i.seriesId != null && i.seriesName != null) Text(i.seriesName + (i.seriesIndex?.let { " · #${number(it)}" } ?: ""), Modifier.clickable { nav.go(Screen.Series(i.seriesId)) }, color = MaterialTheme.colorScheme.primary, maxLines = 1, overflow = TextOverflow.Ellipsis)
            LinearProgressIndicator({ (percent / 100).toFloat() }, Modifier.fillMaxWidth().padding(top = 6.dp), drawStopIndicator = {})
            Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) { Text("${percent.toInt()}%", fontWeight = FontWeight.Bold)
                Button({ if (i.readerKind != null) nav.open(i) else nav.go(Screen.Detail(i.id)) }) { Text("Continue") } }
        }
    }
}

/** Dashboard or Bookshelf, the same two as on the website. */
@Composable fun HomeStyleButton() {
    var open by remember { mutableStateOf(false) }
    Box { IconButton({ open = true }) { Icon(Icons.Filled.Tune, "Home style") }
        DropdownMenu(open, { open = false }) { listOf(false to "Dashboard", true to "Bookshelf").forEach { (on, name) ->
            DropdownMenuItem({ Text(name) }, { session.chooseStyle(on); open = false }, leadingIcon = { if (session.bookshelf == on) Icon(Icons.Filled.Check, "Selected") }) } } }
}

/** A report to send to whoever runs the beta. It names no server, no person and nothing from the library. */
fun report(what: String, server: String?, model: String, system: Int, screen: String) =
    "What happened:\n${what.trim()}\n\nTrove for Android ${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})\nTrove server: ${server ?: "not reached"}\nDevice: $model, Android API $system\nScreen: $screen"

@Composable fun ReportDialog(close: () -> Unit) {
    val context = LocalContext.current; var what by rememberSaveable { mutableStateOf("") }
    val d = context.resources.configuration; val screen = "${d.screenWidthDp} x ${d.screenHeightDp} dp"
    AlertDialog(close, title = { Text("Report a problem") }, text = { Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        OutlinedTextField(what, { what = it }, Modifier.fillMaxWidth(), label = { Text("What did you do, and what went wrong?") }, minLines = 4)
        Text("The app and server versions and the kind of device go with it. Your name, your server's address and your library don't.", style = MaterialTheme.typography.bodySmall, color = Muted)
    } }, confirmButton = { TextButton({
        val text = report(what, session.version, "${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}", android.os.Build.VERSION.SDK_INT, screen)
        context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, "Trove: a problem").putExtra(Intent.EXTRA_TEXT, text), "Send the report")); close()
    }, enabled = what.isNotBlank()) { Text("Send…") } }, dismissButton = { TextButton(close) { Text("Cancel") } })
}
