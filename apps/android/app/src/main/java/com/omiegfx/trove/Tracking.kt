package com.omiegfx.trove

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import kotlinx.coroutines.launch

/**
 * "Sync this series to MangaUpdates" on a story or book page, the same as the web app's: off keeps it out of
 * every tracker. Shows nothing until a tracker for this kind of book is connected.
 */
@Composable fun TrackingToggle(path: String, media: MediaType, library: Int?, modifier: Modifier = Modifier) {
    val scope = rememberCoroutineScope(); var state by remember(path) { mutableStateOf<TrackingState?>(null) }; var failed by remember { mutableStateOf<String?>(null) }
    var all by remember(path) { mutableStateOf<List<Tracker>>(emptyList()) }
    LaunchedEffect(path) { try { all = session.client!!.trackers().filter { it.handles(media) }; if (all.isNotEmpty()) state = session.client!!.tracking(path) } catch (_: TroveError) {} }
    val now = state ?: return
    fun names(l: List<Tracker>) = l.map { it.label }.let { if (it.size < 2) it.joinToString() else it.dropLast(1).joinToString(", ") + " and " + it.last() }
    val on = all.filter { it.covers(library) }; val small = MaterialTheme.typography.bodySmall
    if (on.isEmpty()) { Text("Not synced to ${names(all)}: this library is turned off for ${if (all.size == 1) "it" else "them"} in Settings, under Tracking.", modifier, color = Muted, style = small); return }
    Column(modifier) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(if (path.startsWith("series")) "Sync this series to ${names(on)}" else "Sync to ${names(on)}", Modifier.weight(1f))
            Switch(!now.excluded, { want -> state = now.copy(excluded = !want); failed = null
                scope.launch { try { session.client!!.setTracking(path, want) } catch (e: TroveError) { state = now; failed = e.message } } }, enabled = !now.bySeries)
        }
        if (now.bySeries) Text("Off for the whole series.", color = Muted, style = small)
        on.forEach { t -> t.lastError?.let { Text("${t.label}: $it", color = MaterialTheme.colorScheme.error, style = small) } }
        failed?.let { Text(it, color = MaterialTheme.colorScheme.error, style = small) }
    }
}

/** Settings, Tracking: your own accounts, kept on the server. */
@Composable fun TrackingScreen() {
    val scope = rememberCoroutineScope(); var busy by remember { mutableStateOf<String?>(null) }; var failed by remember { mutableStateOf<String?>(null) }
    var connecting by remember { mutableStateOf<Tracker?>(null) }; var leaving by remember { mutableStateOf<Tracker?>(null) }; val notes = remember { mutableStateMapOf<String, String>() }
    val (list, problem, again) = load { session.client!!.trackers() to session.client!!.libraries() }
    fun act(t: Tracker, work: suspend (TroveClient) -> Unit) { if (busy != null) return; busy = t.provider
        scope.launch { try { work(session.client!!) } catch (e: TroveError) { failed = e.message } finally { busy = null }; again() } }
    Page("Tracking") {
        list?.let { (trackers, libraries) -> LazyColumn(Modifier.fillMaxSize()) { items(trackers, key = { it.provider }) { t ->
            val free = busy == null; val kinds = libraries.filter { it.mediaType.name.lowercase() in t.media }
            Column(Modifier.padding(horizontal = 16.dp, vertical = 10.dp)) {
                Text(t.label, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
                if (!t.connected) { Text(t.note, color = Muted, style = MaterialTheme.typography.bodySmall); TextButton({ connecting = t }, enabled = free, contentPadding = PaddingValues(0.dp)) { Text("Connect") } }
                else {
                    Text(listOfNotNull(t.username?.let { "Connected as $it" } ?: "Connected", parseDate(t.lastSyncAt ?: "")?.let { "last sync " + DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withZone(ZoneId.systemDefault()).format(it) }).joinToString(" · "), color = Muted, style = MaterialTheme.typography.bodySmall)
                    Choice("Sync", t.sync, free) { on -> act(t) { it.updateTracker(t.provider, on, t.libraryIds) } }
                    if (t.sync && kinds.size > 1) kinds.forEach { l -> Choice(l.name, t.covers(l.id), free && t.libraryIds != listOf(l.id)) { on ->
                        val now = (t.libraryIds ?: kinds.map { it.id }).toSet().let { if (on) it + l.id else it - l.id }
                        if (now.isNotEmpty()) act(t) { it.updateTracker(t.provider, t.sync, if (now.containsAll(kinds.map { k -> k.id })) null else now.sorted()) }
                    } }
                    Row { if (t.sync) TextButton({ act(t) { val r = it.syncTracker(t.provider)
                            notes[t.provider] = if (r.checked == 0) "Nothing read yet to send." else "Checked your ${r.checked} most recent titles: ${r.sent} sent, ${r.skipped} skipped" + (if (r.failed > 0) ", ${r.failed} failed." else ".") } }, enabled = free, contentPadding = PaddingValues(end = 16.dp)) { Text(if (busy == t.provider) "Syncing…" else "Sync now") }
                        TextButton({ leaving = t }, enabled = free) { Text("Disconnect", color = MaterialTheme.colorScheme.error) } }
                }
                t.lastError?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
                notes[t.provider]?.let { Text(it, color = Muted, style = MaterialTheme.typography.bodySmall) }
            }
            HorizontalDivider()
        } } }
        Waiting(list, problem, again)
    }
    connecting?.let { t -> ConnectTracker(t, { connecting = null }) { connecting = null; again() } }
    leaving?.let { t -> AlertDialog({ leaving = null }, { TextButton({ leaving = null; act(t) { it.disconnectTracker(t.provider) } }) { Text("Disconnect") } }, dismissButton = { TextButton({ leaving = null }) { Text("Cancel") } },
        title = { Text("Disconnect ${t.label}?") }, text = { Text("What's already on your list there stays.") }) }
    failed?.let { AlertDialog({ failed = null }, { TextButton({ failed = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

@Composable private fun Choice(label: String, on: Boolean, enabled: Boolean, set: (Boolean) -> Unit) =
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { Text(label, Modifier.weight(1f)); Switch(on, set, enabled = enabled) }

@Composable private fun ConnectTracker(t: Tracker, close: () -> Unit, done: () -> Unit) {
    val scope = rememberCoroutineScope(); val values = remember { mutableStateMapOf<String, String>() }; var busy by remember { mutableStateOf(false) }; var problem by remember { mutableStateOf<String?>(null) }
    val labels = mapOf("username" to "Username", "password" to "Password", "token" to "Access token", "remember_token" to "remember_user_token cookie")
    AlertDialog(close, {
        TextButton({ busy = true; problem = null; scope.launch { try { session.client!!.connectTracker(t.provider, values.toMap()); done() } catch (e: TroveError) { problem = e.message } finally { busy = false } } },
            enabled = !busy && t.fields.all { !values[it].isNullOrEmpty() }) { Text("Connect") }
    }, dismissButton = { TextButton(close) { Text("Cancel") } }, title = { Text(t.label) }, text = { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(t.note)
        t.fields.forEach { f -> val open = f == "username"
            OutlinedTextField(values[f] ?: "", { values[f] = it }, Modifier.fillMaxWidth(), label = { Text(labels[f] ?: f) }, singleLine = true,
                visualTransformation = if (open) VisualTransformation.None else PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.None, autoCorrectEnabled = false, keyboardType = if (open) KeyboardType.Text else KeyboardType.Password)) }
        problem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    } })
}
