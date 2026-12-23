import SwiftUI
import TroveKit

private extension AppSession {
    func art(_ album: Int, _ cover: String?) -> URL? { cover.flatMap { client?.albumCoverURL(album, $0) } }
    func art(_ c: CoverRef?) -> URL? { c.flatMap { art($0.albumId, $0.cover) } }
}

private struct TVTile: View {
    let route: TVRoute
    let url: URL?
    let title: String
    let detail: String
    var round = false
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            NavigationLink(value: route) { Cover(url: url, title: title, ratio: 1, radius: round ? 200 : 12).frame(width: 240) }
                .buttonStyle(.card).accessibilityLabel(detail.isEmpty ? title : "\(title), \(detail)")
            VStack(alignment: .leading, spacing: 4) { Text(title).font(.caption).lineLimit(1); Text(detail).font(.caption2).foregroundStyle(.secondary).lineLimit(1) }.frame(width: 240, alignment: .leading).accessibilityHidden(true)
        }
    }
}
private struct TVAlbum: View { @Environment(AppSession.self) private var session; let album: Album; var body: some View { TVTile(route: .album(album.id), url: session.art(album.id, album.cover), title: album.title, detail: album.artist) } }
private struct TVArtistTile: View { @Environment(AppSession.self) private var session; let artist: Artist; var body: some View { TVTile(route: .artist(artist.id), url: session.art(artist.cover), title: artist.name, detail: "", round: true) } }
private struct TVPlaylistTile: View { @Environment(AppSession.self) private var session; let playlist: Playlist; var body: some View { TVTile(route: .playlist(playlist.id), url: session.art(playlist.covers?.first), title: playlist.name, detail: playlist.songs == 1 ? "1 song" : "\(playlist.songs) songs") } }

private struct TVRow<Content: View>: View {
    let title: String
    @ViewBuilder var content: () -> Content
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.headline)
            ScrollView(.horizontal, showsIndicators: false) { HStack(alignment: .top, spacing: 44, content: content).padding(.vertical, 24) }.scrollClipDisabled()
        }.focusSection()
    }
}
private struct TVSquares<Content: View>: View {
    @ViewBuilder var content: () -> Content
    var body: some View { LazyVGrid(columns: Array(repeating: GridItem(.fixed(240), spacing: 44, alignment: .top), count: 6), spacing: 60, content: content).padding(.vertical, 40) }
}

private struct TVSongs: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    let songs: [Song]
    var numbered = false
    var body: some View {
        LazyVStack(spacing: 12) {
            ForEach(Array(songs.enumerated()), id: \.offset) { i, s in
                Button { session.songs.play(songs, at: i); router.showPlayer = true } label: {
                    HStack(spacing: 24) {
                        if numbered { Text(s.number.map { String($0) } ?? "").monospacedDigit().foregroundStyle(.secondary).frame(width: 60) } else { Cover(url: session.art(s.albumId, s.cover), title: "", ratio: 1, radius: 8, maxPixels: 200).frame(width: 70) }
                        VStack(alignment: .leading) { Text(s.title).lineLimit(1); Text(s.artist).font(.caption2).foregroundStyle(.secondary).lineLimit(1) }
                        Spacer()
                        if session.songs.loved(s) { Image(systemName: "heart.fill").foregroundStyle(Theme.accent).accessibilityLabel("Favourite") }
                        if session.songs.active, session.songs.song?.id == s.id { Image(systemName: "waveform").foregroundStyle(Theme.accent).accessibilityLabel("Playing now") }
                        Text(clock(s.duration)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    }
                }
                .contextMenu {
                    let loved = session.songs.loved(s)
                    Button(loved ? "Remove from favourites" : "Add to favourites") { session.songs.love(s, !loved) }
                    Button("Play next") { session.songs.add([s], soon: true) }
                    Button("Add to queue") { session.songs.add([s], soon: false) }
                }
            }
        }.focusSection()
    }
}
private struct TVPlayButtons: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    let songs: [Song]
    var body: some View {
        HStack(spacing: 24) {
            Button { session.songs.play(songs); router.showPlayer = true } label: { Label("Play", systemImage: "play.fill") }
            Button { session.songs.play(songs, shuffle: true); router.showPlayer = true } label: { Label("Shuffle", systemImage: "shuffle") }
        }.disabled(songs.isEmpty).focusSection()
    }
}

struct TVMusic: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    @State private var home: MusicHome?
    @State private var lists: [Playlist] = []
    @State private var problem: String?
    var body: some View {
        ScrollView {
            if let h = home {
                VStack(alignment: .leading, spacing: 40) {
                    if h.count.songs == 0 { ContentUnavailableView("No music yet", systemImage: "music.note", description: Text("It shows up here once your Trove server has read the music folder.")) } else {
                        HStack(spacing: 24) {
                            Button { Task { if let s = try? await session.client?.songs(.random, limit: 1000).tracks, !s.isEmpty { session.songs.play(s); router.showPlayer = true } } } label: { Label("Shuffle everything", systemImage: "shuffle") }
                            NavigationLink("Artists", value: TVRoute.artists)
                            NavigationLink("Albums", value: TVRoute.albums)
                            NavigationLink("Favourites", value: TVRoute.loved)
                            NavigationLink(value: TVRoute.findMusic) { Label("Search", systemImage: "magnifyingglass") }
                        }.focusSection()
                        if !h.recent.isEmpty { TVRow(title: "Played lately") { ForEach(h.recent) { TVAlbum(album: $0) } } }
                        if !lists.isEmpty { TVRow(title: "Playlists") { ForEach(lists) { TVPlaylistTile(playlist: $0) } } }
                        if !h.added.isEmpty { TVRow(title: "Added lately") { ForEach(h.added) { TVAlbum(album: $0) } } }
                        if !h.artists.isEmpty { TVRow(title: "Your artists") { ForEach(h.artists) { TVArtistTile(artist: $0) } } }
                    }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .overlay { if home == nil { if let problem { TVProblem(message: problem) { await load() } } else { ProgressView() } } }
        .task(id: router.closed) { await load() }
    }
    private func load() async {
        do { home = try await session.client?.musicHome(); problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription }
        if let l = try? await session.client?.playlists() { lists = l }
    }
}

struct TVAlbumView: View {
    @Environment(AppSession.self) private var session
    let id: Int
    @State private var album: Album?
    @State private var problem: String?
    var body: some View {
        TVRecord(url: album.flatMap { session.art($0.id, $0.cover) }, title: album?.title, songs: album?.tracks ?? [], numbered: true, problem: problem, retry: load) {
            if let a = album {
                NavigationLink(a.artist, value: TVRoute.artist(a.artistId))
                Text([a.year.map { String($0) }, a.genre, length(a.duration ?? 0)].compactMap { $0 }.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
            }
        }.task { await load() }
    }
    private func load() async { do { album = try await session.client?.album(id); problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }
}
struct TVPlaylistView: View {
    @Environment(AppSession.self) private var session
    let id: Int
    @State private var list: Playlist?
    @State private var problem: String?
    var body: some View {
        TVRecord(url: session.art(list?.covers?.first), title: list?.name, songs: (list?.entries ?? []).compactMap(\.track), problem: problem, retry: load) {
            if let l = list { Text([l.from, l.songs == 1 ? "1 song" : "\(l.songs) songs", (l.waiting ?? 0) > 0 ? "\(l.waiting!) not here yet" : nil].compactMap { $0 }.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary) }
        }.task { await load() }
    }
    private func load() async { do { list = try await session.client?.playlist(id); problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }
}
struct TVLoved: View {
    @Environment(AppSession.self) private var session
    @State private var songs: [Song]?
    @State private var problem: String?
    var body: some View {
        TVRecord(url: songs?.first.flatMap { session.art($0.albumId, $0.cover) }, title: songs == nil ? nil : "Favourites", songs: songs ?? [], problem: problem, retry: load) { if songs?.isEmpty == true { Text("Press the heart while a song plays and it's kept here.").foregroundStyle(.secondary) } }.task { await load() }
    }
    private func load() async { do { songs = try await session.client?.songs(.loved, loved: true, limit: 1000).tracks; problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }
}
private struct TVRecord<Words: View>: View {
    let url: URL?
    let title: String?
    let songs: [Song]
    var numbered = false
    let problem: String?
    let retry: () async -> Void
    @ViewBuilder var words: () -> Words
    var body: some View {
        if let title {
            HStack(alignment: .top, spacing: 70) {
                VStack(alignment: .leading, spacing: 20) {
                    Cover(url: url, title: title, ratio: 1, radius: 20, maxPixels: 1000).frame(width: 460)
                    Text(title).font(.headline).lineLimit(3)
                    words()
                    TVPlayButtons(songs: songs)
                }.frame(width: 520, alignment: .leading).focusSection()
                ScrollView { TVSongs(songs: songs, numbered: numbered).padding(30) }.scrollClipDisabled()
            }.padding(.top, 40)
        } else if let problem { TVProblem(message: problem) { await retry() } } else { ProgressView() }
    }
}

struct TVArtistView: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    let id: Int
    @State private var artist: ArtistDetail?
    @State private var problem: String?
    var body: some View {
        ScrollView {
            if let a = artist {
                VStack(alignment: .leading, spacing: 40) {
                    Text(a.name).font(.title2.bold())
                    Button { Task { if let s = try? await session.client?.songs(.random, artist: a.id, limit: 1000).tracks, !s.isEmpty { session.songs.play(s); router.showPlayer = true } } } label: { Label("Shuffle", systemImage: "shuffle") }.focusSection()
                    if !a.albums.isEmpty { TVRow(title: "Albums") { ForEach(a.albums) { TVAlbum(album: $0) } } }
                    if !a.appearsOn.isEmpty { TVRow(title: "Appears on") { ForEach(a.appearsOn) { TVAlbum(album: $0) } } }
                    if !a.top.isEmpty { Text("Most played").font(.headline); TVSongs(songs: a.top) }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .overlay { if artist == nil { if let problem { TVProblem(message: problem) { await load() } } else { ProgressView() } } }
        .task { await load() }
    }
    private func load() async { do { artist = try await session.client?.artist(id); problem = nil } catch is CancellationError {} catch { problem = error.localizedDescription } }
}

/// Every album, or every artist, a part at a time.
struct TVAllMusic: View {
    @Environment(AppSession.self) private var session
    let artists: Bool
    @State private var albums: [Album] = []
    @State private var people: [Artist] = []
    @State private var total: Int?
    @State private var loading = false
    @State private var problem: String?
    var body: some View {
        ScrollView {
            TVSquares {
                ForEach(people) { a in TVArtistTile(artist: a).onAppear { if a.id == people.last?.id { Task { await more() } } } }
                ForEach(albums) { a in TVAlbum(album: a).onAppear { if a.id == albums.last?.id { Task { await more() } } } }
            }
        }
        .overlay { if albums.isEmpty, people.isEmpty { if let problem { TVProblem(message: problem) { await more() } } else { ProgressView() } } }
        .task { if total == nil { await more() } }
    }
    private func more() async {
        let have = artists ? people.count : albums.count
        guard !loading, let client = session.client, total.map({ have < $0 }) ?? true else { return }
        loading = true; problem = nil
        do {
            if artists { let p = try await client.artists(offset: have), known = Set(people.map(\.id)); people += p.artists.filter { !known.contains($0.id) }; total = p.artists.isEmpty ? have : p.total }
            else { let p = try await client.albums(offset: have), known = Set(albums.map(\.id)); albums += p.albums.filter { !known.contains($0.id) }; total = p.albums.isEmpty ? have : p.total }
        } catch is CancellationError {} catch { problem = error.localizedDescription }
        loading = false
    }
}

struct TVFindMusic: View {
    @Environment(AppSession.self) private var session
    @State private var text = ""
    @State private var found: MusicFound?
    var body: some View {
        ScrollView {
            if let f = found {
                VStack(alignment: .leading, spacing: 40) {
                    if f.isEmpty { ContentUnavailableView.search(text: text) }
                    if !f.artists.isEmpty { TVRow(title: "Artists") { ForEach(f.artists) { TVArtistTile(artist: $0) } } }
                    if !f.albums.isEmpty { TVRow(title: "Albums") { ForEach(f.albums) { TVAlbum(album: $0) } } }
                    if !f.tracks.isEmpty { Text("Songs").font(.headline); TVSongs(songs: f.tracks) }
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .searchable(text: $text, prompt: "Songs, albums, artists")
        .task(id: text) {
            let q = text.trimmingCharacters(in: .whitespaces)
            guard !q.isEmpty else { found = nil; return }
            try? await Task.sleep(for: .milliseconds(350))
            if !Task.isCancelled, let r = try? await session.client?.searchMusic(q) { found = r }
        }
    }
}

struct TVSongPlayer: View {
    @Environment(AppSession.self) private var session
    @FocusState private var focus: String?
    let song: Song
    var body: some View {
        let p = session.songs, loved = p.loved(song)
        HStack(spacing: 90) {
            Cover(url: session.art(song.albumId, song.cover), title: song.album, ratio: 1, radius: 24, maxPixels: 1400).frame(width: 620).shadow(color: .black.opacity(0.4), radius: 40, y: 20)
            VStack(alignment: .leading, spacing: 26) {
                Text(song.title).font(.title2.bold()).lineLimit(3)
                Text(song.artist).foregroundStyle(Theme.accent)
                Text(song.album).foregroundStyle(.secondary)
                if let e = p.error { Text(e).foregroundStyle(.red) }
                ProgressView(value: min(p.position, max(1, p.duration)), total: max(1, p.duration)).accessibilityLabel("Position")
                HStack { Text(clock(p.position)); Spacer(); Text(song.quality); Spacer(); Text("-" + clock(p.duration - p.position)) }.font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                HStack(spacing: 26) {
                    Button("Previous", systemImage: "backward.fill") { p.previous() }
                    Button(p.playing ? "Pause" : "Play", systemImage: p.playing ? "pause.fill" : "play.fill") { p.toggle() }.focused($focus, equals: "play")
                    Button("Next", systemImage: "forward.fill") { p.next() }.disabled(!p.hasNext)
                    Button(loved ? "Remove from favourites" : "Add to favourites", systemImage: loved ? "heart.fill" : "heart") { p.love(song, !loved) }
                }.labelStyle(.iconOnly).focusSection()
                HStack(spacing: 26) {
                    Button(p.queue.shuffle ? "Shuffle on" : "Shuffle off") { p.setShuffle(!p.queue.shuffle) }
                    Button(p.mode == .off ? "Repeat off" : p.mode == .all ? "Repeat all" : "Repeat one") { p.setRepeat(p.mode == .off ? .all : p.mode == .all ? .one : .off) }
                }.focusSection()
            }.frame(width: 800)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .defaultFocus($focus, "play")
        .onPlayPauseCommand { p.toggle() }
    }
}
