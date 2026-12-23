package com.omiegfx.trove

import android.os.SystemClock
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable

/** What a TV has on. `kind` is none, audio, song or comic. */
@Serializable data class NowOnTv(val kind: String = "none", val title: String = "", val subtitle: String = "", val chapter: String = "", val itemId: Int? = null, val albumId: Int? = null, val cover: String? = null,
    val playing: Boolean = false, val position: Double = 0.0, val duration: Double = 0.0, val rate: Double = 1.0, val page: Int? = null, val pages: Int? = null)
@Serializable data class TvScreen(val id: String, val name: String, val now: NowOnTv = NowOnTv())
@Serializable data class TvScreens(val version: Long = 0, val screens: List<TvScreen> = emptyList())
/** `do`: open, songs, toggle, play, pause, seek, skip, next, previous, rate or close. */
@Serializable data class TvCommand(val `do`: String, val value: Double? = null, val itemId: Int? = null, val songIds: List<Int>? = null)

/** The Apple TVs that have Trove open, and the one this phone is the remote for. The server passes the messages on. */
class Remote(private val session: Session) {
    var screens by mutableStateOf<List<TvScreen>>(emptyList()); private set
    /** While one is picked, what you play goes there. */
    var picked by mutableStateOf<String?>(null); private set
    var problem by mutableStateOf<String?>(null); private set
    val screen get() = screens.firstOrNull { it.id == picked }
    private var heard = 0L
    private var version = 0L
    private var work: Job? = null

    /** Where it is by now: the TV says so only when something changes. */
    fun position(s: TvScreen, now: Long = SystemClock.elapsedRealtime()) = position(s.now, (now - heard) / 1000.0)

    fun start() {
        if (work?.isActive == true || session.client == null) return
        work = session.scope.launch {
            while (isActive) {
                val c = session.client ?: return@launch
                try { took(c.tvs(version, if (version == 0L) 0 else 20)) }
                // A server from before this has nothing here, so it's asked rarely.
                catch (e: TroveError) { version = 0L; delay(if (e.temporary) 5_000 else 60_000) }
            }
        }
    }
    fun stop() { work?.cancel(); work = null; version = 0L }
    fun forget() { stop(); screens = emptyList(); picked = null; problem = null }
    private fun took(s: TvScreens) {
        version = s.version; screens = s.screens; heard = SystemClock.elapsedRealtime()
        if (picked != null && screen == null) { picked = null; problem = null }
    }

    /** Makes this phone the TV's remote. What's playing here carries on there. */
    fun pick(id: String?) {
        problem = null; picked = id?.takeIf { i -> screens.any { it.id == i } }
        if (picked == null) return
        val songs = session.songs; val book = session.player
        if (songs.active && songs.playing) {
            val (list, at) = part(songs.queue.list.map { it.song.id }, songs.queue.index); val from = songs.position; songs.pause()
            session.scope.launch { if (send(TvCommand("songs", at.toDouble(), songIds = list))) { songs.rest(); if (from > 5) send(TvCommand("seek", from)) } }
        } else if (book.playing) {
            val item = book.item ?: return; val from = book.position; book.pause()
            session.scope.launch { if (send(TvCommand("open", from, item.id))) book.close() }
        }
    }
    suspend fun send(c: TvCommand, to: String? = picked): Boolean {
        val client = session.client; if (client == null || to == null) return false
        return try { client.command(to, c); problem = null; true } catch (e: TroveError) { problem = e.message; false }
    }
    fun tap(what: String, value: Double? = null) { session.scope.launch { send(TvCommand(what, value)) } }

    /** Sends it to the picked TV, and says whether there is one. */
    fun divert(item: Item, at: Double?): Boolean { if (picked == null) return false; session.scope.launch { send(TvCommand("open", at, item.id)) }; return true }
    fun divert(songs: List<Song>, index: Int, shuffle: Boolean): Boolean {
        if (picked == null) return false
        val (list, at) = part((if (shuffle) songs.shuffled() else songs).map { it.id }, if (shuffle) 0 else index)
        session.scope.launch { send(TvCommand("songs", at.toDouble(), songIds = list)) }
        return true
    }

    companion object {
        /** As much of a long queue as the server takes, and where the song now is in it. */
        fun part(ids: List<Int>, index: Int): Pair<List<Int>, Int> { val from = maxOf(0, index - 50); return ids.drop(from).take(500) to index - from }
        fun position(n: NowOnTv, seconds: Double): Double {
            val at = if (n.playing) n.position + maxOf(0.0, seconds) * (if (n.kind == "audio") n.rate else 1.0) else n.position
            return if (n.duration > 0) minOf(at, n.duration) else at
        }
        fun tidy(code: String) = code.uppercase().filter { it in 'A'..'Z' || it in '0'..'9' }.take(6)
    }
}

private fun picture(n: NowOnTv): Any? = session.client?.let { c -> if (n.albumId != null && n.cover != null) c.albumCover(n.albumId, n.cover) else n.itemId?.let(c::cover) }

/** Picks a TV. Shown only while there is one. */
@Composable fun TvButton() {
    val r = session.remote; var open by remember { mutableStateOf(false) }
    if (r.screens.isEmpty()) return
    Box { IconButton({ open = true }) { Icon(Icons.Filled.Tv, if (r.screen == null) "Play on a TV" else "Playing on ${r.screen?.name}", tint = if (r.picked != null) MaterialTheme.colorScheme.primary else LocalContentColor.current) }
        TvMenu(open) { open = false } }
}
@Composable private fun TvMenu(open: Boolean, close: () -> Unit) {
    val r = session.remote
    DropdownMenu(open, close) {
        r.screens.forEach { s -> DropdownMenuItem({ Text(s.name) }, { close(); r.pick(s.id) }, leadingIcon = { Icon(Icons.Filled.Tv, null) }, trailingIcon = { if (s.id == r.picked) Icon(Icons.Filled.Check, "Picked") }) }
        DropdownMenuItem({ Text("This phone") }, { close(); r.pick(null) }, leadingIcon = { Icon(Icons.Filled.PhoneAndroid, null) }, trailingIcon = { if (r.picked == null) Icon(Icons.Filled.Check, "Picked") })
    }
}

/** At the bottom of every page while this phone is a TV's remote, or while a TV is on and nothing plays here. */
@Composable fun TvBar(modifier: Modifier = Modifier, open: () -> Unit) {
    val r = session.remote; val s = r.screen ?: return; val n = s.now
    Surface(color = MaterialTheme.colorScheme.surfaceContainerHigh) { Row(modifier.fillMaxWidth().clickable(onClickLabel = "Open the remote", onClick = open).padding(start = 12.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        if (n.kind == "none") Icon(Icons.Filled.Tv, null, Modifier.padding(10.dp)) else Cover(picture(n), "", if (n.kind == "comic") 2f / 3f else 1f, Modifier.width(if (n.kind == "comic") 30.dp else 44.dp), 6.dp)
        Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
            Text(if (n.kind == "none") "Nothing is on yet" else n.title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium)
            Text(r.problem ?: "On ${s.name}", maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall, color = if (r.problem != null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
        }
        if (n.kind == "audio" || n.kind == "song") IconButton({ r.tap("toggle") }) { Icon(if (n.playing) Icons.Filled.Pause else Icons.Filled.PlayArrow, if (n.playing) "Pause" else "Play") }
        TvButton()
    } }
}

@Composable fun RemoteScreen(close: () -> Unit) {
    val r = session.remote; val s = r.screen; var drag by remember { mutableStateOf<Float?>(null) }; var tick by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }; var speed by remember { mutableStateOf(false) }
    BackHandler(onBack = close)
    if (s == null) { LaunchedEffect(Unit) { close() }; return }
    LaunchedEffect(Unit) { while (true) { tick = SystemClock.elapsedRealtime(); delay(500) } }
    val n = s.now; val sound = n.kind == "audio" || n.kind == "song"
    Surface(Modifier.fillMaxSize()) { BoxWithConstraints(contentAlignment = Alignment.TopCenter) { val tall = maxHeight
        Column(Modifier.widthIn(max = 560.dp).fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 12.dp), Arrangement.spacedBy(12.dp), Alignment.CenterHorizontally) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { IconButton(close) { Icon(Icons.Filled.KeyboardArrowDown, "Close") }; Text("On ${s.name}", Modifier.weight(1f), textAlign = TextAlign.Center, color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis); TvButton() }
            if (n.kind == "none") Column(Modifier.padding(top = tall * .2f), Arrangement.spacedBy(12.dp), Alignment.CenterHorizontally) {
                Icon(Icons.Filled.Tv, null, Modifier.size(72.dp), tint = Muted); Text("Nothing is on yet", style = MaterialTheme.typography.titleLarge); Text("Pick something in Trove on this phone and it plays on ${s.name}.", color = Muted, textAlign = TextAlign.Center)
            } else {
                val ratio = if (n.kind == "comic") 2f / 3f else 1f
                Cover(picture(n), n.title, ratio, Modifier.width(minOf(320.dp, tall * .4f * ratio)), 16.dp)
                Text(n.title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis)
                if (n.subtitle.isNotEmpty()) Text(n.subtitle, color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (n.chapter.isNotEmpty()) Text(n.chapter, color = MaterialTheme.colorScheme.primary, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            r.problem?.let { Text(it, color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center) }
            if (sound) {
                val top = maxOf(1f, n.duration.toFloat()); val at = drag?.toDouble() ?: r.position(s, tick)
                Column { Slider(at.toFloat().coerceIn(0f, top), { drag = it }, Modifier.semantics { contentDescription = "Position, ${clock(at)} of ${clock(n.duration)}" }, valueRange = 0f..top, onValueChangeFinished = { drag?.let { r.tap("seek", it.toDouble()) }; drag = null })
                    Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) { Text(clock(at), color = Muted); Text(clock(n.duration), color = Muted) } }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    IconButton({ r.tap("previous") }) { Icon(Icons.Filled.SkipPrevious, if (n.kind == "song") "Previous" else "Previous chapter") }
                    IconButton({ r.tap("skip", -15.0) }) { Icon(Icons.Filled.Replay, "Back 15 seconds", Modifier.size(32.dp)) }
                    IconButton({ r.tap("toggle") }, Modifier.size(72.dp)) { Icon(if (n.playing) Icons.Filled.Pause else Icons.Filled.PlayArrow, if (n.playing) "Pause" else "Play", Modifier.size(52.dp)) }
                    IconButton({ r.tap("skip", 30.0) }) { Icon(Icons.Filled.Forward30, "Forward 30 seconds", Modifier.size(32.dp)) }
                    IconButton({ r.tap("next") }) { Icon(Icons.Filled.SkipNext, if (n.kind == "song") "Next" else "Next chapter") }
                }
            }
            if (n.kind == "comic") {
                n.page?.let { Text("Page $it" + (n.pages?.let { p -> " of $p" } ?: ""), color = Muted) }
                Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(12.dp)) {
                    FilledTonalButton({ r.tap("previous") }, Modifier.weight(1f).height(96.dp)) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowLeft, null); Text("Back") }
                    Button({ r.tap("next") }, Modifier.weight(1f).height(96.dp)) { Text("Next"); Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null) }
                }
            }
            if (n.kind != "none") Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (n.kind == "audio") Box { TextButton({ speed = true }) { Text("${number(n.rate)}×") }
                    DropdownMenu(speed, { speed = false }) { listOf(.75, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0).forEach { v -> DropdownMenuItem({ Text("${number(v)}×") }, { speed = false; r.tap("rate", v) }) } } }
                TextButton({ r.tap("close") }) { Icon(Icons.Filled.Stop, null); Text(" Stop on the TV") }
            }
        }
    } }
}

/** Approves the code an Apple TV shows, so nothing is typed with its remote. */
@Composable fun TvCodeDialog(close: () -> Unit) {
    var code by remember { mutableStateOf("") }; var name by remember { mutableStateOf<String?>(null) }; var problem by remember { mutableStateOf<String?>(null) }; var busy by remember { mutableStateOf(false) }; val scope = rememberCoroutineScope()
    fun act(work: suspend (TroveClient) -> Unit) { busy = true; problem = null; scope.launch { try { work(session.client!!) } catch (e: TroveError) { problem = if (e.code == 404) "There's no TV waiting with that code. Check it, or get a new one on the TV." else e.message; name = null }; busy = false } }
    AlertDialog(close, title = { Text(if (name == null) "Sign in a TV" else "Sign in “$name”?") }, text = { Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (name == null) { Text("Open Trove on your Apple TV and type the code it shows.")
            OutlinedTextField(code, { code = it }, label = { Text("Code") }, singleLine = true, keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters, autoCorrectEnabled = false, keyboardType = KeyboardType.Ascii)) }
        else Text("It will be signed in as ${session.user?.name ?: "you"}. Only approve a TV you're looking at.")
        problem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    } }, confirmButton = { if (name == null) TextButton({ act { name = it.waitingTv(code) } }, enabled = Remote.tidy(code).length == 6 && !busy) { Text("Check") } else TextButton({ act { it.approveTv(code, true); close() } }, enabled = !busy) { Text("Sign it in") } },
        dismissButton = { TextButton({ if (name == null) close() else act { it.approveTv(code, false); close() } }) { Text(if (name == null) "Cancel" else "Don't") } })
}
