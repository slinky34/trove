package com.omiegfx.trove

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.GlanceTheme
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetManager
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.LinearProgressIndicator
import androidx.glance.appwidget.SizeMode
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.appWidgetBackground
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.updateAll
import androidx.glance.background
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.ContentScale
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.layout.width
import androidx.glance.material3.ColorProviders
import androidx.glance.semantics.contentDescription
import androidx.glance.semantics.semantics
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.runInterruptible
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import okhttp3.Request
import java.io.File

/** What a home-screen widget shows, and where the last answer is kept for when the server can't be reached. */
enum class Feed(val heading: String, val empty: String) {
    GOING("Continue", "Books you start show up here."), CHAPTERS("New chapters", "You're all caught up.");

    @Serializable data class Book(val id: Int, val title: String, val detail: String, val percent: Double, val audio: Boolean, val cover: String?)
    @Serializable private data class Kept(val server: String, val books: List<Book>)
    class Shown(val note: String? = null, val books: List<Book> = emptyList(), val covers: Map<Int, Bitmap> = emptyMap())
    /** Watched by widgets that are already being drawn: those don't start over when they're told to update. */
    val shown = MutableStateFlow<Shown?>(null)

    suspend fun load(context: Context) { shown.value = withContext(Dispatchers.IO) { ask(context) } }

    private suspend fun ask(context: Context): Shown {
        val dir = File(context.cacheDir, "widgets"); val file = File(dir, "$name.json")
        val client = session.client ?: run { file.delete(); return Shown("Open Trove to sign in.") }
        val books = try {
            val items = if (this == GOING) client.continueItems() else client.newChapters()
            items.take(MOST).map { i -> Book(i.id, i.cardTitle, i.cardDetail, i.progress?.percent ?: 0.0, i.mediaType.isAudio, i.comicSeriesId?.let { "/series/$it/cover" } ?: if (i.hasCover) "/items/${i.id}/cover" else null) }
                .also { dir.mkdirs(); file.writeText(TroveJson.encodeToString(Kept(client.base.toString(), it))) }
        } catch (e: CancellationException) { throw e } catch (e: Exception) {
            if (session.client == null) { file.delete(); return Shown("Open Trove to sign in.") }
            runCatching { TroveJson.decodeFromString<Kept>(file.readText()) }.getOrNull()?.takeIf { it.server == client.base.toString() }?.books ?: return Shown("Can't reach your server.")
        }
        if (books.isEmpty()) return Shown(empty)
        val covers = coroutineScope { books.map { b -> async { cover(client, dir, b)?.let { b.id to it } } }.awaitAll().filterNotNull().toMap() }
        return Shown(books = books, covers = covers)
    }

    /** Small, because a widget may only carry so much. Kept for a week. */
    private suspend fun cover(client: TroveClient, dir: File, b: Book): Bitmap? {
        val path = b.cover ?: return null
        val f = File(dir, "${client.base.host}-${client.base.port}$path".replace('/', '-'))
        if (!f.exists() || System.currentTimeMillis() - f.lastModified() > 7 * 86_400_000L) try {
            runInterruptible(Dispatchers.IO) {
                client.http.newCall(Request.Builder().url(client.url(path, "w" to 240)).build()).execute().use { r ->
                    if (r.isSuccessful) { val part = File.createTempFile("cover", null, dir); part.outputStream().use { r.body.byteStream().copyTo(it) }; part.renameTo(f) }
                }
            }
        } catch (e: java.io.IOException) { /* An older copy will do. */ }
        return if (f.exists()) BitmapFactory.decodeFile(f.path) else null
    }

    companion object {
        const val MOST = 6
        /** Called when you stop reading or listening, and on signing in or out. */
        suspend fun changed(context: Context) {
            val manager = GlanceAppWidgetManager(context)
            for (w in listOf(ContinueWidget(), ChaptersWidget())) try {
                if (manager.getGlanceIds(w.javaClass).isEmpty()) continue
                w.feed.load(context); w.updateAll(context)
            } catch (e: CancellationException) { throw e } catch (e: Exception) { /* A launcher without widgets. */ }
        }
        fun link(context: Context, id: Int) = Intent(Intent.ACTION_VIEW, Uri.parse("trove://open/$id"), context, MainActivity::class.java)
    }
}

class ContinueWidget : BooksWidget(Feed.GOING)
class ChaptersWidget : BooksWidget(Feed.CHAPTERS)
class ContinueWidgetReceiver : GlanceAppWidgetReceiver() { override val glanceAppWidget = ContinueWidget() }
class ChaptersWidgetReceiver : GlanceAppWidgetReceiver() { override val glanceAppWidget = ChaptersWidget() }
/** The same widgets on a Galaxy Z Flip's cover screen, which only takes ones made for it. */
class ContinueCoverReceiver : GlanceAppWidgetReceiver() { override val glanceAppWidget = ContinueWidget() }
class ChaptersCoverReceiver : GlanceAppWidgetReceiver() { override val glanceAppWidget = ChaptersWidget() }

private val Colors = ColorProviders(light = Light, dark = Dark)
private val SMALL = DpSize(110.dp, 110.dp); private val WIDE = DpSize(230.dp, 110.dp); private val TALL = DpSize(230.dp, 230.dp)

abstract class BooksWidget(val feed: Feed) : GlanceAppWidget() {
    override val sizeMode = SizeMode.Exact

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        feed.load(context)
        provideContent { val now by feed.shown.collectAsState(); GlanceTheme(Colors) { Content(now ?: Feed.Shown("")) } }
    }

    @Composable private fun Content(s: Feed.Shown) {
        val size = LocalSize.current; val context = LocalContext.current
        val whole = GlanceModifier.fillMaxSize().appWidgetBackground().background(GlanceTheme.colors.widgetBackground).cornerRadius(20.dp)
        val first = s.books.firstOrNull()
        when {
            first == null -> Column(whole.padding(14.dp).clickable(actionStartActivity(Intent(context, MainActivity::class.java)))) { Heading(); Text(s.note ?: feed.empty, style = second(13)) }
            size.width < WIDE.width -> Column(whole.padding(12.dp).open(first)) {
                Cover(s, first, (size.height - 82.dp).coerceIn(36.dp, 130.dp)); Spacer(GlanceModifier.defaultWeight())
                Title(first.title); Text(first.detail, style = second(11), maxLines = 1); Bar(first, size.width - 24.dp)
            }
            size.height < TALL.height -> Column(whole.padding(12.dp)) {
                Heading()
                // At least four side by side, more where there's room. Audiobook covers are square, at the same width.
                val room = size.width - 24.dp; val most = (size.height - 62.dp).coerceIn(48.dp, 180.dp) * 2 / 3
                val n = (room / (most + 10.dp)).toInt().coerceIn(4, Feed.MOST); val each = minOf(room / n - 10.dp, most)
                Row(GlanceModifier.defaultWeight(), verticalAlignment = Alignment.CenterVertically) {
                    for (b in s.books.take(n)) Column(GlanceModifier.width(room / n).open(b)) {
                        Box(GlanceModifier.height(each * 3 / 2), Alignment.BottomStart) { Cover(s, b, if (b.audio) each else each * 3 / 2) }; Bar(b, each)
                    }
                }
            }
            else -> Column(whole.padding(14.dp)) {
                Heading()
                s.books.take(((size.height - 44.dp) / 64.dp).toInt().coerceIn(1, Feed.MOST)).forEach { b ->
                    Row(GlanceModifier.fillMaxWidth().height(64.dp).open(b), verticalAlignment = Alignment.CenterVertically) {
                        Box(GlanceModifier.width(56.dp)) { Cover(s, b, if (b.audio) 46.dp else 56.dp) }
                        Column(GlanceModifier.defaultWeight()) { Title(b.title); Text(b.detail, style = second(12), maxLines = 1); Bar(b, size.width - 84.dp) }
                    }
                }
            }
        }
    }

    @Composable private fun GlanceModifier.open(b: Feed.Book): GlanceModifier {
        val said = "${b.title}, ${b.detail}" + if (b.percent > 0) ", ${b.percent.toInt()} percent" else ""
        return clickable(actionStartActivity(Feed.link(LocalContext.current, b.id))).semantics { contentDescription = said }
    }
    @Composable private fun second(size: Int) = TextStyle(GlanceTheme.colors.onSurfaceVariant, size.sp)
    @Composable private fun Heading() = Text(feed.heading, style = TextStyle(GlanceTheme.colors.primary, 13.sp, FontWeight.Bold), maxLines = 1)
    @Composable private fun Title(t: String) = Text(t, style = TextStyle(GlanceTheme.colors.onSurface, 14.sp, FontWeight.Medium), maxLines = 1)
    @Composable private fun Bar(b: Feed.Book, width: Dp) = Box(GlanceModifier.padding(top = 5.dp).height(9.dp)) {
        if (b.percent > 0) LinearProgressIndicator((b.percent / 100).toFloat().coerceIn(0f, 1f), GlanceModifier.width(width).height(4.dp), GlanceTheme.colors.primary, GlanceTheme.colors.surfaceVariant)
    }
    @Composable private fun Cover(s: Feed.Shown, b: Feed.Book, height: Dp) {
        val shape = GlanceModifier.size(if (b.audio) height else height * 2 / 3, height).cornerRadius(6.dp); val art = s.covers[b.id]
        if (art != null) Image(ImageProvider(art), null, shape, ContentScale.Crop)
        else Box(shape.background(Color(0xFF30384F)).padding(3.dp), Alignment.Center) { Text(b.title, style = TextStyle(ColorProvider(Color.White), 9.sp), maxLines = 3) }
    }
}
