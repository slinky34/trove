import SwiftUI
import TroveKit

func count(_ n: Int, _ what: String) -> String { "\(n.formatted()) \(what)\(n == 1 ? "" : "s")" }

extension AppSession {
    func art(_ album: Int, _ cover: String?) -> URL? { (offline ? music.cover(album) : nil) ?? cover.flatMap { client?.albumCoverURL(album, $0) } }
    func art(_ c: CoverRef?) -> URL? { c.flatMap { art($0.albumId, $0.cover) } }
}

/// A long list, fetched a part at a time as it's scrolled.
@MainActor @Observable
final class Pages<Row: Identifiable & Sendable> where Row.ID == Int {
    private(set) var rows: [Row]?
    private(set) var total = 0
    private(set) var problem: String?
    private var turn = 0
    private var loading = false
    private var fetch: ((Int) async throws -> (Int, [Row]))?

    func start(_ fetch: @escaping (Int) async throws -> (Int, [Row])) async { self.fetch = fetch; turn += 1; loading = false; await more(fresh: true) }
    func again() async { turn += 1; loading = false; problem = nil; await more(fresh: true) }
    func more(fresh: Bool = false) async {
        guard let fetch, !loading, fresh || (rows?.count ?? 0) < total else { return }
        loading = true
        let mine = turn, have = fresh ? [] : rows ?? []
        do {
            let (t, new) = try await fetch(have.count)
            guard mine == turn else { return }
            let known = Set(have.map(\.id)), added = new.filter { !known.contains($0.id) }
            rows = have + added; total = added.isEmpty ? have.count : t; problem = nil
        } catch is CancellationError { if mine == turn { loading = false }; return } catch { if mine == turn { problem = error.localizedDescription } }
        if mine == turn { loading = false }
    }
}

private struct Waiting<T>: ViewModifier {
    let what: T?
    let problem: String?
    let retry: () async -> Void
    func body(content: Content) -> some View {
        content.overlay { if what == nil { if let problem { Problem(message: problem) { Task { await retry() } } } else { ProgressView() } } }
    }
}
private extension View { func waiting<T>(for what: T?, _ problem: String?, _ retry: @escaping () async -> Void) -> some View { modifier(Waiting(what: what, problem: problem, retry: retry)) } }

/// What's typed, once it's been still for a moment.
private struct Settled: ViewModifier {
    let text: String
    @Binding var asked: String
    func body(content: Content) -> some View {
        content.task(id: text) {
            let q = text.trimmingCharacters(in: .whitespaces)
            if !q.isEmpty { try? await Task.sleep(for: .milliseconds(300)) }
            if !Task.isCancelled { asked = q }
        }
    }
}

// MARK: Pieces

struct AlbumCard: View {
    @Environment(AppSession.self) private var session
    let album: Album
    var detail: String?
    var width: CGFloat?
    var body: some View {
        NavigationLink(value: Route.album(album.id)) {
            VStack(alignment: .leading, spacing: 4) {
                Cover(url: session.art(album.id, album.cover), title: album.title, ratio: 1)
                Text(album.title).font(.subheadline.weight(.medium)).lineLimit(1)
                Text(detail ?? album.artist).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }.frame(width: width, alignment: .leading).contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityElement(children: .combine)
    }
}
struct ArtistCard: View {
    @Environment(AppSession.self) private var session
    let artist: Artist
    var width: CGFloat?
    var body: some View {
        NavigationLink(value: Route.artist(artist.id)) {
            VStack(spacing: 6) {
                Cover(url: session.art(artist.cover), title: artist.name, ratio: 1, radius: 400)
                Text(artist.name).font(.subheadline.weight(.medium)).lineLimit(1)
            }.frame(width: width).contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityElement(children: .combine)
    }
}
private struct Shelf<Content: View>: View {
    let title: String
    @ViewBuilder var content: () -> Content
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.title2.bold()).accessibilityAddTraits(.isHeader).padding(.horizontal)
            ScrollView(.horizontal, showsIndicators: false) { LazyHStack(alignment: .top, spacing: 14, content: content).padding(.horizontal) }
        }
    }
}
/// Four of its covers, or one.
struct PlaylistArt: View {
    @Environment(AppSession.self) private var session
    let playlist: Playlist
    var radius: CGFloat = 8
    var body: some View {
        let c = playlist.covers ?? []
        if c.count < 4 { Cover(url: session.art(c.first), title: playlist.name, ratio: 1, radius: radius) } else {
            Grid(horizontalSpacing: 0, verticalSpacing: 0) {
                GridRow { tile(c[0]); tile(c[1]) }
                GridRow { tile(c[2]); tile(c[3]) }
            }.aspectRatio(1, contentMode: .fit).clipShape(RoundedRectangle(cornerRadius: radius, style: .continuous)).accessibilityHidden(true)
        }
    }
    private func tile(_ c: CoverRef) -> some View { Cover(url: session.art(c), title: "", ratio: 1, radius: 0, maxPixels: 300) }
}

/// What can be done with a song, the same everywhere.
struct SongActions: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let song: Song
    var body: some View {
        let p = session.songs, loved = p.loved(song)
        Button(loved ? "Remove from favourites" : "Add to favourites", systemImage: loved ? "heart.slash" : "heart") { p.love(song, !loved) }
        Button("Play next", systemImage: "text.line.first.and.arrowtriangle.forward") { p.add([song], soon: true); router.say("Plays next") }
        Button("Add to queue", systemImage: "text.line.last.and.arrowtriangle.forward") { p.add([song], soon: false); router.say("Added to the queue") }
        Button("Add to playlist", systemImage: "text.badge.plus") { router.adding = Songs(list: [song]) }
        if session.music.group(KeptMusic.singles)?.songs.contains(where: { $0.id == song.id }) == true { Button("Remove download", systemImage: "arrow.down.circle.fill") { session.music.remove(song: song.id) } }
        else if session.music.file(song.id) == nil, !session.offline { Button("Download", systemImage: "arrow.down.circle") { if let c = session.client { session.music.keep(song, client: c); router.say("Downloading") } } }
        Divider()
        Button("Go to album", systemImage: "square.stack") { router.go(.album(song.albumId)) }
        Button("Go to artist", systemImage: "music.mic") { router.go(.artist(song.artistId)) }
    }
}
struct Songs: Identifiable { let id = UUID(); let list: [Song] }

struct SongRow<Extra: View>: View {
    @Environment(AppSession.self) private var session
    let song: Song
    /// A track number in place of the cover, inside an album.
    var number: String?
    var under: String?
    let play: () -> Void
    @ViewBuilder var extra: () -> Extra

    var body: some View {
        let p = session.songs, now = p.active && p.song?.id == song.id
        HStack(spacing: 12) {
            Button(action: play) {
                HStack(spacing: 12) {
                    if let number { Text(number).monospacedDigit().foregroundStyle(.secondary).frame(width: 28) } else { Cover(url: session.art(song.albumId, song.cover), title: "", ratio: 1, radius: 6, maxPixels: 200).frame(width: 44) }
                    VStack(alignment: .leading, spacing: 2) {
                        Text(song.title).fontWeight(now ? .bold : .regular).foregroundStyle(now ? Theme.accent : .primary).lineLimit(1)
                        Text(under ?? song.artist).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    }
                    Spacer(minLength: 0)
                    if session.music.file(song.id) != nil { Image(systemName: "arrow.down.circle.fill").font(.caption).foregroundStyle(.secondary).accessibilityLabel("Downloaded") }
                    if p.loved(song) { Image(systemName: "heart.fill").font(.caption).foregroundStyle(Theme.accent).accessibilityLabel("Favourite") }
                    Text(clock(song.duration)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityElement(children: .combine).accessibilityHint("Plays it")
            Menu { SongActions(song: song); extra() } label: { Image(systemName: "ellipsis").frame(width: 32, height: 36).contentShape(Rectangle()) }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().foregroundStyle(.secondary).accessibilityLabel("More about \(song.title)")
        }
        .contextMenu { SongActions(song: song); extra() }
    }
}
extension SongRow where Extra == EmptyView { init(song: Song, number: String? = nil, under: String? = nil, play: @escaping () -> Void) { self.init(song: song, number: number, under: under, play: play) { EmptyView() } } }

struct PlayButtons: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let songs: [Song]
    var keep: KeptMusic.Group?
    /// In a narrow column, or with large text, shuffle is only its picture.
    var body: some View { ViewThatFits(in: .horizontal) { row(words: true); row(words: false) }.disabled(songs.isEmpty) }
    private func row(words: Bool) -> some View {
        HStack(spacing: 10) {
            Button { session.songs.play(songs) } label: { HStack(spacing: 8) { Image(systemName: "play.fill"); Text("Play") } }.buttonStyle(.borderedProminent)
            Button { session.songs.play(songs, shuffle: true) } label: { HStack(spacing: 8) { Image(systemName: "shuffle"); if words { Text("Shuffle") } } }.buttonStyle(.bordered).accessibilityLabel("Shuffle")
            if let keep { KeepButton(key: keep.key) { keep }.buttonStyle(.plain).font(.title3) }
            Menu("More", systemImage: "ellipsis.circle") {
                Button("Play next") { session.songs.add(songs, soon: true); router.say("Plays next") }
                Button("Add to queue") { session.songs.add(songs, soon: false); router.say("Added to the queue") }
                Button("Add to playlist") { router.adding = Songs(list: songs) }
            }.labelStyle(.iconOnly).menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize().font(.title3)
        }.lineLimit(1).fixedSize()
    }
}

struct AddToPlaylist: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @Environment(\.dismiss) private var dismiss
    let songs: [Song]
    @State private var lists: [Playlist]?
    @State private var problem: String?
    @State private var naming = false
    @State private var name = ""
    var body: some View {
        NavigationStack {
            List {
                Button("New playlist", systemImage: "plus") { name = ""; naming = true }
                ForEach(lists ?? []) { p in
                    Button { put(p.name) { try await $0.addToPlaylist(p.id, songs.map(\.id)) } } label: {
                        HStack(spacing: 12) { PlaylistArt(playlist: p, radius: 6).frame(width: 44); VStack(alignment: .leading) { Text(p.name); Text(count(p.songs, "song")).font(.caption).foregroundStyle(.secondary) }; Spacer() }.contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
                if let problem { Text(problem).foregroundStyle(.red) }
            }
            .navigationTitle("Add to playlist")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        }
        .task { do { lists = try await session.client?.playlists().filter(\.mine) } catch { problem = error.localizedDescription } }
        .alert("New playlist", isPresented: $naming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Save") { let n = name.trimmingCharacters(in: .whitespaces); if !n.isEmpty { put(n) { _ = try await $0.createPlaylist(n, songs.map(\.id)) } } }
        }
        #if os(macOS)
        .frame(width: 420, height: 480)
        #endif
    }
    private func put(_ name: String, _ work: @escaping (TroveClient) async throws -> Void) {
        guard let client = session.client else { return }
        Task { do { try await work(client); session.songs.changes += 1; dismiss(); router.say("Added to \(name)") } catch { problem = error.localizedDescription } }
    }
}

/// The playlist picker and the short messages, over the pages or over the player, whichever is in front.
struct MusicExtras: ViewModifier {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let inPlayer: Bool
    func body(content: Content) -> some View {
        content
            .sheet(item: Binding { router.showPlayer == inPlayer ? router.adding : nil } set: { router.adding = $0 }) { AddToPlaylist(songs: $0.list).environment(session).environment(router) }
            .overlay(alignment: .bottom) {
                if let s = router.said, router.showPlayer == inPlayer { Text(s).font(.subheadline.weight(.medium)).padding(.horizontal, 18).padding(.vertical, 10).background(.thickMaterial, in: Capsule()).padding(.bottom, inPlayer ? 24 : 130).transition(.opacity).allowsHitTesting(false).accessibilityAddTraits(.updatesFrequently) }
            }
            .animation(.easeInOut(duration: 0.2), value: router.said)
            #if os(iOS)
            .onChange(of: router.said) { _, s in if let s { UIAccessibility.post(notification: .announcement, argument: s) } }
            #endif
    }
}

// MARK: Browsing

struct MusicView: View {
    @Environment(AppSession.self) private var session
    @State private var home: MusicHome?
    @State private var problem: String?
    @State private var text: String
    @State private var asked = ""
    @State private var found: MusicFound?
    @State private var lost: String?
    /// `words` is for coming from the search of everything.
    init(_ words: String = "") { _text = State(initialValue: words) }

    var body: some View {
        Group { if text.trimmingCharacters(in: .whitespaces).isEmpty { front } else { results } }
            .navigationTitle("Music")
            .finding($text, "Songs, albums, artists")
            .modifier(Settled(text: text, asked: $asked))
            .task(id: asked) {
                lost = nil
                guard !asked.isEmpty else { found = nil; return }
                do { found = try await session.client?.searchMusic(asked) } catch is CancellationError {} catch { if !Task.isCancelled { lost = error.localizedDescription; found = nil } }
            }
            .task(id: session.offline) { await load() }
    }
    private func load() async { do { home = try await session.client?.musicHome(); problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }

    private var front: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 26) {
                OfflineNote()
                if session.offline {
                    // What's here plays without the server.
                    if session.music.groups.isEmpty { ContentUnavailableView("No music downloaded", systemImage: "arrow.down.circle", description: Text("Download albums, playlists or your favourites while you're connected and they play here.")) }
                    else {
                        if !session.music.here.isEmpty { Button { session.songs.play(session.music.here, shuffle: true) } label: { Label("Shuffle everything here", systemImage: "shuffle") }.buttonStyle(.borderedProminent).padding(.horizontal) }
                        VStack(alignment: .leading, spacing: 14) { KeptRows().buttonStyle(.plain) }.padding(.horizontal)
                    }
                } else if let h = home {
                    if h.count.songs == 0 {
                        ContentUnavailableView("No music yet", systemImage: "music.note", description: Text("It shows up here once your Trove server has read the music folder."))
                    } else {
                        // A thousand at random, from the whole library.
                        Button { Task { if let s = try? await session.client?.songs(.random, limit: 1000).tracks { session.songs.play(s) } } } label: { Label("Shuffle everything", systemImage: "shuffle") }
                            .buttonStyle(.borderedProminent).padding(.horizontal)
                        VStack(spacing: 0) {
                            into("Playlists", "music.note.list", nil, .playlists)
                            into("Favourites", "heart", h.count.loved, .songs(true))
                            into("Artists", "music.mic", h.count.artists, .artists)
                            into("Albums", "square.stack", h.count.albums, .albums)
                            into("Songs", "music.note", h.count.songs, .songs(false))
                            into("Downloaded", "arrow.down.circle", session.music.files.count, .keptMusic)
                        }.padding(.horizontal)
                        if !h.recent.isEmpty { Shelf(title: "Played lately") { ForEach(h.recent) { AlbumCard(album: $0, width: 140) } } }
                        if !h.added.isEmpty { Shelf(title: "Added lately") { ForEach(h.added) { AlbumCard(album: $0, width: 140) } } }
                        if !h.artists.isEmpty { Shelf(title: "Your artists") { ForEach(h.artists) { ArtistCard(artist: $0, width: 112) } } }
                    }
                }
            }.padding(.vertical)
        }
        .waiting(for: session.offline || home != nil ? 0 : nil, problem) { await load() }
        .refreshable { await session.refresh(); await load() }
    }
    private func into(_ name: String, _ symbol: String, _ n: Int?, _ route: Route) -> some View {
        NavigationLink(value: route) {
            VStack(spacing: 0) {
                HStack(spacing: 14) { Image(systemName: symbol).foregroundStyle(Theme.accent).frame(width: 26); Text(name); Spacer(); if let n { Text(n.formatted()).foregroundStyle(.secondary) }; Image(systemName: "chevron.right").font(.caption.bold()).foregroundStyle(.tertiary) }.padding(.vertical, 12)
                Divider()
            }.contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityElement(children: .combine)
    }
    private var results: some View {
        ScrollView {
            if let f = found, f.isEmpty { ContentUnavailableView.search(text: asked) }
            LazyVStack(alignment: .leading, spacing: 22) {
                if let f = found {
                    if !f.artists.isEmpty { Shelf(title: "Artists") { ForEach(f.artists) { ArtistCard(artist: $0, width: 104) } } }
                    if !f.albums.isEmpty { Shelf(title: "Albums") { ForEach(f.albums) { AlbumCard(album: $0, width: 140) } } }
                    if !f.tracks.isEmpty {
                        Text("Songs").font(.title2.bold()).accessibilityAddTraits(.isHeader).padding(.horizontal)
                        VStack(spacing: 8) { ForEach(Array(f.tracks.enumerated()), id: \.element.id) { i, s in SongRow(song: s) { session.songs.play(f.tracks, at: i) } } }.padding(.horizontal)
                    }
                }
            }.padding(.vertical)
        }.waiting(for: found, lost) { let q = asked; asked = ""; asked = q }
    }
}

private struct ListTools: ViewModifier {
    let title: String
    let hint: String
    @Binding var text: String
    @Binding var asked: String
    func body(content: Content) -> some View {
        content.navigationTitle(title).finding($text, hint).modifier(Settled(text: text, asked: $asked))
    }
}
private struct SquareGrid<Content: View>: View {
    var least: CGFloat = 136
    @ViewBuilder var content: () -> Content
    var body: some View { LazyVGrid(columns: [GridItem(.adaptive(minimum: least, maximum: 200), spacing: 14, alignment: .top)], spacing: 20, content: content).padding() }
}

struct ArtistsView: View {
    @Environment(AppSession.self) private var session
    @State private var pages = Pages<Artist>()
    @State private var text = ""
    @State private var asked = ""
    var body: some View {
        ScrollView {
            SquareGrid(least: 104) { ForEach(pages.rows ?? []) { a in ArtistCard(artist: a).onAppear { if a.id == pages.rows?.last?.id { Task { await pages.more() } } } } }
            if pages.rows?.isEmpty == true { ContentUnavailableView("No artists found", systemImage: "music.mic") }
        }
        .waiting(for: pages.rows, pages.problem) { await pages.again() }
        .modifier(ListTools(title: "Artists", hint: "Filter artists", text: $text, asked: $asked))
        .task(id: asked) { guard let c = session.client else { return }; let q = asked.isEmpty ? nil : asked; await pages.start { let p = try await c.artists(q, offset: $0); return (p.total, p.artists) } }
    }
}

struct AlbumsView: View {
    @Environment(AppSession.self) private var session
    @State private var pages = Pages<Album>()
    @State private var text = ""
    @State private var asked = ""
    @AppStorage("music.albums.sort") private var sort = TroveClient.MusicOrder.title
    var body: some View {
        ScrollView {
            SquareGrid { ForEach(pages.rows ?? []) { a in AlbumCard(album: a, detail: sort == .year ? a.year.map { "\(String($0)) · \(a.artist)" } : nil).onAppear { if a.id == pages.rows?.last?.id { Task { await pages.more() } } } } }
            if pages.rows?.isEmpty == true { ContentUnavailableView("No albums found", systemImage: "square.stack") }
        }
        .waiting(for: pages.rows, pages.problem) { await pages.again() }
        .modifier(ListTools(title: "Albums", hint: "Filter albums", text: $text, asked: $asked))
        .toolbar { Menu("Sort", systemImage: "arrow.up.arrow.down") { Picker("Sort", selection: $sort) { Text("Title").tag(TroveClient.MusicOrder.title); Text("Artist").tag(TroveClient.MusicOrder.artist); Text("Recently added").tag(TroveClient.MusicOrder.added); Text("Release year").tag(TroveClient.MusicOrder.year) } } }
        .task(id: "\(asked)|\(sort)") { guard let c = session.client else { return }; let q = asked.isEmpty ? nil : asked, by = sort; await pages.start { let p = try await c.albums(by, q, offset: $0); return (p.total, p.albums) } }
    }
}

struct SongsView: View {
    @Environment(AppSession.self) private var session
    let loved: Bool
    @State private var pages = Pages<Song>()
    @State private var text = ""
    @State private var asked = ""
    @State private var sort: TroveClient.MusicOrder
    init(loved: Bool) { self.loved = loved; _sort = State(initialValue: loved ? .loved : .title) }
    private var query: String? { asked.isEmpty ? nil : asked }

    var body: some View {
        let rows = pages.rows?.filter { !loved || session.songs.loved($0) }
        List {
            ForEach(Array((rows ?? []).enumerated()), id: \.element.id) { i, s in
                SongRow(song: s, under: "\(s.artist) · \(s.album)") { play(rows ?? [], i) }.onAppear { if s.id == pages.rows?.last?.id { Task { await pages.more() } } }
            }
        }
        .listStyle(.plain)
        .overlay { if rows?.isEmpty == true { loved && asked.isEmpty ? ContentUnavailableView("No favourites yet", systemImage: "heart", description: Text("Tap the heart while a song plays and it's kept here.")) : ContentUnavailableView("No songs found", systemImage: "music.note") } }
        .waiting(for: pages.rows, pages.problem) { await pages.again() }
        .modifier(ListTools(title: loved ? "Favourites" : "Songs", hint: "Filter songs", text: $text, asked: $asked))
        .toolbar {
            if loved { KeepButton(key: KeptMusic.loved) { if let c = session.client { KeptMusic.Group(loved: try await KeptMusic.allLoved(c)) } else { nil } } }
            Button("Shuffle", systemImage: "shuffle") { Task { if let s = try? await session.client?.songs(.random, query, loved: loved, limit: 1000).tracks { session.songs.play(s) } } }
            Menu("Sort", systemImage: "arrow.up.arrow.down") { Picker("Sort", selection: $sort) { if loved { Text("Newest first").tag(TroveClient.MusicOrder.loved) }; Text("Title").tag(TroveClient.MusicOrder.title); Text("Artist").tag(TroveClient.MusicOrder.artist); Text("Recently added").tag(TroveClient.MusicOrder.added) } }
        }
        .task(id: "\(asked)|\(sort)") { guard let c = session.client else { return }; let q = query, by = sort, l = loved; await pages.start { let p = try await c.songs(by, q, loved: l, offset: $0); return (p.total, p.tracks) } }
    }
    /// From here on: the rest of the list too, not only what's been scrolled to.
    private func play(_ rows: [Song], _ i: Int) {
        session.songs.play(rows, at: i)
        let have = pages.rows?.count ?? 0, q = query, by = sort
        guard have < pages.total, let client = session.client else { return }
        let keys = session.songs.queue.list.map(\.song.id)
        Task { if let more = try? await client.songs(by, q, loved: loved, offset: have, limit: 1000).tracks, session.songs.queue.list.map(\.song.id) == keys, !session.songs.queue.shuffle { session.songs.add(more, soon: false) } }
    }
}

/// Cover on one side and the list on the other when there's room, as on an iPad or a Mac.
private struct Record<Art: View, Words: View, Rows: View>: View {
    let songs: [Song]
    let keep: KeptMusic.Group
    @ViewBuilder var art: () -> Art
    @ViewBuilder var words: () -> Words
    @ViewBuilder var rows: () -> Rows
    var body: some View {
        GeometryReader { g in
            if g.size.width >= 640 || (Fold.active(g).map { $0.height > $0.width } ?? false) {
                Halves(share: 0.38) {
                    ScrollView { VStack(alignment: .leading, spacing: 14) { art().frame(maxWidth: 360); words(); PlayButtons(songs: songs, keep: keep) }.frame(maxWidth: .infinity, alignment: .leading).padding(20) }
                } second: { List { rows() }.listStyle(.plain) }
            } else {
                List {
                    VStack(alignment: .leading, spacing: 14) {
                        HStack(spacing: 16) { art().frame(width: 128); VStack(alignment: .leading, spacing: 4) { words() }; Spacer(minLength: 0) }
                        PlayButtons(songs: songs, keep: keep)
                    }.listRowSeparator(.hidden)
                    rows()
                }.listStyle(.plain)
            }
        }
    }
}

struct AlbumView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let id: Int
    @State private var album: Album?
    @State private var problem: String?
    var body: some View {
        Group {
            if let a = album {
                let songs = a.tracks ?? [], discs = Dictionary(grouping: songs.indices, by: { songs[$0].disc })
                Record(songs: songs, keep: KeptMusic.Group(a)) { Cover(url: session.art(a.id, a.cover), title: a.title, ratio: 1, radius: 12, maxPixels: 800) } words: {
                    Text(a.title).font(.title2.bold())
                    Button(a.artist) { router.go(.artist(a.artistId)) }.buttonStyle(.plain).foregroundStyle(Theme.accent)
                    Text([a.year.map { String($0) }, a.genre, count(songs.count, "song"), length(a.duration ?? 0)].compactMap { $0 }.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
                } rows: {
                    ForEach(discs.keys.sorted(), id: \.self) { d in
                        Section {
                            ForEach(discs[d] ?? [], id: \.self) { i in
                                let s = songs[i]
                                SongRow(song: s, number: s.number.map { String($0) } ?? "", under: s.artist == a.artist ? s.quality : "\(s.artist) · \(s.quality)") { session.songs.play(songs, at: i) }
                            }
                        } header: { if discs.count > 1 { Text("Disc \(d)") } }
                    }
                }
            } else { Color.clear }
        }
        .waiting(for: album, problem) { await load() }
        .navigationTitle(album?.title ?? "Album").inline()
        .task { await load() }
    }
    private func load() async { do { album = try await session.client?.album(id); problem = nil; if let album { session.music.update(KeptMusic.Group(album)) } } catch is CancellationError {} catch { problem = error.localizedDescription } }
}
extension View {
    func finding(_ text: Binding<String>, _ prompt: String) -> some View {
        #if os(iOS)
        searchable(text: text, placement: .navigationBarDrawer(displayMode: .always), prompt: prompt).textInputAutocapitalization(.never).autocorrectionDisabled()
        #else
        searchable(text: text, prompt: prompt).autocorrectionDisabled()
        #endif
    }
    func inline() -> some View {
        #if os(iOS)
        navigationBarTitleDisplayMode(.inline)
        #else
        self
        #endif
    }
}

struct ArtistView: View {
    @Environment(AppSession.self) private var session
    let id: Int
    @State private var artist: ArtistDetail?
    @State private var problem: String?
    var body: some View {
        ScrollView {
            if let a = artist {
                LazyVStack(alignment: .leading, spacing: 24) {
                    Button { Task { if let s = try? await session.client?.songs(.random, artist: a.id, limit: 1000).tracks { session.songs.play(s) } } } label: { Label("Shuffle", systemImage: "shuffle") }.buttonStyle(.borderedProminent).padding(.horizontal)
                    if !a.top.isEmpty {
                        Text("Most played").font(.title2.bold()).accessibilityAddTraits(.isHeader).padding(.horizontal)
                        VStack(spacing: 8) { ForEach(Array(a.top.enumerated()), id: \.element.id) { i, s in SongRow(song: s, under: s.album) { session.songs.play(a.top, at: i) } } }.padding(.horizontal)
                    }
                    albums("Albums", a.albums) { $0.year.map { String($0) } }
                    albums("Appears on", a.appearsOn) { _ in nil }
                }.padding(.vertical)
            }
        }
        .waiting(for: artist, problem) { await load() }
        .navigationTitle(artist?.name ?? "Artist")
        .task { await load() }
    }
    @ViewBuilder private func albums(_ title: String, _ list: [Album], _ detail: @escaping (Album) -> String?) -> some View {
        if !list.isEmpty {
            VStack(alignment: .leading, spacing: 0) { Text(title).font(.title2.bold()).accessibilityAddTraits(.isHeader).padding(.horizontal); SquareGrid { ForEach(list) { AlbumCard(album: $0, detail: detail($0)) } } }
        }
    }
    private func load() async { do { artist = try await session.client?.artist(id); problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }
}

struct PlaylistsView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @Environment(\.openURL) private var openURL
    @State private var lists: [Playlist]?
    @State private var problem: String?
    @State private var naming = false
    @State private var name = ""
    @State private var note: String?
    var body: some View {
        List {
            if let note { Text(note).foregroundStyle(.red) }
            if lists?.isEmpty == true { ContentUnavailableView("No playlists yet", systemImage: "music.note.list", description: Text("Make one with the plus button, or bring yours in.")) }
            ForEach(lists ?? []) { p in
                NavigationLink(value: Route.playlist(p.id)) {
                    HStack(spacing: 12) {
                        PlaylistArt(playlist: p, radius: 6).frame(width: 56)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(p.name).lineLimit(1)
                            Text([count(p.songs, "song"), (p.waiting ?? 0) > 0 ? "\(p.waiting!) not here yet" : nil, p.from, p.mine ? (p.shared ? "Shared" : nil) : "By \(p.owner ?? "someone")"].compactMap { $0 }.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        }
                    }
                }
            }
            // Joining Plex, Spotify and Last.fm is done on the website.
            if lists != nil, let page = session.client?.musicConnections { Button("Bring in playlists from Plex, Spotify or Apple Music", systemImage: "arrow.up.forward.app") { openURL(page) } }
        }
        .waiting(for: lists, problem) { await load() }
        .navigationTitle("Playlists")
        .toolbar { Button("New playlist", systemImage: "plus") { name = ""; naming = true } }
        .refreshable { await load() }
        .task(id: session.songs.changes) { await load() }
        .alert("New playlist", isPresented: $naming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Save") {
                let n = name.trimmingCharacters(in: .whitespaces)
                guard !n.isEmpty, let client = session.client else { return }
                Task { do { let p = try await client.createPlaylist(n); note = nil; session.songs.changes += 1; router.go(.playlist(p.id)) } catch { note = error.localizedDescription } }
            }
        }
    }
    private func load() async { do { lists = try await session.client?.playlists(); problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }
}

struct PlaylistView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let id: Int
    @State private var list: Playlist?
    @State private var problem: String?
    @State private var note: String?
    @State private var busy = false
    @State private var renaming = false
    @State private var deleting = false
    @State private var name = ""

    var body: some View {
        Group {
            if let l = list {
                let entries = l.entries ?? [], here = entries.filter { $0.track != nil }, songs = here.compactMap(\.track)
                Record(songs: songs, keep: KeptMusic.Group(l)) { PlaylistArt(playlist: l, radius: 12) } words: {
                    Text(l.name).font(.title2.bold())
                    if let d = l.description, !d.isEmpty { Text(d).font(.subheadline).lineLimit(4) }
                    Text([l.mine ? nil : "By \(l.owner ?? "someone")", l.from, count(l.songs, "song"), songs.isEmpty ? nil : length(l.duration ?? 0)].compactMap { $0 }.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
                    if let w = l.waiting, w > 0 { Text(w == 1 ? "1 song isn't in the library yet. It joins in by itself when added." : "\(w) songs aren't in the library yet. They join in by themselves when added.").font(.caption).foregroundStyle(.secondary) }
                    if let e = note ?? l.lastError { Text(e).font(.caption).foregroundStyle(.red) }
                } rows: {
                    if entries.isEmpty { Text("Nothing in it yet. Use the menu beside a song and choose “Add to playlist”.").foregroundStyle(.secondary) }
                    ForEach(entries) { e in
                        if let s = e.track {
                            SongRow(song: s) { session.songs.play(songs, at: here.firstIndex { $0.id == e.id } ?? 0) } extra: { if l.mine { Divider(); Button("Remove from this playlist", systemImage: "minus.circle", role: .destructive) { remove(e.id) } } }
                        } else {
                            VStack(alignment: .leading, spacing: 2) { Text(e.title).lineLimit(1); Text([e.artist ?? "", e.waiting == true ? "Not in the library yet" : "Not available"].filter { !$0.isEmpty }.joined(separator: " · ")).font(.caption).lineLimit(1) }.foregroundStyle(.secondary).padding(.leading, 56)
                        }
                    }
                    .onMove(perform: l.mine ? { from, to in move(from, to) } : nil)
                    .onDelete(perform: l.mine ? { i in i.first.map { remove(entries[$0].id) } } : nil)
                }
            } else { Color.clear }
        }
        .waiting(for: list, problem) { await load() }
        .navigationTitle(list?.name ?? "Playlist").inline()
        .toolbar {
            if let l = list, l.mine {
                if busy { ProgressView().controlSize(.small) }
                #if os(iOS)
                EditButton()
                #endif
                Menu("Change this playlist", systemImage: "ellipsis.circle") {
                    Button("Rename", systemImage: "pencil") { name = l.name; renaming = true }
                    Button(l.shared ? "Stop sharing" : "Share with everyone here", systemImage: "person.2") { change { try await $0.updatePlaylist(id, shared: !l.shared) } }
                    if l.canFollow == true {
                        Button(l.follow == true ? "Stop following \(l.from ?? "it")" : "Follow it on \(l.from ?? "its service")", systemImage: "arrow.triangle.2.circlepath") { change { try await $0.updatePlaylist(id, follow: l.follow != true) } }
                        Button("Look for changes now", systemImage: "arrow.clockwise") { change { try await $0.checkPlaylist(id) } }
                    }
                    Button("Delete", systemImage: "trash", role: .destructive) { deleting = true }
                }
            }
        }
        .task(id: session.songs.changes) { await load() }
        .alert("Rename playlist", isPresented: $renaming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Save") { let n = name.trimmingCharacters(in: .whitespaces); if !n.isEmpty { change { try await $0.updatePlaylist(id, name: n) } } }
        }
        .confirmationDialog("Delete “\(list?.name ?? "")”?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { Task { do { try await session.client?.deletePlaylist(id); session.songs.changes += 1; dismiss() } catch { note = error.localizedDescription } } }
        } message: { Text("The songs stay in your library.") }
    }
    /// Shown moved or removed at once, before the server has answered.
    private func move(_ from: IndexSet, _ to: Int) {
        guard var e = list?.entries else { return }
        e.move(fromOffsets: from, toOffset: to); list?.entries = e
        change { try await $0.orderPlaylist(id, e.map(\.id)) }
    }
    private func remove(_ entry: Int) { list?.entries?.removeAll { $0.id == entry }; change { try await $0.removeFromPlaylist(id, entry: entry) } }
    /// One change after another: the second waits for the first.
    @State private var last: Task<Void, Never>?
    private func change(_ work: @escaping (TroveClient) async throws -> Void) {
        guard let client = session.client else { return }
        let before = last
        busy = true
        last = Task { await before?.value; do { try await work(client); note = nil } catch { note = error.localizedDescription }; busy = false; session.songs.changes += 1 }
    }
    private func load() async { do { let l = try await session.client?.playlist(id); if !busy { list = l; if let l { session.music.update(KeptMusic.Group(l)) } }; problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }
}

// MARK: Playing

struct PlaySong: View {
    @Environment(AppSession.self) private var session
    var body: some View {
        let p = session.songs
        Button { p.toggle() } label: {
            if p.loading { ProgressView() } else { Image(systemName: p.playing ? "pause.fill" : "play.fill").contentTransition(.symbolEffect(.replace)) }
        }.buttonStyle(.plain).accessibilityLabel(p.playing ? "Pause" : "Play")
    }
}

struct SongBar: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let song: Song
    var body: some View {
        let p = session.songs
        HStack(spacing: 16) {
            Button { router.showPlayer = true } label: {
                HStack(spacing: 12) {
                    Cover(url: session.art(song.albumId, song.cover), title: "", ratio: 1, radius: 6, maxPixels: 200).frame(width: 42)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(song.title).font(.subheadline.weight(.medium)).lineLimit(1)
                        Text(p.error ?? song.artist).font(.caption).foregroundStyle(p.error == nil ? Color.secondary : .red).lineLimit(1)
                    }
                    Spacer(minLength: 0)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityLabel("Now playing: \(song.title), \(song.artist)").accessibilityHint("Opens the player")
            PlaySong().font(.title2).frame(width: 28)
            Button("Next", systemImage: "forward.fill") { p.next() }.disabled(!p.hasNext)
            AirPlay(player: p.airplay).frame(width: 26, height: 26)
            TVButton()
            Button("Close player", systemImage: "xmark") { p.close() }.foregroundStyle(.secondary)
        }
        .labelStyle(.iconOnly).buttonStyle(.plain).font(.title3).padding(.horizontal, 12).padding(.vertical, 8)
        .background(.regularMaterial)
        .overlay(alignment: .top) { GeometryReader { g in Rectangle().fill(Theme.accent).frame(width: p.duration > 0 ? g.size.width * min(1, p.position / p.duration) : 0, height: 2) }.frame(height: 2) }
    }
}

/// The song player's own part of the player screen.
struct SongControls: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let song: Song
    @Binding var showQueue: Bool
    @State private var dragging: Double?
    var body: some View {
        let p = session.songs, loved = p.loved(song)
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 4) {
                Text(song.title).font(.title2.bold()).lineLimit(2)
                Button(song.artist) { router.go(.artist(song.artistId)) }.foregroundStyle(Theme.accent).lineLimit(1)
                Button(song.album) { router.go(.album(song.albumId)) }.font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                if let e = p.error { Text(e).font(.footnote).foregroundStyle(.red) }
            }
            Spacer(minLength: 8)
            Button(loved ? "Remove from favourites" : "Add to favourites", systemImage: loved ? "heart.fill" : "heart") { p.love(song, !loved) }.labelStyle(.iconOnly).font(.title2).foregroundStyle(loved ? Theme.accent : .secondary)
        }.buttonStyle(.plain)
        VStack(spacing: 2) {
            Slider(value: .init(get: { dragging ?? min(p.position, max(1, p.duration)) }, set: { dragging = $0 }), in: 0...max(1, p.duration)) { editing in
                if !editing, let d = dragging { p.seek(d); dragging = nil }
            }.accessibilityLabel("Position").accessibilityValue("\(clock(p.position)) of \(clock(p.duration))")
            HStack { Text(clock(dragging ?? p.position)); Spacer(); Text(song.quality).fontDesign(.default); Spacer(); Text("-" + clock(p.duration - (dragging ?? p.position))) }.font(.caption.monospacedDigit()).foregroundStyle(.secondary)
        }
        HStack(spacing: 0) {
            Button(p.queue.shuffle ? "Shuffle is on" : "Shuffle is off", systemImage: "shuffle") { p.setShuffle(!p.queue.shuffle) }.foregroundStyle(p.queue.shuffle ? Theme.accent : .secondary)
            Spacer(minLength: 6)
            Button("Previous", systemImage: "backward.fill") { p.previous() }.font(.title)
            Spacer(minLength: 6)
            PlaySong().font(.system(size: 46)).frame(width: 60, height: 60)
            Spacer(minLength: 6)
            Button("Next", systemImage: "forward.fill") { p.next() }.font(.title).disabled(!p.hasNext)
            Spacer(minLength: 6)
            Button(p.mode == .off ? "Repeat is off" : p.mode == .all ? "Repeating the queue" : "Repeating this song", systemImage: p.mode == .one ? "repeat.1" : "repeat") { p.setRepeat(p.mode == .off ? .all : p.mode == .all ? .one : .off) }.foregroundStyle(p.mode == .off ? .secondary : Theme.accent)
        }.labelStyle(.iconOnly).buttonStyle(.plain).font(.title3).frame(maxWidth: 340)
        HStack(spacing: 26) {
            Button("Up next", systemImage: "list.bullet") { showQueue = true }
            Menu { SongActions(song: song) } label: { Label("More", systemImage: "ellipsis") }.menuIndicator(.hidden)
        }.fixedSize()
    }
}

struct SongQueueList: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        let p = session.songs, q = p.queue
        NavigationStack {
            ScrollViewReader { scroll in
                List {
                    ForEach(Array(q.list.enumerated()), id: \.element.id) { i, e in
                        HStack {
                            Button { p.jump(e.key) } label: {
                                HStack { VStack(alignment: .leading, spacing: 2) { Text(e.song.title).fontWeight(i == q.index ? .bold : .regular).foregroundStyle(i == q.index ? Theme.accent : i < q.index ? .secondary : .primary).lineLimit(1); Text(e.song.artist).font(.caption).foregroundStyle(.secondary).lineLimit(1) }; Spacer() }.contentShape(Rectangle())
                            }.buttonStyle(.plain)
                            if i == q.index { Image(systemName: "waveform").foregroundStyle(Theme.accent).accessibilityLabel("Playing now") }
                            else { Button("Take \(e.song.title) out", systemImage: "minus.circle") { p.remove(e.key) }.labelStyle(.iconOnly).buttonStyle(.borderless).foregroundStyle(.secondary) }
                        }.id(e.key)
                    }
                }.onAppear { if let k = q.current?.key { scroll.scrollTo(k, anchor: .center) } }
            }
            .navigationTitle("Up next").inline()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Clear") { dismiss(); p.close() } }
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
            }
        }
        #if os(macOS)
        .frame(width: 420, height: 520)
        #endif
    }
}
