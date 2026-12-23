package com.omiegfx.trove

import android.content.ComponentName
import android.net.Uri
import android.os.SystemClock
import androidx.annotation.OptIn
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.ForwardingSimpleBasePlayer
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player as Media3Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaController
import androidx.media3.session.MediaSession
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import java.io.File
import java.time.Instant

@Serializable data class Song(val id: Int, val title: String, val artist: String, val artistId: Int, val album: String, val albumId: Int, val cover: String? = null, val disc: Int = 1, val number: Int? = null,
    val duration: Double = 0.0, val fmt: String = "", val bitrate: Int? = null, val sampleRate: Int? = null, val bitDepth: Int? = null, val lossless: Boolean = false, val loved: Boolean = false) {
    /** "FLAC 24-bit / 96 kHz", "MP3 320 kbps". */
    val quality get() = if (lossless) (fmt.uppercase() + " " + listOfNotNull(bitDepth?.let { "$it-bit" }, sampleRate?.let { "${(it / 100 / 10.0).toString().removeSuffix(".0")} kHz" }).joinToString(" / ")).trim()
        else ((if (fmt == "m4a") "AAC" else fmt.uppercase()) + (bitrate?.let { " ${(it + 500) / 1000} kbps" } ?: "")).trim()
}
@Serializable data class Album(val id: Int, val title: String, val artist: String, val artistId: Int, val year: Int? = null, val genre: String? = null, val cover: String? = null, val duration: Double = 0.0, val tracks: List<Song> = emptyList())
@Serializable data class CoverRef(val albumId: Int, val cover: String)
@Serializable data class Artist(val id: Int, val name: String, val albums: Int = 0, val plays: Int = 0, val cover: CoverRef? = null)
@Serializable data class ArtistPage(val total: Int, val artists: List<Artist>)
@Serializable data class AlbumPage(val total: Int, val albums: List<Album>)
@Serializable data class SongPage(val total: Int, val tracks: List<Song>)
@Serializable data class ArtistDetail(val id: Int, val name: String, val albums: List<Album> = emptyList(), val appearsOn: List<Album> = emptyList(), val top: List<Song> = emptyList())
@Serializable data class MusicHome(val added: List<Album> = emptyList(), val recent: List<Album> = emptyList(), val artists: List<Artist> = emptyList(), val count: Count = Count()) {
    @Serializable data class Count(val songs: Int = 0, val albums: Int = 0, val artists: Int = 0, val loved: Int = 0)
}
@Serializable data class MusicFound(val artists: List<Artist> = emptyList(), val albums: List<Album> = emptyList(), val tracks: List<Song> = emptyList())
@Serializable data class Playlist(val id: Int, val name: String, val description: String? = null, val shared: Boolean = false, val mine: Boolean = true, val owner: String? = null, val source: String? = null,
    val follow: Boolean = false, val canFollow: Boolean = false, val lastError: String? = null, val songs: Int = 0, val duration: Double = 0.0, val waiting: Int = 0, val covers: List<CoverRef> = emptyList(), val entries: List<Entry> = emptyList()) {
    /** No `track`: its file isn't in the library yet. */
    @Serializable data class Entry(val id: Int, val title: String, val artist: String = "", val duration: Double = 0.0, val waiting: Boolean = false, val track: Song? = null)
}
@Serializable data class SongPlay(val trackId: Int, val playedAt: String, val seconds: Int)

/** What's lined up, in the order it plays. Kept apart from the player so it can be tested without one. */
@Serializable data class Queue(val list: List<Entry> = emptyList(), val index: Int = 0, val shuffle: Boolean = false, val next: Int = 1) {
    /** The same song can be in it twice, so each place has a key. `place` is where it goes when nothing is shuffled. */
    @Serializable data class Entry(val key: Int, val song: Song, val place: Double)
    val current get() = list.getOrNull(index)

    fun shuffled(on: Boolean, mix: (List<Entry>) -> List<Entry> = { it.shuffled() }): Queue {
        val now = current ?: return copy(shuffle = on)
        if (on) return copy(list = listOf(now) + mix(list - now), index = 0, shuffle = true)
        val back = list.sortedBy { it.place }
        return copy(list = back, index = back.indexOf(now), shuffle = false)
    }
    fun adding(songs: List<Song>, soon: Boolean): Queue {
        val at = if (soon && list.isNotEmpty()) index + 1 else list.size
        val sorted = list.map { it.place }.sorted()
        val after = if (soon) current?.place ?: 0.0 else sorted.lastOrNull() ?: 0.0
        val until = sorted.firstOrNull { it > after } ?: (after + songs.size + 1)
        val step = (until - after) / (songs.size + 1)
        val new = songs.mapIndexed { i, s -> Entry(next + i, s, after + step * (i + 1)) }
        return copy(list = list.take(at) + new + list.drop(at), next = next + songs.size)
    }
    fun removing(key: Int): Queue { val at = list.indexOfFirst { it.key == key }; return if (at < 0 || at == index) this else copy(list = list - list[at], index = if (at < index) index - 1 else index) }
    /** A very long queue isn't worth keeping whole: what's around now is. */
    fun trimmed(most: Int = 1000): Queue { if (list.size <= most) return this; val from = (index - 50).coerceIn(0, list.size - most); return copy(list = list.subList(from, from + most).toList(), index = index - from) }
    companion object {
        fun of(songs: List<Song>, index: Int, shuffle: Boolean): Queue {
            val list = songs.mapIndexed { i, s -> Entry(i + 1, s, i + 1.0) }
            return if (shuffle) Queue(list.shuffled(), 0, true, list.size + 1) else Queue(list, index.coerceIn(list.indices), false, list.size + 1)
        }
    }
}

/** Songs heard, kept until the server has them, so being offline loses nothing. The server ignores one it already has. */
class Heard(private val file: File) {
    private val lock = Mutex()
    private var waiting: List<SongPlay> = runCatching { TroveJson.decodeFromString<List<SongPlay>>(file.readText()) }.getOrDefault(emptyList())
    private fun put(l: List<SongPlay>) { waiting = l; file.parentFile?.mkdirs(); file.writeText(TroveJson.encodeToString(l)) }
    suspend fun add(p: SongPlay) = withContext(Dispatchers.IO) { lock.withLock { put((waiting + p).takeLast(5000)) } }
    suspend fun send(client: TroveClient) = withContext(Dispatchers.IO) { lock.withLock {
        while (waiting.isNotEmpty()) { val some = waiting.take(200); try { client.sendPlays(some) } catch (e: TroveError) { if (e.temporary || e.code == 401) return@withLock }; put(waiting.drop(some.size)) }
    } }
}

/** Plays songs. Android joins one to the next without a gap. */
@OptIn(UnstableApi::class)
class Songs(private val session: Session) {
    var queue by mutableStateOf(Queue()); private set
    var playing by mutableStateOf(false); private set
    var loading by mutableStateOf(false); private set
    var position by mutableDoubleStateOf(0.0); private set
    var error by mutableStateOf<String?>(null); private set
    var repeat by mutableIntStateOf(Media3Player.REPEAT_MODE_OFF); private set
    /** What the lock screen, headphones and car control: songs, or else a book. */
    var active by mutableStateOf(false); private set
    /** The service puts the right player in its session. */
    var changed: (() -> Unit)? = null
    /** Favourites marked here since the lists were loaded. */
    private val marked = mutableStateMapOf<Int, Boolean>()
    /** Goes up when a playlist changes here, so lists load again. */
    var changes by mutableIntStateOf(0)

    val song get() = queue.current?.song
    val duration get() = song?.duration ?: 0.0
    val hasNext get() = queue.index + 1 < queue.list.size || repeat == Media3Player.REPEAT_MODE_ALL

    private var file: File? = null
    private var heard: Heard? = null
    private var loaded = false
    private var controller: ListenableFuture<MediaController>? = null
    private var ticker: Job? = null
    private var counting: Song? = null
    private var seconds = 0.0
    private var startedAt = Instant.EPOCH
    private var retries = 0
    private var skipped = 0
    private var changing = false

    val exo: ExoPlayer by lazy {
        val http = OkHttpDataSource.Factory { r -> (session.client?.http ?: TroveClient.plain).newCall(r) }
        ExoPlayer.Builder(session.app).setMediaSourceFactory(DefaultMediaSourceFactory(DefaultDataSource.Factory(session.app, http)))
            .setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MUSIC).build(), true)
            .setHandleAudioBecomingNoisy(true).setWakeMode(C.WAKE_MODE_NETWORK).setMaxSeekToPreviousPositionMs(4000).build().apply {
                addListener(object : Media3Player.Listener {
                    override fun onIsPlayingChanged(isPlaying: Boolean) { playing = isPlaying; if (isPlaying) { error = null; tick() } else { read(); save() } }
                    override fun onPlaybackStateChanged(state: Int) {
                        loading = state == Media3Player.STATE_BUFFERING
                        if (state == Media3Player.STATE_READY) retries = 0
                        if (state == Media3Player.STATE_ENDED && exo.mediaItemCount > 0) { finish(); exo.pause(); exo.seekTo(0, 0) }
                    }
                    override fun onMediaItemTransition(item: MediaItem?, reason: Int) { if (!changing && item != null) { finish(); begin() } }
                    override fun onPositionDiscontinuity(a: Media3Player.PositionInfo, b: Media3Player.PositionInfo, reason: Int) = read()
                    override fun onPlayerError(e: PlaybackException) = trouble()
                })
            }
    }
    /** The same player as the car, the lock screen and headphones see it: shuffling goes through the queue. */
    val forCar by lazy { SongPlayer(this) }

    fun open(dir: File) {
        file = File(dir, "music.json"); heard = Heard(File(dir, "plays.json"))
        val kept = runCatching { TroveJson.decodeFromString<Kept>(file!!.readText()) }.getOrNull() ?: return
        if (kept.queue.current == null) return
        queue = kept.queue; position = kept.position; repeat = kept.repeat; loaded = false
    }
    @Serializable private data class Kept(val queue: Queue, val position: Double = 0.0, val repeat: Int = 0)

    private fun media(s: Song): MediaItem {
        return MediaItem.Builder().setMediaId(CarId.song(s.id)).setUri(session.music.file(s.id)?.let(Uri::fromFile) ?: Uri.parse(session.client?.songFile(s.id, converted(s)) ?: "")).setMediaMetadata(MediaMetadata.Builder().setTitle(s.title).setArtist(s.artist).setAlbumTitle(s.album)
            .setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC).setArtworkUri(s.cover?.let { Covers.album(s.albumId, it) }).build()).build()
    }

    fun play(songs: List<Song>, index: Int = 0, shuffle: Boolean = false) {
        if (songs.isEmpty() || session.client == null || session.remote.divert(songs, index, shuffle)) return
        val from = line(songs, index, shuffle)
        exo.setMediaItems(from.mediaItems, from.startIndex, from.startPositionMs); exo.prepare(); exo.play()
    }
    /** Makes these what's lined up and says what to play. A car sets that on the player itself. */
    fun line(songs: List<Song>, index: Int = 0, shuffle: Boolean = false): MediaSession.MediaItemsWithStartPosition {
        finish(); queue = Queue.of(songs, index, shuffle); position = 0.0
        return ready()
    }
    /** What was on last, from where it was. */
    fun again(): MediaSession.MediaItemsWithStartPosition? = if (queue.current == null) null else { finish(); ready() }
    private fun ready(): MediaSession.MediaItemsWithStartPosition {
        session.player.close(); error = null; retries = 0; skipped = 0; loaded = true; exo.repeatMode = repeat
        if (!active) { active = true; changed?.invoke() }
        if (controller == null) controller = MediaController.Builder(session.app, SessionToken(session.app, ComponentName(session.app, PlaybackService::class.java))).buildAsync()
        return MediaSession.MediaItemsWithStartPosition(queue.list.map { media(it.song) }, queue.index, (position * 1000).toLong())
    }
    private fun load() { if (loaded || queue.current == null) return; val from = ready(); changing = true; exo.setMediaItems(from.mediaItems, from.startIndex, from.startPositionMs); changing = false; begin(from.startPositionMs / 1000.0) }

    fun toggle() = if (playing) pause() else resume()
    fun pause() = exo.pause()
    fun resume() { load(); error = null; retries = 0; if (exo.playbackState == Media3Player.STATE_IDLE) exo.prepare(); exo.play() }
    fun next() { load(); if (queue.index + 1 < queue.list.size) go(queue.index + 1) else if (repeat == Media3Player.REPEAT_MODE_ALL) go(0) }
    fun previous() { load(); if (position > 4 || queue.index == 0) seek(0.0) else go(queue.index - 1) }
    fun jump(key: Int) { load(); queue.list.indexOfFirst { it.key == key }.takeIf { it >= 0 }?.let { go(it); resume() } }
    private fun go(index: Int) { skipped = 0; exo.seekTo(index, 0); if (exo.playbackState == Media3Player.STATE_IDLE) exo.prepare() }
    fun seek(s: Double) { position = s.coerceIn(0.0, maxOf(0.0, duration - .3)); if (loaded) exo.seekTo((position * 1000).toLong()) }
    fun repeating(mode: Int) { repeat = mode; if (loaded) exo.repeatMode = mode; changed?.invoke(); save() }
    fun shuffle(on: Boolean) = change(queue.shuffled(on))
    fun add(songs: List<Song>, soon: Boolean) { if (queue.current == null) play(songs) else change(queue.adding(songs, soon)) }
    fun remove(key: Int) = change(queue.removing(key))

    /** The current song goes on untouched while what's around it changes. */
    private fun change(to: Queue) {
        load(); val at = exo.currentMediaItemIndex; changing = true
        val old = queue; queue = to
        // Added after this song, and nothing else: leave what's already loaded alone.
        if (to.index == old.index && to.list.size > old.list.size && to.list.take(at + 1) == old.list.take(at + 1)) {
            val from = to.list.zip(old.list).indexOfFirst { (a, b) -> a.key != b.key }.let { if (it < 0) old.list.size else it }
            exo.addMediaItems(from, to.list.subList(from, from + to.list.size - old.list.size).map { media(it.song) })
        } else {
            if (at + 1 < exo.mediaItemCount) exo.removeMediaItems(at + 1, exo.mediaItemCount)
            if (at > 0) exo.removeMediaItems(0, at)
            exo.addMediaItems(1, to.list.drop(to.index + 1).map { media(it.song) }); exo.addMediaItems(0, to.list.take(to.index).map { media(it.song) })
        }
        changing = false; changed?.invoke(); save()
    }

    private fun begin(at: Double = 0.0) {
        val i = exo.currentMediaItemIndex; if (i in queue.list.indices) queue = queue.copy(index = i)
        counting = song; seconds = 0.0; position = at; startedAt = Instant.now(); changed?.invoke(); save()
        val c = session.client; val id = song?.id
        if (c != null && id != null) session.scope.launch { delay(3000); if (song?.id == id && playing) try { c.nowPlaying(id) } catch (_: TroveError) {} }
    }
    /** A song counts once half of it, or four minutes, was heard. */
    private fun finish() {
        val s = counting ?: return; counting = null
        if (seconds < 1 || (seconds < 240 && seconds < s.duration / 2 - 1)) return
        val play = SongPlay(s.id, startedAt.truncatedTo(java.time.temporal.ChronoUnit.SECONDS).toString(), seconds.toInt()); val box = heard ?: return; val c = session.client
        session.scope.launch { box.add(play); if (c != null) box.send(c) }
    }
    suspend fun sendHeard(c: TroveClient) { heard?.send(c) }

    private fun read() { if (loaded && exo.mediaItemCount > 0) position = exo.currentPosition / 1000.0 }
    private fun tick() {
        ticker?.cancel()
        ticker = session.scope.launch {
            var last = SystemClock.elapsedRealtime(); var n = 0
            while (isActive && exo.isPlaying) {
                delay(400); val now = SystemClock.elapsedRealtime()
                if (counting == null) counting = song
                seconds += (now - last) / 1000.0; last = now; read(); if (seconds > 5) skipped = 0; if (++n % 40 == 0) save()
            }
        }
    }
    private fun trouble() {
        val at = exo.currentPosition
        if (retries++ < 2) { session.scope.launch { delay(1200L * retries); if (loaded && queue.current != null && exo.playerError != null) { exo.seekTo(at); exo.prepare() } }; return }
        retries = 0; val name = song?.title
        // One bad file doesn't end the music. Several in a row mean something else is wrong.
        if (skipped++ < 2 && hasNext && (!session.offline || queue.list.getOrNull(queue.index + 1)?.song?.id?.let(session.music::file) != null)) { val n = queue.index + 1; exo.seekTo(if (n < queue.list.size) n else 0, 0); exo.prepare(); error = "Couldn't play “$name”." }
        else { exo.pause(); error = "Playback stopped. Check your connection and try again." }
    }
    private fun save() {
        val f = file ?: return; val kept = Kept(queue.trimmed(), position, repeat)
        session.scope.launch(Dispatchers.IO) { synchronized(this@Songs) { runCatching { f.parentFile?.mkdirs(); val t = File(f.path + ".tmp"); t.writeText(TroveJson.encodeToString(kept)); t.renameTo(f) } } }
    }

    fun loved(s: Song) = marked[s.id] ?: s.loved
    fun love(s: Song, on: Boolean) {
        val c = session.client ?: return; marked[s.id] = on; changed?.invoke()
        session.scope.launch { try { c.love(s.id, on) } catch (e: TroveError) { marked[s.id] = !on; changed?.invoke() } }
    }

    /** Something else is playing now. What's lined up stays, to come back to. */
    fun rest() {
        if (!active) return
        read(); finish(); save(); ticker?.cancel(); loaded = false; exo.stop(); exo.clearMediaItems(); playing = false; loading = false; active = false
        controller?.let { MediaController.releaseFuture(it) }; controller = null; changed?.invoke()
    }
    fun close() { rest(); queue = Queue(shuffle = false); position = 0.0; error = null; save() }
    /** Signed out: nothing of it is for the next person. */
    fun leave() { val kept = listOf("music.json", "plays.json").map { File(file?.parentFile, it) }; file = null; heard = null; rest(); kept.forEach { it.delete() }; queue = Queue(); position = 0.0; error = null; marked.clear() }

    companion object {
        private val PLAYS = setOf("mp3", "m4a", "aac", "flac", "ogg", "oga", "opus", "wav")
        /** Phones play these as they are. The server converts the rest to this. */
        fun converted(s: Song) = when { s.fmt in PLAYS -> null; s.lossless -> "flac"; else -> "mp3" }
    }
}

@OptIn(UnstableApi::class)
class SongPlayer(private val songs: Songs) : ForwardingSimpleBasePlayer(songs.exo) {
    override fun getState(): State = super.getState().let { it.buildUpon().setShuffleModeEnabled(songs.queue.shuffle).build() }
    override fun handleSetShuffleModeEnabled(on: Boolean): ListenableFuture<*> { songs.shuffle(on); return Futures.immediateVoidFuture() }
    override fun handleSetRepeatMode(mode: Int): ListenableFuture<*> { songs.repeating(mode); return Futures.immediateVoidFuture() }
}
