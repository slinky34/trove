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
        assertEquals(listOf("Continue", "Audiobooks", "Podcasts", "Downloads"), list(root.mediaId).map { it.mediaMetadata.title.toString() })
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
}
