package com.omiegfx.trove

import android.app.PendingIntent
import android.content.ComponentName
import android.content.Intent
import android.net.Uri
import androidx.annotation.OptIn
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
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
import androidx.media3.session.MediaSessionService
import androidx.media3.session.SessionToken
import com.google.common.util.concurrent.ListenableFuture
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** Plays audiobooks and podcasts. `position` is seconds from the start of the whole book, however many files it's in. */
@OptIn(UnstableApi::class)
class Player(private val session: Session) {
    enum class Sleep { OFF, TIMED, CHAPTER }
    var item by mutableStateOf<Item?>(null); private set
    var timeline by mutableStateOf<Timeline?>(null); private set
    var playing by mutableStateOf(false); private set
    var loading by mutableStateOf(false); private set
    var position by mutableDoubleStateOf(0.0); private set
    var error by mutableStateOf<String?>(null); private set
    var sleep by mutableStateOf(Sleep.OFF); private set
    var sleepAt by mutableStateOf(0L); private set
    private val prefs = session.app.getSharedPreferences("trove", 0)
    var rate by mutableFloatStateOf(prefs.getFloat("rate", 1f)); private set

    val duration get() = timeline?.duration ?: 0.0
    val chapter get() = timeline?.let { t -> t.chapterIndex(position)?.let { t.chapters[it] } }

    private var controller: ListenableFuture<MediaController>? = null
    private var ticker: Job? = null
    private var opening: Job? = null
    private var lastSave = 0L
    private var retries = 0
    private var sleepChapter = -1

    val exo: ExoPlayer by lazy {
        val http = OkHttpDataSource.Factory { r -> (session.client?.http ?: TroveClient.plain).newCall(r) }
        ExoPlayer.Builder(session.app).setMediaSourceFactory(DefaultMediaSourceFactory(DefaultDataSource.Factory(session.app, http)))
            .setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_SPEECH).build(), true)
            .setHandleAudioBecomingNoisy(true).setWakeMode(C.WAKE_MODE_NETWORK).setSeekBackIncrementMs(15_000).setSeekForwardIncrementMs(30_000).build().apply {
                addListener(object : Media3Player.Listener {
                    override fun onIsPlayingChanged(isPlaying: Boolean) { playing = isPlaying; if (isPlaying) { error = null; tick() } else { read(); save(true) } }
                    override fun onPlaybackStateChanged(state: Int) { loading = state == Media3Player.STATE_BUFFERING; if (state == Media3Player.STATE_ENDED) finished() }
                    override fun onPositionDiscontinuity(a: Media3Player.PositionInfo, b: Media3Player.PositionInfo, reason: Int) = read()
                    override fun onPlayerError(e: PlaybackException) {
                        if (retries++ < 3) session.scope.launch { delay(1500L * retries); if (item != null) { exo.prepare(); exo.play() } }
                        else error = "Playback stopped. Check your connection and try again."
                    }
                })
            }
    }

    fun play(summary: Item, at: Double? = null) {
        if (item?.id == summary.id && timeline != null) { at?.let(::seek); resume(); return }
        save(true); opening?.cancel(); exo.stop(); exo.clearMediaItems()
        item = summary; timeline = null; position = 0.0; error = null; loading = true; retries = 0
        opening = session.scope.launch {
            try {
                val local = session.downloads.saved[summary.id]; val client = session.client ?: return@launch
                val detail = if (local != null) local.item.copy(progress = runCatching { if (session.offline) null else client.progress(summary.id) }.getOrNull() ?: local.item.progress) else client.item(summary.id)
                val info = local?.audio ?: client.audio(summary.id)
                val t = Timeline(info); val place = session.place(summary.id, detail.progress)
                val from = at ?: if (place.status == "finished") 0.0 else place.audioPositionSeconds ?: 0.0
                val uris: List<Uri> = if (info.tracks.isEmpty()) listOf(session.downloads.file(summary.id)?.let(Uri::fromFile) ?: Uri.parse(info.remoteUrl ?: throw TroveError(404, "There's no audio for this one.")))
                    else info.tracks.map { tr -> session.downloads.file(summary.id, tr.sequence)?.let(Uri::fromFile) ?: Uri.parse(client.file(summary.id, sequence = tr.sequence)) }
                val art = session.downloads.cover(summary.id)?.readBytes()
                val meta = MediaMetadata.Builder().setTitle(detail.title).setArtist(detail.byline).setMediaType(MediaMetadata.MEDIA_TYPE_AUDIO_BOOK)
                    .apply { if (art != null) setArtworkData(art, MediaMetadata.PICTURE_TYPE_FRONT_COVER) else if (detail.hasCover) setArtworkUri(Uri.parse(client.cover(detail.id))) }.build()
                item = detail; timeline = t
                connect()
                val (track, offset) = t.locate(from)
                exo.setMediaItems(uris.map { MediaItem.Builder().setUri(it).setMediaMetadata(meta).build() }, track, (offset * 1000).toLong())
                exo.setPlaybackSpeed(rate); exo.prepare(); exo.play(); position = from
            } catch (e: TroveError) { error = e.message; loading = false }
        }
    }

    /** Connecting a controller is what starts the service, and with it the lock-screen controls. */
    private fun connect() { if (controller == null) controller = MediaController.Builder(session.app, SessionToken(session.app, ComponentName(session.app, PlaybackService::class.java))).buildAsync() }

    private fun read() { timeline?.let { if (exo.mediaItemCount > 0) position = it.position(exo.currentMediaItemIndex, exo.currentPosition / 1000.0) } }
    private fun tick() {
        ticker?.cancel()
        ticker = session.scope.launch {
            while (isActive && exo.isPlaying) {
                read(); save(false); if (position > 0) retries = 0
                if (sleep == Sleep.TIMED && System.currentTimeMillis() >= sleepAt) { sleep = Sleep.OFF; pause() }
                if (sleep == Sleep.CHAPTER && (timeline?.chapterIndex(position) ?: -1) != sleepChapter) { sleep = Sleep.OFF; pause() }
                delay(500)
            }
        }
    }
    fun toggle() = if (playing) pause() else resume()
    fun resume() { if (timeline != null) { error = null; retries = 0; if (exo.playbackState == Media3Player.STATE_IDLE) exo.prepare(); if (exo.playbackState == Media3Player.STATE_ENDED) seek(0.0); exo.play() } else item?.let { val i = it; item = null; play(i) } }
    fun pause() = exo.pause()
    fun seek(s: Double) { val t = timeline ?: return; val (track, offset) = t.locate(s); exo.seekTo(track, (offset * 1000).toLong()); position = t.clamp(s); if (sleep == Sleep.CHAPTER) sleepChapter = t.chapterIndex(position) ?: -1; save(true) }
    fun skip(d: Double) = seek(position + d)
    fun nextChapter() { timeline?.nextChapter(position)?.let(::seek) }
    fun previousChapter() { timeline?.let { seek(it.previousChapter(position)) } }
    fun speed(r: Float) { rate = r; prefs.edit { putFloat("rate", r) }; exo.setPlaybackSpeed(r) }
    fun sleepIn(minutes: Int?) { sleep = if (minutes == null) Sleep.OFF else Sleep.TIMED; sleepAt = System.currentTimeMillis() + (minutes ?: 0) * 60_000L }
    fun sleepAtChapterEnd() { sleep = Sleep.CHAPTER; sleepChapter = timeline?.chapterIndex(position) ?: -1 }

    private fun save(force: Boolean) {
        val i = item ?: return; val now = System.currentTimeMillis()
        if (timeline == null || position <= 0 || (duration > 0 && position >= duration - 0.2) || (!force && now - lastSave < 15_000)) return
        lastSave = now
        session.save(i.id, ProgressUpdate(ProgressUpdate.tidy(if (duration > 0) position / duration * 100 else null), audioPositionSeconds = kotlin.math.floor(position)), quiet = !force)
    }
    private fun finished() { val i = item ?: return; sleep = Sleep.OFF; position = duration; session.save(i.id, ProgressUpdate(100.0, audioPositionSeconds = duration, status = "finished")) }
    fun close() {
        if (item == null) return
        save(true); opening?.cancel(); ticker?.cancel(); exo.stop(); exo.clearMediaItems()
        controller?.let { MediaController.releaseFuture(it) }; controller = null
        item = null; timeline = null; position = 0.0; error = null; sleep = Sleep.OFF; loading = false
    }
}

@OptIn(UnstableApi::class)
class PlaybackService : MediaSessionService() {
    private var media: MediaSession? = null
    override fun onCreate() {
        super.onCreate()
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        media = MediaSession.Builder(this, com.omiegfx.trove.session.player.exo).setSessionActivity(open).build()
    }
    override fun onGetSession(info: MediaSession.ControllerInfo) = media
    override fun onTaskRemoved(rootIntent: Intent?) { if (!com.omiegfx.trove.session.player.playing) stopSelf() }
    // The player outlives the service, so only the session goes.
    override fun onDestroy() { media?.release(); media = null; super.onDestroy() }
}
