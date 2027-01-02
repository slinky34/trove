@file:kotlin.OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
package com.omiegfx.trove

import android.content.Intent
import android.net.Uri
import android.text.Html
import android.text.format.Formatter
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.*
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.automirrored.outlined.MenuBook
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.*
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import coil3.compose.AsyncImage
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import okhttp3.HttpUrl
import java.util.Locale

fun clock(s: Double): String { val t = maxOf(0.0, s).toLong(); val h = t / 3600; val m = t / 60 % 60; return if (h > 0) "%d:%02d:%02d".format(h, m, t % 60) else "%d:%02d".format(m, t % 60) }
fun day(at: java.time.Instant): String = java.time.format.DateTimeFormatter.ofLocalizedDate(java.time.format.FormatStyle.MEDIUM).withZone(java.time.ZoneId.systemDefault()).format(at)
fun length(s: Double): String { val m = (s / 60).toLong(); return if (m >= 60) "${m / 60} hr ${m % 60} min" else "${maxOf(1, m)} min" }
fun plain(html: String) = Html.fromHtml(html, Html.FROM_HTML_MODE_COMPACT).toString().trim()
internal fun number(d: Double) = if (d % 1.0 == 0.0) d.toLong().toString() else d.toString()
val Muted @Composable get() = MaterialTheme.colorScheme.onSurfaceVariant

/** Loads something for a screen, again whenever a key changes, keeping what's there meanwhile. */
@Composable fun <T> load(vararg keys: Any?, first: T? = null, block: suspend () -> T): Triple<T?, String?, () -> Unit> {
    var value by remember { mutableStateOf(first) }; var problem by remember { mutableStateOf<String?>(null) }; var again by remember { mutableIntStateOf(0) }
    LaunchedEffect(*keys, again) { try { value = block(); problem = null } catch (e: TroveError) { problem = e.message } }
    return Triple(value, problem) { again++ }
}
@Composable fun Waiting(value: Any?, problem: String?, retry: () -> Unit) {
    if (value != null) return
    Column(Modifier.fillMaxSize().padding(32.dp), Arrangement.Center, Alignment.CenterHorizontally) {
        if (problem == null) CircularProgressIndicator() else { Text(problem, textAlign = TextAlign.Center); Spacer(Modifier.height(12.dp)); OutlinedButton(retry) { Text("Try again") } }
    }
}
@Composable fun Empty(title: String, detail: String = "") = Column(Modifier.fillMaxWidth().padding(40.dp), horizontalAlignment = Alignment.CenterHorizontally) {
    Text(title, style = MaterialTheme.typography.titleMedium, textAlign = TextAlign.Center); if (detail.isNotEmpty()) Text(detail, color = Muted, textAlign = TextAlign.Center)
}
@Composable fun ConfirmDelete(title: String, text: String, close: () -> Unit, label: String = "Delete", go: () -> Unit) =
    AlertDialog(close, { TextButton({ close(); go() }) { Text(label, color = MaterialTheme.colorScheme.error) } }, dismissButton = { TextButton(close) { Text("Cancel") } }, title = { Text(title) }, text = { Text(text) })
@Composable fun Page(title: String, actions: @Composable RowScope.() -> Unit = {}, body: @Composable () -> Unit) {
    val nav = LocalNav.current
    Column(Modifier.fillMaxSize()) {
        TopAppBar({ Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis) }, navigationIcon = { if (nav.depth > 1) IconButton({ nav.back() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } }, actions = actions)
        Box(Modifier.weight(1f)) { body() }
    }
}

@Composable fun Cover(model: Any?, title: String, ratio: Float, modifier: Modifier = Modifier, radius: Dp = 8.dp) {
    val hue = remember(title) { (title.hashCode() and 0xFFFF) % 360f }
    Box(modifier.aspectRatio(ratio).clip(RoundedCornerShape(radius)).background(Brush.verticalGradient(listOf(Color.hsv(hue, .45f, .42f), Color.hsv(hue, .38f, .55f)))), Alignment.Center) {
        Text(title, Modifier.padding(8.dp), Color.White, fontFamily = FontFamily.Serif, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center, maxLines = 5, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
        if (model != null) AsyncImage(model, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
    }
}
// A chapter's own cover is only its first page, and one read online has none: show the story's.
fun coverOf(i: Item): Any? = i.comicSeriesId?.takeIf { !session.offline }?.let { session.client?.seriesCover(it) } ?: session.downloads.cover(i.id) ?: if (i.hasCover) session.client?.cover(i.id) else null

@Composable fun ItemCard(item: Item, modifier: Modifier = Modifier) {
    val nav = LocalNav.current
    val title = item.cardTitle
    val detail = item.cardDetail
    Column(modifier.clickable { nav.go(item.comicSeriesId?.let { Screen.Series(it) } ?: Screen.Detail(item.id)) }.semantics(mergeDescendants = true) { contentDescription = "$title, $detail" }) {
        Box {
            Cover(coverOf(item), title, item.mediaType.coverRatio)
            val p = item.progress
            if (!item.isSeriesCard && p != null) {
                if (p.going) LinearProgressIndicator({ (p.percent / 100).toFloat() }, Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(6.dp), color = Ruby, trackColor = Color.Black.copy(.55f), drawStopIndicator = {})
                if (p.done) Icon(Icons.Filled.CheckCircle, "Finished", Modifier.align(Alignment.TopEnd).padding(6.dp).background(Color.White, RoundedCornerShape(50)), Ruby)
            }
        }
        Text(title, Modifier.padding(top = 6.dp), maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
        if (detail.isNotEmpty()) Text(detail, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, color = Muted)
    }
}
private fun LazyListScope.shelf(title: String, list: List<Item>, all: (() -> Unit)? = null) {
    if (list.isEmpty()) return
    item(key = title) {
        Column(Modifier.padding(bottom = 24.dp)) {
            Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), Arrangement.SpaceBetween, Alignment.CenterVertically) {
                Text(title, Modifier.weight(1f).padding(vertical = 10.dp).semantics { heading() }, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                if (all != null) TextButton(all) { Text("See all") }
            }
            LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) { items(list, key = { it.id }) { ItemCard(it, Modifier.width(if (it.mediaType.isAudio) 150.dp else 124.dp)) } }
        }
    }
}
@Composable fun CoverGrid(list: List<Item>, end: () -> Unit = {}) = LazyVerticalGrid(GridCells.Adaptive(112.dp), Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
    items(list, key = { it.id }) { ItemCard(it) }
    if (list.isNotEmpty()) item(span = { GridItemSpan(maxLineSpan) }) { LaunchedEffect(list.size) { end() } }
}

// MARK: Signing in

@Composable fun SignInScreen() {
    val scope = rememberCoroutineScope(); val context = LocalContext.current
    var address by rememberSaveable { mutableStateOf("") }; var server by remember { mutableStateOf<HttpUrl?>(null) }; var sso by remember { mutableStateOf(SsoConfig()) }
    var useKey by remember { mutableStateOf(false) }; var name by rememberSaveable { mutableStateOf("") }; var secret by remember { mutableStateOf("") }; var busy by remember { mutableStateOf(false) }
    fun attempt(work: suspend () -> Unit) { if (busy) return; busy = true; session.notice = null; scope.launch { try { work() } catch (e: TroveError) { session.notice = e.message } finally { busy = false } } }
    val askHome = HomeNetwork.asker(context); var blocked by remember { mutableStateOf(false) }
    fun find() = attempt {
        val u = TroveClient.parseAddress(address) ?: throw TroveError(400, "That doesn't look like a server address.")
        blocked = false; askHome(u.host)
        sso = try { TroveClient.probe(u) } catch (e: TroveError) { if (e.offline && HomeNetwork.blocks(context, u.host)) { blocked = true; throw TroveError(0, HomeNetwork.WHY) }; throw e }
        server = u
    }
    fun enter() = attempt { val s = server!!; val c = if (useKey) TroveClient.signIn(s, secret.trim()) else TroveClient.signIn(s, name.trim(), secret); secret = ""; session.signIn(s, c) }
    // Room for the keyboard goes outside the scrolling, or the box being typed in ends up behind it.
    Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp), Arrangement.Center, Alignment.CenterHorizontally) {
        Column(Modifier.widthIn(max = 460.dp).fillMaxWidth(), Arrangement.spacedBy(14.dp), Alignment.CenterHorizontally) {
            Box(Modifier.size(96.dp).clip(RoundedCornerShape(22.dp)).background(Brush.linearGradient(listOf(Color(0xFFFF6A5C), Ruby, Color(0xFFB8123A))))) { Image(painterResource(R.drawable.ic_gem), null, Modifier.fillMaxSize()) }
            Text("Trove", style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.Bold)
            Text("Your books, audiobooks and comics, from your own server.", color = Muted, textAlign = TextAlign.Center)
            val s = server; val done = KeyboardActions(onGo = { if (s == null) find() else enter() })
            if (session.choosing != null) {
                var fresh by remember { mutableStateOf("") }; var again by remember { mutableStateOf("") }
                fun choose() = attempt { if (fresh.length < 8) throw TroveError(400, "Use at least 8 characters."); if (fresh != again) throw TroveError(400, "The two passwords aren't the same."); session.choosePassword(fresh) }
                Text("Choose your own password", style = MaterialTheme.typography.titleLarge)
                Text("The one you were given is temporary. Use at least 8 characters.", color = Muted, textAlign = TextAlign.Center)
                OutlinedTextField(fresh, { fresh = it }, Modifier.fillMaxWidth(), label = { Text("New password") }, singleLine = true, visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(KeyboardCapitalization.None, false, KeyboardType.Password, ImeAction.Next))
                OutlinedTextField(again, { again = it }, Modifier.fillMaxWidth(), label = { Text("Same password again") }, singleLine = true, visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(KeyboardCapitalization.None, false, KeyboardType.Password, ImeAction.Go), keyboardActions = KeyboardActions(onGo = { choose() }))
                Button({ choose() }, Modifier.fillMaxWidth(), enabled = !busy && fresh.isNotEmpty() && again.isNotEmpty()) { Text(if (busy) "Saving…" else "Save and continue") }
                TextButton({ session.choosing = null; session.notice = null }) { Text("Cancel") }
            } else if (s == null) {
                OutlinedTextField(address, { address = it }, Modifier.fillMaxWidth(), label = { Text("Server address") }, placeholder = { Text("192.168.1.10:11881") }, supportingText = { Text("The address you open Trove at in a browser.") }, singleLine = true, keyboardOptions = KeyboardOptions(KeyboardCapitalization.None, false, KeyboardType.Uri, ImeAction.Go), keyboardActions = done)
                Button({ find() }, Modifier.fillMaxWidth(), enabled = !busy && address.isNotBlank()) { Text(if (busy) "Looking…" else "Continue") }
            } else {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { Text(s.host + if (s.port in listOf(80, 443)) "" else ":${s.port}", Modifier.weight(1f)); TextButton({ server = null; session.notice = null }) { Text("Change") } }
                if (!s.isHttps) Text("This connection isn't encrypted. That's fine at home; use an https address when you're away.", style = MaterialTheme.typography.bodySmall, color = Muted)
                if (sso.enabled && sso.app) OutlinedButton({ try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(session.beginSso(s)))) } catch (e: android.content.ActivityNotFoundException) { session.notice = "There's no browser on this device to sign in with." } }, Modifier.fillMaxWidth()) { Text("Sign in with ${sso.name}") }
                SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) { listOf("Password", "API key").forEachIndexed { i, t -> SegmentedButton(useKey == (i == 1), { useKey = i == 1; secret = "" }, SegmentedButtonDefaults.itemShape(i, 2)) { Text(t) } } }
                if (!useKey) OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth(), label = { Text("Username") }, singleLine = true, keyboardOptions = KeyboardOptions(KeyboardCapitalization.None, false, KeyboardType.Text, ImeAction.Next))
                OutlinedTextField(secret, { secret = it }, Modifier.fillMaxWidth(), label = { Text(if (useKey) "API key (trove_…)" else "Password") }, singleLine = true, visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(KeyboardCapitalization.None, false, KeyboardType.Password, ImeAction.Go), keyboardActions = done)
                if (useKey) Text("Make one on your server under Settings → Account → API keys.", style = MaterialTheme.typography.bodySmall, color = Muted)
                else if (sso.enabled && !sso.app) Text("To use ${sso.name} here, update your server to Trove 0.37, or sign in with an API key.", style = MaterialTheme.typography.bodySmall, color = Muted)
                Button({ enter() }, Modifier.fillMaxWidth(), enabled = !busy && secret.isNotEmpty() && (useKey || name.isNotBlank())) { Text(if (busy) "Signing in…" else "Sign in") }
            }
            session.notice?.let { Text(it, color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center) }
            if (blocked && session.notice != null) OutlinedButton({ HomeNetwork.settings(context) }) { Text("Open settings") }
        }
    }
}

// MARK: Browsing

private class HomeData(val going: List<Item>, val fresh: List<Item>, val wanted: List<Item>, val recent: List<Pair<Library, List<Item>>>)
/** What Home showed last, so coming back to it doesn't start from an empty screen. */
private var lastHome: Pair<TroveClient, HomeData>? = null

@Composable fun HomeScreen() {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); var pulling by remember { mutableStateOf(false) }; var turn by remember { mutableIntStateOf(0) }
    val (data, problem, again) = load(session.saves, session.offline, session.bookshelf, first = lastHome?.takeIf { it.first === session.client }?.second) {
        val c = session.client!!
        if (session.bookshelf) return@load null
        coroutineScope {
            val a = async { c.continueItems() }; val b = async { c.newChapters() }; val w = async { c.wantToRead(home = true) }
            val r = c.libraries().filter { it.enabled && it.onHome }.map { l -> async { l to c.items(library = l.id, sort = "updated", order = "desc", limit = 20).items } }
            HomeData(a.await(), b.await(), w.await(), r.map { it.await() }).also { lastHome = c to it }
        }
    }
    Page("Home", { if (!session.offline) HomeStyleButton() }) {
        PullToRefreshBox(pulling, { scope.launch { pulling = true; session.refresh().join(); again(); turn++; delay(400); pulling = false } }, Modifier.fillMaxSize()) {
            if (session.bookshelf && !session.offline) Bookshelf(turn) else LazyColumn(Modifier.fillMaxSize()) {
                if (session.offline) { item { val context = LocalContext.current
                    Column(Modifier.fillMaxWidth().padding(16.dp).background(MaterialTheme.colorScheme.surfaceContainerHigh, RoundedCornerShape(12.dp)).padding(14.dp)) {
                        Text(if (session.homeBlocked) "${HomeNetwork.WHY} Downloads still work." else "Can't reach your server. Downloads still work.")
                        if (session.homeBlocked) TextButton({ HomeNetwork.settings(context) }) { Text("Open settings") }
                    } }; shelf("On this phone", session.downloads.saved.values.map { it.item }) }
                data?.let { d ->
                    shelf("Continue", d.going); shelf("New chapters", d.fresh)
                    d.recent.forEach { (l, i) -> shelf("New in ${l.name}", i) { nav.go(Screen.LibraryItems(l)) } }
                    shelf("Want to read", d.wanted)
                    if (d.going.isEmpty() && d.recent.all { it.second.isEmpty() }) item { Empty("Nothing here yet", "Add a library on your Trove server and it shows up here.") }
                }
            }
            if (!session.offline && !session.bookshelf) Waiting(data, problem, again)
        }
    }
}

@Composable fun LibrariesScreen() {
    val nav = LocalNav.current
    val (libs, problem, again) = load(session.offline, session.changes) { session.client!!.libraries().filter { it.enabled } }
    val (shelves, _, _) = load(session.offline) { session.client!!.shelves() }
    Page("Library") {
        LazyColumn(Modifier.fillMaxSize()) {
            if (!session.offline) item { Line(Icons.AutoMirrored.Outlined.MenuBook, "My books", "") { nav.go(Screen.MyBooks) } }
            items(libs ?: emptyList()) { l -> Line(when (l.mediaType) { MediaType.BOOK -> Icons.Outlined.Book; MediaType.AUDIOBOOK -> Icons.Outlined.Headphones; MediaType.COMIC -> Icons.Outlined.AutoStories; MediaType.PODCAST -> Icons.Outlined.Mic }, l.name, "${l.itemCount}", if (l.owner == null) null else if (!l.mine) "Shared by ${l.owner}" else if (l.shared) "Yours, shared" else "Only you") { nav.go(Screen.LibraryItems(l)) } }
            if (session.user?.ownLibraries != false || libs.orEmpty().any { it.mine }) item { Line(Icons.Outlined.CreateNewFolder, "My libraries", "") { nav.go(Screen.MyLibraries) } }
            items(shelves ?: emptyList()) { s -> Line(Icons.Outlined.CollectionsBookmark, s.name, "${s.count}") { nav.go(Screen.ShelfItems(s)) } }
            item { Line(Icons.Outlined.Download, "Downloads", "${session.downloads.saved.size}") { nav.go(Screen.Downloads) } }
            if (libs == null && problem != null) item { Empty("That didn't load", problem) }
        }
    }
}
@Composable private fun Line(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, detail: String, under: String? = null, tap: () -> Unit) =
    ListItem({ Text(title) }, Modifier.clickable(onClick = tap), supportingContent = under?.let { { Text(it) } }, leadingContent = { Icon(icon, null) }, trailingContent = { Text(detail, color = Muted) })

@Composable fun LibraryScreen(library: Library) {
    if (library.mediaType == MediaType.PODCAST) { PodcastsScreen(library); return }
    // Comics open as their series, the way Trove's web pages do.
    val comic = library.mediaType == MediaType.COMIC; var each by rememberSaveable { mutableStateOf(false) }
    if (comic && !each) SeriesLibraryScreen(library) { each = true } else TitlesScreen(library, back = if (comic) ({ each = false }) else null)
}
/** Every title in a library, or with a tag. `back` goes back to a comic library's series. */
@Composable fun TitlesScreen(library: Library? = null, tag: String? = null, back: (() -> Unit)? = null) {
    val scope = rememberCoroutineScope(); var sort by rememberSaveable { mutableStateOf("title") }; var status by rememberSaveable { mutableStateOf("") }; var menu by remember { mutableStateOf(false) }
    var list by remember { mutableStateOf<List<Item>?>(null) }; var total by remember { mutableIntStateOf(Int.MAX_VALUE) }; var busy by remember { mutableStateOf(false) }; var problem by remember { mutableStateOf<String?>(null) }
    suspend fun more(fresh: Boolean) {
        val have = if (fresh) emptyList() else list ?: emptyList()
        if (!fresh && (busy || have.size >= total)) return
        busy = true
        try {
            val p = session.client!!.items(library = library?.id, tag = tag, sort = sort, order = if (sort == "title") "asc" else "desc", status = status.ifEmpty { null }, collapse = back == null, offset = have.size)
            val ids = have.mapTo(HashSet()) { it.id }; val new = p.items.filter { it.id !in ids }
            list = have + new; total = if (new.isEmpty()) have.size else p.total; problem = null
        } catch (e: TroveError) { problem = e.message } finally { busy = false }
    }
    LaunchedEffect(sort, status, session.changes) { list = null; more(true) }
    Page(library?.name ?: tag ?: "", { Box { IconButton({ menu = true }) { Icon(Icons.Filled.FilterList, "Sort and filter") }
        DropdownMenu(menu, { menu = false }) {
            if (back != null) { DropdownMenuItem({ Text("Show as series") }, { back(); menu = false }); HorizontalDivider() }
            listOf("title" to "Title", "updated" to "Recently updated", "added" to "Recently added", "published" to "Published").forEach { (k, t) -> DropdownMenuItem({ Text(t) }, { sort = k; menu = false }, leadingIcon = { if (sort == k) Icon(Icons.Filled.Check, "Selected") }) }
            HorizontalDivider()
            (library?.mediaType ?: MediaType.BOOK).let { m -> listOf("" to "Everything", "reading" to "In progress") + ReadingStatus.entries.filter { it != ReadingStatus.READING && it.fits(m) }.map { it.key to it.label(m) } }.forEach { (k, t) -> DropdownMenuItem({ Text(t) }, { status = k; menu = false }, leadingIcon = { if (status == k) Icon(Icons.Filled.Check, "Selected") }) }
        } } }) {
        list?.let { if (it.isEmpty()) Empty("Nothing matches") else CoverGrid(it) { scope.launch { more(false) } } }
        Waiting(list, problem) { scope.launch { more(true) } }
    }
}
@Composable private fun SeriesLibraryScreen(library: Library, all: () -> Unit) {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); var sort by rememberSaveable { mutableStateOf("name") }; var read by rememberSaveable { mutableStateOf("") }; var menu by remember { mutableStateOf(false) }
    var list by remember { mutableStateOf<List<SeriesCard>?>(null) }; var total by remember { mutableIntStateOf(Int.MAX_VALUE) }; var busy by remember { mutableStateOf(false) }; var problem by remember { mutableStateOf<String?>(null) }
    suspend fun more(fresh: Boolean) {
        val have = if (fresh) emptyList() else list ?: emptyList()
        if (!fresh && (busy || have.size >= total)) return
        busy = true
        try {
            val p = session.client!!.seriesList(library.id, sort, read.ifEmpty { null }, have.size)
            val ids = have.mapTo(HashSet()) { it.id }; val new = p.items.filter { it.id !in ids }
            list = have + new; total = if (new.isEmpty()) have.size else p.total; problem = null
        } catch (e: TroveError) { problem = e.message } finally { busy = false }
    }
    LaunchedEffect(sort, read, session.changes) { list = null; more(true) }
    Page(library.name, { Box { IconButton({ menu = true }) { Icon(Icons.Filled.FilterList, "Sort and filter") }
        DropdownMenu(menu, { menu = false }) {
            DropdownMenuItem({ Text("Show all chapters") }, { menu = false; all() }); HorizontalDivider()
            listOf("name" to "A to Z", "added" to "Recently added", "updated" to "Recently updated").forEach { (k, t) -> DropdownMenuItem({ Text(t) }, { sort = k; menu = false }, leadingIcon = { if (sort == k) Icon(Icons.Filled.Check, "Selected") }) }
            HorizontalDivider()
            listOf("" to "Everything", "unread" to "Unread", "reading" to "In progress", "read" to "Read").forEach { (k, t) -> DropdownMenuItem({ Text(t) }, { read = k; menu = false }, leadingIcon = { if (read == k) Icon(Icons.Filled.Check, "Selected") }) }
        } } }) {
        list?.let { l -> if (l.isEmpty()) Empty("No series match") else LazyVerticalGrid(GridCells.Adaptive(112.dp), Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
            items(l, key = { it.id }) { SeriesTile(it) { nav.go(Screen.Series(it.id)) } }
            item(span = { GridItemSpan(maxLineSpan) }) { LaunchedEffect(l.size) { more(false) } }
        } }
        Waiting(list, problem) { scope.launch { more(true) } }
    }
}
@Composable fun SeriesTile(s: SeriesCard, tap: () -> Unit) {
    val detail = (if (s.itemCount == 1) "1 item" else "${s.itemCount} items") + (s.status?.let { " · $it" } ?: "")
    Column(Modifier.clickable(onClick = tap).semantics(mergeDescendants = true) { contentDescription = "${s.name}, $detail, " + if (s.unread == 0) "all read" else "${s.unread} unread" }) {
        Box {
            Cover(if (s.hasCover) session.client?.seriesCover(s.id) else null, s.name, MediaType.COMIC.coverRatio)
            if (s.percent > 0 && s.percent < 100) LinearProgressIndicator({ (s.percent / 100).toFloat() }, Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(6.dp), color = Ruby, trackColor = Color.Black.copy(.55f), drawStopIndicator = {})
            if (s.unread > 0) Text("${s.unread}", Modifier.align(Alignment.TopEnd).padding(6.dp).background(Color(0xFFB8123A), RoundedCornerShape(50)).padding(horizontal = 7.dp, vertical = 2.dp), Color.White, style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            else Icon(Icons.Filled.CheckCircle, null, Modifier.align(Alignment.TopEnd).padding(6.dp).background(Color.White, RoundedCornerShape(50)), Ruby)
        }
        Text(s.name, Modifier.padding(top = 6.dp), maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
        Text(detail, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, color = Muted)
    }
}
@Composable fun ShelfScreen(shelf: Shelf) { val (l, p, r) = load(shelf.id) { session.client!!.shelfItems(shelf.id).items }; Page(shelf.name) { l?.let { if (it.isEmpty()) Empty("This shelf is empty") else CoverGrid(it) }; Waiting(l, p, r) } }

@Composable fun SearchScreen() {
    var q by rememberSaveable { mutableStateOf("") }; var found by remember { mutableStateOf<List<Item>?>(null) }; var problem by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(q) { problem = null; if (q.isBlank()) { found = null; return@LaunchedEffect }; delay(300); val c = session.client ?: return@LaunchedEffect
        try { found = c.items(q = q.trim()).items } catch (e: TroveError) { problem = e.message }
    }
    Page("Search") { Column {
        OutlinedTextField(q, { q = it }, Modifier.fillMaxWidth().padding(horizontal = 16.dp), placeholder = { Text("Titles, authors, series") }, leadingIcon = { Icon(Icons.Filled.Search, null) }, trailingIcon = { if (q.isNotEmpty()) IconButton({ q = "" }) { Icon(Icons.Filled.Close, "Clear") } }, singleLine = true, shape = RoundedCornerShape(50))
        problem?.let { Empty("That didn't load", it) } ?: found?.let { if (it.isEmpty()) Empty("No results for “$q”") else CoverGrid(it) } ?: Empty("Search your library", "Titles, authors and series.")
    } }
}

@Composable fun PodcastsScreen(library: Library) {
    val nav = LocalNav.current; val (feeds, p, r) = load(session.changes) { session.client!!.podcasts(library.id) }
    Page(library.name) {
        if (feeds?.isEmpty() == true) Empty("No podcasts yet", if (library.mine) "Add some files and they show up here." else "An admin can add them on your Trove server.")
        LazyVerticalGrid(GridCells.Adaptive(130.dp), contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
            items(feeds ?: emptyList()) { f -> Column(Modifier.clickable { nav.go(Screen.Podcast(f)) }) { Cover(f.imageUrl, f.title ?: "Podcast", 1f); Text(f.title ?: "Podcast", Modifier.padding(top = 6.dp), maxLines = 2); Text(if (f.episodes == 1) "1 episode" else "${f.episodes} episodes", style = MaterialTheme.typography.bodySmall, color = Muted) } }
        }
        Waiting(feeds, p, r)
    }
}
@Composable fun PodcastScreen(feed: PodcastFeed) {
    val nav = LocalNav.current; val d = session.downloads; val show = feed.seriesId; var saving by remember { mutableStateOf(false) }; var removing by remember { mutableStateOf<Item?>(null) }
    /** Episodes ticked to download, or null when not choosing. */
    var picked by remember { mutableStateOf<Set<Int>?>(null) }
    val (list, p, r) = load(session.saves) { if (show == null) emptyList() else try { session.client!!.episodes(show) } catch (e: TroveError) {
        // With no connection the episodes kept here are still worth listing.
        d.saved.values.map { it.item }.filter { it.shelfSeriesId == show }.sortedByDescending { it.publishedAt ?: "" }.takeIf { e.temporary && it.isNotEmpty() } ?: throw e
    } }
    fun wants(e: Item) = d.state(e.id).let { it == Downloads.State.None || it is Downloads.State.Failed }
    fun fetch(l: List<Item>) { saving = false; picked = null; session.client?.let { c -> d.start(l.map { Downloads.Ask(it) }, c) } }
    val left = list.orEmpty().filter(::wants); val fresh = left.filter { it.progress?.status != "finished" }
    androidx.activity.compose.BackHandler(picked != null) { picked = null }
    Page(picked?.let { "${it.size} chosen" } ?: feed.title ?: "Podcast", { val now = picked
        if (now != null) {
            TextButton({ picked = if (now.size == left.size) emptySet() else left.map { it.id }.toSet() }) { Text(if (now.size == left.size) "None" else "All") }
            TextButton({ fetch(left.filter { it.id in now }) }, enabled = now.isNotEmpty()) { Text("Download") }
            IconButton({ picked = null }) { Icon(Icons.Filled.Close, "Stop choosing") }
        } else if (!list.isNullOrEmpty()) Box { IconButton({ saving = true }) { Icon(Icons.Outlined.Download, "Download episodes") }
            DropdownMenu(saving, { saving = false }) {
                DropdownMenuItem({ Text("Newest 5 unplayed") }, { fetch(fresh.take(5)) }, enabled = fresh.isNotEmpty())
                DropdownMenuItem({ Text("All unplayed (${fresh.size})") }, { fetch(fresh) }, enabled = fresh.isNotEmpty())
                DropdownMenuItem({ Text("Choose episodes…") }, { saving = false; picked = emptySet() }, enabled = left.isNotEmpty())
                if (show != null && (d.asks.any { it.series == show } || d.saved.values.any { it.item.shelfSeriesId == show })) DropdownMenuItem({ Text("See downloads") }, { saving = false; nav.go(Screen.DownloadedSeries(show, feed.title ?: "Podcast", MediaType.PODCAST)) })
            } } }) {
        LazyColumn { items(list ?: emptyList(), key = { it.id }) { e -> ListItem({ Text(e.title, maxLines = 2) }, Modifier.clickable { val now = picked; if (now == null) nav.go(Screen.Detail(e.id)) else if (wants(e)) picked = if (e.id in now) now - e.id else now + e.id },
            supportingContent = { Text(listOfNotNull(parseDate(e.publishedAt)?.let(::day), e.durationSeconds?.takeIf { it > 0 }?.let(::length), if (e.progress?.status == "finished") "Played" else e.progress?.takeIf { it.going }?.let { "${it.percent.toInt()}%" }).joinToString(" · ")) },
            leadingContent = { val now = picked; if (now == null) IconButton({ nav.open(e) }) { Icon(Icons.Filled.PlayCircle, "Play ${e.title}", tint = Ruby) } else if (wants(e)) Checkbox(e.id in now, { on -> picked = if (on) now + e.id else now - e.id }) else Box(Modifier.size(48.dp), Alignment.Center) { DownloadMark(e.id) } },
            trailingContent = if (picked != null) null else { {
                if (wants(e)) IconButton({ fetch(listOf(e)) }) { if (d.state(e.id) is Downloads.State.Failed) Icon(Icons.Filled.Refresh, "Download failed. Try ${e.title} again", tint = MaterialTheme.colorScheme.error) else Icon(Icons.Outlined.Download, "Download ${e.title}", tint = Muted) }
                else IconButton({ if (d.state(e.id) == Downloads.State.Done) removing = e else nav.go(Screen.DownloadParts(e.id, e.title)) }) { DownloadMark(e.id) }
            } }) } }
        Waiting(list, p, r)
    }
    removing?.let { e -> AlertDialog({ removing = null }, { TextButton({ d.remove(e.id); removing = null }) { Text("Remove") } }, dismissButton = { TextButton({ removing = null }) { Text("Cancel") } }, title = { Text("Remove this download?") }, text = { Text("“${e.title}” stays on your server.") }) }
}

// MARK: One title

@Composable fun DownloadButton(item: Item) {
    val d = session.downloads; var ask by remember { mutableStateOf(false) }; val nav = LocalNav.current
    fun look() = nav.go(Screen.DownloadParts(item.id, item.title))
    when (val s = d.state(item.id)) {
        Downloads.State.None, is Downloads.State.Failed -> FilledTonalIconButton({ d.start(item, session.client!!) }, enabled = item.readerKind != null) { if (s is Downloads.State.Failed) Icon(Icons.Filled.Refresh, "Download failed. ${s.message} Try again") else Icon(Icons.Outlined.Download, "Download") }
        Downloads.State.Waiting -> FilledTonalIconButton({ look() }) { Icon(Icons.Outlined.Schedule, "Waiting to download. See details") }
        is Downloads.State.Running -> FilledTonalIconButton({ look() }) { CircularProgressIndicator({ s.fraction }, Modifier.size(22.dp).semantics { contentDescription = "Downloading. See details" }) }
        Downloads.State.Done -> FilledTonalIconButton({ ask = true }) { Icon(Icons.Filled.DownloadDone, "Downloaded") }
    }
    if (ask) AlertDialog({ ask = false }, { TextButton({ d.remove(item.id); ask = false }) { Text("Remove") } }, dismissButton = { TextButton({ ask = false }) { Text("Cancel") } }, title = { Text("Remove this download?") }, text = { Text("It stays on your server.") })
}

@Composable fun ItemScreen(id: Int) {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); val context = LocalContext.current; var menu by remember { mutableStateOf(false) }; var failed by remember { mutableStateOf<String?>(null) }; var chapters by rememberSaveable { mutableStateOf(false) }; var deleting by remember { mutableStateOf(false) }
    val (item, problem, again) = load(id, session.saves) {
        val i = try { session.client!!.item(id) } catch (e: TroveError) { session.downloads.saved[id]?.item ?: throw e }
        i.copy(progress = session.place(id, i.progress))
    }
    // Books and audiobooks have a page in the reading log. A server from before that has only the stars.
    val keeps = item?.mediaType == MediaType.BOOK || item?.mediaType == MediaType.AUDIOBOOK; val log = remember(id) { LogState(scope, item = id) { again() } }
    LaunchedEffect(id, keeps, item?.progress) { if (keeps) try { log.open() } catch (_: TroveError) {} }
    val (similar, _, _) = load(id) { session.client!!.similar(id) }
    fun act(work: suspend (TroveClient) -> Unit) { menu = false; scope.launch { try { work(session.client!!); again() } catch (e: TroveError) { failed = e.message } } }
    Page(item?.title ?: "") {
        if (item != null) BoxWithConstraints { val open = maxWidth >= 600.dp
          val about: @Composable () -> Unit = { LazyColumn(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
            item { Column(Modifier.widthIn(max = 760.dp).fillMaxWidth().padding(16.dp), Arrangement.spacedBy(10.dp)) {
                if (!open) Cover(coverOf(item), item.title, item.mediaType.coverRatio, Modifier.width(210.dp).align(Alignment.CenterHorizontally), 14.dp)
                Text(item.title, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                item.subtitle?.takeIf { it.isNotEmpty() }?.let { Text(it, color = Muted) }
                if (item.authors.isNotEmpty()) Text("by " + item.authors.joinToString(", "), color = Muted)
                if (item.narrators.isNotEmpty()) Text("Read by " + item.narrators.joinToString(", "), color = Muted, style = MaterialTheme.typography.bodyMedium)
                if (item.seriesId != null && item.seriesName != null && item.mediaType != MediaType.PODCAST) TextButton({ nav.go(Screen.Series(item.seriesId)) }, contentPadding = PaddingValues(0.dp)) { Text(item.seriesName + (item.seriesIndex?.let { " · ${number(it)}" } ?: "")) }
                val going = item.progress?.let { it.going || it.status == "on_hold" && it.percent > 0 } == true
                if (going) Row(verticalAlignment = Alignment.CenterVertically) { LinearProgressIndicator({ (item.progress!!.percent / 100).toFloat() }, Modifier.width(200.dp), drawStopIndicator = {}); Text("  ${item.progress!!.percent.toInt()}%", color = Muted) }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Button({ nav.open(item) }, enabled = item.readerKind != null) { Icon(if (item.mediaType.isAudio) Icons.Filled.PlayArrow else Icons.AutoMirrored.Filled.MenuBook, null); Spacer(Modifier.width(8.dp)); Text(if (item.mediaType.isAudio) (if (going) "Resume" else "Play") else if (going) "Continue" else "Read") }
                    DownloadButton(item)
                    if (item.mediaType.isAudio) TvButton()
                    Box { FilledTonalIconButton({ menu = true }) { Icon(Icons.Filled.MoreHoriz, "More") }
                        DropdownMenu(menu, { menu = false }) { 
                            if (item.mediaType == MediaType.COMIC) session.remote.screens.forEach { tv -> DropdownMenuItem({ Text("Read on ${tv.name}") }, { menu = false; scope.launch { session.remote.pick(tv.id); if (session.remote.send(TvCommand("open", itemId = id))) nav.player = true else failed = session.remote.problem } }) }
                            if (item.mine) DropdownMenuItem({ Text("Delete from my library", color = MaterialTheme.colorScheme.error) }, { menu = false; deleting = true }) } }
                }
                StatusMenu(item.progress, item.mediaType) { s -> act { it.setStatus(id, status = s.key) } }
                if (log.book == null) Row { val r = item.progress?.rating ?: 0.0; (1..5).forEach { n -> IconButton({ act { it.setStatus(id, rating = n.toDouble()) } }, Modifier.size(40.dp)) { Icon(if (r >= n) Icons.Filled.Star else if (r >= n - .5) Icons.AutoMirrored.Filled.StarHalf else Icons.Outlined.StarOutline, "Rate $n of 5", tint = if (r > 0) Ruby else Muted) } } }
                item.editions.forEach { e -> TextButton({ nav.go(Screen.Detail(e.id)) }, contentPadding = PaddingValues(0.dp)) { Text(if (e.mediaType.isAudio) "Listen to the audiobook" else "Read the book") } }
                TrackingToggle("items/$id", item.mediaType, item.libraryId)
                if (item.readerKind == null) Text("The app can't open ${item.formats.joinToString(" or ") { it.uppercase() }} files.", color = Muted)
                item.description?.takeIf { it.isNotEmpty() }?.let { Blurb(plain(it)) }
                if (item.chapters.size > 1) { TextButton({ chapters = !chapters }, contentPadding = PaddingValues(0.dp)) { Text("${item.chapters.size} chapters"); Icon(if (chapters) Icons.Filled.ExpandLess else Icons.Filled.ExpandMore, if (chapters) "Hide" else "Show") }
                    if (chapters) item.chapters.forEach { c -> Row(Modifier.fillMaxWidth().clickable { session.player.play(item, c.start); nav.player = true }.padding(vertical = 10.dp)) { Text(c.title, Modifier.weight(1f)); Text(clock(c.start), color = Muted) } } }
                LogCards(log)
                val size = item.files.filter { !it.missing }.sumOf { it.sizeBytes }
                listOf("Length" to item.durationSeconds?.takeIf { it > 0 }?.let(::length), "Pages" to item.pageCount?.toString(), "Publisher" to item.publisher, "Language" to item.language?.let { Locale.forLanguageTag(it).displayLanguage },
                    "Format" to item.formats.joinToString(", ") { it.uppercase() }, "Size" to size.takeIf { it > 0 }?.let { Formatter.formatShortFileSize(context, it) }).filter { !it.second.isNullOrEmpty() }.forEach { (k, v) -> Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) { Text(k); Text(v!!, color = Muted) } }
                if (item.tags.isNotEmpty()) { Text("Tags"); Tags(item.tags) }
            } }
            shelf("More like this", similar ?: emptyList())
          } }
          // Opened out, the cover has a side of its own.
          if (open) Halves(share = .4f, first = { Box(Modifier.fillMaxSize().padding(20.dp), Alignment.TopCenter) { Cover(coverOf(item), item.title, item.mediaType.coverRatio, Modifier.widthIn(max = 340.dp).fillMaxWidth(), 14.dp) } }, second = { about() }) else about()
        }
        Waiting(item, problem, again)
    }
    if (deleting) ConfirmDelete("Delete “${item?.title}”?", "Its file is deleted from the server too, and can't be brought back.", { deleting = false }) { scope.launch { try { session.client!!.deleteMyItem(id); nav.back(); session.changes++ } catch (e: TroveError) { failed = e.message } } }
    failed?.let { AlertDialog({ failed = null }, { TextButton({ failed = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

/** Your status, to see and to change, with when you started and finished. */
@Composable fun StatusMenu(progress: ReadProgress?, media: MediaType, pick: (ReadingStatus) -> Unit) {
    var open by remember { mutableStateOf(false) }; val now = ReadingStatus.of(progress?.status)
    fun icon(s: ReadingStatus) = when (s) {
        ReadingStatus.UNREAD -> Icons.Outlined.Circle; ReadingStatus.WANT -> Icons.Outlined.BookmarkBorder; ReadingStatus.READING -> Icons.Outlined.Contrast; ReadingStatus.AGAIN -> Icons.Outlined.Replay
        ReadingStatus.ON_HOLD -> Icons.Outlined.PauseCircle; ReadingStatus.FINISHED -> Icons.Outlined.CheckCircle; ReadingStatus.SKIMMED -> Icons.Outlined.FastForward; ReadingStatus.ABANDONED -> Icons.Outlined.Cancel
    }
    Box { OutlinedButton({ open = true }, Modifier.semantics { contentDescription = "Your status: ${now.label(media)}" }) { Icon(icon(now), null, Modifier.size(18.dp)); Spacer(Modifier.width(8.dp)); Text(now.label(media)); Icon(Icons.Filled.ArrowDropDown, null) }
        DropdownMenu(open, { open = false }) { ReadingStatus.entries.filter { it.fits(media) }.groupBy { it.group }.entries.forEachIndexed { n, (name, all) ->
            if (n > 0) HorizontalDivider()
            Text(name, Modifier.padding(horizontal = 12.dp, vertical = 6.dp).semantics { heading() }, color = Muted, style = MaterialTheme.typography.labelMedium)
            all.forEach { s -> DropdownMenuItem({ Text(s.label(media)) }, { open = false; if (s != now) pick(s) }, leadingIcon = { Icon(icon(s), null) }, trailingIcon = { if (s == now) Icon(Icons.Filled.Check, "Selected") }) }
        } } }
    if (progress != null && now != ReadingStatus.UNREAD && now != ReadingStatus.WANT) {
        val finished = parseDate(progress.finishedAt)?.let(::day); val parts = mutableListOf<String>()
        if (progress.done && finished != null) parts += "${now.label(media)} $finished"
        parseDate(progress.startedAt)?.let { parts += (if (parts.isEmpty()) "Started " else "started ") + day(it) }
        if (now == ReadingStatus.AGAIN && finished != null) parts += "last finished $finished"
        if (parts.isNotEmpty()) Text(parts.joinToString(" · "), color = Muted, style = MaterialTheme.typography.bodyMedium)
    }
}

/** Each tag opens everything that has it. */
@Composable private fun Tags(names: List<String>, modifier: Modifier = Modifier) {
    val nav = LocalNav.current; var all by rememberSaveable(names) { mutableStateOf(false) }; val list = names.distinct(); val few = 12
    FlowRow(modifier, Arrangement.spacedBy(8.dp)) {
        (if (all || list.size <= few + 1) list else list.take(few)).forEach { t -> AssistChip({ nav.go(Screen.Tagged(t)) }, { Text(t, maxLines = 1, overflow = TextOverflow.Ellipsis) }) }
        if (!all && list.size > few + 1) TextButton({ all = true }) { Text("${list.size - few} more") }
    }
}

/** A description, three lines at first. Tap it for the rest. */
@Composable private fun Blurb(text: String, modifier: Modifier = Modifier) {
    var open by rememberSaveable(text) { mutableStateOf(false) }; var more by remember(text) { mutableStateOf(false) }
    Column(modifier.fillMaxWidth().clickable(enabled = open || more, onClickLabel = if (open) "Show less" else "Show more") { open = !open }) {
        Text(text, color = Muted, style = MaterialTheme.typography.bodyMedium, maxLines = if (open) Int.MAX_VALUE else 3, overflow = TextOverflow.Ellipsis, onTextLayout = { if (!open) more = it.hasVisualOverflow })
        if (open || more) Text(if (open) "Less" else "More", Modifier.padding(vertical = 6.dp), color = Ruby, style = MaterialTheme.typography.labelLarge)
    }
}

@Composable fun SeriesScreen(id: Int) {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); var menu by remember { mutableStateOf(false) }; val prefs = LocalContext.current.getSharedPreferences("trove", 0); var newest by remember { mutableStateOf(prefs.getBoolean("newestFirst", false)) }; var deleting by remember { mutableStateOf(false) }; var failed by remember { mutableStateOf<String?>(null) }
    val d = session.downloads; var saving by remember { mutableStateOf(false) }
    /** Chapters ticked to download, or null when not choosing. */
    var picked by remember { mutableStateOf<Set<Int>?>(null) }
    val (s, problem, again) = load(id, session.saves) { session.client!!.series(id) }
    fun act(work: suspend (TroveClient) -> Unit) { menu = false; scope.launch { try { work(session.client!!); again() } catch (e: TroveError) { failed = e.message } } }
    fun open(i: Int) { scope.launch { try { nav.open(session.downloads.saved[i]?.item ?: session.client!!.item(i)) } catch (e: TroveError) { failed = e.message } } }
    // Not here, not on the way, or worth another try.
    fun wants(e: SeriesEntry) = d.state(e.id).let { it == Downloads.State.None || it is Downloads.State.Failed }
    fun fetch(list: List<SeriesEntry>) { saving = false; picked = null; val c = session.client; if (s != null && c != null) d.start(list.map { Downloads.Ask.of(it, s) }, c) }
    val left = s?.readingOrder?.filter(::wants).orEmpty(); val unread = left.filter { !it.read }; val things = if (s?.mediaType == MediaType.COMIC) "chapters" else "books"
    androidx.activity.compose.BackHandler(picked != null) { picked = null }
    Page(picked?.let { "${it.size} chosen" } ?: s?.name ?: "", { val now = picked
        if (now != null) {
            TextButton({ picked = if (now.size == left.size) emptySet() else left.map { it.id }.toSet() }) { Text(if (now.size == left.size) "None" else "All") }
            TextButton({ fetch(left.filter { it.id in now }) }, enabled = now.isNotEmpty()) { Text("Download") }
            IconButton({ picked = null }) { Icon(Icons.Filled.Close, "Stop choosing") }
        } else { if (s != null) Box { IconButton({ saving = true }) { Icon(Icons.Outlined.Download, "Download $things") }
            DropdownMenu(saving, { saving = false }) {
                DropdownMenuItem({ Text("All $things (${left.size})") }, { fetch(left) }, enabled = left.isNotEmpty())
                DropdownMenuItem({ Text("All unread (${unread.size})") }, { fetch(unread) }, enabled = unread.isNotEmpty())
                DropdownMenuItem({ Text("Next 5 unread") }, { fetch(unread.take(5)) }, enabled = unread.isNotEmpty())
                DropdownMenuItem({ Text("Choose $things…") }, { saving = false; picked = emptySet() }, enabled = left.isNotEmpty())
                if (s.mediaType == MediaType.COMIC && d.asks.any { it.series == id } || d.saved.values.any { it.item.comicSeriesId == id }) DropdownMenuItem({ Text("See downloads") }, { saving = false; nav.go(Screen.DownloadedSeries(id, s.name)) })
            } }
          Box { IconButton({ menu = true }) { Icon(Icons.Filled.MoreVert, "Options") }
        DropdownMenu(menu, { menu = false }) {
            DropdownMenuItem({ Text("Mark all as read") }, { act { it.markSeries(id, true) } }); DropdownMenuItem({ Text("Mark all as unread") }, { act { it.markSeries(id, false) } })
            if (s?.mine == true) DropdownMenuItem({ Text("Delete from my library", color = MaterialTheme.colorScheme.error) }, { menu = false; deleting = true })
        } } } }) {
        if (s != null) BoxWithConstraints { val open = maxWidth >= 600.dp
          val about: LazyListScope.() -> Unit = {
            item { Row(Modifier.padding(16.dp), Arrangement.spacedBy(16.dp)) {
                Cover(if (s.hasCover) session.client?.seriesCover(id) else null, s.name, (s.mediaType ?: MediaType.COMIC).coverRatio, Modifier.width(120.dp), 12.dp)
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(s.name, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold); if (s.writers.isNotEmpty()) Text(s.writers.take(3).joinToString(", "), color = Muted)
                    Text("${s.readCount} of ${s.itemCount} read", color = Muted)
                    s.continueItemId?.let { Button({ open(it) }) { Text((if (s.readCount == 0 && s.readingOrder.none { (it.progress?.percent ?: 0.0) > 0 }) "Start " else "Continue ") + (s.continueLabel ?: "")) } }
                }
            } }
            item { TrackingToggle("series/$id", s.mediaType ?: MediaType.COMIC, s.libraryId, Modifier.padding(horizontal = 16.dp)) }
            s.description?.takeIf { it.isNotEmpty() }?.let { item { Blurb(plain(it), Modifier.padding(horizontal = 16.dp)) } }
            if (s.genres.isNotEmpty()) item { Tags(s.genres, Modifier.padding(16.dp, 8.dp)) }
          }
          val parts: LazyListScope.() -> Unit = {
            listOf((if (s.mediaType == MediaType.COMIC) "Volumes" else "Books") to s.volumes, "Chapters" to s.chapters, "Extras" to s.specials).forEach { (title, list) -> if (list.isNotEmpty()) {
                item { Row(Modifier.fillMaxWidth().padding(16.dp, 10.dp, 4.dp, 0.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(title, Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleMedium)
                    if (list.size > 1) TextButton({ newest = !newest; prefs.edit().putBoolean("newestFirst", newest).apply() }) { Icon(if (newest) Icons.Filled.ArrowUpward else Icons.Filled.ArrowDownward, null, Modifier.size(18.dp)); Spacer(Modifier.width(6.dp)); Text(if (newest) "Newest first" else "Oldest first") }
                } }
                items(if (newest) list.reversed() else list, key = { it.id }) { e -> var held by remember { mutableStateOf(false) }; Box { ListItem({ Text(e.heading, fontWeight = if (e.read) FontWeight.Normal else FontWeight.SemiBold) }, Modifier.combinedClickable(onLongClickLabel = "More", onLongClick = { if (picked == null) held = true }) { val now = picked; if (now == null) open(e.id) else if (wants(e)) picked = if (e.id in now) now - e.id else now + e.id },
                    supportingContent = e.subheading?.let { { Text(it, maxLines = 1, overflow = TextOverflow.Ellipsis) } },
                    leadingContent = picked?.let { now -> { if (wants(e)) Checkbox(e.id in now, { on -> picked = if (on) now + e.id else now - e.id }) else Box(Modifier.size(48.dp), Alignment.Center) { DownloadMark(e.id) } } },
                    trailingContent = if (picked != null) null else { { Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) { DownloadMark(e.id); val p = e.progress?.percent ?: 0.0
                        if (!e.read && p > 0) Text("${p.toInt()}%", color = Ruby); IconButton({ act { it.markSeries(id, !e.read, listOf(e.id)) } }) { Icon(if (e.read) Icons.Filled.CheckCircle else Icons.Outlined.Circle, if (e.read) "Read. Mark as unread" else "Mark as read", tint = Muted) } } } })
                    DropdownMenu(held, { held = false }) {
                        if (s.mediaType == MediaType.COMIC) session.remote.screens.forEach { tv -> DropdownMenuItem({ Text("Read on ${tv.name}") }, { held = false; scope.launch { session.remote.pick(tv.id); if (session.remote.send(TvCommand("open", itemId = e.id))) nav.player = true else failed = session.remote.problem } }) }
                        if (wants(e)) DropdownMenuItem({ Text("Download") }, { held = false; fetch(listOf(e)) })
                        DropdownMenuItem({ Text("Details") }, { held = false; nav.go(Screen.Detail(e.id)) })
                    } } }
            } }
          }
          // Opened out, the story is on one side and its chapters on the other.
          if (open) Halves(share = .42f, first = { LazyColumn(Modifier.fillMaxSize(), content = about) }, second = { LazyColumn(Modifier.fillMaxSize(), content = parts) })
          else LazyColumn(Modifier.fillMaxSize()) { about(); parts() }
        }
        Waiting(s, problem, again)
    }
    if (deleting) ConfirmDelete("Delete “${s?.name}” and everything in it?", "The files are deleted from the server too, and can't be brought back.", { deleting = false }) { scope.launch { try { session.client!!.deleteMySeries(id); nav.back(); session.changes++ } catch (e: TroveError) { failed = e.message } } }
    failed?.let { AlertDialog({ failed = null }, { TextButton({ failed = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

// MARK: Requests and settings

@Composable fun RequestsScreen() {
    val scope = rememberCoroutineScope(); var kind by rememberSaveable { mutableStateOf(RequestKind.book) }; var q by rememberSaveable { mutableStateOf("") }; var found by remember { mutableStateOf<SearchResults?>(null) }; var busy by remember { mutableStateOf(false) }; var failed by remember { mutableStateOf<String?>(null) }
    val asked = remember { mutableStateListOf<String>() }; val (list, _, again) = load(session.offline) { session.client!!.requests() }; val admin = session.user?.isAdmin == true
    fun search() { if (q.isBlank()) return; val k = kind; busy = true; scope.launch { try { val r = session.client!!.searchRequests(k, q.trim()); if (k == kind) found = r } catch (e: TroveError) { failed = e.message } finally { busy = false } } }
    fun act(work: suspend (TroveClient) -> Unit) { scope.launch { try { work(session.client!!) } catch (e: TroveError) { failed = e.message }; again() } }
    fun art(s: String?) = s?.let { if (it.startsWith("/")) session.client!!.base.toString().trimEnd('/') + it else it }
    Page("Requests") { LazyColumn(Modifier.fillMaxSize()) {
        item { Column(Modifier.padding(horizontal = 16.dp)) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { RequestKind.entries.forEach { k -> FilterChip(kind == k, { kind = k; found = null; search() }, { Text(k.name.replaceFirstChar(Char::uppercase)) }) } }
            OutlinedTextField(q, { q = it }, Modifier.fillMaxWidth(), placeholder = { Text("Search for something to add") }, singleLine = true, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), keyboardActions = KeyboardActions(onSearch = { search() }),
                trailingIcon = { if (busy) CircularProgressIndicator(Modifier.size(22.dp)) else IconButton({ search() }) { Icon(Icons.Filled.Search, "Search") } })
        } }
        found?.let { f ->
            if (f.results.isEmpty()) item { Empty("Nothing found") }
            items(f.results) { h -> ListItem({ Text(h.title, maxLines = 2) }, supportingContent = { Text(listOfNotNull(h.creator, h.year, h.subtitle).filter { it.isNotEmpty() }.joinToString(" · "), maxLines = 2) }, leadingContent = { Cover(art(h.cover), h.title, 2f / 3f, Modifier.width(40.dp), 5.dp) },
                trailingContent = { if (h.id in asked) Text("Requested") else TextButton({ val k = kind; act { it.request(k, h); asked += h.id } }) { Text("Request") } }) }
            items(f.errors ?: emptyList()) { Text(it, Modifier.padding(horizontal = 16.dp), color = Muted, style = MaterialTheme.typography.bodySmall) }
        }
        val (waiting, rest) = (list ?: emptyList()).partition { it.status == "pending" }
        if (waiting.isNotEmpty()) item { Text(if (admin) "Waiting for you" else "Waiting for approval", Modifier.padding(16.dp, 16.dp, 16.dp, 4.dp), style = MaterialTheme.typography.titleMedium) }
        items(waiting) { r -> ListItem({ Text(r.title, maxLines = 2) }, supportingContent = { Text(listOfNotNull(r.kind, r.creator, r.requestedBy?.takeIf { admin }?.let { "for $it" }, "already in the library".takeIf { r.inLibrary }).joinToString(" · ")) }, leadingContent = { Cover(art(r.coverUrl), r.title, 2f / 3f, Modifier.width(40.dp), 5.dp) },
            trailingContent = { if (admin) Row { IconButton({ act { it.markAvailable(r.id) } }) { Icon(Icons.Outlined.LibraryAddCheck, "Mark available: it's in the library already", tint = Color(0xFF2F7DE1)) }; IconButton({ act { it.decide(r.id, true) } }) { Icon(Icons.Filled.CheckCircle, "Approve", tint = Color(0xFF2EA95C)) }; IconButton({ act { it.decide(r.id, false) } }) { Icon(Icons.Filled.Cancel, "Decline", tint = MaterialTheme.colorScheme.error) } } else TextButton({ act { it.withdraw(r.id) } }) { Text("Withdraw") } }) }
        if (rest.isNotEmpty()) item { Text("Requests", Modifier.padding(16.dp, 16.dp, 16.dp, 4.dp), style = MaterialTheme.typography.titleMedium) }
        items(rest) { r -> ListItem({ Text(r.title, maxLines = 2) }, supportingContent = { Text(listOfNotNull(r.kind, r.creator, r.note?.takeIf { r.status in listOf("failed", "declined") }).joinToString(" · ")) }, leadingContent = { Cover(art(r.coverUrl), r.title, 2f / 3f, Modifier.width(40.dp), 5.dp) }, trailingContent = { Text(r.status.replaceFirstChar(Char::uppercase)) }) }
    } }
    failed?.let { AlertDialog({ failed = null }, { TextButton({ failed = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

@Composable fun SettingsScreen() {
    val nav = LocalNav.current; val context = LocalContext.current; var tv by remember { mutableStateOf(false) }; var ask by remember { mutableStateOf(false) }; var reporting by remember { mutableStateOf(false) }
    Page("Settings") { Column(Modifier.verticalScroll(rememberScrollState())) {
        ListItem({ Text("Account") }, trailingContent = { Text(session.user?.name ?: "—") })
        ListItem({ Text("Server") }, supportingContent = { Text(session.client?.base.toString()) }, trailingContent = { Text(if (session.offline) "Can't reach it" else session.version?.let { "Trove $it" } ?: "Connected") })
        session.version?.takeIf { TroveClient.older(it) }?.let { ListItem({ Text("Update your server") }, supportingContent = { Text("It has Trove $it. Some of this app needs ${TroveClient.NEEDS} or newer, like signing in a TV and using this device as its remote. Everything else works.") }, leadingContent = { Icon(Icons.Filled.SystemUpdateAlt, null, tint = MaterialTheme.colorScheme.primary) }) }
        ListItem({ Text("Tracking") }, Modifier.clickable { nav.go(Screen.Tracking) }, supportingContent = { Text("Keep MangaUpdates, AniList, Hardcover and others up to date as you read.") })
        if (session.user?.ownLibraries != false) ListItem({ Text("My libraries") }, Modifier.clickable { nav.go(Screen.MyLibraries) }, supportingContent = { Text("Add your own books, comics and audiobooks, from this device or Google Drive.") })
        ListItem({ Text("Downloads") }, Modifier.clickable { nav.go(Screen.Downloads) }, trailingContent = { Text(Formatter.formatShortFileSize(context, session.downloads.total)) })
        ListItem({ Text("Sign in a TV") }, Modifier.clickable { tv = true }, supportingContent = { Text("Approve the code Trove shows on an Apple TV.") })
        ListItem({ Text("Open Trove on the web") }, Modifier.clickable { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(session.client!!.base.toString()))) }, supportingContent = { Text("Libraries, metadata, sources and users are managed there.") })
        ListItem({ Text("Report a problem") }, Modifier.clickable { reporting = true }, supportingContent = { Text("Write what went wrong and send it to whoever invited you.") })
        ListItem({ Text("Sign out", color = MaterialTheme.colorScheme.error) }, Modifier.clickable { ask = true })
        ListItem({ Text("Version") }, supportingContent = { Text("EPUBs are laid out with epub.js (BSD) and JSZip (MIT).") }, trailingContent = { Text(BuildConfig.VERSION_NAME) })
    } }
    if (reporting) ReportDialog { reporting = false }
    if (tv) TvCodeDialog { tv = false }
    if (ask) AlertDialog({ ask = false }, { TextButton({ ask = false; session.signOut(false) }) { Text("Sign out, keep downloads") } }, dismissButton = { TextButton({ ask = false; session.signOut(true) }) { Text("Sign out and remove downloads") } }, title = { Text("Sign out of Trove?") })
}
