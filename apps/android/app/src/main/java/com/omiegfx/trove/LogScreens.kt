@file:kotlin.OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
package com.omiegfx.trove

import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDate
import kotlin.math.ceil

private fun cap(s: String) = s.replaceFirstChar(Char::uppercase)

/** Quarter stars: tap or slide along them. The same value again takes it back. */
@Composable fun Stars(rating: Double, size: Dp = 24.dp, set: ((Double?) -> Unit)? = null) {
    var sliding by remember { mutableStateOf<Double?>(null) }; val shown = sliding ?: rating
    val now by rememberUpdatedState(rating); val pick by rememberUpdatedState(set)
    fun at(x: Float, width: Int) = (ceil(x / width * 20) / 4.0).coerceIn(.25, 5.0)
    val says = if (rating > 0) "${number(rating)} of 5" else "Not rated"
    val touch = if (set == null) Modifier.clearAndSetSemantics { contentDescription = "Your rating: $says" } else Modifier
        .pointerInput(Unit) { detectTapGestures { p -> val v = at(p.x, this.size.width); pick?.invoke(if (v == now) null else v) } }
        .pointerInput(Unit) { detectHorizontalDragGestures(onDragEnd = { sliding?.let { pick?.invoke(it) }; sliding = null }, onDragCancel = { sliding = null }) { c, _ -> c.consume(); sliding = at(c.position.x, this.size.width) } }
        .clearAndSetSemantics { contentDescription = "Your rating"; stateDescription = says; progressBarRangeInfo = ProgressBarRangeInfo(rating.toFloat(), 0f..5f, 19); setProgress { v -> pick?.invoke((Math.round(v * 4) / 4.0).coerceIn(.25, 5.0)); true } }
    Row(touch) { for (n in 0..4) Box(Modifier.size(size)) {
        Icon(Icons.Outlined.StarOutline, null, Modifier.fillMaxSize(), Muted)
        val part = (shown - n).coerceIn(0.0, 1.0).toFloat()
        if (part > 0) Icon(Icons.Filled.Star, null, Modifier.fillMaxSize().clipToBounds().drawWithContent { clipRect(right = this.size.width * part) { this@drawWithContent.drawContent() } }, Ruby)
    } }
}

@Composable private fun LogCard(title: String, action: @Composable () -> Unit = {}, body: @Composable ColumnScope.() -> Unit) =
    Surface(Modifier.fillMaxWidth(), MaterialTheme.shapes.large, MaterialTheme.colorScheme.surfaceContainerHigh) {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(10.dp)) {
            Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween, Alignment.CenterVertically) { Text(title, Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleMedium); action() }
            body()
        }
    }

/** What a writing dialog is for. */
private class Writing(val title: String, val note: String, val text: String, val place: Boolean = false, val save: (String, Int?, Double?) -> Unit)

/** What you made of a book, when you read it, and a journal. */
@Composable fun LogCards(log: LogState) {
    val b = log.book ?: return
    var writing by remember { mutableStateOf<Writing?>(null) }; var describing by remember { mutableStateOf(false) }; var dates by remember { mutableStateOf<Pair<Boolean, LogRead?>>(false to null) }
    Column(Modifier.fillMaxWidth().padding(vertical = 8.dp), Arrangement.spacedBy(14.dp)) {
        LogCard("Your rating", { if (b.state != ReadingStatus.READING && b.state != ReadingStatus.AGAIN) FilterChip(b.next, { log.change(mapOf("next" to JsonPrimitive(!b.next))) }, { Text("Up next") }, leadingIcon = { Icon(if (b.next) Icons.Filled.Check else Icons.Filled.Add, null, Modifier.size(18.dp)) }) }) {
            Row(verticalAlignment = Alignment.CenterVertically) { Stars(b.rating ?: 0.0, 40.dp) { log.change(mapOf("rating" to JsonPrimitive(it))) }; b.rating?.let { Text("  ${number(it)}", color = Muted) } }
            @Composable fun words(title: String, note: String, text: String?, ask: String, key: String) = Column(Modifier.fillMaxWidth().clickable(onClickLabel = "Write") { writing = Writing(title, note, text ?: "") { t, _, _ -> log.change(key, t.ifEmpty { null }) } }.padding(vertical = 4.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) { Text(title, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium); Text(note, color = Muted, style = MaterialTheme.typography.bodySmall) }
                if (text != null) Text(text) else Text(ask, color = MaterialTheme.colorScheme.primary)
            }
            words("Review", "Others on your server can read it", b.review, "Write a review", "review")
            words("Private notes", "Only you see these", b.notes, "Write a note", "notes")
            HorizontalDivider()
            val feel = b.moods.map(::cap) + listOfNotNull(b.pace?.let { "${cap(it)} pace" }, b.driven?.let { mapOf("plot" to "Plot driven", "mix" to "Plot and characters", "character" to "Character driven")[it] ?: it })
            if (feel.isNotEmpty()) Text(feel.joinToString(" · "))
            if (b.warnings.isNotEmpty()) Text("Content warnings: " + b.warnings.entries.sortedBy { it.key }.joinToString(", ") { "${it.key} (${it.value})" }, color = Muted, style = MaterialTheme.typography.bodyMedium)
            TextButton({ describing = true }, enabled = log.options != null, contentPadding = PaddingValues(0.dp)) { Text(if (b.described) "Change mood, pace and warnings" else "Add mood, pace and warnings") }
        }
        val times = b.reads.count { it.outcome == "finished" }
        LogCard((if (b.media.isAudio) "Times listened" else "Times read") + if (times > 0) " · $times" else "", { TextButton({ dates = true to null }) { Text("Add") } }) {
            if (b.reads.isEmpty()) Text("Read it before? Add when, and it counts in that year.", color = Muted, style = MaterialTheme.typography.bodyMedium)
            b.reads.forEach { r -> Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Change the dates") { dates = true to r }.padding(vertical = 6.dp), Arrangement.spacedBy(8.dp)) { Text(r.label, fontWeight = FontWeight.SemiBold); Text(r.dates, Modifier.weight(1f), color = Muted); Icon(Icons.Outlined.Edit, null, Modifier.size(18.dp), Muted) } }
        }
        LogCard("Journal", { TextButton({ writing = Writing("Journal", "Only you see this", "", b.itemId == null) { t, page, percent ->
            val body = buildMap<String, JsonElement> { if (t.isNotEmpty()) put("note", JsonPrimitive(t)); page?.let { put("page", JsonPrimitive(it)) }; percent?.let { put("percent", JsonPrimitive(it)) } }
            if (body.isNotEmpty()) log.withId { c, id -> c.writeJournal(id, body) } } }) { Text(if (b.itemId == null) "Update" else "Write") } }) {
            if (b.journal.isEmpty()) Text(if (b.itemId == null) "Say how far you are, or write down a thought." else "Write down a thought, a quote or a guess at the ending.", color = Muted, style = MaterialTheme.typography.bodyMedium)
            b.journal.forEach { e -> key(e.id) { var menu by remember { mutableStateOf(false) }; Column {
                Row(verticalAlignment = Alignment.CenterVertically) { Text(listOfNotNull(parseDate(e.at)?.let(::day), e.page?.let { "page $it" }, e.percent?.let { "${Math.round(it)}%" }).joinToString(" · "), Modifier.weight(1f), color = Muted, style = MaterialTheme.typography.bodySmall)
                    Box { IconButton({ menu = true }) { Icon(Icons.Filled.MoreHoriz, "Options") }; DropdownMenu(menu, { menu = false }) {
                        DropdownMenuItem({ Text("Edit") }, { menu = false; writing = Writing("Journal", "Only you see this", e.note ?: "") { t, _, _ -> log.withId { c, id -> c.rewriteJournal(id, e.id, t) } } })
                        DropdownMenuItem({ Text("Delete", color = MaterialTheme.colorScheme.error) }, { menu = false; log.withId { c, id -> c.removeJournal(id, e.id) } }) } } }
                e.note?.let { Text(it) }
            } } }
        }
    }
    writing?.let { w -> WriteDialog(w, b) { writing = null } }
    if (dates.first) ReadDialog(dates.second, log) { dates = false to null }
    if (describing) DescribeSheet(log) { describing = false }
    log.problem?.let { AlertDialog({ log.problem = null }, { TextButton({ log.problem = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

@Composable private fun WriteDialog(w: Writing, b: LogBook, close: () -> Unit) {
    var text by rememberSaveable { mutableStateOf(w.text) }; var place by rememberSaveable { mutableStateOf("") }; var percent by rememberSaveable { mutableStateOf(b.pageCount == null && b.media.isAudio) }
    val n = place.replace(',', '.').toDoubleOrNull(); val wrong = place.isNotEmpty() && (n == null || n < 0 || n > if (percent) 100 else 100_000)
    AlertDialog(close, { TextButton({ w.save(text.trim(), if (percent) null else n?.toInt(), if (percent) n else null); close() }, enabled = !wrong) { Text("Save") } }, dismissButton = { TextButton(close) { Text("Cancel") } }, title = { Text(w.title) }, text = {
        Column(Modifier.verticalScroll(rememberScrollState()), Arrangement.spacedBy(10.dp)) {
            if (w.place) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { FilterChip(!percent, { percent = false }, { Text("Page") }); FilterChip(percent, { percent = true }, { Text("Percent") }) }
                OutlinedTextField(place, { place = it }, Modifier.fillMaxWidth(), label = { Text(if (percent) "How far, in percent" else b.pageCount?.let { "Page, of $it" } ?: "Page") }, singleLine = true, isError = wrong, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
            }
            OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth(), label = { Text(if (w.place) "A thought, if you like" else w.title) }, supportingText = { Text(w.note) }, minLines = 4)
        }
    })
}

@Composable private fun ReadDialog(read: LogRead?, log: LogState, close: () -> Unit) {
    var start by remember { mutableStateOf(read?.startedOn?.let(LogDay::date)) }; var end by remember { mutableStateOf(if (read == null) LocalDate.now() else read.endedOn?.let(LogDay::date)) }
    var outcome by remember { mutableStateOf(if (read?.outcome == "abandoned") "abandoned" else "finished") }; var picking by remember { mutableStateOf<String?>(null) }
    val going = read?.outcome == "reading"; val wrong = start != null && end != null && start!! > end!!
    fun value(d: LocalDate?) = JsonPrimitive(d?.toString())
    fun save() {
        val body = buildMap<String, JsonElement> { put("started_on", value(start)); if (!going) { put("ended_on", value(end)); put("outcome", JsonPrimitive(outcome)) } }
        log.withId { c, id -> if (read != null) c.changeRead(id, read.id, body) else c.addRead(id, body) }; close()
    }
    @Composable fun line(name: String, d: LocalDate?, key: String, clear: () -> Unit) = Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(name, Modifier.weight(1f)); TextButton({ picking = key }) { Text(d?.let { LogDay.show(it.toString()) } ?: "Add a date") }; if (d != null) IconButton(clear) { Icon(Icons.Filled.Close, "Clear the date") }
    }
    AlertDialog(close, { TextButton(::save, enabled = !wrong) { Text("Save") } }, dismissButton = { Row { if (read != null) TextButton({ log.withId { c, id -> c.removeRead(id, read.id) }; close() }) { Text("Remove", color = MaterialTheme.colorScheme.error) }; TextButton(close) { Text("Cancel") } } },
        title = { Text(if (read == null) "Add a time you read it" else "Change the dates") }, text = { Column {
            line("Started", start, "start") { start = null }
            if (!going) {
                line(if (outcome == "finished") "Finished" else "Stopped", end, "end") { end = null }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { FilterChip(outcome == "finished", { outcome = "finished" }, { Text("Finished it") }); FilterChip(outcome == "abandoned", { outcome = "abandoned" }, { Text("Stopped partway") }) }
            }
            Text(if (wrong) "It can't be finished before it was started." else "Leave a date off if you don't remember it.", color = if (wrong) MaterialTheme.colorScheme.error else Muted, style = MaterialTheme.typography.bodySmall)
        } })
    picking?.let { which ->
        val today = LogDay.millis(LocalDate.now())
        val state = rememberDatePickerState(LogDay.millis((if (which == "start") start else end) ?: LocalDate.now()), selectableDates = object : SelectableDates { override fun isSelectableDate(utcTimeMillis: Long) = utcTimeMillis <= today })
        DatePickerDialog({ picking = null }, { TextButton({ state.selectedDateMillis?.let(LogDay::of)?.let { if (which == "start") start = it else end = it }; picking = null }) { Text("OK") } }, dismissButton = { TextButton({ picking = null }) { Text("Cancel") } }) { DatePicker(state) }
    }
}

/** Moods, pace, what drives it, its characters, and what to be warned about. */
@Composable private fun DescribeSheet(log: LogState, close: () -> Unit) {
    val b = log.book ?: return; val o = log.options ?: return; var adding by remember { mutableStateOf(false) }; var level by remember { mutableStateOf<String?>(null) }
    fun words(m: Map<String, String>) = JsonObject(m.mapValues { JsonPrimitive(it.value) })
    @Composable fun title(t: String) = Text(t, Modifier.padding(top = 12.dp).semantics { heading() }, style = MaterialTheme.typography.titleSmall)
    @Composable fun one(name: String, values: List<String>, now: String?, names: Map<String, String> = emptyMap(), set: (String?) -> Unit) {
        title(name); FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { values.forEach { v -> FilterChip(now == v, { set(if (now == v) null else v) }, { Text(names[v] ?: cap(v)) }) } }
    }
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(20.dp, 0.dp, 20.dp, 32.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) { Text("Mood, pace and warnings", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge); TextButton(close) { Text("Done") } }
            title("Mood")
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { o.moods.forEach { m -> val on = m in b.moods; FilterChip(on, { log.change(mapOf("moods" to JsonArray((if (on) b.moods - m else b.moods + m).map(::JsonPrimitive)))) }, { Text(cap(m)) }) } }
            one("Pace", o.paces, b.pace) { log.change("pace", it) }
            one("Driven by", o.driven, b.driven, mapOf("plot" to "The plot", "mix" to "A mix", "character" to "The characters")) { log.change("driven", it) }
            o.traits.forEach { t -> one(t.label, o.answers, b.traits[t.key], mapOf("complicated" to "It's complicated")) { a -> log.change(mapOf("traits" to words(if (a == null) b.traits - t.key else b.traits + (t.key to a)))) } }
            title("Content warnings")
            b.warnings.entries.sortedBy { it.key }.forEach { (k, v) -> Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { Text(k, Modifier.weight(1f)); Text(cap(v), color = Muted); IconButton({ log.change(mapOf("warnings" to words(b.warnings - k))) }) { Icon(Icons.Filled.Close, "Remove $k") } } }
            TextButton({ adding = true }, contentPadding = PaddingValues(0.dp)) { Text("Add a warning") }
        }
    }
    if (adding) AlertDialog({ adding = false; level = null }, { TextButton({ adding = false; level = null }) { Text("Cancel") } }, title = { Text(level ?: "Add a warning") }, text = {
        val name = level
        if (name == null) LazyColumn { items(o.warnings.filter { it !in b.warnings }) { w -> Text(w, Modifier.fillMaxWidth().clickable { level = w }.padding(vertical = 12.dp)) } }
        else Column { Text("How much of it is there?", color = Muted); o.warningLevels.forEach { l -> Text(cap(l), Modifier.fillMaxWidth().clickable { log.change(mapOf("warnings" to words(b.warnings + (name to l)))); adding = false; level = null }.padding(vertical = 12.dp)) } }
    })
}

// MARK: My books

private val shelves = listOf("reading" to "Reading", "next" to "Up next", "want" to "Want to read", "finished" to "Finished", "stopped" to "Stopped", "all" to "All")
private val bare = mapOf("reading" to "You're not in the middle of anything.", "next" to "Nothing lined up. Add a book to Up next on its page.", "want" to "Nothing on your list yet.",
    "finished" to "Nothing finished yet. You can bring in your history from Goodreads, StoryGraph or Hardcover on Trove's website.", "stopped" to "Nothing on hold or abandoned.", "all" to "Your reading log is empty.")

@Composable fun MyBooksScreen() {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); val prefs = LocalContext.current.getSharedPreferences("trove", 0)
    var shelf by rememberSaveable { mutableStateOf(prefs.getString("logShelf", "reading")!!) }; var q by rememberSaveable { mutableStateOf("") }
    var list by remember { mutableStateOf<List<LogBook>?>(null) }; var page by remember { mutableStateOf<LogPage?>(null) }; var problem by remember { mutableStateOf<String?>(null) }; var busy by remember { mutableStateOf(false) }
    var goals by remember { mutableStateOf<LogGoals?>(null) }; var adding by rememberSaveable { mutableStateOf(false) }; var aiming by remember { mutableStateOf(false) }; var failed by remember { mutableStateOf<String?>(null) }; var turn by remember { mutableIntStateOf(0) }
    val sort = if (shelf == "finished") "finished" else null
    fun open(b: LogBook) = nav.go(b.itemId?.let { Screen.Detail(it) } ?: Screen.LogBook(b.id!!))
    LaunchedEffect(shelf, q, turn) {
        if (q.isNotEmpty()) delay(300)
        try { val c = session.client!!; val p = c.myBooks(shelf, q.trim(), sort); page = p; list = p.items; problem = null; goals = c.goals() } catch (e: TroveError) { problem = e.message }
    }
    fun more() { val have = list ?: return; if (busy || have.size >= (page?.total ?: 0)) return; busy = true; val s = shelf; val t = q
        scope.launch { try { val p = session.client!!.myBooks(s, t.trim(), sort, have.size); if (s == shelf && t == q && list === have) { val ids = have.map { it.key }.toSet(); list = have + p.items.filter { it.key !in ids } } } catch (e: TroveError) { failed = e.message } finally { busy = false } } }
    fun move(from: Int, to: Int) { val l = list!!.toMutableList(); l.add(to, l.removeAt(from)); list = l; scope.launch { try { session.client!!.orderNext(l.mapNotNull { it.id }) } catch (e: TroveError) { failed = e.message; turn++ } } }
    Page("My books", { IconButton({ adding = true }) { Icon(Icons.Filled.Add, "Add a book") } }) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
            goals?.let { g -> item(key = "goals") { Box(Modifier.padding(16.dp, 4.dp)) { LogCard("${g.year} goals", { TextButton({ aiming = true }) { Text(if (g.each.all { it.second.target == 0 }) "Set a goal" else "Change") } }) {
                g.each.filter { it.second.target > 0 }.forEach { (name, one) -> Text("${number(one.done)} of ${one.target} $name", style = MaterialTheme.typography.bodyMedium); LinearProgressIndicator({ (one.done / one.target).toFloat().coerceIn(0f, 1f) }, Modifier.fillMaxWidth(), drawStopIndicator = {}) }
            } } } }
            item(key = "lists") { Column(Modifier.padding(horizontal = 16.dp)) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { shelves.forEach { (k, t) -> FilterChip(shelf == k, { if (shelf != k) { shelf = k; prefs.edit().putString("logShelf", k).apply(); list = null; page = null } }, { Text(t + (page?.counts?.get(k)?.takeIf { it > 0 }?.let { " $it" } ?: "")) }) } }
                OutlinedTextField(q, { q = it }, Modifier.fillMaxWidth().padding(vertical = 6.dp), placeholder = { Text("Find in this list") }, leadingIcon = { Icon(Icons.Filled.Search, null) }, trailingIcon = { if (q.isNotEmpty()) IconButton({ q = "" }) { Icon(Icons.Filled.Close, "Clear") } }, singleLine = true)
            } }
            val l = list ?: emptyList(); val ordering = shelf == "next" && q.isEmpty()
            itemsIndexed(l, key = { _, b -> b.key }) { i, b -> LogRow(b, { open(b) }, if (!ordering) null else ({ Column {
                IconButton({ move(i, i - 1) }, Modifier.size(36.dp), enabled = i > 0) { Icon(Icons.Filled.KeyboardArrowUp, "Move ${b.title} up") }
                IconButton({ move(i, i + 1) }, Modifier.size(36.dp), enabled = i < l.lastIndex) { Icon(Icons.Filled.KeyboardArrowDown, "Move ${b.title} down") } } })) }
            if (l.isNotEmpty() && l.size < (page?.total ?: 0)) item(key = "more") { LaunchedEffect(l.size) { more() } }
            if (list?.isEmpty() == true) item { Empty(if (q.isEmpty()) bare[shelf] ?: "" else "Nothing matches") }
            if (list == null) item { if (problem == null) Box(Modifier.fillMaxWidth().padding(40.dp), Alignment.Center) { CircularProgressIndicator() } else Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) { Empty("That didn't load", problem!!); OutlinedButton({ turn++ }) { Text("Try again") } } }
        }
    }
    if (adding) AddBook({ adding = false }) { adding = false; open(it) }
    if (aiming) goals?.let { g -> GoalDialog(g, { aiming = false }) { goals = it } }
    failed?.let { AlertDialog({ failed = null }, { TextButton({ failed = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

@Composable private fun LogRow(b: LogBook, tap: () -> Unit, end: (@Composable () -> Unit)?) = ListItem({ Text(b.title, maxLines = 2, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.SemiBold) }, Modifier.clickable(onClick = tap),
    leadingContent = { Cover(session.client?.logCover(b.cover, 200), b.title, 2f / 3f, Modifier.width(48.dp), 5.dp) }, trailingContent = end,
    supportingContent = { Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(listOfNotNull(b.authors.joinToString(", ").ifEmpty { null }, b.formatLabel.takeIf { b.itemId == null }).joinToString(" · "), maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(b.state.label(b.media) + (b.finishedOn?.takeIf { b.state == ReadingStatus.FINISHED || b.state == ReadingStatus.SKIMMED }?.let { " ${LogDay.show(it)}" } ?: "") + if (b.going) " · ${b.percent.toInt()}%" else "", style = MaterialTheme.typography.bodySmall)
        if (b.going) LinearProgressIndicator({ (b.percent / 100).toFloat() }, Modifier.width(160.dp), drawStopIndicator = {})
        b.rating?.let { Stars(it, 16.dp) }
    } })

@Composable private fun GoalDialog(g: LogGoals, close: () -> Unit, done: (LogGoals) -> Unit) {
    val scope = rememberCoroutineScope(); val values = remember { mutableStateMapOf<String, String>().apply { g.each.forEach { (k, v) -> put(k, if (v.target > 0) "${v.target}" else "") } } }; var problem by remember { mutableStateOf<String?>(null) }
    AlertDialog(close, { TextButton({ scope.launch { try { done(session.client!!.goals(values.mapValues { it.value.toIntOrNull() ?: 0 })); close() } catch (e: TroveError) { problem = e.message } } }) { Text("Save") } }, dismissButton = { TextButton(close) { Text("Cancel") } }, title = { Text("${g.year} goals") }, text = { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf("books" to "Books and audiobooks", "pages" to "Pages in finished books", "hours" to "Hours in Trove").forEach { (k, t) -> OutlinedTextField(values[k] ?: "", { v -> values[k] = v.filter(Char::isDigit).take(7) }, Modifier.fillMaxWidth(), label = { Text(t) }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)) }
        Text(problem ?: "Leave one empty for no goal.", color = if (problem == null) Muted else MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
    } })
}

/** A book you're reading anywhere: on paper, from the library, on another reader. */
@Composable private fun AddBook(close: () -> Unit, added: (LogBook) -> Unit) {
    val scope = rememberCoroutineScope(); var q by rememberSaveable { mutableStateOf("") }; var format by rememberSaveable { mutableStateOf("paper") }; var status by rememberSaveable { mutableStateOf("want_to_read") }
    var found by remember { mutableStateOf<LogSearch?>(null) }; var busy by remember { mutableStateOf(false) }; var problem by remember { mutableStateOf<String?>(null) }; var author by rememberSaveable { mutableStateOf("") }; var pages by rememberSaveable { mutableStateOf("") }
    val keys = LocalSoftwareKeyboardController.current
    fun run(work: suspend (TroveClient) -> Unit) { if (busy) return; busy = true; problem = null; scope.launch { try { work(session.client!!) } catch (e: TroveError) { problem = e.message } finally { busy = false } } }
    fun look() { val t = q.trim(); if (t.length >= 2) { keys?.hide(); run { found = it.searchLog(t, format == "audiobook") } } }
    @Composable fun row(title: String, authors: List<String>, extra: String?, cover: String?, pick: suspend (TroveClient) -> LogBook) = ListItem({ Text(title, maxLines = 2) }, Modifier.clickable(enabled = !busy, onClickLabel = "Add to your books") { run { added(pick(it)) } }, colors = ListItemDefaults.colors(MaterialTheme.colorScheme.surfaceContainerLow),
        supportingContent = { Text(listOfNotNull(authors.joinToString(", ").ifEmpty { null }, extra?.ifEmpty { null }).joinToString(" · "), maxLines = 2) }, leadingContent = { Cover(session.client?.logCover(cover, 200), title, 2f / 3f, Modifier.width(40.dp), 4.dp) }, trailingContent = { Icon(Icons.Filled.AddCircleOutline, null, tint = Ruby) })
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) { LazyColumn(Modifier.fillMaxWidth().fillMaxHeight(.95f).imePadding()) {
        item { Column(Modifier.padding(horizontal = 20.dp), Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) { Text("Add a book", Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleLarge); TextButton(close) { Text("Cancel") } }
            OutlinedTextField(q, { q = it }, Modifier.fillMaxWidth(), placeholder = { Text("Title, author or ISBN") }, singleLine = true, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), keyboardActions = KeyboardActions(onSearch = { look() }), trailingIcon = { if (busy) CircularProgressIndicator(Modifier.size(22.dp)) else IconButton({ look() }) { Icon(Icons.Filled.Search, "Search") } })
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { listOf("paper" to "Paper", "ebook" to "Ebook", "audiobook" to "Audiobook").forEach { (k, t) -> FilterChip(format == k, { format = k }, { Text(t) }) } }
            Text("Add it as", color = Muted, style = MaterialTheme.typography.bodySmall)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) { listOf(ReadingStatus.WANT, ReadingStatus.READING, ReadingStatus.FINISHED, ReadingStatus.ABANDONED).forEach { s -> FilterChip(status == s.key, { status = s.key }, { Text(s.label(MediaType.BOOK)) }) } }
            problem?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        } }
        found?.let { f ->
            fun title(t: String) = item { Text(t, Modifier.padding(20.dp, 14.dp, 20.dp, 4.dp).semantics { heading() }, style = MaterialTheme.typography.titleSmall) }
            if (f.library.isNotEmpty()) { title("In your libraries"); items(f.library) { b -> row(b.title, b.authors, if (b.mediaType.isAudio) "Audiobook" else "Ebook", b.cover) { it.addToLog(b.itemId, status) } } }
            if (f.matches.isNotEmpty()) { title("Everywhere else"); items(f.matches) { b -> row(b.title, b.authors, listOfNotNull(b.publishedYear, b.pageCount?.let { "$it pages" }).joinToString(" · "), b.coverUrl) { it.addToLog(b, format, status) } } }
            title("Not there? Add it yourself")
            item { Column(Modifier.padding(20.dp, 0.dp, 20.dp, 32.dp), Arrangement.spacedBy(8.dp)) {
                f.problem?.let { Text(it, color = Muted, style = MaterialTheme.typography.bodySmall) }
                OutlinedTextField(author, { author = it }, Modifier.fillMaxWidth(), label = { Text("Author") }, singleLine = true)
                OutlinedTextField(pages, { v -> pages = v.filter(Char::isDigit).take(6) }, Modifier.fillMaxWidth(), label = { Text("Pages") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                Button({ run { added(it.addToLog(LogSearch.Match(q.trim(), author.split(',').map(String::trim).filter(String::isNotEmpty), pageCount = pages.toIntOrNull()), format, status)) } }, enabled = !busy && q.isNotBlank()) { Text("Add “${q.trim()}”") }
            } }
        }
    } }
}

/** The page of a book Trove doesn't have. */
@Composable fun LogBookScreen(id: Int) {
    val nav = LocalNav.current; val scope = rememberCoroutineScope(); val log = remember(id) { LogState(scope, id = id) }; var menu by remember { mutableStateOf(false) }; var removing by remember { mutableStateOf(false) }
    val (_, problem, again) = load(id) { log.open() }; val b = log.book
    Page(b?.title ?: "", { Box { IconButton({ menu = true }) { Icon(Icons.Filled.MoreVert, "Options") }; DropdownMenu(menu, { menu = false }) { DropdownMenuItem({ Text("Remove from my books", color = MaterialTheme.colorScheme.error) }, { menu = false; removing = true }) } } }) {
        if (b != null) Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), horizontalAlignment = Alignment.CenterHorizontally) { Column(Modifier.widthIn(max = 760.dp).fillMaxWidth().padding(16.dp), Arrangement.spacedBy(10.dp)) {
            Cover(session.client?.logCover(b.cover, 600), b.title, 2f / 3f, Modifier.width(190.dp).align(Alignment.CenterHorizontally), 14.dp)
            Text(b.title, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            if (b.authors.isNotEmpty()) Text("by " + b.authors.joinToString(", "), color = Muted)
            b.seriesName?.let { Text(it + (b.seriesIndex?.let { n -> " · ${number(n)}" } ?: ""), color = Muted) }
            Text(listOfNotNull(b.formatLabel, b.publishedYear?.toString(), b.pageCount?.let { "$it pages" }, "Not in your library".takeIf { b.itemId == null }).joinToString(" · "), color = Muted, style = MaterialTheme.typography.bodyMedium)
            if (b.going) Row(verticalAlignment = Alignment.CenterVertically) { LinearProgressIndicator({ (b.percent / 100).toFloat() }, Modifier.width(180.dp), drawStopIndicator = {}); Text("  " + (b.page?.let { "Page $it · " } ?: "") + "${b.percent.toInt()}%", color = Muted) }
            StatusMenu(ReadProgress(b.status, b.percent), b.media) { log.change("status", it.key) }
            b.inLibrary.forEach { c -> OutlinedButton({ log.withId { t, n -> t.linkLog(n, c.itemId) } }) { Icon(Icons.Filled.Link, null); Spacer(Modifier.width(8.dp)); Text("Use the ${if (c.mediaType.isAudio) "audiobook" else "ebook"} in your library") } }
            b.itemId?.let { i -> TextButton({ nav.go(Screen.Detail(i)) }, contentPadding = PaddingValues(0.dp)) { Text("Open it in your library") } }
            LogCards(log)
        } }
        Waiting(b, problem, again)
    }
    if (removing) ConfirmDelete("Remove “${b?.title}”?", "Its dates, rating, review and journal go too, and can't be brought back.", { removing = false }, "Remove") { scope.launch { try { session.client!!.removeLog(id); nav.back() } catch (e: TroveError) { log.problem = e.message } } }
}
