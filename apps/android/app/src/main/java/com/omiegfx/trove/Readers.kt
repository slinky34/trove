@file:kotlin.OptIn(ExperimentalMaterial3Api::class)
package com.omiegfx.trove

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.*
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException

@Composable fun HideBars(hidden: Boolean) {
    val view = LocalView.current; val window = (view.context as Activity).window
    // Again on coming back to the window: pulling down the shade can leave the bars showing over the page.
    val here = androidx.compose.ui.platform.LocalWindowInfo.current.isWindowFocused
    LaunchedEffect(hidden, here) { WindowCompat.getInsetsController(window, view).run {
        systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        if (hidden) hide(WindowInsetsCompat.Type.systemBars()) else show(WindowInsetsCompat.Type.systemBars())
    } }
    DisposableEffect(Unit) { onDispose { WindowCompat.getInsetsController(window, view).run { systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_DEFAULT; show(WindowInsetsCompat.Type.systemBars()) } } }
}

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
