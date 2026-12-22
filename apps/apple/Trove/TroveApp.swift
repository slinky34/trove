import SwiftUI
import TroveKit
import WidgetKit

@main
struct TroveApp: App {
    @State private var session = AppSession.shared
    @State private var router = Router()
    @Environment(\.scenePhase) private var scene

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(session)
                .environment(router)
                .tint(Theme.accent)
                .task { await session.start() }
                .onChange(of: scene) { _, now in
                    if now == .active { Task { await session.refresh() } }
                    if now == .background { WidgetCenter.shared.reloadAllTimelines() }
                }
                .onChange(of: [session.phase == .ready ? 1 : 0, router.closed]) { WidgetCenter.shared.reloadAllTimelines() }
                .onOpenURL { url in if let id = WidgetFeed.opened(url) { router.wanted = id } }
                // On a Mac, a widget's book opens in the window that's already there.
                .handlesExternalEvents(preferring: ["*"], allowing: ["*"])
                #if os(macOS)
                .frame(minWidth: 760, minHeight: 520)
                #endif
        }
        #if os(macOS)
        .defaultSize(width: 1180, height: 780)
        .commands {
            CommandMenu("Playback") {
                Button(session.player.playing ? "Pause" : "Play") { session.player.toggle() }.keyboardShortcut("p").disabled(session.player.item == nil)
                Button("Forward 30 Seconds") { session.player.skip(30) }.keyboardShortcut(.rightArrow, modifiers: [.command, .shift]).disabled(session.player.item == nil)
                Button("Back 15 Seconds") { session.player.skip(-15) }.keyboardShortcut(.leftArrow, modifiers: [.command, .shift]).disabled(session.player.item == nil)
            }
        }
        #endif
    }
}

extension AppSession {
    /// One sign-in and one player for the windows and the car, whichever opens first.
    static let shared: AppSession = {
        let s = AppSession()
        s.player.makeArtwork = nowPlayingArtwork
        return s
    }()
}

enum Place: Hashable { case home, library(Library), podcasts, search, requests, downloads, mine, settings }
enum Route: Hashable { case item(Int), series(Int), podcast(PodcastFeed), library(Library), shelf(Shelf), libraries, podcasts, downloads, tracking, mine, myLibrary(Int) }

struct OpenBook: Equatable, Identifiable { let id: Int; let kind: ReaderKind }

@MainActor @Observable
final class Router {
    var reading: OpenBook?
    var showPlayer = false
    /// Goes up when a reader closes, so the screens behind it show your new place.
    private(set) var closed = 0

    func open(_ item: Item, _ session: AppSession) {
        switch item.readerKind {
        case .audio: Task { await session.player.play(item) }; showPlayer = true
        case let kind?: reading = OpenBook(id: item.id, kind: kind)
        case nil: break
        }
    }
    /// Goes up when libraries or what's in them change here, so lists load again.
    var changes = 0

    /// A book picked from a widget, waiting for the sign-in to be ready.
    var wanted: Int?
    func openWanted(_ session: AppSession) async {
        guard session.phase == .ready, let id = wanted else { return }
        wanted = nil
        var item = session.downloads.saved[id]?.item
        if let fresh = try? await session.client?.item(id) { item = fresh }
        guard let item, item.readerKind != nil else { return }
        if showPlayer, item.readerKind != .audio { showPlayer = false }
        if item.readerKind == .audio { reading = nil }
        if reading?.id != id { open(item, session) }
    }

    func closeReader() { reading = nil }
    /// Called once a reader's last save has finished, so what reloads is up to date.
    func saved(_ work: Task<Void, Never>?) { Task { await work?.value; closed += 1 } }
}

struct RootView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router

    var body: some View {
        @Bindable var router = router
        ZStack {
            Group {
                switch session.phase {
                case .starting: ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
                case .signedOut: SignInView()
                case .ready: MainView()
                }
            }
            .accessibilityHidden(router.reading != nil)
            if let book = router.reading {
                Group {
                    switch book.kind {
                    case .comic, .epub: WebReader(book: book)
                    case .pdf: PdfReader(id: book.id)
                    case .audio: EmptyView()
                    }
                }
                .id(book.id)
                .transition(.opacity)
                .zIndex(1)
            }
        }
        .animation(.easeInOut(duration: 0.2), value: router.reading)
        .sheet(isPresented: $router.showPlayer) { PlayerView().environment(session).environment(router) }
        .task(id: [router.wanted ?? 0, session.phase == .ready ? 1 : 0]) { await router.openWanted(session) }
        .onChange(of: router.showPlayer) { _, open in if !open { router.saved(session.player.saveNow()) } }
        .onChange(of: session.phase) { _, now in if now != .ready { router.reading = nil; router.showPlayer = false } }
    }
}

struct MainView: View {
    @Environment(AppSession.self) private var session
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var width
    #endif
    @Environment(Router.self) private var router
    @State private var libraries: [Library] = []
    @State private var place: Place? = .home

    private var compact: Bool {
        #if os(iOS)
        width == .compact
        #else
        false
        #endif
    }

    var body: some View {
        Group { if compact { tabs } else { split } }
            .task(id: [session.offline ? 1 : 0, router.changes]) { if let l = try? await session.client?.libraries() { libraries = l.filter(\.enabled) } }
    }

    private func stack(_ root: some View) -> some View {
        NavigationStack { root.navigationDestination(for: Route.self) { RouteView(route: $0) } }
    }

    private var tabs: some View {
        TabView {
            Group {
                stack(HomeView(libraries: libraries)).tabItem { Label("Home", systemImage: "house") }
                stack(LibrariesView(libraries: libraries)).tabItem { Label("Library", systemImage: "books.vertical") }
                stack(SearchView()).tabItem { Label("Search", systemImage: "magnifyingglass") }
                stack(RequestsView()).tabItem { Label("Requests", systemImage: "plus.bubble") }
                stack(SettingsView()).tabItem { Label("Settings", systemImage: "gearshape") }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }
        }
    }

    private var split: some View {
        NavigationSplitView {
            List(selection: $place) {
                Label("Home", systemImage: "house").tag(Place.home)
                Label("Search", systemImage: "magnifyingglass").tag(Place.search)
                Section("Libraries") {
                    ForEach(libraries) { l in
                        Label(l.name, systemImage: l.mediaType.symbol).tag(l.mediaType == .podcast ? Place.podcasts : Place.library(l))
                    }
                }
                Section("You") {
                    Label("My libraries", systemImage: "folder.badge.person.crop").tag(Place.mine)
                    Label("Requests", systemImage: "plus.bubble").tag(Place.requests)
                    Label("Downloads", systemImage: "arrow.down.circle").tag(Place.downloads)
                    Label("Settings", systemImage: "gearshape").tag(Place.settings)
                }
            }
            .navigationTitle("Trove")
            .navigationSplitViewColumnWidth(min: 190, ideal: 220)
        } detail: {
            stack(Group {
                switch place ?? .home {
                case .home: HomeView(libraries: libraries)
                case .library(let l): LibraryView(library: l)
                case .podcasts: PodcastsView()
                case .search: SearchView()
                case .requests: RequestsView()
                case .downloads: DownloadsView()
                case .mine: MyLibrariesView()
                case .settings: SettingsView()
                }
            })
            .id(place)
            .safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }
        }
    }
}

struct RouteView: View {
    let route: Route
    var body: some View {
        switch route {
        case .item(let id): ItemView(id: id)
        case .series(let id): SeriesView(id: id)
        case .podcast(let f): PodcastView(feed: f)
        case .library(let l): if l.mediaType == .podcast { PodcastsView() } else { LibraryView(library: l) }
        case .shelf(let s): ShelfView(shelf: s)
        case .libraries: LibrariesView(libraries: [])
        case .podcasts: PodcastsView()
        case .downloads: DownloadsView()
        case .tracking: TrackingView()
        case .mine: MyLibrariesView()
        case .myLibrary(let id): MyLibraryView(id: id)
        }
    }
}
