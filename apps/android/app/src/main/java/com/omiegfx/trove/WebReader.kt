package com.omiegfx.trove

import android.annotation.SuppressLint
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.edit
import androidx.core.view.WindowCompat
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.*
import okhttp3.Request
import java.io.ByteArrayInputStream
import java.io.File
import java.io.IOException

/** What the reader page may ask for. Anything else is refused. */
object ReaderRules {
    private val calls = mapOf(
        "GET" to setOf("/items/N", "/items/N/pages", "/items/N/bookmarks", "/items/N/highlights", "/series/N", "/series/N/bookmarks", "/fonts"),
        "POST" to setOf("/items/N/bookmarks", "/items/N/highlights"), "PATCH" to setOf("/bookmarks/N"), "DELETE" to setOf("/bookmarks/N"), "PUT" to setOf("/progress/N"),
    )
    private val font = Regex("/fonts/[A-Za-z0-9_-]+/file")
    /** The numbers in a path swapped for N, and the numbers. */
    fun shape(path: String): Pair<String, List<Int>> {
        val n = mutableListOf<Int>()
        return path.split('/').joinToString("/") { p -> (if (p.isNotEmpty() && p.all { it in '0'..'9' }) p.toIntOrNull() else null)?.let { n += it; "N" } ?: p } to n
    }
    fun allows(method: String, path: String) = calls[method]?.contains(shape(path).first) == true
    fun allowsFile(path: String) = shape(path).first.let { it == "/items/N/file" || it == "/items/N/pages/N" } || font.matches(path)

    /** Images are told apart by their first bytes, since a downloaded page has no type. */
    fun type(b: ByteArray): String {
        fun at(i: Int, s: String) = b.size >= i + s.length && s.indices.all { b[i + it] == s[it].code.toByte() }
        return when {
            b.size > 1 && b[0] == 0xFF.toByte() && b[1] == 0xD8.toByte() -> "image/jpeg"
            at(1, "PNG") -> "image/png"; at(0, "GIF") -> "image/gif"; at(0, "RIFF") && at(8, "WEBP") -> "image/webp"
            at(4, "ftypavi") -> "image/avif"; at(4, "ftyp") -> "image/heic"
            else -> "application/octet-stream"
        }
    }
}

@Serializable private data class Told(val type: String, val n: Int = 0, val method: String = "", val path: String = "", val body: String? = null, val key: String = "", val value: String = "", val shown: Boolean = true, val paper: String = "", val comic: Boolean = false)
@Serializable private data class Place(val percent: Double? = null, val locator: String? = null, val page: Int? = null, val status: String? = null)

/** Answers the page, using downloads and saved places as the rest of the app does. The page has no sign-in of its own. */
private class ReaderPage(var current: Int) {
    private var saving: Job? = null; private var savingId: Int? = null

    suspend fun answer(method: String, path: String, body: String?): Pair<Int, String?> {
        val c = session.client; if (c == null || !ReaderRules.allows(method, path)) return 403 to null
        val (shape, n) = ReaderRules.shape(path)
        return try {
            when {
                method == "PUT" -> { save(n[0], body); 200 to "{}" }
                method == "GET" && shape == "/items/N" -> 200 to item(n[0], c)
                method == "GET" && shape == "/items/N/pages" && session.downloads.saved[n[0]]?.pageCount != null -> 200 to """{"count":${session.downloads.saved[n[0]]?.pageCount}}"""
                else -> c.pass(method, path, body).let { (if (it.isEmpty()) 204 else 200) to it }
            }
        } catch (e: TroveError) { (if (e.code == 0) 503 else if (e.code == 200) 502 else e.code) to buildJsonObject { put("detail", e.message) }.toString() }
    }
    private suspend fun item(id: Int, c: TroveClient): String {
        current = id
        // A place still on its way from here has to land before the server is asked for it.
        if (savingId == id && !session.offline) saving?.join()
        val local = session.downloads.saved[id]?.item
        val raw: JsonObject; val place: ReadProgress?
        if (local != null) {
            raw = TroveJson.encodeToJsonElement(local).jsonObject
            place = (if (session.offline) null else try { c.progress(id) } catch (e: TroveError) { null }) ?: session.downloads.saved[id]?.item?.progress
        } else { raw = TroveJson.parseToJsonElement(c.pass("GET", "/items/$id", null)).jsonObject; place = TroveJson.decodeFromJsonElement<Item>(raw).progress }
        return JsonObject(raw + ("progress" to TroveJson.encodeToJsonElement(session.place(id, place)))).toString()
    }
    private fun save(id: Int, body: String?) {
        val p = body?.let { runCatching { TroveJson.decodeFromString<Place>(it) }.getOrNull() } ?: return
        // The page always says a book is being read; without that, one read to the end counts as finished.
        val u = ProgressUpdate(ProgressUpdate.tidy(p.percent), p.locator, p.page, status = if (p.locator == null) p.status else null)
        savingId = id; saving = session.save(id, u, after = saving)
    }
}

/** Serves the reader page, and the book, comic pages and fonts it shows. Everything else is refused, so a book can't reach the internet. */
private class ReaderFiles(private val context: android.content.Context, private val died: () -> Unit) : WebViewClient() {
    private val assets = mapOf("/reader.html" to "text/html", "/reader.css" to "text/css", "/reader.js" to "text/javascript")
    override fun shouldInterceptRequest(view: WebView, r: WebResourceRequest): WebResourceResponse? {
        if (r.url.scheme == "blob" || r.url.scheme == "data") return null
        val path = r.url.path ?: ""
        if (r.url.host != HOST || r.method != "GET") return gone(404)
        assets[path]?.let { return WebResourceResponse(it, "utf-8", context.assets.open(path.drop(1))) }
        val p = path.removePrefix("/api/v1"); val c = session.client
        if (c == null || p == path || !ReaderRules.allowsFile(p)) return gone(404)
        val n = ReaderRules.shape(p).second
        return try {
            val local = n.firstOrNull()?.let { session.downloads.file(it, n.getOrElse(1) { 0 }) }
            val bytes = local?.readBytes() ?: c.http.newCall(Request.Builder().url(if (n.size == 1 && p.startsWith("/items/")) c.url(p, "fmt" to if (r.url.getQueryParameter("fmt") == "kepub") "kepub" else "epub") else c.url(p)).build()).execute().use { if (!it.isSuccessful) return gone(it.code); it.body.bytes() }
            val type = ReaderRules.type(bytes)
            WebResourceResponse(type, null, 200, "OK", buildMap { put("Content-Length", "${bytes.size}"); put("X-Content-Type-Options", "nosniff"); if (type.startsWith("image/")) put("Cache-Control", "private, max-age=3600") }, ByteArrayInputStream(bytes))
        } catch (e: IOException) { gone((e as? TroveError)?.code?.takeIf { it >= 400 } ?: 503) }
    }
    private fun gone(code: Int) = WebResourceResponse("text/plain", "utf-8", code.takeIf { it in 400..599 } ?: 502, "Not available", emptyMap(), ByteArrayInputStream(ByteArray(0)))
    /** Links out of a book don't get to replace the reader. */
    override fun shouldOverrideUrlLoading(view: WebView, r: WebResourceRequest) = true
    // The system can end the page's process to get memory back; open the book again where it was.
    override fun onRenderProcessGone(view: WebView, d: RenderProcessGoneDetail): Boolean { view.post(died); return true }
    companion object { const val HOST = "reader.trove.invalid" }
}

/** What the page remembers (theme, font, reading direction…). Choices made in earlier versions carry over. */
private class ReaderSettings {
    private val prefs = session.app.getSharedPreferences("reader", 0)
    fun all(): JsonObject {
        prefs.getString("page", null)?.let { s -> runCatching { return Json.parseToJsonElement(s).jsonObject } }
        return buildJsonObject {
            for ((k, v) in prefs.all) if (k == "mode" || k.startsWith("mode.")) put("trove.comic$k", v.toString())
            prefs.getString("theme", null)?.let { put("trove.reader", buildJsonObject { put("theme", it) }.toString()) }
        }
    }
    fun set(key: String, value: String) { val next = JsonObject(all() + (key to JsonPrimitive(value))).toString(); prefs.edit { putString("page", next) } }
}

/** Shows the web app's own book and comic readers (apps/reader/www), so reading here is the same as on the web. */
@SuppressLint("SetJavaScriptEnabled")
@Composable fun WebReader(id: Int, kind: ReaderKind, pdf: (Int) -> Unit, close: () -> Unit) {
    val page = remember { ReaderPage(id) }; val settings = remember { ReaderSettings() }
    var ready by remember { mutableStateOf(false) }; var bars by remember { mutableStateOf(true) }; var comic by remember { mutableStateOf(kind == ReaderKind.COMIC) }
    var paper by remember { mutableStateOf<Color?>(null) }; var web by remember { mutableStateOf<WebView?>(null) }; var round by remember { mutableIntStateOf(0) }; var loaded by remember { mutableIntStateOf(0) }
    val back = paper ?: if (comic) Color.Black else MaterialTheme.colorScheme.background
    fun run(js: String) { web?.evaluateJavascript("void ($js)", null) }
    // Folded shut, a phone may not say that it folds until it's opened.
    val folds = foldable(session.app)
    LaunchedEffect(folds, loaded) { if (folds && loaded > 0) run("window.TroveApp && TroveApp.foldable && TroveApp.foldable()") }
    fun hear(text: String) {
        val m = runCatching { Json { ignoreUnknownKeys = true; coerceInputValues = true }.decodeFromString<Told>(text) }.getOrNull() ?: return
        when (m.type) {
            "loaded" -> { loaded++; run("TroveApp.start(${buildJsonObject { put("path", (if (kind == ReaderKind.COMIC) "/comic/" else "/read/") + page.current); put("settings", settings.all()); put("foldable", foldable(session.app)) }})") }
            "api" -> session.scope.launch { val (status, body) = page.answer(m.method, m.path, m.body); run("TroveApp.answer(${m.n}, $status, ${JsonPrimitive(body)})") }
            "setting" -> settings.set(m.key, m.value)
            "bars" -> { ready = true; bars = m.shown; comic = m.comic; paper = runCatching { Color(android.graphics.Color.parseColor(m.paper)) }.getOrNull() }
            "leave" -> m.path.removePrefix("/pdf/").toIntOrNull()?.let(pdf) ?: close()
        }
    }
    // Bars, camera cut-outs and the keyboard, in the page's own units.
    val density = LocalDensity.current; val safe = WindowInsets.systemBars.union(WindowInsets.displayCutout)
    val top = with(density) { safe.getTop(this).toDp().value }; val bottom = with(density) { safe.getBottom(this).toDp().value }; val keys = with(density) { WindowInsets.ime.getBottom(this).toDp().value }
    LaunchedEffect(keys) { if (ready) run("TroveApp.keyboard($keys)") }
    LaunchedEffect(top, bottom, loaded) { if (loaded > 0) run("TroveApp.insets($top, $bottom)") }
    BackHandler { if (ready) run("TroveApp.leave()") else close() }; HideBars(!bars); BarColours(comic)
    Box(Modifier.fillMaxSize().background(back)) {
        key(round) {
            AndroidView({ c -> WebView(c).apply {
                web = this
                // Left to size itself, a web view lays the page out with no height at all.
                layoutParams = android.view.ViewGroup.LayoutParams(-1, -1); setBackgroundColor(android.graphics.Color.TRANSPARENT); overScrollMode = WebView.OVER_SCROLL_NEVER
                this.settings.run { javaScriptEnabled = true; allowFileAccess = false; allowContentAccess = false; domStorageEnabled = true; textZoom = 100; builtInZoomControls = true; displayZoomControls = false }
                addJavascriptInterface(object { @JavascriptInterface fun postMessage(s: String) { post { if (web === this@apply) hear(s) } } }, "TroveHost")
                webViewClient = ReaderFiles(c.applicationContext) { ready = false; round++ }
                loadUrl("https://${ReaderFiles.HOST}/reader.html"); requestFocus()
            } }, Modifier.fillMaxSize().alpha(if (ready) 1f else 0f), onRelease = { if (web === it) web = null; it.destroy() })
        }
        // The page has its own way back once it's up.
        if (!ready) { Waiting(null, null) {}; IconButton(close, Modifier.safeDrawingPadding().padding(4.dp)) { Icon(Icons.Filled.Close, "Close", tint = if (comic) Color.White else MaterialTheme.colorScheme.onBackground) } }
    }
}

/** The reader's top bar follows the phone's light or dark setting, and is always dark for comics; the clock has to show up on it. */
@Composable private fun BarColours(comic: Boolean) {
    val view = LocalView.current; val window = (view.context as android.app.Activity).window; val night = isSystemInDarkTheme()
    // Folding or turning the phone puts Android's own colours back, so they're set again each time.
    val shape = androidx.compose.ui.platform.LocalConfiguration.current
    DisposableEffect(comic, night, shape) {
        val c = WindowCompat.getInsetsController(window, view); c.isAppearanceLightStatusBars = !night && !comic; c.isAppearanceLightNavigationBars = !night && !comic
        onDispose { c.isAppearanceLightStatusBars = !night; c.isAppearanceLightNavigationBars = !night }
    }
}
