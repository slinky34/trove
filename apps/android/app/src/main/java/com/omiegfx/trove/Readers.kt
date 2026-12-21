@file:kotlin.OptIn(ExperimentalMaterial3Api::class)
package com.omiegfx.trove

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.Bitmap
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.edit
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import coil3.compose.SubcomposeAsyncImage
import coil3.imageLoader
import coil3.request.ImageRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException
import kotlin.math.abs

@Composable private fun HideBars(hidden: Boolean) {
    val view = LocalView.current; val window = (view.context as Activity).window
    LaunchedEffect(hidden) { WindowCompat.getInsetsController(window, view).run { if (hidden) hide(WindowInsetsCompat.Type.systemBars()) else show(WindowInsetsCompat.Type.systemBars()) } }
    DisposableEffect(Unit) { onDispose { WindowCompat.getInsetsController(window, view).show(WindowInsetsCompat.Type.systemBars()) } }
}
private fun prefs() = session.app.getSharedPreferences("reader", 0)

/** Holds the newest place and sends it a moment after you stop moving, or at once on leaving. */
@Composable private fun rememberSaver(id: Int, wait: Long): (ProgressUpdate) -> Unit {
    val scope = rememberCoroutineScope(); val box = remember(id) { object { var next: ProgressUpdate? = null; var job: kotlinx.coroutines.Job? = null; fun flush() { job?.cancel(); next?.let { next = null; session.save(id, it) } } } }
    LifecycleEventEffect(Lifecycle.Event.ON_STOP) { box.flush() }
    DisposableEffect(box) { onDispose { box.flush() } }
    return { u -> box.next = u; box.job?.cancel(); box.job = scope.launch { delay(wait); box.flush() } }
}
private suspend fun opened(id: Int): Item {
    val local = session.downloads.saved[id]?.item; val c = session.client ?: throw TroveError(401, "You're signed out.")
    val i = if (local != null) local.copy(progress = runCatching { if (session.offline) null else c.progress(id) }.getOrNull() ?: local.progress) else c.item(id)
    return i.copy(progress = session.place(id, i.progress))
}

// MARK: Comics

private class Comic(val item: Item, val count: Int, val start: Int, val previous: SeriesEntry?, val next: SeriesEntry?)

@Composable fun ComicReader(first: Int, close: () -> Unit) {
    var id by remember { mutableIntStateOf(first) }
    BackHandler(onBack = close)
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        key(id) {
            val (c, problem, again) = load(id) {
                val i = opened(id); val n = session.downloads.saved[id]?.pageCount ?: session.client!!.pageCount(id)
                if (n == 0) throw TroveError(404, "This chapter has no pages.")
                val order = i.seriesId?.let { runCatching { session.client!!.series(it).readingOrder }.getOrNull() } ?: emptyList(); val at = order.indexOfFirst { it.id == id }
                val p = i.progress; Comic(i, n, if (p?.status == "finished") 0 else (p?.page ?: 0).coerceIn(0, n - 1), order.getOrNull(at - 1).takeIf { at > 0 }, order.getOrNull(at + 1).takeIf { at >= 0 })
            }
            if (c != null) ComicPages(c, close) { id = it }
            else MaterialTheme(darkColorScheme(primary = Ruby)) { CompositionLocalProvider(LocalContentColor provides Color.White) { Waiting(null, problem, again); IconButton(close, Modifier.safeDrawingPadding()) { Icon(Icons.Filled.Close, "Close") } } }
        }
    }
}

@Composable private fun ComicPages(c: Comic, close: () -> Unit, open: (Int) -> Unit) {
    val key = c.item.seriesId?.let { "mode.$it" } ?: "mode"; var mode by remember { mutableStateOf(prefs().getString(key, null) ?: prefs().getString("mode", "ltr")!!) }
    var bars by remember { mutableStateOf(true) }; var menu by remember { mutableStateOf(false) }; var page by remember { mutableIntStateOf(c.start) }; val scope = rememberCoroutineScope(); val context = LocalContext.current
    val saver = rememberSaver(c.item.id, 700); HideBars(!bars)
    fun url(p: Int): Any = session.downloads.file(c.item.id, p) ?: session.client!!.page(c.item.id, p)
    LaunchedEffect(page) {
        saver(ProgressUpdate(ProgressUpdate.tidy(if (c.count > 1) page * 100.0 / (c.count - 1) else 100.0), page = page, status = if (page >= c.count - 1) "finished" else "reading"))
        for (p in listOf(page + 1, page + 2, page - 1)) if (p in 0 until c.count) context.imageLoader.enqueue(ImageRequest.Builder(context).data(url(p)).build())
    }
    var jump by remember { mutableStateOf<suspend (Int) -> Unit>({}) }
    if (mode == "webtoon") {
        val list = rememberLazyListState(page); jump = { list.scrollToItem(it) }
        LaunchedEffect(list) { snapshotFlow { list.layoutInfo.let { l -> if (l.totalItemsCount > 0 && !list.canScrollForward) c.count - 1 else list.firstVisibleItemIndex } }.collectLatest { page = it.coerceAtMost(c.count - 1) } }
        LazyColumn(Modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures { bars = !bars } }, list, horizontalAlignment = Alignment.CenterHorizontally) {
            items(c.count) { p -> ComicPage(url(p), p, Modifier.widthIn(max = 820.dp).fillMaxWidth().heightIn(min = 200.dp), ContentScale.FillWidth) }
            c.next?.let { n -> item { Button({ open(n.id) }, Modifier.padding(40.dp)) { Text("Next: ${n.label}") } } }
        }
    } else {
        val rtl = mode == "rtl"; val pager = rememberPagerState(page) { c.count }; var zoomed by remember { mutableStateOf(false) }; jump = { pager.scrollToPage(it) }
        LaunchedEffect(pager) { snapshotFlow { pager.settledPage }.collectLatest { page = it } }
        fun step(d: Int) { val to = pager.currentPage + d; if (to >= c.count) c.next?.let { open(it.id) } else if (to < 0) c.previous?.let { open(it.id) } else scope.launch { pager.animateScrollToPage(to) } }
        CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr) {
            HorizontalPager(pager, Modifier.fillMaxSize(), reverseLayout = rtl, beyondViewportPageCount = 1, userScrollEnabled = !zoomed) { p ->
                Zoomable({ zoomed = it }, { x -> if (x < .3f) step(if (rtl) 1 else -1) else if (x > .7f) step(if (rtl) -1 else 1) else bars = !bars }, "Page ${p + 1} of ${c.count}", { step(1) }, { step(-1) }) { ComicPage(url(p), p, Modifier.fillMaxSize(), ContentScale.Fit) }
            }
        }
    }
    CompositionLocalProvider(LocalContentColor provides Color.White) { Column(Modifier.fillMaxSize()) {
        AnimatedVisibility(bars, enter = fadeIn(), exit = fadeOut()) { Row(Modifier.fillMaxWidth().background(Color.Black.copy(.75f)).statusBarsPadding().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(close) { Icon(Icons.Filled.Close, "Close") }
            Column(Modifier.weight(1f)) { Text(c.item.seriesName ?: c.item.title, maxLines = 1, overflow = TextOverflow.Ellipsis); if (c.item.seriesName != null) Text(c.item.title, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall) }
            Box { IconButton({ menu = true }) { Icon(when (mode) { "rtl" -> Icons.AutoMirrored.Filled.ArrowBack; "webtoon" -> Icons.Filled.ArrowDownward; else -> Icons.AutoMirrored.Filled.ArrowForward }, "Reading direction") }
                DropdownMenu(menu, { menu = false }) { listOf("ltr" to "Left to right", "rtl" to "Right to left", "webtoon" to "Webtoon").forEach { (k, t) -> DropdownMenuItem({ Text(t) }, { mode = k; prefs().edit { putString(key, k); putString("mode", k) }; menu = false }, leadingIcon = { if (mode == k) Icon(Icons.Filled.Check, "Selected") }) } } }
        } }
        Spacer(Modifier.weight(1f))
        AnimatedVisibility(bars, enter = fadeIn(), exit = fadeOut()) { Row(Modifier.fillMaxWidth().background(Color.Black.copy(.75f)).navigationBarsPadding().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton({ c.previous?.let { open(it.id) } }, enabled = c.previous != null) { Icon(Icons.Filled.SkipPrevious, "Previous chapter") }
            if (c.count > 1) CompositionLocalProvider(LocalLayoutDirection provides if (mode == "rtl") LayoutDirection.Rtl else LayoutDirection.Ltr) { Slider(page.toFloat(), { v -> page = v.toInt(); scope.launch { jump(page) } }, Modifier.weight(1f).semantics { contentDescription = "Page ${page + 1} of ${c.count}" }, valueRange = 0f..(c.count - 1f)) } else Spacer(Modifier.weight(1f))
            Text("${page + 1} / ${c.count}", Modifier.padding(horizontal = 10.dp)); IconButton({ c.next?.let { open(it.id) } }, enabled = c.next != null) { Icon(Icons.Filled.SkipNext, "Next chapter") }
        } }
    } }
}
@Composable private fun ComicPage(model: Any, page: Int, modifier: Modifier, scale: ContentScale) {
    var attempt by remember { mutableIntStateOf(0) }
    key(attempt) { SubcomposeAsyncImage(model, "Page ${page + 1}", modifier, contentScale = scale, loading = { Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator(color = Color.White) } },
        error = { Box(Modifier.fillMaxSize(), Alignment.Center) { OutlinedButton({ attempt++ }) { Text("That page didn't load. Try again", color = Color.White) } } }) }
}
/** Pinch and double-tap zoom that leaves one-finger swipes to the pager until you've zoomed in. */
@Composable private fun Zoomable(zoomed: (Boolean) -> Unit, tap: (Float) -> Unit, label: String, next: () -> Unit, previous: () -> Unit, content: @Composable () -> Unit) {
    var scale by remember { mutableFloatStateOf(1f) }; var pan by remember { mutableStateOf(Offset.Zero) }; val onTap by rememberUpdatedState(tap)
    fun set(s: Float, p: Offset, w: Int, h: Int) { scale = s.coerceIn(1f, 5f); val x = w * (scale - 1) / 2; val y = h * (scale - 1) / 2; pan = Offset(p.x.coerceIn(-x, x), p.y.coerceIn(-y, y)); zoomed(scale > 1.01f) }
    Box(Modifier.fillMaxSize().semantics { contentDescription = label; customActions = listOf(CustomAccessibilityAction("Next page") { next(); true }, CustomAccessibilityAction("Previous page") { previous(); true }) }
        .pointerInput(Unit) { detectTapGestures(onDoubleTap = { set(if (scale > 1f) 1f else 2.2f, Offset.Zero, size.width, size.height) }) { onTap(if (scale > 1f) .5f else it.x / size.width) } }
        .pointerInput(Unit) { awaitEachGesture { awaitFirstDown(false); do { val e = awaitPointerEvent(); if (e.changes.count { it.pressed } > 1 || scale > 1f) { set(scale * e.calculateZoom(), pan + e.calculatePan(), size.width, size.height); e.changes.forEach { if (it.positionChanged()) it.consume() } } } while (e.changes.any { it.pressed }) } }
        .graphicsLayer { scaleX = scale; scaleY = scale; translationX = pan.x; translationY = pan.y }) { content() }
}

// MARK: EPUB

@Serializable private data class Toc(val label: String, val href: String, val depth: Int)
@Serializable private data class Told(val type: String, val cfi: String? = null, val percent: Double? = null, val chapter: String? = null, val toc: List<Toc>? = null, val data: String? = null, val message: String? = null)
@Serializable private data class Look(val theme: String, val size: Int, val line: Double, val font: String)
@Serializable private data class Start(val url: String, val cfi: String?, val percent: Double, val locations: String?, val look: Look)
private val Loose = Json { ignoreUnknownKeys = true }

/** The page shared with the Apple apps (reader/www) lays the book out; everything around it is here. */
@SuppressLint("SetJavaScriptEnabled")
@Composable fun EpubReader(id: Int, close: () -> Unit) {
    val context = LocalContext.current; val scope = rememberCoroutineScope(); val saver = rememberSaver(id, 2000)
    var ready by remember { mutableStateOf(false) }; var problem by remember { mutableStateOf<String?>(null) }; var percent by remember { mutableStateOf<Double?>(null) }; var chapter by remember { mutableStateOf("") }; var toc by remember { mutableStateOf<List<Toc>>(emptyList()) }
    var bars by remember { mutableStateOf(true) }; var showToc by remember { mutableStateOf(false) }; var showLook by remember { mutableStateOf(false) }; var drag by remember { mutableStateOf<Float?>(null) }
    val night = androidx.compose.foundation.isSystemInDarkTheme()
    var theme by remember { mutableStateOf(prefs().getString("theme", if (night) "dark" else "light")!!) }; var size by remember { mutableIntStateOf(prefs().getInt("size", 110)) }; var serif by remember { mutableStateOf(prefs().getBoolean("serif", true)) }
    fun look() = Look(theme, size, 1.55, if (serif) "Georgia, serif" else "sans-serif")
    var web by remember { mutableStateOf<WebView?>(null) }
    fun run(js: String) { web?.evaluateJavascript("void ($js)", null) }
    val (book, failed, again) = load(id) {
        val i = opened(id)
        val f = session.downloads.file(id) ?: withContext(Dispatchers.IO) {
            File(context.cacheDir, "reading.epub").also { to -> try { session.client!!.http.newCall(okhttp3.Request.Builder().url(session.client!!.file(id, "epub")).build()).execute().use { r -> if (!r.isSuccessful) throw TroveError(r.code, "The book didn't load (${r.code})."); to.outputStream().use { o -> r.body.byteStream().copyTo(o) } } } catch (e: TroveError) { throw e } catch (e: IOException) { throw TroveError(0, "Can't reach your server.") } }
        }
        i to f
    }
    // Working out percentages is slow on a long book, so it's done once per file.
    fun places() = File(context.cacheDir, "locations-${session.client?.base?.host}-$id-${book!!.second.length()}.json")
    val hear by rememberUpdatedState { text: String -> runCatching { Loose.decodeFromString<Told>(text) }.getOrNull()?.let { m -> when (m.type) {
        "loaded" -> { val p = book!!.first.progress ?: ReadProgress(); val fresh = p.status == "finished"; run("TroveReader.open(${Json.encodeToString(Start("book.epub", if (fresh) null else p.locator, if (fresh) 0.0 else p.percent, runCatching { places().readText() }.getOrNull(), look()))})") }
        "toc" -> toc = m.toc ?: emptyList()
        "ready" -> { ready = true; m.percent?.let { percent = it }; m.chapter?.let { chapter = it } }
        "place" -> { m.percent?.let { percent = it }; m.chapter?.let { chapter = it }; saver(ProgressUpdate(ProgressUpdate.tidy(m.percent), locator = m.cfi)) }
        "locations" -> m.data?.let { d -> scope.launch(Dispatchers.IO) { places().writeText(d) } }
        "error" -> problem = m.message ?: "This book couldn't be opened."
    } }; Unit }
    BackHandler(onBack = close); HideBars(!bars)
    LaunchedEffect(theme, size, serif) { prefs().edit { putString("theme", theme); putInt("size", size); putBoolean("serif", serif) }; if (ready) run("TroveReader.style(${Json.encodeToString(look())})") }
    val (paper, ink) = when (theme) { "sepia" -> Color(0xFFF6ECD9) to Color(0xFF4B3A26); "dark" -> Color(0xFF15181F) to Color(0xFFD6D9E0); "black" -> Color.Black to Color(0xFFC9CCD3); else -> Color.White to Color(0xFF1D1D1F) }
    CompositionLocalProvider(LocalContentColor provides ink) { Column(Modifier.fillMaxSize().background(paper).systemBarsPadding()) {
        Row(Modifier.fillMaxWidth().height(56.dp).padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) { if (bars) {
            IconButton(close) { Icon(Icons.Filled.Close, "Close") }
            Column(Modifier.weight(1f)) { Text(book?.first?.title ?: "", maxLines = 1, overflow = TextOverflow.Ellipsis); Text(chapter, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall) }
            IconButton({ showToc = true }, enabled = toc.isNotEmpty()) { Icon(Icons.AutoMirrored.Filled.List, "Contents") }; IconButton({ showLook = true }) { Icon(Icons.Filled.FormatSize, "Text") }
        } }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (book != null) AndroidView({ c -> WebView(c).apply {
                web = this
                // Left to size itself, a web view lays the page out with no height at all.
                layoutParams = android.view.ViewGroup.LayoutParams(-1, -1); setBackgroundColor(android.graphics.Color.TRANSPARENT); isVerticalScrollBarEnabled = false; isHorizontalScrollBarEnabled = false
                settings.run { javaScriptEnabled = true; allowFileAccess = false; allowContentAccess = false; domStorageEnabled = false; textZoom = 100 }
                addJavascriptInterface(object { @JavascriptInterface fun postMessage(s: String) { post { hear(s) } } }, "TroveHost")
                webViewClient = ReaderFiles(c.applicationContext, book.second)
                loadUrl("https://reader.trove.invalid/reader.html")
            } }, Modifier.fillMaxSize().padding(horizontal = 8.dp), onRelease = { web = null; it.destroy() })
            // Taps are taken here: a book's own page can't run scripts, so it can't pass them on.
            var moved = 0f
            Box(Modifier.fillMaxSize().semantics { contentDescription = "Page"; customActions = listOf(CustomAccessibilityAction("Next page") { run("TroveReader.next()"); true }, CustomAccessibilityAction("Previous page") { run("TroveReader.prev()"); true }) }
                .pointerInput(Unit) { detectTapGestures { val x = it.x / this.size.width; if (x < .3f) run("TroveReader.prev()") else if (x > .7f) run("TroveReader.next()") else bars = !bars } }
                .pointerInput(Unit) { detectHorizontalDragGestures({ moved = 0f }, { if (abs(moved) > 40) run(if (moved < 0) "TroveReader.next()" else "TroveReader.prev()") }) { _, d -> moved += d } })
            val wrong = problem ?: failed
            if (!ready || wrong != null) Box(Modifier.fillMaxSize().background(paper)) { Waiting(null, wrong) { problem = null; again() } }
        }
        Row(Modifier.fillMaxWidth().height(52.dp).padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) { if (bars) {
            Slider(drag ?: percent?.toFloat() ?: 0f, { drag = it }, Modifier.weight(1f).semantics { contentDescription = "Place in the book" }, enabled = percent != null, valueRange = 0f..100f, onValueChangeFinished = { drag?.let { run("TroveReader.goPercent($it)") }; drag = null })
            Text(percent?.let { "${(drag ?: it.toFloat()).toInt()}%" } ?: "…", Modifier.padding(start = 12.dp))
        } }
    } }
    if (showToc) ModalBottomSheet({ showToc = false }) { LazyColumn { items(toc) { t -> ListItem({ Text(t.label, Modifier.padding(start = (t.depth * 16).dp)) }, Modifier.clickable { run("TroveReader.go(${Json.encodeToString(t.href)})"); showToc = false }) } } }
    if (showLook) ModalBottomSheet({ showLook = false }) { Column(Modifier.padding(24.dp, 0.dp, 24.dp, 32.dp), Arrangement.spacedBy(14.dp)) {
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) { listOf("light", "sepia", "dark", "black").forEachIndexed { i, t -> SegmentedButton(theme == t, { theme = t }, SegmentedButtonDefaults.itemShape(i, 4)) { Text(t.replaceFirstChar(Char::uppercase)) } } }
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { Text("Text size $size%", Modifier.weight(1f)); IconButton({ size = maxOf(70, size - 10) }) { Icon(Icons.Filled.Remove, "Smaller") }; IconButton({ size = minOf(220, size + 10) }) { Icon(Icons.Filled.Add, "Bigger") } }
        Row(Modifier.fillMaxWidth().clickable { serif = !serif }, verticalAlignment = Alignment.CenterVertically) { Text("Serif text", Modifier.weight(1f)); Switch(serif, { serif = it }) }
    } }
}

/** Serves the reader page and the one open book. Everything else is refused, so a book can't reach the internet. */
private class ReaderFiles(private val context: android.content.Context, private val book: File) : WebViewClient() {
    private val types = mapOf("reader.html" to "text/html", "reader.css" to "text/css", "reader.js" to "text/javascript", "epub.min.js" to "text/javascript", "jszip.min.js" to "text/javascript")
    override fun shouldInterceptRequest(view: WebView, r: WebResourceRequest): WebResourceResponse? {
        if (r.url.scheme == "blob" || r.url.scheme == "data") return null
        val name = if (r.url.host == "reader.trove.invalid") r.url.path?.trimStart('/') else null
        val type = types[name]
        return try { if (name == "book.epub") WebResourceResponse("application/epub+zip", null, book.inputStream()) else if (type != null) WebResourceResponse(type, "utf-8", context.assets.open(name!!)) else gone() } catch (e: IOException) { gone() }
    }
    private fun gone() = WebResourceResponse("text/plain", "utf-8", 404, "Not Found", emptyMap(), ByteArrayInputStream(ByteArray(0)))
    override fun shouldOverrideUrlLoading(view: WebView, r: WebResourceRequest) = true
    override fun onRenderProcessGone(view: WebView, d: android.webkit.RenderProcessGoneDetail): Boolean { (view.context as? Activity)?.recreate(); return true }
}

// MARK: PDF

private class Pdf(val item: Item, private val fd: ParcelFileDescriptor) {
    private val renderer = PdfRenderer(fd); private val lock = Mutex(); val count = renderer.pageCount
    // One page at a time is all PdfRenderer allows.
    suspend fun render(n: Int, width: Int): Bitmap = withContext(Dispatchers.IO) { lock.withLock { renderer.openPage(n).use { p -> Bitmap.createBitmap(width, maxOf(1, width * p.height / p.width), Bitmap.Config.ARGB_8888).also { b -> b.eraseColor(android.graphics.Color.WHITE); p.render(b, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY) } } } }
    suspend fun close() = withContext(Dispatchers.IO + kotlinx.coroutines.NonCancellable) { lock.withLock { renderer.close(); fd.close() } }
}

/** Pages are saved counting from 1, as Trove's web reader does. */
@Composable fun PdfReader(id: Int, close: () -> Unit) {
    val context = LocalContext.current; val saver = rememberSaver(id, 1000); BackHandler(onBack = close)
    val (pdf, problem, again) = load(id) {
        val i = opened(id)
        withContext(Dispatchers.IO) {
            val f = session.downloads.file(id) ?: File(context.cacheDir, "reading.pdf").also { to -> try { session.client!!.http.newCall(okhttp3.Request.Builder().url(session.client!!.file(id, "pdf")).build()).execute().use { r -> if (!r.isSuccessful) throw TroveError(r.code, "The PDF didn't load (${r.code})."); to.outputStream().use { o -> r.body.byteStream().copyTo(o) } } } catch (e: TroveError) { throw e } catch (e: IOException) { throw TroveError(0, "Can't reach your server.") } }
            try { Pdf(i, ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY)) } catch (e: Exception) { throw TroveError(415, "This PDF can't be opened. It may be locked with a password.") }
        }
    }
    DisposableEffect(pdf) { onDispose { pdf?.let { session.scope.launch { it.close() } } } }
    Surface(Modifier.fillMaxSize()) { Column(Modifier.systemBarsPadding()) {
        val p = pdf?.item?.progress; val start = if (p?.status == "finished") 0 else ((p?.page ?: 1) - 1).coerceIn(0, maxOf(0, (pdf?.count ?: 1) - 1))
        var page by remember(pdf) { mutableIntStateOf(start) }
        Row(verticalAlignment = Alignment.CenterVertically) { IconButton(close) { Icon(Icons.Filled.Close, "Close") }; Text(pdf?.item?.title ?: "", Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis); if (pdf != null) Text("${page + 1} / ${pdf.count}", Modifier.padding(end = 16.dp)) }
        if (pdf == null) Waiting(null, problem, again) else BoxWithConstraints(Modifier.weight(1f).fillMaxWidth()) {
            val width = constraints.maxWidth; var zoom by remember { mutableFloatStateOf(1f) }; var x by remember { mutableFloatStateOf(0f) }; val list = rememberLazyListState(start)
            LaunchedEffect(list) { snapshotFlow { list.layoutInfo.let { l -> val mid = (l.viewportStartOffset + l.viewportEndOffset) / 2; l.visibleItemsInfo.firstOrNull { it.offset + it.size > mid }?.index ?: list.firstVisibleItemIndex } }.collectLatest { if (it != page) { page = it; saver(ProgressUpdate(ProgressUpdate.tidy((it + 1) * 100.0 / pdf.count), page = it + 1)) } } }
            LazyColumn(Modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures(onDoubleTap = { zoom = if (zoom > 1f) 1f else 2f; x = 0f }) }
                .pointerInput(Unit) { awaitEachGesture { awaitFirstDown(false); do { val e = awaitPointerEvent(PointerEventPass.Initial); val two = e.changes.count { it.pressed } > 1; if (two) zoom = (zoom * e.calculateZoom()).coerceIn(1f, 4f); val m = width * (zoom - 1) / 2; x = (x + e.calculatePan().x).coerceIn(-m, m); if (two) e.changes.forEach { it.consume() } } while (e.changes.any { it.pressed }) } }
                .graphicsLayer { scaleX = zoom; scaleY = zoom; translationX = x }, list, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(pdf.count) { n -> val b by produceState<Bitmap?>(null, n) { value = pdf.render(n, minOf(2200, width * 3 / 2)) }
                    b?.let { Image(it.asImageBitmap(), "Page ${n + 1}", Modifier.fillMaxWidth(), contentScale = ContentScale.FillWidth) } ?: Box(Modifier.fillMaxWidth().aspectRatio(.7f).background(Color.White)) }
            }
        }
    } }
}
