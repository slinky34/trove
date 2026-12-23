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
    private fun song(id: Int) = Song(id, "S$id", "A", 1, "B", 1)
    @Test fun queue() {
        val q = Queue.of(listOf(1, 2, 3, 4).map(::song), 1, false); fun Queue.ids() = list.map { it.song.id }
        assertEquals(2, q.current!!.song.id)
        val mixed = q.shuffled(true) { it.reversed() }
        assertEquals(listOf(2, 4, 3, 1), mixed.ids()); assertEquals(0, mixed.index)
        // Added while shuffled, it still follows the song it was put after once the order is back.
        val more = mixed.adding(listOf(song(9), song(10)), true)
        assertEquals(listOf(2, 9, 10, 4, 3, 1), more.ids())
        val back = more.shuffled(false); assertEquals(listOf(1, 2, 9, 10, 3, 4), back.ids()); assertEquals(1, back.index)
        assertEquals(listOf(1, 2, 3, 4, 2), q.adding(listOf(song(2)), false).ids())
        assertEquals(5, q.adding(listOf(song(2)), false).list.map { it.key }.distinct().size)
        val less = q.removing(q.list[0].key); assertEquals(listOf(2, 3, 4), less.ids()); assertEquals(2, less.current!!.song.id)
        assertEquals(q, q.removing(q.current!!.key))
        val long = Queue.of((1..5000).map(::song), 4990, false).trimmed(); assertEquals(1000, long.list.size); assertEquals(4991, long.current!!.song.id)
        assertEquals(q, TroveJson.decodeFromString<Queue>(TroveJson.encodeToString(q)))
        assertEquals(listOf(7), Queue().adding(listOf(song(7)), true).ids())
    }
    @Test fun music() {
        assertEquals(7 to "album:3", CarId.songIn(CarId.song(7, CarId.album(3)))); assertEquals(7 to null, CarId.songIn("song:7")); assertNull(CarId.songIn("item:7"))
        assertEquals("FLAC 24-bit / 96 kHz", song(1).copy(fmt = "flac", lossless = true, bitDepth = 24, sampleRate = 96000).quality)
        assertEquals("FLAC 16-bit / 44.1 kHz", song(1).copy(fmt = "flac", lossless = true, bitDepth = 16, sampleRate = 44100).quality)
        assertEquals("AAC 256 kbps", song(1).copy(fmt = "m4a", bitrate = 255_800).quality)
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
        // A search result's payload goes back exactly as it came.
        val raw = """{"id":"1","title":"t","payload":{"camelKey":[1,null,"a"],"snake_key":true}}"""
        assertEquals("""{"camelKey":[1,null,"a"],"snake_key":true}""", TroveJson.decodeFromString<SearchHit>(raw).payload.toString())
    }
}

class RemoteTest {
    @org.junit.Test fun `a long queue is cut around the song that's on`() {
        val (list, at) = Remote.part((0 until 2000).toList(), 700)
        org.junit.Assert.assertEquals(500, list.size); org.junit.Assert.assertEquals(700, list[at])
        org.junit.Assert.assertEquals(listOf(7, 8) to 1, Remote.part(listOf(7, 8), 1))
    }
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
