import SwiftUI
import TroveKit

@main
struct TroveTVApp: App {
    @State private var session = AppSession()
    @State private var router = TVRouter()
    @Environment(\.scenePhase) private var scene

    var body: some Scene {
        WindowGroup {
            Group {
                switch session.phase {
                case .starting: ProgressView()
                case .signedOut: TVSignIn()
                case .ready: TVMain()
                }
            }
            .environment(session).environment(router).tint(Theme.accent)
            .task { session.player.makeArtwork = nowPlayingArtwork; session.songs.makeArtwork = nowPlayingArtwork; await session.start() }
            .onChange(of: scene) { _, now in
                if now == .active { listen(); Task { await session.refresh() } }
                // Trove only keeps running behind other apps while it plays.
                if now == .background, !session.player.playing, !session.songs.playing { router.host.stop(leaving: true) }
            }
            .onChange(of: session.phase) { listen() }
        }
    }
}

extension TroveTVApp {
    /// Follows the remotes on this account's phones and computers.
    private func listen() {
        guard session.phase == .ready else { router.host.stop(); return }
        router.host.open = { [router, session] in router.open($0, session, at: $1) }
        router.host.showPlayer = { [router] in router.player() }
        router.host.start(session)
    }
}

struct TVBook: Identifiable, Equatable { let id: Int }
enum TVRoute: Hashable { case item(Int), series(Int), podcast(PodcastFeed), library(Library), artists, albums, loved, findMusic, album(Int), artist(Int), playlist(Int) }

@MainActor @Observable
final class TVRouter {
    var comic: TVBook?
    var showPlayer = false
    private(set) var closed = 0
    static var name: String { UIDevice.current.name }
    @ObservationIgnored let host = TVHost(name: TVRouter.name)
    @ObservationIgnored private var turn: Task<Void, Never>?

    /// What a remote picked, in place of whatever is on the screen: one has to go before the next can come.
    func open(_ item: Item, _ session: AppSession, at start: Double?) {
        if comic?.id == item.id { return }
        if item.readerKind == .audio { Task { await session.player.play(item, at: start) }; player(); return }
        session.player.pause()
        change(from: comic != nil || showPlayer) { $0.open(item, session) }
    }
    func player() { if !showPlayer { change(from: comic != nil) { $0.showPlayer = true } } }
    private func change(from busy: Bool, _ then: @escaping (TVRouter) -> Void) {
        comic = nil; showPlayer = false
        turn?.cancel()
        turn = Task { if busy { try? await Task.sleep(for: .seconds(0.8)) }; if !Task.isCancelled { then(self) } }
    }

    func open(_ item: Item, _ session: AppSession) {
        switch item.readerKind {
        case .audio: Task { await session.player.play(item) }; showPlayer = true
        case .comic: comic = TVBook(id: item.id)
        default: break
        }
    }
    func saved(_ work: Task<Void, Never>?) { Task { await work?.value; closed += 1 } }
}

extension Item {
    /// Apple TV has no web or PDF view, so books are for the other devices.
    var opensOnTV: Bool { readerKind == .audio || readerKind == .comic }
}

struct TVMain: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    @State private var libraries: [Library] = []

    var body: some View {
        @Bindable var router = router
        TabView {
            stack(TVHome(libraries: libraries)).tabItem { Text("Home") }
            ForEach(libraries) { l in
                stack(Group { if l.mediaType == .podcast { TVPodcasts() } else { TVLibrary(library: l) } }).tabItem { Text(l.name) }
            }
            if session.hasMusic { stack(TVMusic()).tabItem { Text("Music") } }
            stack(TVSearch()).tabItem { Image(systemName: "magnifyingglass").accessibilityLabel("Search") }
            if session.player.item != nil || session.songs.active { TVPlayer().tabItem { Label("Playing", systemImage: "waveform") } }
            TVSettings().tabItem { Image(systemName: "gearshape").accessibilityLabel("Settings") }
        }
        .fullScreenCover(item: $router.comic) { TVComic(id: $0.id).environment(session).environment(router) }
        .fullScreenCover(isPresented: $router.showPlayer) { TVPlayer().environment(session).environment(router).background(.background) }
        .onChange(of: router.showPlayer) { _, open in if !open { router.saved(session.player.saveNow()) } }
        // Stopped from a remote.
        .onChange(of: session.player.item == nil && !session.songs.active) { _, silent in if silent { router.showPlayer = false } }
        .task(id: session.offline) { if let l = try? await session.client?.libraries() { libraries = l.filter(\.enabled) } }
    }

    private func stack(_ root: some View) -> some View {
        NavigationStack {
            root.navigationDestination(for: TVRoute.self) { r in
                Group {
                    switch r {
                    case .item(let id): TVItem(id: id)
                    case .series(let id): TVSeries(id: id)
                    case .podcast(let f): TVPodcast(feed: f)
                    case .library(let l): TVLibrary(library: l)
                    case .artists: TVAllMusic(artists: true)
                    case .albums: TVAllMusic(artists: false)
                    case .loved: TVLoved()
                    case .findMusic: TVFindMusic()
                    case .album(let id): TVAlbumView(id: id)
                    case .artist(let id): TVArtistView(id: id)
                    case .playlist(let id): TVPlaylistView(id: id)
                    }
                }
                // With the menu showing, focus lands on it while a page loads, and Back then leaves the app.
                .toolbar(.hidden, for: .tabBar)
            }
        }
    }
}

struct TVSignIn: View {
    @Environment(AppSession.self) private var session
    @AppStorage("server.address") private var address = ""
    @State private var server: URL?
    @State private var typing = false
    @State private var useKey = false
    @State private var username = ""
    @State private var secret = ""
    @State private var fresh = ""
    @State private var again = ""
    @State private var busy = false
    @State private var problem: String?

    var body: some View {
        HStack(spacing: 100) {
            VStack(spacing: 30) {
                AppMark(size: 240)
                Text("Trove").font(.largeTitle.bold())
                Text(session.notice ?? "Your audiobooks, podcasts, comics and music, from your own server.").foregroundStyle(.secondary).multilineTextAlignment(.center)
            }.frame(width: 560)
            VStack(alignment: .leading, spacing: 26) {
                if session.choosing {
                    Text("Choose your own password").font(.headline)
                    SecureField("New password (8 or more characters)", text: $fresh).textContentType(.newPassword)
                    SecureField("Same password again", text: $again).textContentType(.newPassword)
                    VStack(alignment: .leading, spacing: 24) {
                        Button("Save and continue") { attempt {
                            guard fresh == again else { throw TroveError.http(400, "The two passwords aren't the same.") }
                            try await session.choosePassword(fresh)
                            fresh = ""; again = ""
                        } }.disabled(busy || fresh.count < 8 || again.isEmpty)
                        Button("Cancel") { session.stopChoosing(); fresh = ""; again = ""; problem = nil }
                    }
                    Text("The one you were given is temporary.").font(.caption).foregroundStyle(.secondary)
                } else if let server, !typing {
                    TVCodePanel(server: server) { typing = true }
                    Button("Different server") { self.server = nil; problem = nil }
                } else if let server {
                    Text("\(server.host ?? "")\(server.port.map { ":\($0)" } ?? "")").font(.headline)
                    Picker("Sign in with", selection: $useKey) { Text("Password").tag(false); Text("API key").tag(true) }.pickerStyle(.segmented)
                    if useKey { SecureField("API key (trove_…)", text: $secret) }
                    else {
                        TextField("Username", text: $username).textContentType(.username).textInputAutocapitalization(.never).autocorrectionDisabled()
                        SecureField("Password", text: $secret).textContentType(.password)
                    }
                    // One above the other: side by side, pressing down from the password skips "Sign in".
                    VStack(alignment: .leading, spacing: 24) {
                        Button("Sign in") { attempt {
                            let c = useKey ? try await TroveClient.signIn(server, apiKey: secret.trimmingCharacters(in: .whitespacesAndNewlines)) : try await TroveClient.signIn(server, username: username, password: secret)
                            secret = ""
                            await session.signIn(server, c)
                        } }.disabled(busy || secret.isEmpty || (!useKey && username.isEmpty))
                        Button("Use a code instead") { typing = false; problem = nil }
                        Button("Different server") { self.server = nil; typing = false; problem = nil }
                    }
                    Text("The keyboard also appears on a nearby iPhone or iPad, which makes this quicker.").font(.caption).foregroundStyle(.secondary)
                } else {
                    TextField("Server address, like 192.168.1.10:11881", text: $address).keyboardType(.URL).textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button("Continue") { attempt {
                        guard let url = TroveClient.parseAddress(address) else { throw TroveError.badAddress }
                        _ = try await TroveClient.probe(url)
                        server = url
                    } }.disabled(busy || address.isEmpty)
                    Text("The address you open Trove at in a browser.").font(.caption).foregroundStyle(.secondary)
                }
                if let problem { Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.red) }
            }.frame(width: 860)
        }
    }

    private func attempt(_ work: @escaping () async throws -> Void) {
        busy = true; problem = nil
        Task { do { try await work() } catch { problem = error.localizedDescription }; busy = false }
    }
}

struct TVSettings: View {
    @Environment(AppSession.self) private var session
    @State private var confirm = false
    var body: some View {
        VStack(spacing: 40) {
            AppMark(size: 160)
            VStack(spacing: 14) {
                Text(session.user?.name ?? "").font(.title2.bold())
                Text(session.client?.baseURL.absoluteString ?? "").foregroundStyle(.secondary)
                if session.offline { Label("Can't reach your server", systemImage: "wifi.slash").foregroundStyle(.red) }
                Text("Version \(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "")").font(.caption).foregroundStyle(.secondary)
            }
            Button("Sign out", role: .destructive) { confirm = true }
        }
        .confirmationDialog("Sign out of Trove?", isPresented: $confirm) { Button("Sign out", role: .destructive) { session.signOut(removeDownloads: true) } }
    }
}
