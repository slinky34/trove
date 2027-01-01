package com.omiegfx.trove

import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNamingStrategy
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import kotlin.math.round

@OptIn(ExperimentalSerializationApi::class)
val TroveJson = Json { ignoreUnknownKeys = true; explicitNulls = false; coerceInputValues = true; encodeDefaults = true; namingStrategy = JsonNamingStrategy.SnakeCase }

@Serializable
enum class MediaType(val label: String) {
    @SerialName("book") BOOK("Books"), @SerialName("audiobook") AUDIOBOOK("Audiobooks"),
    @SerialName("comic") COMIC("Comics"), @SerialName("podcast") PODCAST("Podcasts");
    val isAudio get() = this == AUDIOBOOK || this == PODCAST
    val coverRatio get() = if (isAudio) 1f else 2f / 3f
}
enum class ReaderKind { AUDIO, COMIC, EPUB, PDF }

@Serializable data class User(val id: Int, val username: String, val displayName: String? = null, val isAdmin: Boolean = false,
    /** False when the admin turned personal libraries off for them. Trove 0.41 and later. */
    val ownLibraries: Boolean = true) {
    val name get() = displayName?.takeIf { it.isNotEmpty() } ?: username
}
@Serializable data class TokenPair(val accessToken: String, val refreshToken: String, val expiresIn: Long,
    /** They signed in with a password an admin set, and must choose their own. Trove 0.38 and later. */
    val mustChangePassword: Boolean = false)
@Serializable data class Library(val id: Int, val name: String, val mediaType: MediaType, val enabled: Boolean = true, val itemCount: Int = 0,
    /** Personal libraries: whose it is, whether that's you, and whether everyone sees it. Trove 0.38 and later. */
    val owner: String? = null, val mine: Boolean = false, val shared: Boolean = false,
    /** False when it's turned off for your home screen, on the website. Newer Trove servers only. */
    val onHome: Boolean = true)

/** One of your own libraries. */
@Serializable data class MyLibrary(val id: Int, val name: String, val mediaType: MediaType, val shared: Boolean = false, val itemCount: Int = 0, val sizeBytes: Long = 0, val scanning: Boolean = false, val drive: Drive? = null) {
    @Serializable data class Drive(val folderName: String, val watch: Boolean = true, val lastSyncAt: String? = null, val lastError: String? = null, val syncing: Boolean = false)
    val busy get() = scanning || drive?.syncing == true
}
/** `allowed`: the admin lets this account have libraries of its own. */
@Serializable data class MyLibraries(val allowed: Boolean = true, val libraries: List<MyLibrary> = emptyList(), val usedBytes: Long = 0, val limitBytes: Long? = null)
/** `available`: the server has been set up with Google. */
@Serializable data class DriveStatus(val available: Boolean = false, val connected: Boolean = false, val account: String? = null, val error: String? = null, val checkMinutes: Int = 0)
@Serializable data class DriveEntry(val id: String, val name: String) {
    /** The starting places themselves are too much to copy. */
    val usable get() = TOP.none { it.id == id }
    companion object { val TOP = listOf(DriveEntry("root", "My Drive"), DriveEntry("shared", "Shared with me")) }
}

@Serializable data class ReadProgress(
    val status: String = "unread", val percent: Double = 0.0, val rating: Double? = null, val locator: String? = null,
    val page: Int? = null, val audioPositionSeconds: Double? = null, val lastReadAt: String? = null,
    val startedAt: String? = null, val finishedAt: String? = null,
) {
    /** Under way, with something to continue. */
    val going get() = (status == "reading" || status == "rereading") && percent > 0
    /** Finished, or as good as. */
    val done get() = status == "finished" || status == "skimmed"
}

/** Your status for a title, in the order they're picked from. */
enum class ReadingStatus(val key: String, private val read: String, private val heard: String = read, val group: String) {
    UNREAD("unread", "Unread", "Not started", "Not started"), WANT("want_to_read", "Want to read", "Want to listen", "Not started"),
    READING("reading", "Currently reading", "Currently listening", "In progress"), AGAIN("rereading", "Rereading", "Listening again", "In progress"), ON_HOLD("on_hold", "On hold", group = "In progress"),
    FINISHED("finished", "Finished", group = "Done"), SKIMMED("skimmed", "Skimmed", group = "Done"), ABANDONED("abandoned", "Abandoned", group = "Done");

    /** Only books and audiobooks have them all: a chapter or an episode is just read or not. */
    fun fits(media: MediaType) = media == MediaType.BOOK || media == MediaType.AUDIOBOOK || this !in listOf(AGAIN, ON_HOLD, SKIMMED)
    fun label(media: MediaType) = if (media.isAudio) heard else read
    companion object { fun of(key: String?) = entries.find { it.key == key } ?: UNREAD }
}

@Serializable data class ProgressUpdate(
    val percent: Double? = null, val locator: String? = null, val page: Int? = null,
    val audioPositionSeconds: Double? = null, val status: String? = null, val source: String = "app",
) {
    companion object {
        fun tidy(percent: Double?) = percent?.let { (round(it * 10) / 10).coerceIn(0.0, 100.0) }
    }
}

@Serializable data class MediaFile(val id: Int, val fmt: String, val sizeBytes: Long = 0, val sequence: Int = 0, val missing: Boolean = false)
@Serializable data class Edition(val id: Int, val mediaType: MediaType, val title: String)
@Serializable data class Chapter(val title: String, val start: Double)

@Serializable data class Item(
    val id: Int, val libraryId: Int = 0, val mediaType: MediaType, val title: String, val subtitle: String? = null,
    val seriesId: Int? = null, val seriesName: String? = null, val seriesIndex: Double? = null,
    val authors: List<String> = emptyList(), val narrators: List<String> = emptyList(), val pageCount: Int? = null,
    val durationSeconds: Double? = null, val hasCover: Boolean = false, val formats: List<String> = emptyList(),
    val progress: ReadProgress? = null, val seriesItemCount: Int? = null, val description: String? = null,
    val publisher: String? = null, val publishedAt: String? = null, val language: String? = null, val files: List<MediaFile> = emptyList(),
    val chapters: List<Chapter> = emptyList(), val enclosureUrl: String? = null, val editions: List<Edition> = emptyList(),
    val tags: List<String> = emptyList(),
    /** In a library of your own. */
    val mine: Boolean = false,
) {
    val isSeriesCard get() = mediaType == MediaType.COMIC && seriesId != null && (seriesItemCount ?: 0) > 0
    /** The series a comic belongs to. Comics are shown as their story, never as a loose chapter. */
    val comicSeriesId get() = if (mediaType == MediaType.COMIC) seriesId else null
    /** What its download is listed under: a comic's story or a podcast's show. */
    val shelfSeriesId get() = if (mediaType == MediaType.PODCAST) seriesId else comicSeriesId
    val cardTitle get() = if (comicSeriesId != null) seriesName ?: title else title
    val cardDetail get() = when { isSeriesCard -> if (seriesItemCount == 1) "1 chapter" else "$seriesItemCount chapters"; comicSeriesId != null && seriesName != null -> title; else -> byline }
    val byline get() = if (authors.isNotEmpty()) authors.take(2).joinToString(", ") else seriesName ?: ""
    /** Kobo's own kind of EPUB opens like any other. */
    val ebookFormat get() = listOf("epub", "kepub").firstOrNull { it in formats }
    val readerKind: ReaderKind? get() = when {
        mediaType.isAudio -> ReaderKind.AUDIO
        formats.any { it in setOf("cbz", "zip", "cbr", "rar", "cb7", "7z") } -> ReaderKind.COMIC
        ebookFormat != null -> ReaderKind.EPUB
        "pdf" in formats -> ReaderKind.PDF
        // A comic chapter with no file is streamed from its source, page by page.
        mediaType == MediaType.COMIC && formats.isEmpty() -> ReaderKind.COMIC
        else -> null
    }
}
/** Trove lists every part-read chapter, last read first: keep a comic once, at the chapter read last. */
fun List<Item>.onePerStory(): List<Item> { val seen = HashSet<Int>(); return filter { i -> i.comicSeriesId?.let(seen::add) ?: true } }
@Serializable data class ItemPage(val total: Int, val items: List<Item>)
@Serializable data class AudioTrack(val sequence: Int, val fmt: String = "", val start: Double, val duration: Double)
@Serializable data class AudioInfo(val itemId: Int, val duration: Double, val tracks: List<AudioTrack> = emptyList(), val chapters: List<Chapter> = emptyList(), val remoteUrl: String? = null)
@Serializable data class PageCount(val count: Int)

@Serializable data class SeriesCard(val id: Int, val name: String, val status: String? = null, val itemCount: Int = 0, val readCount: Int = 0, val percent: Double = 0.0, val hasCover: Boolean = false, val lastReleased: String? = null, val lastAdded: String? = null) {
    /** When its newest part came out. Servers before 0.39.1 only say when it was added. */
    val newest: Instant get() = parseDate(lastReleased) ?: parseDate(lastAdded) ?: Instant.MIN
    val unread get() = (itemCount - readCount).coerceAtLeast(0)
}
@Serializable data class SeriesPage(val total: Int, val items: List<SeriesCard>)
@Serializable data class SeriesEntry(
    val id: Int, val mediaType: MediaType, val title: String, val officialTitle: String? = null, val kind: String = "",
    val number: Double? = null, val read: Boolean = false, val progress: ReadProgress? = null,
) {
    val label: String get() {
        val n = number?.let { if (it % 1.0 == 0.0) it.toLong().toString() else it.toString().trimEnd('0') } ?: return title
        return when (kind) { "volume" -> if (mediaType == MediaType.COMIC) "Volume $n" else "Book $n"; "chapter" -> "Chapter $n"; else -> title }
    }
    private val name get() = officialTitle ?: title
    /** The top line in a series: a book's title, or a comic's chapter number. */
    val heading get() = if (mediaType == MediaType.COMIC || name.isEmpty()) label else name
    /** The small line under it: the other one of the two. */
    val subheading get() = (if (heading == label) name else label).takeIf { it.isNotEmpty() && it != heading }
}
@Serializable data class SeriesDetail(
    val id: Int, val libraryId: Int? = null, val name: String, val mediaType: MediaType? = null, val description: String? = null, val writers: List<String> = emptyList(),
    val genres: List<String> = emptyList(), val itemCount: Int = 0, val readCount: Int = 0, val hasCover: Boolean = false,
    val continueItemId: Int? = null, val continueLabel: String? = null, val volumes: List<SeriesEntry> = emptyList(),
    val chapters: List<SeriesEntry> = emptyList(), val specials: List<SeriesEntry> = emptyList(),
    /** In a library of your own. */
    val mine: Boolean = false,
) { val readingOrder get() = volumes + chapters + specials }

@Serializable data class Bookmark(val id: Int, val itemId: Int, val locator: String, val title: String? = null, val percent: Double? = null) {
    /** The moment it marks, for a bookmark in a recording ("audio:640"). */
    val seconds get() = if (locator.startsWith("audio:")) locator.drop(6).toDoubleOrNull() else null
}
@Serializable data class NewBookmark(val locator: String, val title: String?, val percent: Double?)

/** An outside reading list (MangaUpdates, AniList, Hardcover…) the server keeps up to date for you. No libraryIds is every library. */
@Serializable data class Tracker(
    val provider: String, val label: String, val note: String = "", val media: List<String> = emptyList(), val fields: List<String> = emptyList(),
    val connected: Boolean = false, val username: String? = null, val sync: Boolean = false, val libraryIds: List<Int>? = null,
    val lastSyncAt: String? = null, val lastError: String? = null,
) {
    fun handles(type: MediaType) = connected && sync && type.name.lowercase() in media
    fun covers(library: Int?) = libraryIds == null || library == null || library in libraryIds
}
/** bySeries: the whole series is kept out, so one book of it can't be switched on. */
@Serializable data class TrackingState(val excluded: Boolean, val bySeries: Boolean = false)
@Serializable data class SyncResult(val checked: Int = 0, val sent: Int = 0, val skipped: Int = 0, val failed: Int = 0)

@Serializable data class PodcastFeed(val id: Int, val seriesId: Int? = null, val title: String? = null, val description: String? = null, val imageUrl: String? = null, val episodes: Int = 0)
@Serializable data class Shelf(val id: Int, val name: String, val count: Int = 0)

enum class RequestKind { book, audiobook, manga }
@Serializable data class SearchHit(val id: String, val title: String, val creator: String? = null, val year: String? = null, val cover: String? = null, val subtitle: String? = null,
    /** Sent back exactly as it came: the server uses it to find the same release again. */
    val payload: JsonElement? = null)
@Serializable data class SearchResults(val results: List<SearchHit> = emptyList(), val errors: List<String>? = null)
@Serializable data class MediaRequest(val id: Int, val kind: String, val title: String, val creator: String? = null, val coverUrl: String? = null, val status: String, val note: String? = null, val requestedBy: String? = null,
    /** For admins, on waiting requests: the library seems to have it. Trove 0.41 and later. */
    val inLibrary: Boolean = false)
/** `app` is true when the server can hand a sign-in back to an app (Trove 0.37 and later). */
@Serializable data class SsoConfig(val enabled: Boolean = false, val name: String = "", val app: Boolean = false)

/** Trove sends dates with and without a zone; no zone means UTC. */
fun parseDate(s: String?): Instant? {
    if (s == null) return null
    val t = s.replace(' ', 'T')
    return runCatching { OffsetDateTime.parse(t).toInstant() }.getOrNull()
        ?: runCatching { LocalDateTime.parse(t).toInstant(ZoneOffset.UTC) }.getOrNull()
        ?: runCatching { LocalDate.parse(t).atStartOfDay().toInstant(ZoneOffset.UTC) }.getOrNull()
}

/** An audiobook can be many files. This presents them as one line of seconds. */
class Timeline(info: AudioInfo) {
    val tracks = info.tracks
    val chapters = info.chapters.sortedBy { it.start }
    val duration = info.duration
    fun clamp(s: Double) = maxOf(0.0, if (duration > 0) minOf(s, maxOf(0.0, duration - 0.5)) else s)
    fun locate(s: Double): Pair<Int, Double> {
        val t = clamp(s); val i = tracks.indexOfLast { it.start <= t }.coerceAtLeast(0)
        return i to maxOf(0.0, t - (tracks.getOrNull(i)?.start ?: 0.0))
    }
    fun position(track: Int, offset: Double) = (tracks.getOrNull(track)?.start ?: 0.0) + maxOf(0.0, offset)
    fun chapterIndex(s: Double) = chapters.indexOfLast { it.start <= s + 0.5 }.takeIf { it >= 0 }
    fun chapterEnd(i: Int) = chapters.getOrNull(i + 1)?.start ?: duration
    fun previousChapter(s: Double): Double {
        val i = chapterIndex(s) ?: return 0.0
        return if (s - chapters[i].start > 4 || i == 0) chapters[i].start else chapters[i - 1].start
    }
    fun nextChapter(s: Double): Double? = chapterIndex(s)?.let { chapters.getOrNull(it + 1)?.start }
}
