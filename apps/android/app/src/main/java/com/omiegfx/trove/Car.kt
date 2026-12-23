package com.omiegfx.trove

import android.app.PendingIntent
import android.content.ContentProvider
import android.content.ContentValues
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.ParcelFileDescriptor
import androidx.annotation.OptIn
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player as Media3Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.common.ForwardingSimpleBasePlayer
import androidx.media3.session.CommandButton
import androidx.media3.session.LibraryResult
import androidx.media3.session.MediaConstants
import androidx.media3.session.MediaLibraryService
import androidx.media3.session.MediaSession
import androidx.media3.session.SessionCommand
import androidx.media3.session.SessionError
import androidx.media3.session.SessionResult
import com.google.common.collect.ImmutableList
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import com.google.common.util.concurrent.SettableFuture
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import okhttp3.Request
import java.io.File
import java.io.FileNotFoundException

/** What the car, the lock screen and headphones see: next and previous move by chapter, however many files a book is in. */
@OptIn(UnstableApi::class)
class ChapterPlayer(private val player: Player) : ForwardingSimpleBasePlayer(player.exo) {
    override fun getState(): State = super.getState().let { s ->
        s.buildUpon().setAvailableCommands(s.availableCommands.buildUpon().addAll(Media3Player.COMMAND_SEEK_TO_NEXT, Media3Player.COMMAND_SEEK_TO_PREVIOUS)
            .removeAll(Media3Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM, Media3Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM).build()).build()
    }
    override fun handleSeek(mediaItemIndex: Int, positionMs: Long, seekCommand: Int): ListenableFuture<*> = when (seekCommand) {
        Media3Player.COMMAND_SEEK_TO_NEXT -> { player.nextChapter(); Futures.immediateVoidFuture() }
        Media3Player.COMMAND_SEEK_TO_PREVIOUS -> { player.previousChapter(); Futures.immediateVoidFuture() }
        else -> super.handleSeek(mediaItemIndex, positionMs, seekCommand)
    }
}

/** The names of things in the car's lists. */
object CarId {
    const val ROOT = "root"; const val CONTINUE = "continue"; const val BOOKS = "books"; const val PODCASTS = "podcasts"; const val DOWNLOADS = "downloads"
    const val MUSIC = "music"; const val PLAYLISTS = "playlists"; const val LOVED = "loved"; const val ARTISTS = "artists"; const val ALBUMS = "albums"; const val SHUFFLE = "shuffle"
    fun item(id: Int) = "item:$id"
    fun song(id: Int) = "song:$id"
    /** A song in a list, so that picking it lines up the rest. */
    fun song(id: Int, list: String) = "song:$id@$list"
    fun songIn(id: String): Pair<Int, String?>? = number("song", id.substringBefore('@'))?.let { it to id.substringAfter('@', "").ifEmpty { null } }
    fun album(id: Int) = "album:$id"
    fun artist(id: Int) = "artist:$id"
    fun playlist(id: Int) = "playlist:$id"
    fun library(id: Int) = "library:$id"
    fun feed(series: Int) = "feed:$series"
    fun number(kind: String, id: String) = id.removePrefix("$kind:").takeIf { it != id }?.toIntOrNull()
}

/** Keeps playback going in the background, and gives Android Auto its lists of books and podcasts. */
@OptIn(UnstableApi::class)
class PlaybackService : MediaLibraryService() {
    private var media: MediaLibrarySession? = null
    private val trove get() = com.omiegfx.trove.session
    private val back = SessionCommand("com.omiegfx.trove.BACK", Bundle.EMPTY)
    private val forward = SessionCommand("com.omiegfx.trove.FORWARD", Bundle.EMPTY)

    private val loved = SessionCommand("com.omiegfx.trove.LOVED", Bundle.EMPTY)
    private val shuffle = SessionCommand("com.omiegfx.trove.SHUFFLE", Bundle.EMPTY)
    private val repeat = SessionCommand("com.omiegfx.trove.REPEAT", Bundle.EMPTY)
    /** What was found for the last search, so that picking a song from it goes on to the others. */
    private var sung = emptyList<Song>()

    private fun buttons(): ImmutableList<CommandButton> {
        val songs = trove.songs
        if (!songs.active) return ImmutableList.of(
            CommandButton.Builder(CommandButton.ICON_SKIP_BACK_15).setDisplayName("Back 15 seconds").setSessionCommand(back).build(),
            CommandButton.Builder(CommandButton.ICON_SKIP_FORWARD_30).setDisplayName("Forward 30 seconds").setSessionCommand(forward).build())
        val heart = songs.song?.let(songs::loved) == true; val mixed = songs.queue.shuffle
        return ImmutableList.of(
            CommandButton.Builder(if (heart) CommandButton.ICON_HEART_FILLED else CommandButton.ICON_HEART_UNFILLED).setDisplayName(if (heart) "Remove from favourites" else "Add to favourites").setSessionCommand(loved).build(),
            CommandButton.Builder(if (mixed) CommandButton.ICON_SHUFFLE_ON else CommandButton.ICON_SHUFFLE_OFF).setDisplayName(if (mixed) "Shuffle is on" else "Shuffle is off").setSessionCommand(shuffle).build(),
            CommandButton.Builder(when (songs.repeat) { Media3Player.REPEAT_MODE_ONE -> CommandButton.ICON_REPEAT_ONE; Media3Player.REPEAT_MODE_ALL -> CommandButton.ICON_REPEAT_ALL; else -> CommandButton.ICON_REPEAT_OFF }).setDisplayName("Repeat").setSessionCommand(repeat).build())
    }
    /** One session for both: it holds whichever is playing. */
    private fun fit() { val m = media ?: return; val p = if (trove.songs.active) trove.songs.forCar else trove.player.forCar; if (m.player !== p) m.player = p; m.setMediaButtonPreferences(buttons()) }

    override fun onCreate() {
        super.onCreate()
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        media = MediaLibrarySession.Builder(this, if (trove.songs.active) trove.songs.forCar else trove.player.forCar, Lists()).setSessionActivity(open).setMediaButtonPreferences(buttons()).build()
        trove.songs.changed = ::fit
    }
    override fun onGetSession(info: MediaSession.ControllerInfo) = media
    override fun onTaskRemoved(rootIntent: Intent?) { if (!trove.player.playing && !trove.songs.playing) stopSelf() }
    // The player outlives the service, so only the session goes.
    override fun onDestroy() { trove.songs.changed = null; media?.release(); media = null; super.onDestroy() }

    private fun <T> future(work: suspend () -> T): ListenableFuture<T> = SettableFuture.create<T>().also { f ->
        trove.scope.launch { try { f.set(work()) } catch (e: CancellationException) { f.cancel(false); throw e } catch (e: Exception) { f.setException(e) } }
    }
    private fun folder(id: String, title: String, type: Int, covers: Boolean = false) = MediaItem.Builder().setMediaId(id).setMediaMetadata(
        MediaMetadata.Builder().setTitle(title).setIsBrowsable(true).setIsPlayable(false).setMediaType(type)
            .setExtras(Bundle().apply { putInt(MediaConstants.EXTRAS_KEY_CONTENT_STYLE_PLAYABLE, if (covers) MediaConstants.EXTRAS_VALUE_CONTENT_STYLE_GRID_ITEM else MediaConstants.EXTRAS_VALUE_CONTENT_STYLE_LIST_ITEM) }).build()).build()

    private inner class Lists : MediaLibrarySession.Callback {
        /** The lists name what's in your library, so only the system, a car and this app may read them. */
        private fun allowed(s: MediaSession, c: MediaSession.ControllerInfo) = c.isTrusted || c.packageName == packageName || s.isAutoCompanionController(c) || s.isAutomotiveController(c) || s.isMediaNotificationController(c)

        override fun onConnect(s: MediaSession, c: MediaSession.ControllerInfo): MediaSession.ConnectionResult =
            MediaSession.ConnectionResult.AcceptedResultBuilder(s).setAvailableSessionCommands(MediaSession.ConnectionResult.DEFAULT_SESSION_AND_LIBRARY_COMMANDS.buildUpon().add(back).add(forward).add(loved).add(shuffle).add(repeat).build()).build()
        override fun onCustomCommand(s: MediaSession, c: MediaSession.ControllerInfo, command: SessionCommand, args: Bundle): ListenableFuture<SessionResult> {
            val songs = trove.songs
            when (command.customAction) {
                loved.customAction -> songs.song?.let { songs.love(it, !songs.loved(it)) }
                shuffle.customAction -> songs.shuffle(!songs.queue.shuffle)
                repeat.customAction -> songs.repeating(when (songs.repeat) { Media3Player.REPEAT_MODE_OFF -> Media3Player.REPEAT_MODE_ALL; Media3Player.REPEAT_MODE_ALL -> Media3Player.REPEAT_MODE_ONE; else -> Media3Player.REPEAT_MODE_OFF })
                back.customAction -> trove.player.skip(-15.0); forward.customAction -> trove.player.skip(30.0); else -> return Futures.immediateFuture(SessionResult(SessionError.ERROR_NOT_SUPPORTED)) }
            return Futures.immediateFuture(SessionResult(SessionResult.RESULT_SUCCESS))
        }

        override fun onGetLibraryRoot(s: MediaLibrarySession, c: MediaSession.ControllerInfo, params: LibraryParams?): ListenableFuture<LibraryResult<MediaItem>> =
            Futures.immediateFuture(if (allowed(s, c)) LibraryResult.ofItem(folder(CarId.ROOT, "Trove", MediaMetadata.MEDIA_TYPE_FOLDER_MIXED), params) else LibraryResult.ofError(SessionError.ERROR_PERMISSION_DENIED))

        override fun onGetItem(s: MediaLibrarySession, c: MediaSession.ControllerInfo, id: String): ListenableFuture<LibraryResult<MediaItem>> {
            val n = CarId.number("item", id); val song = CarId.songIn(id)?.first
            if (allowed(s, c) && song != null) return future { answer { trove.songs.queue.list.firstOrNull { it.song.id == song }?.let { LibraryResult.ofItem(entry(it.song, null, c), null) } ?: LibraryResult.ofError(SessionError.ERROR_BAD_VALUE) } }
            if (!allowed(s, c) || n == null) return Futures.immediateFuture(LibraryResult.ofError(SessionError.ERROR_BAD_VALUE))
            return future { answer { LibraryResult.ofItem(entry(find(n), c), null) } }
        }

        override fun onGetChildren(s: MediaLibrarySession, c: MediaSession.ControllerInfo, parent: String, page: Int, size: Int, params: LibraryParams?): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> {
            if (!allowed(s, c)) return Futures.immediateFuture(LibraryResult.ofError(SessionError.ERROR_PERMISSION_DENIED))
            return future { answer { LibraryResult.ofItemList(children(parent, c).page(page, size), params) } }
        }
        override fun onSearch(s: MediaLibrarySession, c: MediaSession.ControllerInfo, query: String, params: LibraryParams?): ListenableFuture<LibraryResult<Void>> {
            if (!allowed(s, c)) return Futures.immediateFuture(LibraryResult.ofError(SessionError.ERROR_PERMISSION_DENIED))
            return future { answer { s.notifySearchResultChanged(c, query, found(query, c).size, params); LibraryResult.ofVoid() } }
        }
        override fun onGetSearchResult(s: MediaLibrarySession, c: MediaSession.ControllerInfo, query: String, page: Int, size: Int, params: LibraryParams?): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> {
            if (!allowed(s, c)) return Futures.immediateFuture(LibraryResult.ofError(SessionError.ERROR_PERMISSION_DENIED))
            return future { answer { LibraryResult.ofItemList(found(query, c).page(page, size), params) } }
        }

        /** Picked in the car, or asked for out loud ("play Dune on Trove"). With nothing asked for, it's whatever you heard last. */
        override fun onSetMediaItems(s: MediaSession, c: MediaSession.ControllerInfo, items: List<MediaItem>, index: Int, positionMs: Long): ListenableFuture<MediaSession.MediaItemsWithStartPosition> = future {
            val asked = items.getOrNull(index.takeIf { it != C.INDEX_UNSET } ?: 0)
            val n = asked?.let { CarId.number("item", it.mediaId) }; val words = asked?.requestMetadata?.searchQuery
            if (asked?.mediaId == CarId.SHUFFLE) return@future sing(client().songs(sort = "random", limit = 1000).tracks)
            asked?.let { CarId.songIn(it.mediaId) }?.let { (id, list) -> val songs = lined(list); return@future sing(songs, maxOf(0, songs.indexOfFirst { it.id == id })) }
            // "Play Dune" is the book; anything with no book by that name is music.
            if (n == null && !words.isNullOrBlank()) return@future search(words).firstOrNull()?.takeIf { !trove.hasMusic || it.title.contains(words, true) }?.let { start(it) } ?: asked(words) ?: search(words).firstOrNull()?.let { start(it) } ?: throw TroveError(404, "There's nothing by that name.")
            if (n != null) start(find(n)) else last()
        }
        override fun onPlaybackResumption(s: MediaSession, c: MediaSession.ControllerInfo, isForPlayback: Boolean): ListenableFuture<MediaSession.MediaItemsWithStartPosition> =
            future { last() }
    }

    private suspend fun <T : Any> answer(work: suspend () -> LibraryResult<T>): LibraryResult<T> = try { work() } catch (e: TroveError) {
        LibraryResult.ofError(SessionError(if (e.code == 401) SessionError.ERROR_SESSION_AUTHENTICATION_EXPIRED else SessionError.ERROR_IO, e.message ?: "Trove can't be reached."))
    }
    private fun <T : Any> List<T>.page(page: Int, size: Int): ImmutableList<T> = ImmutableList.copyOf(if (size <= 0 || size == Int.MAX_VALUE) this else drop((page.toLong() * size).coerceAtMost(Int.MAX_VALUE.toLong()).toInt()).take(size))
    private fun client() = trove.client ?: throw TroveError(401, "Open Trove on your phone and sign in first.")
    private fun downloads() = client().let { trove.downloads.saved.values.map { it.item }.filter { it.mediaType.isAudio }.sortedBy { it.title.lowercase() } }
    private suspend fun find(id: Int) = client().let { c -> trove.downloads.saved[id]?.item ?: c.item(id) }
    private suspend fun search(q: String) = try { client().items(q = q, collapse = false, limit = 100).items.filter { it.mediaType.isAudio } }
        catch (e: TroveError) { if (e.temporary) downloads().filter { it.title.contains(q, true) || it.byline.contains(q, true) } else throw e }
    private suspend fun heard() = try { client().continueItems().filter { it.mediaType.isAudio } } catch (e: TroveError) { if (e.temporary) downloads().filter { it.progress?.going == true } else throw e }
    /** What's already open carries on from where it is, which the server may not have heard yet. */
    private suspend fun start(i: Item) = trove.player.let { p -> p.open(i, p.position.takeIf { p.item?.id == i.id && p.timeline != null }) }
    private suspend fun last(): MediaSession.MediaItemsWithStartPosition {
        trove.player.item?.let { return start(it) }
        trove.songs.again()?.let { return it }
        return start(heard().firstOrNull() ?: throw TroveError(404, "There's nothing to play."))
    }

    private fun sing(songs: List<Song>, at: Int = 0) = if (songs.isEmpty()) throw TroveError(404, "There's nothing to play.") else trove.songs.line(songs, at)
    /** The songs of a list the car was shown. */
    private suspend fun lined(list: String?): List<Song> = when {
        list == null -> sung
        list == CarId.LOVED -> client().songs(sort = "loved", loved = true, limit = 1000).tracks
        else -> CarId.number("album", list)?.let { client().album(it).tracks } ?: CarId.number("playlist", list)?.let { client().playlist(it).entries.mapNotNull { e -> e.track } } ?: emptyList()
    }
    /** Asked for by name: an artist, an album, a playlist or a song. */
    private suspend fun asked(words: String): MediaSession.MediaItemsWithStartPosition? {
        if (!trove.hasMusic) return null
        val c = client(); val f = c.searchMusic(words); fun same(s: String) = s.equals(words.trim(), true)
        f.artists.firstOrNull { same(it.name) }?.let { return sing(c.songs("random", artist = it.id, limit = 1000).tracks) }
        c.playlists().firstOrNull { same(it.name) }?.let { return sing(lined(CarId.playlist(it.id))) }
        f.albums.firstOrNull { same(it.title) }?.let { return sing(c.album(it.id).tracks) }
        if (f.tracks.isNotEmpty()) return sing(f.tracks)
        f.albums.firstOrNull()?.let { return sing(c.album(it.id).tracks) }
        return f.artists.firstOrNull()?.let { sing(c.songs("random", artist = it.id, limit = 1000).tracks) }
    }
    private suspend fun found(q: String, c: MediaSession.ControllerInfo): List<MediaItem> {
        val books = search(q).map { entry(it, c) }; if (!trove.hasMusic) return books
        val f = client().searchMusic(q); sung = f.tracks
        return f.tracks.map { entry(it, null, c) } + f.albums.map { entry(it, c) } + f.artists.map { entry(it, c) } + books
    }
    private fun lend(art: Uri?, c: MediaSession.ControllerInfo) = art?.also { if (c.packageName != packageName) runCatching { grantUriPermission(c.packageName, it, Intent.FLAG_GRANT_READ_URI_PERMISSION) } }
    private fun entry(s: Song, list: String?, c: MediaSession.ControllerInfo) = MediaItem.Builder().setMediaId(if (list == null) CarId.song(s.id) else CarId.song(s.id, list)).setMediaMetadata(MediaMetadata.Builder().setTitle(s.title).setArtist(s.artist).setSubtitle(s.artist).setAlbumTitle(s.album)
        .setArtworkUri(lend(s.cover?.let { Covers.album(s.albumId, it) }, c)).setIsBrowsable(false).setIsPlayable(true).setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC).build()).build()
    private fun shown(id: String, title: String, under: String?, art: CoverRef?, type: Int, c: MediaSession.ControllerInfo) = MediaItem.Builder().setMediaId(id).setMediaMetadata(MediaMetadata.Builder().setTitle(title).setSubtitle(under).setArtworkUri(lend(art?.let { Covers.album(it.albumId, it.cover) }, c)).setIsBrowsable(true).setIsPlayable(false).setMediaType(type).build()).build()
    private fun entry(a: Album, c: MediaSession.ControllerInfo) = shown(CarId.album(a.id), a.title, a.artist, a.cover?.let { CoverRef(a.id, it) }, MediaMetadata.MEDIA_TYPE_ALBUM, c)
    private fun entry(a: Artist, c: MediaSession.ControllerInfo) = shown(CarId.artist(a.id), a.name, null, a.cover, MediaMetadata.MEDIA_TYPE_ARTIST, c)
    private suspend fun music(parent: String, c: MediaSession.ControllerInfo): List<MediaItem>? = when (parent) {
        CarId.MUSIC -> listOf(MediaItem.Builder().setMediaId(CarId.SHUFFLE).setMediaMetadata(MediaMetadata.Builder().setTitle("Shuffle everything").setIsBrowsable(false).setIsPlayable(true).setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC).build()).build(),
            folder(CarId.PLAYLISTS, "Playlists", MediaMetadata.MEDIA_TYPE_FOLDER_PLAYLISTS), folder(CarId.LOVED, "Favourites", MediaMetadata.MEDIA_TYPE_PLAYLIST), folder(CarId.ALBUMS, "Albums", MediaMetadata.MEDIA_TYPE_FOLDER_ALBUMS), folder(CarId.ARTISTS, "Artists", MediaMetadata.MEDIA_TYPE_FOLDER_ARTISTS))
        CarId.PLAYLISTS -> client().playlists().filter { it.songs > 0 }.map { shown(CarId.playlist(it.id), it.name, null, it.covers.firstOrNull(), MediaMetadata.MEDIA_TYPE_PLAYLIST, c) }
        // Too many to scroll through at the wheel: what you played and added last, then the start of the rest.
        CarId.ALBUMS -> client().musicHome().let { h -> (h.recent + h.added + client().albums(limit = 200).albums).distinctBy { it.id }.map { entry(it, c) } }
        CarId.ARTISTS -> client().musicHome().let { h -> (h.artists + client().artists(limit = 200).artists).distinctBy { it.id }.map { entry(it, c) } }
        else -> CarId.number("artist", parent)?.let { client().artist(it).let { a -> (a.albums + a.appearsOn).map { x -> entry(x, c) } } }
            ?: if (parent == CarId.LOVED || CarId.number("album", parent) != null || CarId.number("playlist", parent) != null) lined(parent).map { entry(it, parent, c) } else null
    }

    private suspend fun children(parent: String, c: MediaSession.ControllerInfo): List<MediaItem> {
        val client = client(); music(parent, c)?.let { return it }
        return when (parent) {
            // A car shows four of these: downloads move in with the books when there's music.
            CarId.ROOT -> if (trove.hasMusic) listOf(folder(CarId.MUSIC, "Music", MediaMetadata.MEDIA_TYPE_FOLDER_MIXED), folder(CarId.CONTINUE, "Continue", MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS, true),
                folder(CarId.BOOKS, "Audiobooks", MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS, true), folder(CarId.PODCASTS, "Podcasts", MediaMetadata.MEDIA_TYPE_FOLDER_PODCASTS))
            else listOf(folder(CarId.CONTINUE, "Continue", MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS, true), folder(CarId.BOOKS, "Audiobooks", MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS, true),
                folder(CarId.PODCASTS, "Podcasts", MediaMetadata.MEDIA_TYPE_FOLDER_PODCASTS), folder(CarId.DOWNLOADS, "Downloads", MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS, true))
            CarId.CONTINUE -> heard().map { entry(it, c) }
            CarId.DOWNLOADS -> downloads().map { entry(it, c) }
            CarId.BOOKS -> (if (trove.hasMusic && downloads().isNotEmpty()) listOf(folder(CarId.DOWNLOADS, "Downloads", MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS, true)) else emptyList()) + client.libraries().filter { it.enabled && it.mediaType == MediaType.AUDIOBOOK }.let { l -> if (l.size == 1) books(l[0].id, c) else l.map { folder(CarId.library(it.id), it.name, MediaMetadata.MEDIA_TYPE_FOLDER_AUDIO_BOOKS, true) } }
            CarId.PODCASTS -> client.podcasts().mapNotNull { f -> f.seriesId?.let { folder(CarId.feed(it), f.title ?: "Podcast", MediaMetadata.MEDIA_TYPE_PODCAST) } }
            else -> CarId.number("library", parent)?.let { books(it, c) }
                ?: CarId.number("feed", parent)?.let { client.items(series = it, sort = "published", order = "desc", collapse = false, limit = 200).items.map { i -> entry(i, c) } }
                ?: emptyList()
        }
    }
    /** Every book, a page at a time: cars ask for a whole list at once. */
    private suspend fun books(library: Int, c: MediaSession.ControllerInfo): List<MediaItem> {
        val all = ArrayList<Item>()
        while (all.size < 1000) { val p = client().items(library = library, collapse = false, offset = all.size, limit = 200); all += p.items; if (p.items.isEmpty() || all.size >= p.total) break }
        return all.map { entry(it, c) }
    }
    private fun entry(i: Item, c: MediaSession.ControllerInfo): MediaItem {
        val art = if (i.hasCover) Covers.uri(i.id) else null
        // The car draws the covers itself, so it's given leave to read these ones and no others.
        if (art != null && c.packageName != packageName) runCatching { grantUriPermission(c.packageName, art, Intent.FLAG_GRANT_READ_URI_PERMISSION) }
        val percent = i.progress?.percent ?: 0.0; val finished = i.progress?.status == "finished"
        return MediaItem.Builder().setMediaId(CarId.item(i.id)).setMediaMetadata(MediaMetadata.Builder().setTitle(i.title).setArtist(i.byline).setSubtitle(i.byline).setArtworkUri(art).setIsBrowsable(false).setIsPlayable(true)
            .setMediaType(if (i.mediaType == MediaType.PODCAST) MediaMetadata.MEDIA_TYPE_PODCAST_EPISODE else MediaMetadata.MEDIA_TYPE_AUDIO_BOOK)
            .setExtras(Bundle().apply {
                putInt(MediaConstants.EXTRAS_KEY_COMPLETION_STATUS, if (finished) MediaConstants.EXTRAS_VALUE_COMPLETION_STATUS_FULLY_PLAYED else if (percent > 0) MediaConstants.EXTRAS_VALUE_COMPLETION_STATUS_PARTIALLY_PLAYED else MediaConstants.EXTRAS_VALUE_COMPLETION_STATUS_NOT_PLAYED)
                putDouble(MediaConstants.EXTRAS_KEY_COMPLETION_PERCENTAGE, if (finished) 1.0 else (percent / 100).coerceIn(0.0, 1.0))
            }).build()).build()
    }
}

/** Covers as files, because a car can't sign in to your server to fetch them. */
class Covers : ContentProvider() {
    companion object { fun uri(id: Int): Uri = Uri.parse("content://${BuildConfig.APPLICATION_ID}.covers/$id")
        fun album(id: Int, cover: String): Uri = Uri.parse("content://${BuildConfig.APPLICATION_ID}.covers/album/$id/${Uri.encode(cover)}") }
    override fun onCreate() = true
    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        val path = uri.pathSegments; val album = if (path.size == 3 && path[0] == "album") path[2] else null
        val id = (if (album != null) path[1] else uri.lastPathSegment)?.toIntOrNull(); val client = session.client
        if (mode != "r" || id == null || client == null) throw FileNotFoundException()
        val kept = (if (album == null) session.downloads.cover(id) else if (session.offline) session.music.cover(id) else null) ?: File(context!!.cacheDir, "covers/${client.base.host}-${client.base.port}-${if (album != null) "album-" else ""}$id").also { f ->
            if (f.exists() && System.currentTimeMillis() - f.lastModified() < 7 * 86_400_000L) return@also
            try {
                client.http.newCall(Request.Builder().url(if (album != null) client.albumCover(id, album) else client.cover(id)).build()).execute().use { r ->
                    if (!r.isSuccessful) throw FileNotFoundException()
                    f.parentFile?.mkdirs(); val part = File.createTempFile("cover", null, f.parentFile)
                    part.outputStream().use { r.body.byteStream().copyTo(it) }; part.renameTo(f)
                }
            } catch (e: java.io.IOException) { if (!f.exists()) throw FileNotFoundException(e.message) }
        }
        return ParcelFileDescriptor.open(kept, ParcelFileDescriptor.MODE_READ_ONLY)
    }
    override fun getType(uri: Uri) = "image/*"
    override fun query(u: Uri, p: Array<out String>?, s: String?, a: Array<out String>?, o: String?) = null
    override fun insert(u: Uri, v: ContentValues?) = null
    override fun delete(u: Uri, s: String?, a: Array<out String>?) = 0
    override fun update(u: Uri, v: ContentValues?, s: String?, a: Array<out String>?) = 0
}
