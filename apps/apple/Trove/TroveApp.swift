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
                    if now == .active { session.tv.start(); Task { await session.refresh() } }
                    if now == .background { session.tv.stop(); WidgetCenter.shared.reloadAllTimelines() }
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
                Divider()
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

enum Place: Hashable { case home, books, library(Library), podcasts, search, requests, downloads, mine, settings }
enum Route: Hashable { case item(Int), books, logBook(Int), series(Int), podcast(PodcastFeed), library(Library), shelf(Shelf), tag(String), libraries, podcasts, downloads, tracking, mine, myLibrary(Int), downloaded(Int, String), parts(Int, String) }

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
    /// What was last searched for, kept when the screen is folded.
    var search = ""
    var spot = Spot()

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
        .onChange(of: session.phase) { _, now in if now == .ready { session.tv.start() } else { router.reading = nil; router.showPlayer = false; router.search = ""; router.spot = Spot() } }
    }
}

/// Where you are, kept while the screen changes between tabs (a phone, or a folded one) and the sidebar.
struct Spot: Equatable {
    enum Tab: Hashable { case home, library, search, requests, settings }
    var tab = Tab.home
    var place: Place? = .home
    var paths: [Tab: [Route]] = [:]
    var path: [Route] = []
    /// Which of the two is showing. The other one may still report changes while it goes away: those don't count.
    var compact: Bool?

    /// Opens a page on top of what's showing. For buttons in a list, where a link would become a row of its own.
    mutating func go(_ r: Route) { if compact == false { path.append(r) } else { paths[tab, default: []].append(r) } }

    /// The sidebar's place for what the tabs show.
    mutating func open() {
        path = paths[tab] ?? []
        switch tab {
        case .home: place = .home
        case .search: place = .search
        case .requests: place = .requests
        case .settings: place = .settings
        case .library:
            switch path.first {
            case .library(let l)?: place = l.mediaType == .podcast ? .podcasts : .library(l)
            case .podcasts?: place = .podcasts
            case .books?: place = .books
            case .downloads?: place = .downloads
            case .mine?: place = .mine
            default: place = .home; return
            }
            path.removeFirst()
        }
    }

    /// The tab, and the way into it, for what the sidebar shows.
    mutating func close() {
        switch place ?? .home {
        case .home: tab = .home; paths[.home] = path
        case .search: tab = .search; paths[.search] = path
        case .requests: tab = .requests; paths[.requests] = path
        case .settings: tab = .settings; paths[.settings] = path
        case .library(let l): tab = .library; paths[.library] = [.library(l)] + path
        case .podcasts: tab = .library; paths[.library] = [.podcasts] + path
        case .books: tab = .library; paths[.library] = [.books] + path
        case .downloads: tab = .library; paths[.library] = [.downloads] + path
        case .mine: tab = .library; paths[.library] = [.mine] + path
        }
    }
}

struct MainView: View {
    @Environment(AppSession.self) private var session
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var width
    #endif
    @Environment(Router.self) private var router
    @State private var libraries: [Library] = []
    @State private var asked = false

    private var compact: Bool {
        #if os(iOS)
        width == .compact
        #else
        false
        #endif
    }

    var body: some View {
        Group { if router.spot.compact ?? compact { tabs } else { split } }
            .onChange(of: compact, initial: true) { _, now in
                if let was = router.spot.compact, was != now { if now { router.spot.close() } else { router.spot.open() } }
                router.spot.compact = now
            }
            .task(id: [session.offline ? 1 : 0, router.changes]) { if let l = try? await session.client?.libraries() { libraries = l.filter(\.enabled) }; if !Task.isCancelled { asked = true } }
    }

    private func stack(_ path: Binding<[Route]>, _ root: some View) -> some View {
        NavigationStack(path: path) { root.navigationDestination(for: Route.self) { RouteView(route: $0) } }
    }
    /// Beside a sidebar, a page that's opened covers whatever was put around the stack, so each page has the player bar itself.
    private func pages(_ path: Binding<[Route]>, _ root: some View) -> some View {
        NavigationStack(path: path) {
            root.safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }
                .navigationDestination(for: Route.self) { RouteView(route: $0).safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() } }
        }
    }

    private func path(_ t: Spot.Tab) -> Binding<[Route]> { Binding { router.spot.paths[t] ?? [] } set: { if router.spot.compact != false { router.spot.paths[t] = $0 } } }

    private var tabs: some View {
        TabView(selection: Binding { router.spot.tab } set: { if router.spot.compact != false { router.spot.tab = $0 } }) {
            stack(path(.home), HomeView(libraries: libraries, known: asked)).safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }.tabItem { Label("Home", systemImage: "house") }.tag(Spot.Tab.home)
            stack(path(.library), LibrariesView(libraries: libraries)).safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }.tabItem { Label("Library", systemImage: "books.vertical") }.tag(Spot.Tab.library)
            stack(path(.search), SearchView()).safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }.tabItem { Label("Search", systemImage: "magnifyingglass") }.tag(Spot.Tab.search)
            stack(path(.requests), RequestsView()).safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }.tabItem { Label("Requests", systemImage: "plus.bubble") }.tag(Spot.Tab.requests)
            stack(path(.settings), SettingsView()).safeAreaInset(edge: .bottom, spacing: 0) { MiniPlayer() }.tabItem { Label("Settings", systemImage: "gearshape") }.tag(Spot.Tab.settings)
        }
    }

    private var split: some View {
        NavigationSplitView {
            List(selection: Binding { router.spot.place } set: { if router.spot.compact != true, let to = $0, to != router.spot.place { router.spot.place = to; router.spot.path = [] } }) {
                Label("Home", systemImage: "house").tag(Place.home)
                Label("Search", systemImage: "magnifyingglass").tag(Place.search)
                Label("My books", systemImage: "text.book.closed").tag(Place.books)
                Section("Libraries") {
                    ForEach(libraries) { l in
                        Label(l.name, systemImage: l.mediaType.symbol).tag(l.mediaType == .podcast ? Place.podcasts : Place.library(l))
                    }
                }
                Section("You") {
                    if session.ownLibraries || libraries.contains(where: { $0.mine == true }) { Label("My libraries", systemImage: "folder.badge.person.crop").tag(Place.mine) }
                    Label("Requests", systemImage: "plus.bubble").tag(Place.requests)
                    Label("Downloads", systemImage: "arrow.down.circle").tag(Place.downloads)
                    Label("Settings", systemImage: "gearshape").tag(Place.settings)
                }
            }
            .navigationTitle("Trove")
            .navigationSplitViewColumnWidth(min: 190, ideal: 220)
        } detail: {
            pages(Binding { router.spot.path } set: { if router.spot.compact != true { router.spot.path = $0 } }, Group {
                switch router.spot.place ?? .home {
                case .home: HomeView(libraries: libraries, known: asked)
                case .library(let l): LibraryView(library: l)
                case .podcasts: PodcastsView()
                case .books: MyBooksView()
                case .search: SearchView()
                case .requests: RequestsView()
                case .downloads: DownloadsView()
                case .mine: MyLibrariesView()
                case .settings: SettingsView()
                }
            })
            .id(router.spot.place)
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
        case .library(let l): if l.mediaType == .podcast { PodcastsView(library: l) } else { LibraryView(library: l) }
        case .shelf(let s): ShelfView(shelf: s)
        case .tag(let t): TitlesView(tag: t)
        case .libraries: LibrariesView(libraries: [])
        case .podcasts: PodcastsView()
        case .books: MyBooksView()
        case .logBook(let id): LogBookView(id: id)
        case .downloads: DownloadsView()
        case .tracking: TrackingView()
        case .mine: MyLibrariesView()
        case .myLibrary(let id): MyLibraryView(id: id)
        case .downloaded(let id, let name): DownloadedSeriesView(id: id, name: name)
        case .parts(let id, let name): DownloadPartsView(id: id, name: name)
        }
    }
}
