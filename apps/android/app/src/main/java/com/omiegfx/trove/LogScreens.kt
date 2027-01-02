@file:kotlin.OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
package com.omiegfx.trove

import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.unit.sp
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.draw.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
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
        if (part > 0) Icon(Icons.Filled.Star, null, Modifier.fillMaxSize().clipToBounds().drawWithContent { clipRect(right = this.size.width * part) { this@drawWithContent.drawContent() } }, Gold)
    } }
}

private val Gold = Color(0xFFF5A93B)
private val round = RoundedCornerShape(50)

/** What each mood looks like, the same as on the website. */
private val moodLooks = mapOf("adventurous" to ("🧭" to 0xFFF59E0B), "challenging" to ("🧗" to 0xFFF97316), "dark" to ("🕯️" to 0xFF6366F1), "emotional" to ("💗" to 0xFFEC4899), "funny" to ("😄" to 0xFFEAB308),
    "hopeful" to ("🌱" to 0xFF22C55E), "informative" to ("💡" to 0xFF0EA5E9), "inspiring" to ("✨" to 0xFFA855F7), "lighthearted" to ("🎈" to 0xFFFB7185), "mysterious" to ("🔍" to 0xFF8B5CF6),
    "reflective" to ("🌊" to 0xFF06B6D4), "relaxing" to ("🍃" to 0xFF14B8A6), "sad" to ("🌧️" to 0xFF3B82F6), "tense" to ("⚡" to 0xFFEF4444))

@Composable private fun Pill(color: Color = MaterialTheme.colorScheme.surfaceContainerHighest, line: Color? = null, modifier: Modifier = Modifier, body: @Composable RowScope.() -> Unit) =
    Row(modifier.clip(round).background(color).then(if (line == null) Modifier else Modifier.border(1.5.dp, line, round)).padding(13.dp, 8.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) { ProvideTextStyle(MaterialTheme.typography.bodyMedium) { body() } }

/** A mood in its own colour once it's picked. */
@Composable private fun MoodPill(m: String, on: Boolean = true, modifier: Modifier = Modifier) {
    val look = moodLooks[m]; val tint = look?.let { Color(it.second) } ?: Ruby
    Pill(if (on) tint.copy(.2f) else MaterialTheme.colorScheme.surfaceContainerHighest, tint.takeIf { on }, modifier) { look?.let { Text(it.first, Modifier.clearAndSetSemantics {}) }; Text(cap(m), fontWeight = FontWeight.Medium) }
}

/** A few answers side by side. The same one again takes it back. */
@Composable private fun Answers(name: String, values: List<String>, now: String?, names: Map<String, String> = emptyMap(), set: (String?) -> Unit) = Column(Modifier.padding(top = 18.dp), Arrangement.spacedBy(8.dp)) {
    Text(name, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleSmall)
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(MaterialTheme.colorScheme.surfaceContainerHighest).padding(3.dp), Arrangement.spacedBy(3.dp)) { values.forEach { v -> val on = v == now
        Box(Modifier.weight(1f).heightIn(min = 42.dp).clip(RoundedCornerShape(11.dp)).background(if (on) MaterialTheme.colorScheme.primary else Color.Transparent).selectable(on, role = Role.RadioButton) { set(if (on) null else v) }.padding(4.dp), Alignment.Center) {
            Text(names[v] ?: cap(v), color = if (on) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurface, style = MaterialTheme.typography.bodyMedium, fontWeight = if (on) FontWeight.SemiBold else FontWeight.Normal, textAlign = TextAlign.Center) } } }
}

/** One stop on a line going down: a time you read it, or a journal entry. */
@Composable private fun Stop(tint: Color, last: Boolean, body: @Composable () -> Unit) {
    val line = MaterialTheme.colorScheme.outlineVariant
    Box(Modifier.fillMaxWidth().drawBehind {
        val x = 9.dp.toPx(); val y = 12.dp.toPx()
        if (!last) drawLine(line, Offset(x, y), Offset(x, this.size.height + y), 2.dp.toPx())
        drawCircle(tint.copy(.22f), 9.dp.toPx(), Offset(x, y)); drawCircle(tint, 5.dp.toPx(), Offset(x, y))
    }.padding(start = 28.dp, bottom = if (last) 0.dp else 16.dp)) { body() }
}

/** A cover's colours, blurred, fading out downwards if asked. Before Android 12 nothing can be blurred, so there's only a tint. */
@Composable private fun Glow(model: Any?, title: String, modifier: Modifier, fade: Boolean = false) {
    val shape = modifier.clearAndSetSemantics {}.graphicsLayer { alpha = .38f; compositingStrategy = CompositingStrategy.Offscreen }.drawWithContent { drawContent(); if (fade) drawRect(Brush.verticalGradient(listOf(Color.Black, Color.Transparent)), blendMode = BlendMode.DstIn) }
    if (android.os.Build.VERSION.SDK_INT >= 31) Box(shape.clipToBounds(), Alignment.Center) { Cover(model, title, 1f, Modifier.fillMaxWidth().scale(1.3f).blur(40.dp), 0.dp) } else Box(shape.background(Ruby.copy(.3f)))
}

@Composable private fun LogCard(title: String, icon: ImageVector? = null, action: @Composable () -> Unit = {}, body: @Composable ColumnScope.() -> Unit) =
    Surface(Modifier.fillMaxWidth(), RoundedCornerShape(24.dp), MaterialTheme.colorScheme.surfaceContainer) {
        Column(Modifier.padding(18.dp), Arrangement.spacedBy(14.dp)) {
            Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) { icon?.let { Icon(it, null, Modifier.size(20.dp), MaterialTheme.colorScheme.primary) }; Text(title, Modifier.weight(1f).semantics { heading() }, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold); action() }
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
        LogCard("Your rating", action = { if (b.state != ReadingStatus.READING && b.state != ReadingStatus.AGAIN) FilterChip(b.next, { log.change(mapOf("next" to JsonPrimitive(!b.next))) }, { Text("Up next") }, shape = round, leadingIcon = { Icon(if (b.next) Icons.Filled.Check else Icons.Filled.Add, null, Modifier.size(18.dp)) }) }) {
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(b.rating?.let(::number) ?: "–", Modifier.widthIn(min = 92.dp).clearAndSetSemantics {}, color = if (b.rating == null) MaterialTheme.colorScheme.outline else MaterialTheme.colorScheme.onSurface, style = MaterialTheme.typography.displayMedium, fontWeight = FontWeight.ExtraBold)
                Column(Modifier.weight(1f, false)) { Stars(b.rating ?: 0.0, 36.dp) { log.change(mapOf("rating" to JsonPrimitive(it))) }; if (b.rating == null) Text("Slide along the stars. Quarters count too.", color = Muted, style = MaterialTheme.typography.bodySmall) }
            }
            @Composable fun words(title: String, note: String, text: String?, ask: String, key: String, icon: ImageVector) = Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) { Icon(icon, null, Modifier.size(16.dp), MaterialTheme.colorScheme.primary); Text(title, fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium); Text(note, color = Muted, style = MaterialTheme.typography.bodySmall) }
                Text(text ?: ask, Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surface).clickable(onClickLabel = "Write") { writing = Writing(title, note, text ?: "") { t, _, _ -> log.change(key, t.ifEmpty { null }) } }.padding(14.dp), color = if (text == null) Muted else Color.Unspecified)
            }
            words("Review", "Others on your server can read it", b.review, "What did you think?", "review", Icons.Filled.FormatQuote)
            words("Private notes", "Only you see these", b.notes, "Anything you want to remember", "notes", Icons.Filled.Lock)
        }
        LogCard("How it felt", Icons.Filled.Favorite, { FilledTonalButton({ describing = true }, Modifier.semantics { contentDescription = if (b.described) "Change mood, pace and warnings" else "Add mood, pace and warnings" }, enabled = log.options != null) { Text(if (b.described) "Change" else "Add") } }) {
            if (!b.described) Text("Its moods, its pace, and anything readers should be warned about.", color = Muted, style = MaterialTheme.typography.bodyMedium)
            val facts = listOfNotNull(b.pace?.let { "${cap(it)} pace" }, b.driven?.let { mapOf("plot" to "Plot driven", "mix" to "Plot and characters", "character" to "Character driven")[it] ?: it })
            if (b.moods.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { b.moods.forEach { MoodPill(it) } }
            if (facts.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { facts.forEach { Pill { Text(it, fontWeight = FontWeight.Medium) } } }
            if (b.warnings.isNotEmpty()) { Text("Content warnings", style = MaterialTheme.typography.titleSmall)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { b.warnings.entries.sortedBy { it.key }.forEach { (k, v) -> val tint = warningTint(v)
                    Pill(tint.copy(.15f)) { Icon(Icons.Filled.Warning, null, Modifier.size(16.dp), tint); Text(k); Text(v, color = Muted) } } } }
        }
        val times = b.reads.count { it.outcome == "finished" }
        LogCard((if (b.media.isAudio) "Times listened" else "Times read") + if (times > 0) " · $times" else "", Icons.Filled.CalendarMonth, { FilledTonalButton({ dates = true to null }) { Text("Add") } }) {
            if (b.reads.isEmpty()) Text("Read it before? Add when, and it counts in that year.", color = Muted, style = MaterialTheme.typography.bodyMedium)
            else Column { b.reads.forEachIndexed { n, r -> Stop(when (r.outcome) { "finished" -> Color(0xFF22A861); "abandoned" -> Color.Gray; else -> Ruby }, n == b.reads.lastIndex) {
                Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Change the dates") { dates = true to r }, verticalAlignment = Alignment.CenterVertically) { Column(Modifier.weight(1f)) { Text(r.label, fontWeight = FontWeight.SemiBold); if (r.dates.isNotEmpty()) Text(r.dates, color = Muted, style = MaterialTheme.typography.bodyMedium) }; Icon(Icons.Outlined.Edit, null, Modifier.size(18.dp), Muted) } } } }
        }
        LogCard("Journal", Icons.Filled.AutoStories, { FilledTonalButton({ writing = Writing("Journal", "Only you see this", "", b.itemId == null) { t, page, percent ->
            val body = buildMap<String, JsonElement> { if (t.isNotEmpty()) put("note", JsonPrimitive(t)); page?.let { put("page", JsonPrimitive(it)) }; percent?.let { put("percent", JsonPrimitive(it)) } }
            if (body.isNotEmpty()) log.withId { c, id -> c.writeJournal(id, body) } } }) { Text(if (b.itemId == null) "Update" else "Write") } }) {
            if (b.journal.isEmpty()) Text(if (b.itemId == null) "Say how far you are, or write down a thought." else "Write down a thought, a quote or a guess at the ending.", color = Muted, style = MaterialTheme.typography.bodyMedium)
            else Column { b.journal.forEachIndexed { n, e -> key(e.id) { var menu by remember { mutableStateOf(false) }; Stop(Ruby, n == b.journal.lastIndex) { Column {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) { Text(parseDate(e.at)?.let(::day) ?: "", color = Muted, style = MaterialTheme.typography.bodySmall)
                    listOfNotNull(e.page?.let { "Page $it" }, e.percent?.let { "${Math.round(it)}%" }).forEach { Text(it, Modifier.clip(round).background(MaterialTheme.colorScheme.surfaceContainerHighest).padding(8.dp, 2.dp), style = MaterialTheme.typography.labelMedium) }
                    Spacer(Modifier.weight(1f))
                    Box { IconButton({ menu = true }, Modifier.size(32.dp)) { Icon(Icons.Filled.MoreHoriz, "Options") }; DropdownMenu(menu, { menu = false }) {
                        DropdownMenuItem({ Text("Edit") }, { menu = false; writing = Writing("Journal", "Only you see this", e.note ?: "") { t, _, _ -> log.withId { c, id -> c.rewriteJournal(id, e.id, t) } } })
                        DropdownMenuItem({ Text("Delete", color = MaterialTheme.colorScheme.error) }, { menu = false; log.withId { c, id -> c.removeJournal(id, e.id) } }) } } }
                e.note?.let { Text(it) }
            } } } } }
        }
    }
    writing?.let { w -> WriteDialog(w, b) { writing = null } }
    if (dates.first) ReadDialog(dates.second, log) { dates = false to null }
    if (describing) DescribeSheet(log) { describing = false }
    log.problem?.let { AlertDialog({ log.problem = null }, { TextButton({ log.problem = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

private fun warningTint(level: String) = if (level == "graphic") Color(0xFFE5484D) else Color(0xFFE8930C)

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
    ModalBottomSheet(close, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(20.dp, 0.dp, 20.dp, 32.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) { Text("How it felt", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold); TextButton(close) { Text("Done") } }
            title("Mood")
            FlowRow(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { o.moods.forEach { m -> val on = m in b.moods
                MoodPill(m, on, Modifier.clip(round).toggleable(on, role = Role.Checkbox) { log.change(mapOf("moods" to JsonArray((if (on) b.moods - m else b.moods + m).map(::JsonPrimitive)))) }) } }
            Answers("Pace", o.paces, b.pace) { log.change("pace", it) }
            Answers("Driven by", o.driven, b.driven, mapOf("plot" to "The plot", "mix" to "A mix", "character" to "Characters")) { log.change("driven", it) }
            o.traits.forEach { t -> Answers(t.label, o.answers, b.traits[t.key], mapOf("complicated" to "It's mixed")) { a -> log.change(mapOf("traits" to words(if (a == null) b.traits - t.key else b.traits + (t.key to a)))) } }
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
    val wide = LocalConfiguration.current.screenWidthDp; val across = (wide / 125).coerceIn(2, 8)
    Page("My books", { IconButton({ adding = true }) { Icon(Icons.Filled.Add, "Add a book") } }) {
        val at = rememberLazyListState()
        // The goals arrive after the books and would stay hidden above them.
        LaunchedEffect(goals != null) { if (at.firstVisibleItemIndex <= 1) at.scrollToItem(0) }
        LazyColumn(Modifier.fillMaxSize(), at, PaddingValues(bottom = 24.dp)) {
            goals?.let { g -> item(key = "goals") { Box(Modifier.padding(16.dp, 4.dp, 16.dp, 12.dp)) { LogCard("${g.year} goals", action = { TextButton({ aiming = true }) { Text(if (g.each.all { it.second.target == 0 }) "Set a goal" else "Change") } }) {
                val set = g.each.filter { it.second.target > 0 }
                if (set.isNotEmpty()) Row(Modifier.fillMaxWidth()) { set.forEach { (name, one) -> Ring(name, one, Modifier.weight(1f)) } }
            } } } }
            item(key = "shelves") { LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), state = rememberLazyListState(shelves.indexOfFirst { it.first == shelf }.coerceAtLeast(0))) { items(shelves) { (k, t) ->
                FilterChip(shelf == k, { if (shelf != k) { shelf = k; prefs.edit().putString("logShelf", k).apply(); list = null; page = null } }, { Text(t + (page?.counts?.get(k)?.takeIf { it > 0 }?.let { "  $it" } ?: ""), Modifier.padding(vertical = 8.dp), fontWeight = FontWeight.SemiBold) }, shape = round, border = null,
                    colors = FilterChipDefaults.filterChipColors(containerColor = MaterialTheme.colorScheme.surfaceContainerHigh, selectedContainerColor = MaterialTheme.colorScheme.primary, selectedLabelColor = MaterialTheme.colorScheme.onPrimary)) } } }
            item(key = "find") { Column(Modifier.padding(horizontal = 16.dp)) {
                OutlinedTextField(q, { q = it }, Modifier.fillMaxWidth().padding(vertical = 6.dp), placeholder = { Text("Find in this list") }, leadingIcon = { Icon(Icons.Filled.Search, null) }, trailingIcon = { if (q.isNotEmpty()) IconButton({ q = "" }) { Icon(Icons.Filled.Close, "Clear") } }, singleLine = true, shape = round)
            } }
            val l = list ?: emptyList(); val ordering = shelf == "next" && q.isEmpty()
            when {
                ordering -> itemsIndexed(l, key = { _, b -> b.key }) { i, b -> NextRow(i + 1, b, { open(b) }) {
                    IconButton({ move(i, i - 1) }, Modifier.size(38.dp), enabled = i > 0) { Icon(Icons.Filled.KeyboardArrowUp, "Move ${b.title} up") }
                    IconButton({ move(i, i + 1) }, Modifier.size(38.dp), enabled = i < l.lastIndex) { Icon(Icons.Filled.KeyboardArrowDown, "Move ${b.title} down") } } }
                shelf == "reading" -> items(l.chunked(if (wide >= 700) 2 else 1), key = { it[0].key }) { row -> Row(Modifier.padding(16.dp, 8.dp), Arrangement.spacedBy(16.dp)) { row.forEach { b -> NowCard(b, Modifier.weight(1f)) { open(b) } }; if (wide >= 700 && row.size == 1) Spacer(Modifier.weight(1f)) } }
                else -> byYear(l, shelf == "finished").forEach { (name, books) ->
                    if (name.isNotEmpty()) item(key = "y$name") { Text(name, Modifier.padding(16.dp, 14.dp, 16.dp, 4.dp).semantics { heading() }, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold) }
                    items(books.chunked(across), key = { it[0].key }) { row -> Row(Modifier.padding(16.dp, 9.dp), Arrangement.spacedBy(14.dp)) { row.forEach { b -> Tile(b, shelf == "all", Modifier.weight(1f)) { open(b) } }; repeat(across - row.size) { Spacer(Modifier.weight(1f)) } } }
                }
            }
            if (l.isNotEmpty() && l.size < (page?.total ?: 0)) item(key = "more") { LaunchedEffect(l.size) { more() } }
            if (list?.isEmpty() == true) item { Empty(if (q.isEmpty()) bare[shelf] ?: "" else "Nothing matches") }
            if (list == null) item { if (problem == null) Box(Modifier.fillMaxWidth().padding(40.dp), Alignment.Center) { CircularProgressIndicator() } else Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) { Empty("That didn't load", problem!!); OutlinedButton({ turn++ }) { Text("Try again") } } }
        }
    }
    if (adding) AddBook({ adding = false }) { adding = false; open(it) }
    if (aiming) goals?.let { g -> GoalDialog(g, { aiming = false }) { goals = it } }
    failed?.let { AlertDialog({ failed = null }, { TextButton({ failed = null }) { Text("OK") } }, title = { Text("That didn't work") }, text = { Text(it) }) }
}

private val LogBook.facts get() = listOfNotNull(authors.joinToString(", ").ifEmpty { null }, formatLabel.takeIf { itemId == null }).joinToString(" · ")
/** Finished books under the year each was finished; anything else in one piece. */
internal fun byYear(l: List<LogBook>, split: Boolean) = if (split) l.groupBy { it.finishedOn?.take(4) ?: "No date" }.toList() else if (l.isEmpty()) emptyList() else listOf("" to l)

/** One of this year's goals. */
@Composable private fun Ring(name: String, one: LogGoals.One, modifier: Modifier) = Column(modifier.semantics(mergeDescendants = true) {}, Arrangement.spacedBy(6.dp), Alignment.CenterHorizontally) {
    val part = (one.done / one.target).toFloat().coerceIn(0f, 1f); val back = MaterialTheme.colorScheme.surfaceContainerHighest; val tint = when (name) { "pages" -> Gold; "hours" -> Color(0xFF14B8A6); else -> Ruby }
    Box(Modifier.size(72.dp).drawBehind { val w = Stroke(8.dp.toPx(), cap = StrokeCap.Round); val inset = 4.dp.toPx(); val box = Size(this.size.width - 2 * inset, this.size.height - 2 * inset)
        drawArc(back, 0f, 360f, false, Offset(inset, inset), box, style = w); if (part > 0) drawArc(tint, -90f, 360 * part, false, Offset(inset, inset), box, style = w) }, Alignment.Center) { Text("${(part * 100).toInt()}%", Modifier.clearAndSetSemantics {}, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold) }
    Column(horizontalAlignment = Alignment.CenterHorizontally) { Text(number(one.done), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold); Text("of ${"%,d".format(one.target)} $name", color = Muted, style = MaterialTheme.typography.bodySmall) }
}

/** A book you're in the middle of, on its cover's own colours. */
@Composable private fun NowCard(b: LogBook, modifier: Modifier, tap: () -> Unit) = Box(modifier.clip(RoundedCornerShape(24.dp)).background(MaterialTheme.colorScheme.surfaceContainer).clickable(onClick = tap)) {
    val art = session.client?.logCover(b.cover, 400)
    Glow(art, b.title, Modifier.matchParentSize())
    Row(Modifier.padding(16.dp), Arrangement.spacedBy(18.dp)) {
        Cover(art, b.title, 2f / 3f, Modifier.width(104.dp).shadow(10.dp, RoundedCornerShape(10.dp)), 10.dp)
        Column(Modifier.weight(1f).heightIn(min = 156.dp)) {
            Text(b.state.label(b.media), color = Muted, style = MaterialTheme.typography.labelMedium)
            Text(b.title, maxLines = 3, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleLarge.copy(fontSize = 20.sp, lineHeight = 25.sp), fontWeight = FontWeight.Bold)
            Text(b.facts, color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
            Spacer(Modifier.weight(1f))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { Text("${Math.round(b.percent)}%", Modifier.alignByBaseline(), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.ExtraBold)
                b.page?.let { Text("Page $it" + (b.pageCount?.let { n -> " of $n" } ?: ""), Modifier.alignByBaseline(), color = Muted, style = MaterialTheme.typography.bodySmall) } }
            LinearProgressIndicator({ (b.percent / 100).toFloat() }, Modifier.fillMaxWidth().padding(top = 4.dp).height(7.dp), color = Ruby, trackColor = MaterialTheme.colorScheme.onSurface.copy(.15f), drawStopIndicator = {})
        }
    }
}

@Composable private fun Tile(b: LogBook, all: Boolean, modifier: Modifier, tap: () -> Unit) = Column(modifier.clickable(onClick = tap), Arrangement.spacedBy(2.dp)) {
    Box(Modifier.padding(bottom = 5.dp)) { Cover(session.client?.logCover(b.cover, 400), b.title, 2f / 3f, Modifier.fillMaxWidth().shadow(6.dp, RoundedCornerShape(10.dp)), 10.dp)
        if (b.going) LinearProgressIndicator({ (b.percent / 100).toFloat() }, Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(8.dp), color = Ruby, trackColor = Color.Black.copy(.55f), drawStopIndicator = {}) }
    Text(b.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
    Text(b.authors.joinToString(", "), color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
    b.rating?.let { Stars(it, 15.dp) }
    val done = b.state == ReadingStatus.FINISHED || b.state == ReadingStatus.SKIMMED
    (if (all || !done) b.state.label(b.media) else b.finishedOn?.let(LogDay::show))?.let { Text(it, color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall) }
}

@Composable private fun NextRow(place: Int, b: LogBook, tap: () -> Unit, end: @Composable () -> Unit) = Row(Modifier.padding(16.dp, 5.dp).fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(MaterialTheme.colorScheme.surfaceContainer).clickable(onClick = tap).padding(14.dp, 10.dp), Arrangement.spacedBy(14.dp), Alignment.CenterVertically) {
    Text("$place", Modifier.widthIn(min = 26.dp), color = if (place == 1) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.ExtraBold)
    Cover(session.client?.logCover(b.cover, 200), b.title, 2f / 3f, Modifier.width(54.dp), 7.dp)
    Column(Modifier.weight(1f)) { Text(b.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold); Text(b.facts, color = Muted, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium) }
    Column { end() }
}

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
        if (b != null) Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()), horizontalAlignment = Alignment.CenterHorizontally) { Box(Modifier.fillMaxWidth(), Alignment.TopCenter) { Glow(session.client?.logCover(b.cover, 200), b.title, Modifier.fillMaxWidth().height(380.dp), true); Column(Modifier.widthIn(max = 760.dp).fillMaxWidth().padding(16.dp), Arrangement.spacedBy(10.dp)) {
            Cover(session.client?.logCover(b.cover, 600), b.title, 2f / 3f, Modifier.width(190.dp).align(Alignment.CenterHorizontally).shadow(16.dp, RoundedCornerShape(14.dp)), 14.dp)
            Text(b.title, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            if (b.authors.isNotEmpty()) Text("by " + b.authors.joinToString(", "), color = Muted)
            b.seriesName?.let { Text(it + (b.seriesIndex?.let { n -> " · ${number(n)}" } ?: ""), color = Muted) }
            Text(listOfNotNull(b.formatLabel, b.publishedYear?.toString(), b.pageCount?.let { "$it pages" }, "Not in your library".takeIf { b.itemId == null }).joinToString(" · "), color = Muted, style = MaterialTheme.typography.bodyMedium)
            if (b.going) Row(verticalAlignment = Alignment.CenterVertically) { LinearProgressIndicator({ (b.percent / 100).toFloat() }, Modifier.width(180.dp), drawStopIndicator = {}); Text("  " + (b.page?.let { "Page $it · " } ?: "") + "${Math.round(b.percent)}%", color = Muted) }
            StatusMenu(ReadProgress(b.status, b.percent), b.media) { log.change("status", it.key) }
            b.inLibrary.forEach { c -> OutlinedButton({ log.withId { t, n -> t.linkLog(n, c.itemId) } }) { Icon(Icons.Filled.Link, null); Spacer(Modifier.width(8.dp)); Text("Use the ${if (c.mediaType.isAudio) "audiobook" else "ebook"} in your library") } }
            b.itemId?.let { i -> TextButton({ nav.go(Screen.Detail(i)) }, contentPadding = PaddingValues(0.dp)) { Text("Open it in your library") } }
            LogCards(log)
        } } }
        Waiting(b, problem, again)
    }
    if (removing) ConfirmDelete("Remove “${b?.title}”?", "Its dates, rating, review and journal go too, and can't be brought back.", { removing = false }, "Remove") { scope.launch { try { session.client!!.removeLog(id); nav.back() } catch (e: TroveError) { log.problem = e.message } } }
}
