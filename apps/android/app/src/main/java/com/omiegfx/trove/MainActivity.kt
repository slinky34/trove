package com.omiegfx.trove

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp

val Ruby = Color(0xFFFA2D48)
internal val Dark = darkColorScheme(primary = Color(0xFFFF5268), onPrimary = Color.White, primaryContainer = Color(0xFF5A1020), onPrimaryContainer = Color(0xFFFFDADF), secondaryContainer = Color(0xFF3B1A22), onSecondaryContainer = Color(0xFFFFDADF),
    background = Color(0xFF0A0D13), surface = Color(0xFF0A0D13), surfaceContainer = Color(0xFF131823), surfaceContainerHigh = Color(0xFF1A2030), surfaceContainerHighest = Color(0xFF222A3B), onBackground = Color(0xFFE9ECF2), onSurface = Color(0xFFE9ECF2), onSurfaceVariant = Color(0xFF9AA3B5))
internal val Light = lightColorScheme(primary = Color(0xFFD81E3A), onPrimary = Color.White, primaryContainer = Color(0xFFFFDADF), onPrimaryContainer = Color(0xFF410010), secondaryContainer = Color(0xFFFFE1E5), onSecondaryContainer = Color(0xFF410010),
    background = Color.White, surface = Color.White, surfaceContainer = Color(0xFFF5F5F8), surfaceContainerHigh = Color(0xFFEFEFF3), surfaceContainerHighest = Color(0xFFE6E6EB))

sealed interface Screen {
    data object Home : Screen; data object Libraries : Screen; data object Search : Screen; data object Requests : Screen; data object Settings : Screen; data object Downloads : Screen; data object Tracking : Screen; data object MyLibraries : Screen
    data class MyLibraryDetail(val id: Int) : Screen; data class DownloadedSeries(val id: Int, val name: String, val media: MediaType = MediaType.COMIC) : Screen; data class DownloadParts(val id: Int, val name: String) : Screen; data class LibraryItems(val library: Library) : Screen; data class ShelfItems(val shelf: Shelf) : Screen; data class Detail(val id: Int) : Screen; data class Series(val id: Int) : Screen; data class Podcast(val feed: PodcastFeed) : Screen
    data object Music : Screen; data object Artists : Screen; data object Albums : Screen; data object Playlists : Screen; data class SongList(val loved: Boolean) : Screen; data class AlbumDetail(val id: Int) : Screen; data class ArtistPage(val id: Int) : Screen; data class MusicSearch(val words: String) : Screen; data object KeptMusic : Screen; data class KeptSongs(val key: String) : Screen; data class PlaylistPage(val id: Int) : Screen
}
private enum class Tab(val label: String, val icon: ImageVector, val root: Screen) {
    HOME("Home", Icons.Filled.Home, Screen.Home), LIBRARY("Library", Icons.Filled.LibraryBooks, Screen.Libraries), MUSIC("Music", Icons.Filled.MusicNote, Screen.Music), SEARCH("Search", Icons.Filled.Search, Screen.Search),
    REQUESTS("Requests", Icons.Filled.AddComment, Screen.Requests), SETTINGS("Settings", Icons.Filled.Settings, Screen.Settings)
}

class Nav {
    private val stacks = Tab.entries.associateWith { mutableStateListOf(it.root) }
    private var tab by mutableStateOf(Tab.HOME)
    var reading by mutableStateOf<Pair<Int, ReaderKind>?>(null)
    var player by mutableStateOf(false)
    val current get() = stacks.getValue(tab).last()
    val depth get() = stacks.getValue(tab).size
    val tabIndex get() = tab.ordinal
    /** Five fit on a phone. With music, requests are found under Library. */
    val shown get() = if (session.hasMusic) listOf(0, 1, 2, 3, 5) else listOf(0, 1, 3, 4, 5)
    fun go(s: Screen) { stacks.getValue(tab).add(s) }
    fun back() { val s = stacks.getValue(tab); if (s.size > 1) s.removeAt(s.lastIndex) else tab = Tab.HOME }
    fun choose(i: Int) { val t = Tab.entries[i]; if (t == tab) stacks.getValue(t).let { while (it.size > 1) it.removeAt(it.lastIndex) } else tab = t }
    val atHome get() = tab == Tab.HOME && depth == 1
    fun open(item: Item) { when (val k = item.readerKind) { null -> {}; ReaderKind.AUDIO -> { session.player.play(item); player = true }; else -> reading = item.id to k } }
}
val LocalNav = staticCompositionLocalOf<Nav> { error("no nav") }

class MainActivity : ComponentActivity() {
    private val ask = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
    override fun onCreate(state: Bundle?) {
        super.onCreate(state); enableEdgeToEdge(); if (state == null) handle(intent)
        setContent {
            MaterialTheme(if (isSystemInDarkTheme()) Dark else Light) {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    when (session.phase) {
                        Session.Phase.STARTING -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
                        Session.Phase.SIGNED_OUT -> SignInScreen()
                        Session.Phase.READY -> Main { if (Build.VERSION.SDK_INT >= 33) ask.launch(Manifest.permission.POST_NOTIFICATIONS) }
                    }
                }
            }
        }
    }
    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); handle(intent) }
    override fun onStart() { super.onStart(); session.refresh(); session.remote.start() }
    override fun onStop() { super.onStop(); session.remote.stop() }
    private fun handle(i: Intent?) {
        val u = i?.data ?: return; if (u.scheme != "trove") return
        // A book picked from a widget.
        if (u.host == "open") { session.wanted = u.lastPathSegment?.toIntOrNull(); i.data = null; return }
        val code = u.getQueryParameter("code"); val error = u.getQueryParameter("error")
        when (u.host) { "sso" -> session.finishSso(code, error); "drive" -> session.finishDrive(code, error); else -> return }
        i.data = null
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable private fun Main(askNotifications: () -> Unit) {
    val nav = remember { Nav() }; val holder = rememberSaveableStateHolder()
    var asked by remember { mutableStateOf(false) }
    // Asked for when something first plays, since that's what the notification is for.
    LaunchedEffect(nav.player, session.songs.playing) { if ((nav.player || session.songs.playing) && !asked) { asked = true; askNotifications() } }
    LaunchedEffect(session.wanted) {
        val id = session.wanted ?: return@LaunchedEffect
        val item = try { session.client?.item(id) } catch (e: TroveError) { session.downloads.saved[id]?.item }
        session.wanted = null
        if (item?.readerKind != null) { if (item.readerKind == ReaderKind.AUDIO) nav.reading = null else nav.player = false; nav.open(item) }
        // Its page says what's wrong, and has a way to try again.
        else { nav.reading = null; nav.player = false; nav.go(Screen.Detail(id)) }
    }
    // Signed in after the app was opened.
    LaunchedEffect(session.client) { session.remote.start() }
    // The widgets on the home screen show your new place.
    LaunchedEffect(session.saves) { if (session.saves > 0) Feed.changed(session.app) }
    CompositionLocalProvider(LocalNav provides nav, LocalFold provides currentFold()) {
        BackHandler(!nav.atHome && nav.reading == null && !nav.player) { nav.back() }
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val wide = maxWidth >= 640.dp
            val typing = WindowInsets.isImeVisible
            Row(Modifier.fillMaxSize().imePadding()) {
                if (wide) NavigationRail { nav.shown.forEach { i -> val t = Tab.entries[i]; NavigationRailItem(nav.tabIndex == i, { nav.choose(i) }, { Icon(t.icon, null) }, label = { Text(t.label) }) } }
                Column(Modifier.weight(1f)) {
                    Box(Modifier.weight(1f)) { val s = nav.current; holder.SaveableStateProvider("${nav.tabIndex}/${nav.depth}/$s") { ScreenFor(s) } }
                    val bar = if (wide) Modifier.navigationBarsPadding() else Modifier
                    // With the keyboard up there's little room left, and it's for what is being typed.
                    if (typing) {} else if (session.remote.screen != null) TvBar(bar) { nav.player = true } else if (session.player.item != null) MiniPlayer(bar) { nav.player = true } else SongBar(bar) { nav.player = true }
                    if (!wide && !typing) NavigationBar { nav.shown.forEach { i -> val t = Tab.entries[i]; NavigationBarItem(nav.tabIndex == i, { nav.choose(i) }, { Icon(t.icon, null) }, label = { Text(t.label, maxLines = 1) }) } }
                }
            }
            if (nav.player) { if (session.remote.screen != null) RemoteScreen { nav.player = false } else if (session.player.item == null && session.songs.song != null) SongScreen { nav.player = false } else PlayerScreen { nav.player = false } }
            nav.reading?.let { (id, kind) ->
                val close = { nav.reading = null }
                key(id) { when (kind) { ReaderKind.COMIC, ReaderKind.EPUB -> WebReader(id, kind, { nav.reading = it to ReaderKind.PDF }, close); ReaderKind.PDF -> PdfReader(id, close); ReaderKind.AUDIO -> {} } }
            }
        }
    }
}

@Composable private fun ScreenFor(s: Screen) = when (s) {
    Screen.Home -> HomeScreen(); Screen.Libraries -> LibrariesScreen(); Screen.Search -> SearchScreen(); Screen.Requests -> RequestsScreen(); Screen.Settings -> SettingsScreen(); Screen.Downloads -> DownloadsScreen(); Screen.Tracking -> TrackingScreen(); Screen.MyLibraries -> MyLibrariesScreen()
    is Screen.DownloadedSeries -> DownloadedSeriesScreen(s.id, s.name, s.media); is Screen.DownloadParts -> DownloadPartsScreen(s.id, s.name)
    is Screen.MyLibraryDetail -> MyLibraryScreen(s.id)
    is Screen.LibraryItems -> LibraryScreen(s.library); is Screen.ShelfItems -> ShelfScreen(s.shelf); is Screen.Detail -> ItemScreen(s.id); is Screen.Series -> SeriesScreen(s.id); is Screen.Podcast -> PodcastScreen(s.feed)
    Screen.Music -> MusicScreen(); is Screen.MusicSearch -> MusicScreen(s.words); Screen.KeptMusic -> KeptMusicScreen(); is Screen.KeptSongs -> KeptSongsScreen(s.key); Screen.Artists -> ArtistsScreen(); Screen.Albums -> AlbumsScreen(); Screen.Playlists -> PlaylistsScreen(); is Screen.SongList -> SongsScreen(s.loved); is Screen.AlbumDetail -> AlbumScreen(s.id); is Screen.ArtistPage -> ArtistScreen(s.id); is Screen.PlaylistPage -> PlaylistScreen(s.id)
}
