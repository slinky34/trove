package com.omiegfx.trove

import android.content.ActivityNotFoundException
import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import android.text.format.Formatter
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody
import okio.BufferedSink
import java.io.IOException
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

/** Files on their way to the server. It outlives the screen that started them. */
object Uploads {
    class Entry(val library: Int, val name: String, internal val uri: Uri, internal val size: Long, internal val group: String) {
        var sent by mutableFloatStateOf(0f); var done by mutableStateOf(false); var problem by mutableStateOf<String?>(null)
        val over get() = done || problem != null
    }
    val entries = mutableStateListOf<Entry>()
    var running by mutableStateOf(false); private set
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    var reading by mutableStateOf(false); private set
    fun add(files: List<Uri>, library: Int, group: String, context: Context) = send(context) { r -> files.map { u -> val (name, size) = describe(r, u); Entry(library, name, u, size, group) } }
    /** Everything in a folder that the library takes. `none` hears its name if that's nothing. */
    fun addFolder(tree: Uri, library: Int, type: MediaType, group: String, context: Context, none: (String) -> Unit) = send(context) { r ->
        val (chosen, found) = look(r, tree); val fits = found.filter { FolderPlan.accepts(it.path.last(), type) }
        if (fits.isEmpty()) withContext(Dispatchers.Main) { none(chosen) }
        fits.zip(FolderPlan.places(fits.map { it.path }, chosen, type, group)) { f, p -> Entry(library, p.name, f.uri, f.size, p.group) }
    }
    private class Found(val path: List<String>, val uri: Uri, val size: Long)
    /** The folder's name, and every file in it and the folders under it, in reading order. */
    private fun look(r: ContentResolver, tree: Uri): Pair<String, List<Found>> {
        val top = DocumentsContract.getTreeDocumentId(tree); val out = ArrayList<Found>(); val left = ArrayDeque(listOf(top to emptyList<String>())); val seen = HashSet<String>()
        while (left.isNotEmpty()) {
            val (id, path) = left.removeFirst(); if (!seen.add(id)) continue
            r.query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, id), arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_MIME_TYPE, DocumentsContract.Document.COLUMN_SIZE), null, null, null)?.use { c ->
                while (c.moveToNext()) { val name = c.getString(1) ?: continue; if (name.startsWith(".")) continue
                    if (c.getString(2) == DocumentsContract.Document.MIME_TYPE_DIR) left.add(c.getString(0) to path + name)
                    else out += Found(path + name, DocumentsContract.buildDocumentUriUsingTree(tree, c.getString(0)), if (c.isNull(3)) -1L else c.getLong(3)) }
            }
        }
        val natural = android.icu.text.Collator.getInstance().apply { (this as? android.icu.text.RuleBasedCollator)?.numericCollation = true }
        return describe(r, DocumentsContract.buildDocumentUriUsingTree(tree, top)).first to out.sortedWith { a, b -> natural.compare(a.path.joinToString("/"), b.path.joinToString("/")) }
    }

    private fun send(context: Context, gather: suspend (ContentResolver) -> List<Entry>) {
        val resolver = context.applicationContext.contentResolver; val client = session.client ?: return
        scope.launch {
            reading = true
            try { entries += withContext(Dispatchers.IO) { gather(resolver) } } catch (e: Exception) { if (e is kotlinx.coroutines.CancellationException) throw e; session.uploadProblem = "Android wouldn't let Trove read that folder." } finally { reading = false }
            if (running) return@launch
            running = true
            // One after another: they share the connection.
            try { while (true) {
                val e = entries.firstOrNull { !it.over } ?: break
                try { client.upload(e.library, e.name, e.group, Body(resolver, e)); e.done = true } catch (x: IOException) { e.problem = x.message ?: "That didn't work." } catch (x: SecurityException) { e.problem = "Android wouldn't let Trove read this file." }
            } } finally { running = false }
        }
    }
    fun clear(library: Int) { entries.removeAll { it.library == library && it.over } }

    private fun describe(r: ContentResolver, u: Uri): Pair<String, Long> {
        val asked = runCatching { r.query(u, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c -> if (c.moveToFirst()) (c.getString(0) ?: "") to (if (c.isNull(1)) -1L else c.getLong(1)) else null } }.getOrNull()
        return (asked?.first?.ifEmpty { null } ?: u.lastPathSegment?.substringAfterLast('/') ?: "file") to (asked?.second ?: -1L)
    }
    private class Body(val resolver: ContentResolver, val e: Entry) : RequestBody() {
        override fun contentType() = "application/octet-stream".toMediaType()
        override fun contentLength() = e.size
        override fun writeTo(sink: BufferedSink) {
            val buffer = ByteArray(64 * 1024); var sent = 0L; var shown = 0f
            (resolver.openInputStream(e.uri) ?: throw IOException("This file can't be opened.")).use { input ->
                while (true) {
                    val n = input.read(buffer); if (n < 0) break
                    sink.write(buffer, 0, n); sent += n
                    val now = if (e.size > 0) sent.toFloat() / e.size else 0f
                    if (now - shown >= .01f) { shown = now; scope.launch { e.sent = now } }
                }
            }
        }
    }
}

private val OWN = listOf(MediaType.BOOK to "Books", MediaType.COMIC to "Comics", MediaType.AUDIOBOOK to "Audiobooks")
private fun formats(t: MediaType) = when (t) { MediaType.COMIC -> "CBZ, CBR, CB7 or ZIP"; MediaType.AUDIOBOOK -> "M4B, MP3, M4A, FLAC or OGG"; else -> "EPUB, PDF, MOBI, AZW3 or FB2" }
private fun count(n: Int) = if (n == 1) "1 item" else "$n items"
private fun shareNote(on: Boolean) = if (on) "Everyone on this server can read and listen. Only you can change it." else "Only you can see what's in it."
private val fresh = "Libraries of your own need Trove 0.38 or later on your server."
/** Servers before 0.38 don't know the address. */
private suspend fun mine(): MyLibraries = try { session.client!!.myLibraries() } catch (e: TroveError) { throw if (e.code == 404 || e.code == 405) TroveError(e.code, fresh) else e }

@Composable private fun Heading(t: String) = Text(t, Modifier.padding(16.dp, 20.dp, 16.dp, 4.dp).semantics { heading() }, style = MaterialTheme.typography.titleMedium)
@Composable private fun Note(t: String, bad: Boolean = false) = Text(t, Modifier.padding(horizontal = 16.dp, vertical = 4.dp), color = if (bad) MaterialTheme.colorScheme.error else Muted, style = MaterialTheme.typography.bodySmall)
@Composable private fun Failed(text: String?, close: () -> Unit) { text?.let { AlertDialog(close, { TextButton(close) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) } }
@Composable private fun Flip(title: String, on: Boolean, enabled: Boolean = true, set: (Boolean) -> Unit) = ListItem({ Text(title) }, trailingContent = { Switch(on, set, enabled = enabled) })

/** Libraries of your own: private until you share them. */
@Composable fun MyLibrariesScreen() {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); val context = LocalContext.current
    var adding by remember { mutableStateOf(false) }; var leaving by remember { mutableStateOf(false) }; var busy by remember { mutableStateOf(false) }
    val (data, problem, again) = load(session.changes) { mine() to (try { session.client!!.drive() } catch (_: TroveError) { null }) }
    fun connect() { busy = true; scope.launch {
        try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(session.beginDrive()))) } catch (e: TroveError) { session.driveProblem = e.message } catch (_: ActivityNotFoundException) { session.driveProblem = "There's no browser on this device to sign in to Google with." } finally { busy = false }
    } }
    Page("My libraries") {
        data?.let { (all, drive) -> LazyColumn(Modifier.fillMaxSize()) {
            items(all.libraries, key = { it.id }) { l -> ListItem({ Text(l.name) }, Modifier.clickable { nav.go(Screen.MyLibraryDetail(l.id)) }, supportingContent = { Text(count(l.itemCount)) },
                leadingContent = { Icon(when (l.mediaType) { MediaType.AUDIOBOOK -> Icons.Outlined.Headphones; MediaType.COMIC -> Icons.Outlined.AutoStories; else -> Icons.Outlined.Book }, null) },
                trailingContent = { Icon(if (l.shared) Icons.Outlined.Group else Icons.Outlined.Lock, if (l.shared) "Shared with everyone" else "Only you") }) }
            if (all.allowed) item { ListItem({ Text("New library", color = MaterialTheme.colorScheme.primary) }, Modifier.clickable { adding = true }, leadingContent = { Icon(Icons.Outlined.Add, null, tint = MaterialTheme.colorScheme.primary) }) }
            item { Note((if (all.allowed) "Only you see your libraries, unless you share one." else "This account can't make or fill libraries of its own. Ask the server's admin.") +
                if (all.usedBytes > 0) " Using ${Formatter.formatShortFileSize(context, all.usedBytes)}${all.limitBytes?.let { " of " + Formatter.formatShortFileSize(context, it) } ?: ""}." else "") }
            if (all.allowed && drive != null) item { Column {
                Heading("Google Drive")
                if (drive.connected) { ListItem({ Text("Connected") }, supportingContent = drive.account?.let { { Text(it) } }, trailingContent = { TextButton({ leaving = true }) { Text("Disconnect") } }); Note("Open a library to pick the folder it's filled from.") }
                else if (drive.available) { Note("Pick a folder for a library, and Trove copies what's in it" + (if (drive.checkMinutes > 0) " and looks for new files about every ${drive.checkMinutes} minutes" else "") + ". It can only read your Drive.")
                    Button({ connect() }, Modifier.padding(16.dp, 4.dp), enabled = !busy) { Text("Connect Google Drive") } }
                else Note("The server's admin hasn't set this up yet. It's in Trove on the web, under Settings, Libraries.")
                drive.error?.let { Note(it, true) }
            } }
        } }
        Waiting(data, problem, again)
    }
    if (adding) NewLibrary({ adding = false })
    if (leaving) ConfirmDelete("Disconnect Google Drive?", "What was already copied stays in your libraries.", { leaving = false }, "Disconnect") { scope.launch { try { session.client!!.disconnectDrive() } catch (e: TroveError) { session.driveProblem = e.message }; again() } }
    Failed(session.driveProblem) { session.driveProblem = null; again() }
}

@Composable private fun NewLibrary(close: () -> Unit) {
    val scope = rememberCoroutineScope(); var type by remember { mutableStateOf(OWN[0]) }; var name by remember { mutableStateOf("") }; var shared by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }; var problem by remember { mutableStateOf<String?>(null) }; val fallback = "My " + type.second.lowercase()
    AlertDialog(close, { TextButton({ busy = true; scope.launch { try { session.client!!.createLibrary(name.trim().ifEmpty { fallback }, type.first, shared); session.changes++; close() } catch (e: TroveError) { problem = e.message } finally { busy = false } } }, enabled = !busy) { Text("Make") } },
        dismissButton = { TextButton(close) { Text("Cancel") } }, title = { Text("New library") }, text = { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { OWN.forEach { t -> FilterChip(type == t, { type = t }, { Text(t.second) }) } }
            OutlinedTextField(name, { name = it.take(100) }, Modifier.fillMaxWidth(), label = { Text("Name") }, placeholder = { Text(fallback) }, singleLine = true)
            Row(verticalAlignment = Alignment.CenterVertically) { Text("Share with everyone", Modifier.weight(1f)); Switch(shared, { shared = it }) }
            Text(shareNote(shared), color = Muted, style = MaterialTheme.typography.bodySmall)
            problem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        } })
}

/** One library of your own: add files, share it, fill it from Google Drive. */
@Composable fun MyLibraryScreen(id: Int) {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); val context = LocalContext.current; val view = LocalView.current
    var group by rememberSaveable { mutableStateOf("") }; var picking by remember { mutableStateOf(false) }; var deleting by remember { mutableStateOf(false) }; var naming by remember { mutableStateOf<String?>(null) }; var failed by remember { mutableStateOf<String?>(null) }
    val sending = Uploads.entries.filter { it.library == id }; val done = sending.count { it.done }
    val (data, problem, again) = load(id, done) { val all = mine(); Triple(all.libraries.find { it.id == id } ?: throw TroveError(404, "This library is gone."), all.allowed, try { session.client!!.drive() } catch (_: TroveError) { null }) }
    val l = data?.first; val busy = l?.busy == true
    // While something is being added, keep the count current.
    LaunchedEffect(busy) { if (busy) { try { while (true) { delay(2000); again() } } finally { session.changes++ } } }
    DisposableEffect(Uploads.running) { view.keepScreenOn = Uploads.running; onDispose { view.keepScreenOn = false } }
    fun act(work: suspend (TroveClient) -> Unit) { scope.launch { try { work(session.client!!); session.changes++ } catch (e: TroveError) { failed = e.message }; again() } }
    val files = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { if (it.isNotEmpty()) Uploads.add(it, id, group.trim(), context) }
    val folder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { tree -> if (tree != null && l != null) Uploads.addFolder(tree, id, l.mediaType, group.trim(), context) { name -> failed = "There are no ${OWN.first { it.first == l.mediaType }.second.lowercase()} in $name. This library takes ${formats(l.mediaType)}." } }
    Page(l?.name ?: "") {
        if (l != null) { val (_, allowed, drive) = data; LazyColumn(Modifier.fillMaxSize()) {
            item { ListItem({ Text(count(l.itemCount)) }, supportingContent = { Text(OWN.first { it.first == l.mediaType }.second + if (l.sizeBytes > 0) " · " + Formatter.formatShortFileSize(context, l.sizeBytes) else "") }, trailingContent = { if (busy) CircularProgressIndicator(Modifier.size(22.dp)) }) }
            if (allowed) item { Column {
                Heading("Add files or folders")
                if (l.mediaType != MediaType.BOOK) OutlinedTextField(group, { group = it.take(150) }, Modifier.fillMaxWidth().padding(16.dp, 4.dp), label = { Text(if (l.mediaType == MediaType.COMIC) "Series (optional)" else "Audiobook name (optional)") }, singleLine = true)
                FlowRow(Modifier.padding(16.dp, 4.dp), Arrangement.spacedBy(8.dp)) {
                    Button({ files.launch(arrayOf("*/*")) }) { Icon(Icons.Outlined.UploadFile, null); Spacer(Modifier.width(8.dp)); Text("Choose files") }
                    FilledTonalButton({ folder.launch(null) }) { Icon(Icons.Outlined.Folder, null); Spacer(Modifier.width(8.dp)); Text("Choose a folder") }
                }
                if (Uploads.reading) Note("Looking through the folder…")
                Note(formats(l.mediaType) + ", up to 2 GB each. " + when { Uploads.running -> "Keep Trove open until they're sent."; l.mediaType == MediaType.AUDIOBOOK -> "In a folder, each folder of tracks becomes one audiobook."; l.mediaType == MediaType.COMIC -> "In a folder, each folder of chapters becomes a series."; else -> "A folder can have more folders inside." })
                if (sending.size > 20) Note("$done of ${sending.size} uploaded")
            } }
            // In a long list, what's left matters more than what's done.
            items(if (sending.size > 20) sending.filter { !it.done }.take(20) else sending.toList()) { u -> ListItem({ Text(u.name, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                supportingContent = { u.problem?.let { Text(it, color = MaterialTheme.colorScheme.error) } ?: if (!u.done) LinearProgressIndicator({ u.sent }, Modifier.fillMaxWidth(), drawStopIndicator = {}) else Text("Uploaded") },
                trailingContent = { if (u.done) Icon(Icons.Filled.CheckCircle, null, tint = Color(0xFF2EA95C)) }) }
            if (sending.isNotEmpty() && !Uploads.running) item { TextButton({ Uploads.clear(id) }, Modifier.padding(horizontal = 4.dp)) { Text("Clear list") } }
            item { Column {
                Heading("Sharing"); Flip("Share with everyone", l.shared) { on -> act { it.shareLibrary(id, on) } }; Note(shareNote(l.shared))
                Heading("Google Drive")
                val f = l.drive; val on = drive?.connected == true
                if (f != null) {
                    ListItem({ Text(f.folderName) }, supportingContent = { Text(if (f.syncing) "Copying…" else parseDate(f.lastSyncAt ?: "")?.let { "Checked " + DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withZone(ZoneId.systemDefault()).format(it) } ?: "Not checked yet") }, leadingContent = { Icon(Icons.Outlined.Folder, null) })
                    if (!f.syncing) f.lastError?.let { Note(it, true) }
                    Flip("Watch for new files", f.watch) { want -> act { it.watchDrive(id, want) } }
                    FlowRow(Modifier.padding(horizontal = 4.dp)) { TextButton({ act { it.syncDrive(id) } }, enabled = on && !f.syncing) { Text("Check now") }; TextButton({ picking = true }, enabled = on) { Text("Change folder") }; TextButton({ act { it.removeDriveFolder(id) } }) { Text("Stop using it") } }
                    Note("Deleting a file in Drive doesn't delete it here.")
                } else if (on && allowed) { Button({ picking = true }, Modifier.padding(16.dp, 4.dp)) { Text("Choose folder") }; Note("Trove copies what's in the folder, and keeps looking for new files.") }
                else Note(if (drive?.available == true) "Connect Google Drive under My libraries to fill this from a folder." else "Google Drive isn't set up on this server yet.")
                HorizontalDivider(Modifier.padding(top = 16.dp))
                ListItem({ Text("Rename") }, Modifier.clickable { naming = l.name })
                ListItem({ Text("Delete library", color = MaterialTheme.colorScheme.error) }, Modifier.clickable { deleting = true })
            } }
        } }
        Waiting(data, problem, again)
    }
    if (picking) FolderPicker({ picking = false }) { f -> picking = false; act { it.setDriveFolder(id, f.id) } }
    naming?.let { n -> AlertDialog({ naming = null }, { TextButton({ naming = null; act { it.renameLibrary(id, n.trim()) } }, enabled = n.isNotBlank()) { Text("Save") } }, dismissButton = { TextButton({ naming = null }) { Text("Cancel") } }, title = { Text("Rename library") }, text = { OutlinedTextField(n, { naming = it.take(100) }, singleLine = true) }) }
    if (deleting) ConfirmDelete("Delete “${l?.name}” and everything in it?", "The files are deleted from the server and can't be brought back.", { deleting = false }) { scope.launch { try { session.client!!.deleteLibrary(id); nav.back(); session.changes++ } catch (e: TroveError) { failed = e.message } } }
    Failed(failed ?: session.uploadProblem) { failed = null; session.uploadProblem = null }
}

@Composable private fun FolderPicker(close: () -> Unit, pick: (DriveEntry) -> Unit) {
    val trail = remember { mutableStateListOf<DriveEntry>() }; val here = trail.lastOrNull()
    Dialog(close, DialogProperties(usePlatformDefaultWidth = false, dismissOnBackPress = false)) { Surface(Modifier.fillMaxSize()) {
        BackHandler { if (trail.isEmpty()) close() else trail.removeAt(trail.lastIndex) }
        Column(Modifier.fillMaxSize()) {
            TopAppBar({ Text(here?.name ?: "Choose a folder", maxLines = 1, overflow = TextOverflow.Ellipsis) }, navigationIcon = { IconButton({ if (trail.isEmpty()) close() else trail.removeAt(trail.lastIndex) }) { Icon(if (here == null) Icons.Outlined.Close else Icons.AutoMirrored.Filled.ArrowBack, if (here == null) "Cancel" else "Back") } },
                actions = { if (here?.usable == true) TextButton({ pick(here) }) { Text("Use folder") } })
            key(here) {
                val (list, problem, again) = load(here) { if (here == null) DriveEntry.TOP else session.client!!.driveFolders(here.id) }
                Box(Modifier.weight(1f)) {
                    list?.let { if (it.isEmpty()) Empty("No folders in here") else LazyColumn { items(it, key = { f -> f.id }) { f -> ListItem({ Text(f.name) }, Modifier.clickable { trail.add(f) }, leadingContent = { Icon(if (f.id == "shared") Icons.Outlined.Group else Icons.Outlined.Folder, null) }) } } }
                    Waiting(list, problem, again)
                }
            }
        }
    } }
}
