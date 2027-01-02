package com.omiegfx.trove

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

/** What to change about a book. Only what's in it changes; JsonNull takes something back. */
typealias LogChange = Map<String, JsonElement>

/** A book in the reading log, whether Trove has it or not. Trove 0.46 and later. */
@Serializable data class LogBook(
    /** Null for a library book nothing has been said about yet. */
    val id: Int? = null,
    /** Null for a book Trove doesn't have. */
    val itemId: Int? = null,
    val format: String, val title: String, val authors: List<String> = emptyList(), val seriesName: String? = null, val seriesIndex: Double? = null,
    val publishedYear: Int? = null, val pageCount: Int? = null, /** Its path after /api/v1. */ val cover: String? = null,
    val status: String = "unread", val percent: Double = 0.0, val page: Int? = null, val rating: Double? = null, val review: String? = null, val notes: String? = null,
    val moods: List<String> = emptyList(), val pace: String? = null, val driven: String? = null, val traits: Map<String, String> = emptyMap(), val warnings: Map<String, String> = emptyMap(),
    val next: Boolean = false, /** Days, like "2026-05-04". */ val startedOn: String? = null, val finishedOn: String? = null,
    // Only on the book's own page.
    val reads: List<LogRead> = emptyList(), val journal: List<LogEntry> = emptyList(), val inLibrary: List<LogCopy> = emptyList(),
) {
    val key get() = id ?: -(itemId ?: 0)
    val media get() = if (format == "audiobook") MediaType.AUDIOBOOK else MediaType.BOOK
    val state get() = ReadingStatus.of(status)
    val going get() = state.group == "In progress" && percent > 0
    val formatLabel get() = mapOf("paper" to "Paper", "ebook" to "Ebook", "audiobook" to "Audiobook")[format] ?: format
    /** Anything said about how it felt or what's in it. */
    val described get() = moods.isNotEmpty() || pace != null || driven != null || traits.isNotEmpty() || warnings.isNotEmpty()

    /** How it looks once the server has taken this, to show while it does. */
    fun with(c: LogChange): LogBook {
        var b = this
        fun words(v: JsonElement) = (v as? JsonObject)?.mapValues { it.value.jsonPrimitive.content } ?: emptyMap()
        for ((k, v) in c) b = when (k) {
            "rating" -> b.copy(rating = v.jsonPrimitive.doubleOrNull)
            "moods" -> b.copy(moods = (v as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList())
            "pace" -> b.copy(pace = v.jsonPrimitive.contentOrNull)
            "driven" -> b.copy(driven = v.jsonPrimitive.contentOrNull)
            "traits" -> b.copy(traits = words(v))
            "warnings" -> b.copy(warnings = words(v))
            else -> b
        }
        return b
    }
}
/** One time through a book. */
@Serializable data class LogRead(val id: Int, val startedOn: String? = null, val endedOn: String? = null, val outcome: String) {
    val label get() = mapOf("reading" to "Reading now", "finished" to "Finished", "abandoned" to "Stopped")[outcome] ?: outcome
    val dates: String get() { val s = startedOn?.let(LogDay::show); val e = endedOn?.let(LogDay::show)
        return if (outcome == "reading") s?.let { "since $it" } ?: "" else if (s != null && e != null) (if (s == e) e else "$s to $e") else e ?: s?.let { "started $it" } ?: "No dates" }
}
@Serializable data class LogEntry(val id: Int, val at: String, val percent: Double? = null, val page: Int? = null, val note: String? = null)
@Serializable data class LogCopy(val itemId: Int, val title: String, val mediaType: MediaType)
@Serializable data class LogPage(val total: Int, val counts: Map<String, Int> = emptyMap(), val items: List<LogBook> = emptyList())
@Serializable data class LogOptions(val moods: List<String>, val paces: List<String>, val driven: List<String>, val traits: List<Trait>, val answers: List<String>, val warnings: List<String>, val warningLevels: List<String>) {
    @Serializable data class Trait(val key: String, val label: String)
}
@Serializable data class LogSearch(val library: List<Here> = emptyList(), val matches: List<Match> = emptyList(), val problem: String? = null) {
    @Serializable data class Here(val itemId: Int, val title: String, val authors: List<String> = emptyList(), val mediaType: MediaType, val cover: String? = null)
    @Serializable data class Match(val title: String, val authors: List<String> = emptyList(), val isbn13: String? = null, val pageCount: Int? = null, val durationSeconds: Double? = null, val publishedYear: Int? = null,
        val seriesName: String? = null, val seriesIndex: Double? = null, val genres: List<String>? = null, val coverUrl: String? = null)
}
@Serializable data class LogGoals(val year: Int, val books: One, val pages: One, val hours: One) {
    @Serializable data class One(val target: Int = 0, val done: Double = 0.0)
    val each get() = listOf("books" to books, "pages" to pages, "hours" to hours)
}

/** The server's days have no time and no zone: they're the day it was where you were. */
object LogDay {
    fun date(s: String): LocalDate? = runCatching { LocalDate.parse(s.take(10)) }.getOrNull()
    fun show(s: String): String = date(s)?.format(DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM)) ?: s
    /** A date picker counts in UTC midnights. */
    fun millis(d: LocalDate) = d.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli()
    fun of(millis: Long): LocalDate = Instant.ofEpochMilli(millis).atZone(ZoneOffset.UTC).toLocalDate()
}

/** One book's page of the reading log, and every change to it. A library book is found by its item, any other by its own number. */
class LogState(private val scope: CoroutineScope, private val item: Int? = null, private val id: Int? = null, private val saved: () -> Unit = {}) {
    var book by mutableStateOf<LogBook?>(null); private set
    var options by mutableStateOf<LogOptions?>(null); private set
    var problem by mutableStateOf<String?>(null)
    private val turn = Mutex()
    private var waiting = 0

    private suspend fun fetch(c: TroveClient) = if (item != null) c.itemLog(item) else c.logBook(id!!)
    suspend fun open() { val c = session.client ?: return; val b = fetch(c); if (waiting == 0) book = b; if (options == null) options = try { c.logOptions() } catch (e: TroveError) { null } }

    fun change(body: LogChange) {
        // Shown at once: the next tap builds on it.
        book = book?.with(body)
        run { c -> if (item != null) c.changeItemLog(item, body) else c.changeLog(id!!, body) }
    }
    fun change(key: String, value: String?) = change(mapOf(key to JsonPrimitive(value)))
    /** For what hangs off the log's own number: a library book gets one the first time. */
    fun withId(work: suspend (TroveClient, Int) -> LogBook) = run { c -> work(c, book?.id ?: c.changeItemLog(item!!, emptyMap()).id!!) }
    /** One at a time. Only the last answer is shown, so an earlier one can't undo what was tapped since. */
    private fun run(work: suspend (TroveClient) -> LogBook) {
        val c = session.client ?: return
        waiting++
        scope.launch {
            try {
                turn.withLock {
                    try { val b = work(c); if (waiting == 1 || book?.id == null) book = if (waiting == 1) b else book?.copy(id = b.id) }
                    catch (e: TroveError) { problem = e.message; if (waiting == 1) try { book = fetch(c) } catch (_: TroveError) {} }
                }
            } finally { waiting--; if (waiting == 0) saved() }
        }
    }
}

