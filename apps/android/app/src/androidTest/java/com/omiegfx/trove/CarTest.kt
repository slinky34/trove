package com.omiegfx.trove

import android.content.ComponentName
import android.os.Bundle
import androidx.media3.common.MediaItem
import androidx.media3.common.Player as Media3Player
import androidx.media3.session.MediaBrowser
import androidx.media3.session.SessionCommand
import androidx.media3.session.SessionToken
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.google.common.util.concurrent.ListenableFuture
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.TimeUnit

/**
 * Reads the lists and plays a book the way Android Auto does. Needs a server with an audiobook that has chapters:
 * -Pandroid.testInstrumentationRunnerArguments.server=…, and user and password.
 */
@RunWith(AndroidJUnit4::class)
class CarTest {
    private val ins = InstrumentationRegistry.getInstrumentation()
    private fun <T> main(work: () -> T): T { var r: Result<T>? = null; ins.runOnMainSync { r = runCatching(work) }; return r!!.getOrThrow() }
    private fun <T> wait(work: () -> ListenableFuture<T>): T = main(work).get(30, TimeUnit.SECONDS)
    private fun until(what: String, ok: () -> Boolean) { val end = System.currentTimeMillis() + 30_000; while (!main(ok)) { assertTrue("Waited too long: $what", System.currentTimeMillis() < end); Thread.sleep(200) } }

    @Test fun listsAndPlays() {
        val args = InstrumentationRegistry.getArguments(); val server = args.getString("server")
        assumeTrue(server != null)
        val base = TroveClient.parseAddress(server!!)!!
        val sign = kotlinx.coroutines.runBlocking { TroveClient.signIn(base, args.getString("user")!!, args.getString("password")!!) }
        main { session.signIn(base, sign) }
        val car = wait { MediaBrowser.Builder(ins.targetContext, SessionToken(ins.targetContext, ComponentName(ins.targetContext, PlaybackService::class.java))).buildAsync() }
        fun list(id: String) = wait { car.getChildren(id, 0, 100, null) }.let { assertEquals(id, 0, it.resultCode); it.value!! }

        val root = wait { car.getLibraryRoot(null) }.value!!
        val music = kotlinx.coroutines.runBlocking { session.client!!.hasMusic() }; if (music) until("music noticed") { session.hasMusic }
        assertEquals(if (music) listOf("Music", "Continue", "Audiobooks", "Podcasts") else listOf("Continue", "Audiobooks", "Podcasts", "Downloads"), list(root.mediaId).map { it.mediaMetadata.title.toString() })
        list(CarId.CONTINUE); list(CarId.DOWNLOADS); list(CarId.PODCASTS)
        var books: List<MediaItem> = list(CarId.BOOKS); if (books.first().mediaMetadata.isBrowsable == true) books = books.flatMap { list(it.mediaId) }
        assertTrue(books.isNotEmpty())
        val covered = kotlinx.coroutines.runBlocking { session.client!!.items(collapse = false, limit = 200) }.items.first { it.hasCover }
        ins.targetContext.contentResolver.openInputStream(Covers.uri(covered.id))!!.use { assertTrue(it.readBytes().size > 100) }

        // Pick a book with chapters, as a tap in the car does.
        val book = books.first { b -> kotlinx.coroutines.runBlocking { session.client!!.audio(CarId.number("item", b.mediaId)!!) }.chapters.size > 1 }
        main { car.setMediaItem(MediaItem.Builder().setMediaId(book.mediaId).build()); car.prepare(); car.play() }
        until("playing") { car.isPlaying && session.player.playing }
        assertEquals(book.mediaId, "item:${main { session.player.item!!.id }}")

        // Next and previous are chapters, and the two buttons are 30 and 15 seconds.
        val chapters = main { session.player.timeline!!.chapters }
        main { car.pause(); session.player.seek(chapters[0].start) }
        until("next allowed") { car.isCommandAvailable(Media3Player.COMMAND_SEEK_TO_NEXT) }
        main { car.seekToNext() }; until("chapter 2") { session.player.chapter == chapters[1] }
        main { car.seekToPrevious() }; until("chapter 1") { session.player.chapter == chapters[0] }
        assertEquals(2, main { car.mediaButtonPreferences.size })
        main { session.player.seek(20.0) }
        wait { car.sendCustomCommand(SessionCommand("com.omiegfx.trove.BACK", Bundle.EMPTY), Bundle.EMPTY) }; until("15 back") { session.player.position in 4.5..5.5 }
        wait { car.sendCustomCommand(SessionCommand("com.omiegfx.trove.FORWARD", Bundle.EMPTY), Bundle.EMPTY) }; until("30 on") { session.player.position in 34.5..35.5 }

        // Asked for out loud.
        val words = book.mediaMetadata.title.toString().substringBefore(' ')
        assertNotNull(wait { car.search(words, null) })
        main { car.setMediaItem(MediaItem.Builder().setRequestMetadata(MediaItem.RequestMetadata.Builder().setSearchQuery(book.mediaMetadata.title.toString()).build()).build()); car.prepare(); car.play() }
        until("playing what was asked for") { car.isPlaying && session.player.item?.title == book.mediaMetadata.title.toString() }
        main { car.pause(); car.release(); session.player.close() }
    }

    @Test fun music() {
        val args = InstrumentationRegistry.getArguments(); val server = args.getString("server")
        assumeTrue(server != null)
        val base = TroveClient.parseAddress(server!!)!!
        val sign = kotlinx.coroutines.runBlocking { TroveClient.signIn(base, args.getString("user")!!, args.getString("password")!!) }
        main { session.signIn(base, sign) }
        assumeTrue(kotlinx.coroutines.runBlocking { session.client!!.hasMusic() }); until("music noticed") { session.hasMusic }
        val car = wait { MediaBrowser.Builder(ins.targetContext, SessionToken(ins.targetContext, ComponentName(ins.targetContext, PlaybackService::class.java))).buildAsync() }
        fun list(id: String) = wait { car.getChildren(id, 0, 300, null) }.let { assertEquals(id, 0, it.resultCode); it.value!! }
        fun play(id: String) = main { car.setMediaItem(MediaItem.Builder().setMediaId(id).build()); car.prepare(); car.play() }
        val songs = session.songs

        assertEquals(listOf("Shuffle everything", "Playlists", "Favourites", "Albums", "Artists"), list(CarId.MUSIC).map { it.mediaMetadata.title.toString() })
        list(CarId.PLAYLISTS); list(CarId.LOVED); assertTrue(list(list(CarId.ARTISTS).first().mediaId).isNotEmpty())
        val albums = list(CarId.ALBUMS); albums.first { it.mediaMetadata.artworkUri != null }.let { a -> ins.targetContext.contentResolver.openInputStream(a.mediaMetadata.artworkUri!!)!!.use { assertTrue(it.readBytes().size > 100) } }

        // Picking a song lines up the album from there, and next is the next song.
        val album = albums.map { list(it.mediaId) }.maxBy { it.size }; assertTrue(album.size > 2)
        play(album[1].mediaId); until("playing") { car.isPlaying && songs.playing }
        assertEquals(album.size, main { car.mediaItemCount }); assertEquals(album[1].mediaMetadata.title.toString(), main { songs.song!!.title })
        assertEquals(3, main { car.mediaButtonPreferences.size })
        main { car.seekToNext() }; until("next song") { songs.playing && songs.song!!.title == album[2].mediaMetadata.title.toString() }
        assertTrue(main { car.isCommandAvailable(Media3Player.COMMAND_SET_SHUFFLE_MODE) })
        main { car.shuffleModeEnabled = true }; until("shuffled") { songs.queue.shuffle && songs.queue.index == 0 && car.shuffleModeEnabled }
        assertEquals(album[2].mediaMetadata.title.toString(), main { songs.song!!.title }); assertTrue(main { songs.playing })
        main { car.shuffleModeEnabled = false }; until("in order") { !songs.queue.shuffle && songs.queue.index == 2 && car.currentMediaItemIndex == 2 }

        // Joined without a gap: the queue moves on by itself without the player stopping to load.
        val waits = java.util.concurrent.atomic.AtomicInteger(); val moved = java.util.concurrent.atomic.AtomicInteger()
        val tone = kotlinx.coroutines.runBlocking { session.client!!.albums(q = "One Tone").albums.firstOrNull()?.let { session.client!!.album(it.id).tracks } }
        if (tone != null && tone.size > 1) {
            main { songs.play(tone) }; main { songs.seek(songs.duration - 6) }; until("tone") { songs.playing }
            val watch = object : Media3Player.Listener { override fun onPlaybackStateChanged(s: Int) { if (s == Media3Player.STATE_BUFFERING) waits.incrementAndGet() }; override fun onMediaItemTransition(i: MediaItem?, r: Int) { if (r == Media3Player.MEDIA_ITEM_TRANSITION_REASON_AUTO) moved.incrementAndGet() } }
            main { songs.exo.addListener(watch) }; until("joined") { moved.get() > 0 }; main { songs.exo.removeListener(watch) }
            assertEquals(0, waits.get()); assertEquals(1, main { songs.queue.index })
        }

        // Every kind of file in the library plays.
        val kinds = kotlinx.coroutines.runBlocking { session.client!!.songs(limit = 1000).tracks }.distinctBy { it.fmt }
        for (s in kinds) { main { songs.play(listOf(s)) }; until("a ${s.fmt} file") { songs.error?.let { throw AssertionError("${s.fmt}: $it") }; songs.song!!.id == s.id && songs.playing && songs.position > .3 } }

        // Editing what's next leaves what's playing alone.
        val all = kotlinx.coroutines.runBlocking { session.client!!.songs(limit = 6).tracks }
        main { songs.play(all.take(3), 1) }; until("three") { songs.playing && songs.position > .3 }
        main { songs.add(listOf(all[4]), true); songs.add(listOf(all[5]), false) }
        assertEquals(listOf(all[0], all[1], all[4], all[2], all[5]).map { CarId.song(it.id) }, main { (0 until songs.exo.mediaItemCount).map { songs.exo.getMediaItemAt(it).mediaId } })
        main { songs.shuffle(true) }; assertEquals(main { songs.queue.list.map { CarId.song(it.song.id) } }, main { (0 until songs.exo.mediaItemCount).map { songs.exo.getMediaItemAt(it).mediaId } })
        main { songs.shuffle(false); songs.remove(songs.queue.list[0].key) }; assertTrue(main { songs.playing && songs.exo.currentMediaItemIndex == 0 && songs.song!!.id == all[1].id })

        // Asked for out loud, then a book takes over and the songs can be come back to.
        val artist = kotlinx.coroutines.runBlocking { session.client!!.artists().artists.first() }
        main { car.setMediaItem(MediaItem.Builder().setRequestMetadata(MediaItem.RequestMetadata.Builder().setSearchQuery(artist.name).build()).build()); car.prepare(); car.play() }
        until("the artist") { songs.playing && songs.song!!.artistId == artist.id }
        val book = kotlinx.coroutines.runBlocking { session.client!!.items(collapse = false, limit = 200) }.items.first { it.mediaType == MediaType.AUDIOBOOK }
        play(CarId.item(book.id)); until("the book") { session.player.playing && car.isPlaying && !songs.active && !songs.playing }
        assertEquals(2, main { car.mediaButtonPreferences.size })
        main { songs.resume() }; until("the song again") { songs.playing && session.player.item == null && car.isPlaying }
        assertEquals(3, main { car.mediaButtonPreferences.size })
        main { songs.pause(); car.release(); songs.close() }
    }
}
