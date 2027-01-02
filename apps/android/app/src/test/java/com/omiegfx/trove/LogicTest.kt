package com.omiegfx.trove

import kotlinx.serialization.encodeToString
import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class LogicTest {
    @Test fun addresses() {
        fun a(s: String) = TroveClient.parseAddress(s)?.toString()
        assertEquals("http://192.168.1.5:11881/", a("192.168.1.5:11881"))
        assertEquals("http://trove.local:11881/", a(" trove.local:11881 "))
        assertEquals("https://books.example.com/", a("books.example.com"))
        assertEquals("https://example.com/trove", a("https://example.com/trove/?x=1#y"))
        assertEquals("https://172.32.0.1/", a("172.32.0.1"))
        assertNull(a("https://me:secret@example.com")); assertNull(a("two words")); assertNull(a(""))
        assertEquals("https://example.com/trove/api/v1/items?q=a%2Bb%20c", TroveClient.url(a("example.com/trove").let { TroveClient.parseAddress(it!!)!! }, "/items", "q" to "a+b c", "n" to null).toString())
    }
    /** The reader page can ask only for what reading needs. */
    @Test fun homeAddresses() = kotlinx.coroutines.runBlocking {
        for (h in listOf("192.168.1.10", "10.0.2.2", "172.20.0.3", "trove.local", "nas", "fd12:3456::1", "fe80::1")) assertTrue(h, HomeNetwork.isHome(h))
        for (h in listOf("127.0.0.1", "localhost", "::1", "8.8.8.8", "100.101.102.103", "2606:4700::1111")) assertFalse(h, HomeNetwork.isHome(h))
    }
    @Test fun olderServer() {
        assertTrue(TroveClient.unreadable("\n<!doctype html><html>").contains("newer Trove server"))
        assertFalse(TroveClient.unreadable("{\"a\": 1}").contains("newer Trove server"))
    }
    private class Case(val type: MediaType, val chosen: String, val files: List<String>, val want: List<String>)
    @Test fun folderPlan() {
        for (c in listOf(
            Case(MediaType.COMIC, "One Piece", listOf("Ch 1.cbz", "Ch 2.cbz"), listOf("One Piece|Ch 1.cbz", "One Piece|Ch 2.cbz")),
            Case(MediaType.COMIC, "Manga", listOf("Scorched/1.cbz", "BL City/1.cbz", "loose.cbz"), listOf("Scorched|1.cbz", "BL City|1.cbz", "|loose.cbz")),
            Case(MediaType.COMIC, "Manga", listOf("Scorched/Volume 1/1.cbz", "Scorched/Volume 2/1.cbz", "Scorched/Volume 2/9.cbz"), listOf("Scorched|Volume 01 - 1.cbz", "Scorched|Volume 02 - 1.cbz", "Scorched|9.cbz")),
            Case(MediaType.AUDIOBOOK, "Audio", listOf("Ann/Dusk/CD 1/01.mp3", "Ann/Dusk/CD 2/01.mp3", "Ben/Whole.m4b"), listOf("Dusk|CD 01 - 01.mp3", "Dusk|CD 02 - 01.mp3", "|Whole.m4b")),
            Case(MediaType.AUDIOBOOK, "Audio", listOf("Ann/Book 1/a.mp3", "Ben/Book 1/a.mp3"), listOf("Ann - Book 1|a.mp3", "Ben - Book 1|a.mp3")),
            Case(MediaType.BOOK, "Books", listOf("Ann/Dusk.epub"), listOf("|Dusk.epub")),
        )) assertEquals(c.want, FolderPlan.places(c.files.map { it.split("/") }, c.chosen, c.type).map { it.group + "|" + it.name })
        assertEquals(listOf(FolderPlan.Place("Mine", "1.cbz")), FolderPlan.places(listOf(listOf("a", "1.cbz")), "x", MediaType.COMIC, "Mine"))
        assertTrue(FolderPlan.accepts("A.EPUB", MediaType.BOOK)); assertFalse(FolderPlan.accepts("._A.epub", MediaType.BOOK)); assertFalse(FolderPlan.accepts("readme.txt", MediaType.BOOK)); assertFalse(FolderPlan.accepts("mp3", MediaType.AUDIOBOOK))
    }
    @Test fun readerRules() {
        for ((m, p) in listOf("GET" to "/items/7", "GET" to "/items/7/pages", "PUT" to "/progress/7", "POST" to "/items/7/highlights", "DELETE" to "/bookmarks/3", "GET" to "/fonts")) assertTrue(p, ReaderRules.allows(m, p))
        for ((m, p) in listOf("DELETE" to "/items/7", "GET" to "/auth/me", "GET" to "/items/7/../../auth/me", "GET" to "/items/7?x=1", "POST" to "/progress/7", "GET" to "/items/99999999999", "GET" to "//evil.example")) assertFalse(p, ReaderRules.allows(m, p))
        for (p in listOf("/items/7/file", "/items/7/pages/12", "/fonts/lora-2/file")) assertTrue(p, ReaderRules.allowsFile(p))
        for (p in listOf("/items/7", "/fonts/../file", "/fonts/a%2Fb/file", "/items/7/cover")) assertFalse(p, ReaderRules.allowsFile(p))
        assertEquals("image/webp", ReaderRules.type("RIFF1234WEBP".toByteArray())); assertEquals("image/png", ReaderRules.type("\u0000PNG".toByteArray())); assertEquals("application/octet-stream", ReaderRules.type(ByteArray(0)))
        assertEquals(ReaderKind.EPUB, Item(1, mediaType = MediaType.BOOK, title = "K", formats = listOf("kepub")).readerKind)
    }
    @Test fun trackers() {
        val t = TroveJson.decodeFromString<Tracker>("""{"provider":"mangaupdates","label":"MangaUpdates","media":["comic"],"connected":true,"sync":true,"library_ids":[2],"last_error":null}""")
        assertTrue(t.handles(MediaType.COMIC)); assertFalse(t.handles(MediaType.BOOK)); assertTrue(t.covers(2)); assertFalse(t.covers(3)); assertTrue(t.copy(libraryIds = null).covers(3))
        assertEquals("""{"sync":true,"library_ids":null}""", TroveJson.encodeToString(TroveClient.trackerBody(true, null)))
    }
    @Test fun statusWithoutAConnection() {
        fun after(was: String, percent: Double, u: ProgressUpdate) = ReadProgress(was, percent).with(u, 0).status
        fun ebook(p: Double) = ProgressUpdate(p, "epubcfi(/6/8)", status = "reading")
        assertEquals("finished", after("reading", 40.0, ebook(99.0))); assertEquals("reading", after("on_hold", 40.0, ebook(41.0)))
        assertEquals("rereading", after("rereading", 0.0, ebook(5.0))); assertEquals("finished", after("finished", 100.0, ebook(95.0)))
        assertEquals("rereading", after("finished", 100.0, ebook(5.0))); assertEquals("reading", after("finished", 100.0, ProgressUpdate(5.0, page = 1, status = "reading")))
    }
    @Test fun dates() {
        assertEquals(Instant.parse("2026-12-21T10:00:00.123456Z"), parseDate("2026-12-21T10:00:00.123456"))
        assertEquals(Instant.parse("2026-12-21T08:00:00Z"), parseDate("2026-12-21T10:00:00+02:00"))
        assertEquals(Instant.parse("2026-12-21T00:00:00Z"), parseDate("2026-12-21")); assertNull(parseDate("soon"))
    }
    @Test fun timeline() {
        val t = Timeline(AudioInfo(1, 120.0, listOf(AudioTrack(1, "", 0.0, 60.0), AudioTrack(2, "", 60.0, 60.0)), listOf(Chapter("b", 60.0), Chapter("a", 0.0))))
        assertEquals(1 to 5.0, t.locate(65.0)); assertEquals(119.5, t.clamp(500.0), 0.0); assertEquals(65.0, t.position(1, 5.0), 0.0)
        assertEquals(60.0, t.nextChapter(3.0)!!, 0.0); assertNull(t.nextChapter(70.0))
        assertEquals(60.0, t.previousChapter(70.0), 0.0); assertEquals(0.0, t.previousChapter(61.0), 0.0)
    }
    @Test fun myLibraries() {
        assertEquals("Caf%C3%A9%20%26%201%2B1.cbz", TroveClient.headerSafe("Cafe\u0301 & 1+1.cbz")); assertEquals("A%0AB%3A%20c", TroveClient.headerSafe("A\nB: c"))
        val m = TroveJson.decodeFromString<MyLibraries>("""{"allowed":true,"used_bytes":5,"limit_bytes":null,"libraries":[{"id":3,"name":"Mine","media_type":"comic","icon":null,"shared":false,"item_count":2,"size_bytes":5,"scanning":false,"drive":{"folder_id":"f","folder_name":"Comics","watch":true,"last_sync_at":null,"last_error":null,"syncing":true}}]}""")
        assertTrue(m.libraries[0].busy); assertFalse(DriveEntry.TOP[0].usable); assertTrue(DriveEntry("f", "x").usable)
    }
    @Test fun json() {
        val i = TroveJson.decodeFromString<Item>("""{"id":3,"library_id":1,"media_type":"comic","title":"T","series_id":2,"series_item_count":4,"formats":[],"has_cover":true,"progress":null,"new_field":1}""")
        val row = listOf(i, i.copy(id = 4), i.copy(id = 5, seriesId = null), i.copy(id = 6, seriesId = null), i.copy(id = 7, mediaType = MediaType.BOOK), i.copy(id = 8, mediaType = MediaType.BOOK))
        assertEquals(listOf(3, 5, 6, 7, 8), row.onePerStory().map { it.id })
        val c = i.copy(seriesName = "Tidal City", seriesItemCount = null, hasCover = false)
        assertEquals("Tidal City" to "T", c.cardTitle to c.cardDetail); assertEquals(2, c.comicSeriesId); assertEquals("4 chapters", i.cardDetail)
        assertTrue(i.isSeriesCard); assertEquals(ReaderKind.COMIC, i.readerKind)
        assertEquals("""{"percent":3.4,"page":2,"source":"app"}""", TroveJson.encodeToString(ProgressUpdate(ProgressUpdate.tidy(3.44), page = 2)))
        assertEquals("Chapter 10.5", SeriesEntry(1, MediaType.COMIC, "x", kind = "chapter", number = 10.5).label)
        // A book's title comes first, a comic's chapter number does.
        fun lines(m: MediaType, title: String, kind: String, official: String? = null) = SeriesEntry(1, m, title, official, kind, 6.0).let { it.heading to it.subheading }
        assertEquals("Her Fated Mates" to "Book 6", lines(MediaType.BOOK, "Her Fated Mates", "volume"))
        assertEquals("Her Fated Mates" to "Book 6", lines(MediaType.AUDIOBOOK, "Her Fated Mates", "volume"))
        assertEquals("Book 6" to null, lines(MediaType.BOOK, "Book 6", "volume"))
        assertEquals("Chapter 6" to "The Return", lines(MediaType.COMIC, "c006", "chapter", "The Return"))
        // A search result's payload goes back exactly as it came.
        val raw = """{"id":"1","title":"t","payload":{"camelKey":[1,null,"a"],"snake_key":true}}"""
        assertEquals("""{"camelKey":[1,null,"a"],"snake_key":true}""", TroveJson.decodeFromString<SearchHit>(raw).payload.toString())
    }
}

class ReadingLogTest {
    private val book = TroveJson.decodeFromString<LogBook>("""{"id":9,"item_id":null,"format":"paper","title":"The Glass Orchard","authors":["Ana Petrov"],"cover":"/log/9/cover","status":"rereading","percent":12.5,"page":39,"rating":3.75,"moods":["sad"],"pace":"slow","driven":null,"traits":{"development":"yes"},"warnings":{"Panic attacks/disorders":"minor"},"next":false,"started_on":"2026-02-20","reads":[{"id":1,"started_on":"2026-02-20","ended_on":null,"outcome":"reading"}],"journal":[],"in_library":[]}""")
    @org.junit.Test fun `a book is read as the server sends it`() {
        org.junit.Assert.assertEquals(9, book.key); org.junit.Assert.assertTrue(book.going); org.junit.Assert.assertEquals("minor", book.warnings["Panic attacks/disorders"]); org.junit.Assert.assertEquals("Reading now", book.reads.single().label)
    }
    @org.junit.Test fun `a change shows before the server answers`() {
        val b = book.with(mapOf("moods" to TroveJson.parseToJsonElement("""["sad","tense"]"""), "pace" to TroveJson.parseToJsonElement("null"), "rating" to TroveJson.parseToJsonElement("4.25"), "warnings" to TroveJson.parseToJsonElement("{}")))
        org.junit.Assert.assertEquals(listOf("sad", "tense"), b.moods); org.junit.Assert.assertNull(b.pace); org.junit.Assert.assertEquals(4.25, b.rating!!, 0.0); org.junit.Assert.assertTrue(b.warnings.isEmpty()); org.junit.Assert.assertEquals(book.traits, b.traits)
    }
    @org.junit.Test fun `a day stays that day`() { val d = LogDay.date("2026-05-04")!!; org.junit.Assert.assertEquals(d, LogDay.of(LogDay.millis(d))); org.junit.Assert.assertNull(LogDay.date("soon")) }
}

class RemoteTest {
    @org.junit.Test fun `the time runs on between what the TV says`() {
        val n = NowOnTv("audio", playing = true, position = 100.0, duration = 110.0, rate = 2.0)
        org.junit.Assert.assertEquals(106.0, Remote.position(n, 3.0), 0.01); org.junit.Assert.assertEquals(110.0, Remote.position(n, 30.0), 0.01)
        org.junit.Assert.assertEquals(100.0, Remote.position(n.copy(playing = false), 30.0), 0.01)
    }
    @org.junit.Test fun `an older server is told from a newer one`() {
        for (v in listOf("0.40.3", "0.9", "0.40.99")) org.junit.Assert.assertTrue(v, TroveClient.older(v))
        for (v in listOf("0.41.0", "0.41", "v0.41.2", "1.0")) org.junit.Assert.assertFalse(v, TroveClient.older(v))
    }
    @org.junit.Test fun `a problem report doesn't say who or where`() {
        val r = report(" It stopped. ", null, "samsung SM-F741U", 36, "360 x 748 dp")
        org.junit.Assert.assertTrue(r.startsWith("What happened:\nIt stopped.\n")); org.junit.Assert.assertTrue("Trove server: not reached" in r); org.junit.Assert.assertFalse("http" in r)
    }
    /** The server counts versions from the clock, so they don't fit an Int. */
    @org.junit.Test fun `the TVs are read as the server sends them`() {
        val t = TroveJson.decodeFromString<TvScreens>("""{"version":1798005409478,"screens":[{"id":"44A25E0B-75FA","name":"Apple TV 4K","now":{"kind":"none","title":"","subtitle":"","chapter":"","item_id":null,"album_id":null,"cover":null,"playing":false,"position":0.0,"duration":0.0,"rate":1.0,"page":null,"pages":null}}]}""")
        org.junit.Assert.assertEquals(1798005409478L, t.version); org.junit.Assert.assertEquals("Apple TV 4K", t.screens.single().name)
    }
    @org.junit.Test fun `a code can be typed any way`() = org.junit.Assert.assertEquals("AB2CD3", Remote.tidy(" ab2-cd3x"))
}
