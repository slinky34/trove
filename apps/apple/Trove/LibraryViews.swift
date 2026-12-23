import SwiftUI
import TroveKit

struct LibrariesView: View {
    @Environment(AppSession.self) private var session
    let libraries: [Library]
    @State private var shelves: [Shelf] = []

    var body: some View {
        List {
            Section("Libraries") {
                ForEach(libraries) { l in
                    NavigationLink(value: Route.library(l)) { LabeledContent { Text("\(l.itemCount)") } label: { Label { Text(l.name); if let o = l.owner { Text(l.mine == true ? (l.shared == true ? "Yours, shared" : "Only you") : "Shared by \(o)").font(.caption).foregroundStyle(.secondary) } } icon: { Image(systemName: l.mediaType.symbol) } } }
                }
                if session.client != nil, session.ownLibraries || libraries.contains(where: { $0.mine == true }) { NavigationLink(value: Route.mine) { Label("My libraries", systemImage: "folder.badge.person.crop") } }
            }
            if !shelves.isEmpty {
                Section("Shelves") {
                    ForEach(shelves) { s in NavigationLink(value: Route.shelf(s)) { LabeledContent { Text("\(s.count)") } label: { Label(s.name, systemImage: "square.stack") } } }
                }
            }
            Section {
                NavigationLink(value: Route.downloads) { Label("Downloads", systemImage: "arrow.down.circle") }
                if session.hasMusic { NavigationLink(value: Route.requests) { Label("Requests", systemImage: "plus.bubble") } }
            }
        }
        .navigationTitle("Library")
        .task { if let s = try? await session.client?.shelves() { shelves = s } }
    }
}

/// Comics open as their series, the way Trove's web pages do; everything else as titles.
struct LibraryView: View {
    let library: Library
    @AppStorage("library.comics.each") private var each = false
    var body: some View {
        if library.mediaType == .comic, !each { SeriesLibraryView(library: library, each: $each) }
        else { TitlesView(library: library, each: library.mediaType == .comic ? $each : nil) }
    }
}

private struct ShowAs: View {
    @Binding var each: Bool
    var body: some View { Picker("Show as", selection: $each) { Text("Series").tag(false); Text("All chapters").tag(true) } }
}

struct SeriesLibraryView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let library: Library
    @Binding var each: Bool
    @State private var rows: [SeriesCard] = []
    @State private var total: Int?
    @State private var loading = false
    @State private var problem: String?
    @AppStorage("library.series.sort") private var sort = "name"
    @State private var read = ""
    @State private var generation = 0

    var body: some View {
        ScrollView {
            CoverGrid { ForEach(rows) { s in SeriesCardView(series: s).onAppear { if s.id == rows.last?.id { Task { await more() } } } } }.padding()
            if loading, !rows.isEmpty { ProgressView().padding() }
        }
        .overlay {
            if rows.isEmpty {
                if let problem { Problem(message: problem) { Task { await reload() } } }
                else if total == nil { ProgressView() }
                else { ContentUnavailableView("No series match", systemImage: library.mediaType.symbol) }
            }
        }
        .navigationTitle(library.name)
        .toolbar {
            Menu("Sort and filter", systemImage: "line.3.horizontal.decrease.circle") {
                ShowAs(each: $each)
                Picker("Sort", selection: $sort) { Text("A to Z").tag("name"); Text("Recently added").tag("added"); Text("Recently updated").tag("updated") }
                Picker("Show", selection: $read) { Text("Everything").tag(""); Text("Unread").tag("unread"); Text("In progress").tag("reading"); Text("Read").tag("read") }
            }
        }
        .refreshable { await reload() }
        .task(id: "\(sort)|\(read)") { await reload() }
        // Counts change once a chapter has been read; keep the place in the list.
        .onChange(of: router.closed) { Task { await recount() } }
        .onChange(of: router.changes) { Task { await reload() } }
    }

    private func reload() async {
        generation += 1
        rows = []; total = nil; problem = nil; loading = false
        // On its own, so that a screen being put together again can't stop it halfway and leave the page loading for good.
        await Task { await more() }.value
    }
    private func recount() async {
        guard !rows.isEmpty, let client = session.client else { return }
        let mine = generation
        if let page = try? await client.series(library: library.id, sort: sort, read: read.isEmpty ? nil : read, limit: min(500, max(60, rows.count))), mine == generation, rows.count <= 500 {
            rows = page.items; total = page.total
        }
    }
    private func more() async {
        guard !loading, let client = session.client else { return }
        if let total, rows.count >= total { return }
        loading = true
        let mine = generation
        do {
            let page = try await client.series(library: library.id, sort: sort, read: read.isEmpty ? nil : read, offset: rows.count)
            guard mine == generation else { return }
            let have = Set(rows.map(\.id)), new = page.items.filter { !have.contains($0.id) }
            rows += new
            total = new.isEmpty ? rows.count : page.total
        } catch is CancellationError {} catch { if mine == generation { problem = error.localizedDescription; total = total ?? rows.count } }
        if mine == generation { loading = false }
    }
}

/// Every title in a library, a page at a time.
struct TitlesView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let library: Library
    var each: Binding<Bool>?
    @State private var items: [Item] = []
    @State private var total: Int?
    @State private var loading = false
    @State private var problem: String?
    @AppStorage("library.sort") private var sort = "title"
    @State private var status = ""
    @State private var generation = 0

    var body: some View {
        ScrollView {
            CoverGrid {
                ForEach(items) { item in
                    ItemCard(item: item).onAppear { if item.id == items.last?.id { Task { await more() } } }
                }
            }
            .padding()
            if loading, !items.isEmpty { ProgressView().padding() }
        }
        .overlay {
            if items.isEmpty {
                if let problem { Problem(message: problem) { Task { await reload() } } }
                else if total == nil { ProgressView() }
                else { ContentUnavailableView("Nothing matches", systemImage: library.mediaType.symbol) }
            }
        }
        .navigationTitle(library.name)
        .toolbar {
            Menu("Sort and filter", systemImage: "line.3.horizontal.decrease.circle") {
                if let each { ShowAs(each: each) }
                Picker("Sort", selection: $sort) { Text("Title").tag("title"); Text("Recently updated").tag("updated"); Text("Recently added").tag("added"); Text("Published").tag("published") }
                Picker("Show", selection: $status) { Text("Everything").tag(""); Text("In progress").tag("reading"); Text("Not started").tag("unread"); Text("Finished").tag("finished"); Text("Want to read").tag("want_to_read") }
            }
        }
        .refreshable { await reload() }
        .task(id: sort + status) { await reload() }
        .onChange(of: router.changes) { Task { await reload() } }
    }

    private func reload() async {
        generation += 1
        items = []; total = nil; problem = nil; loading = false
        // On its own, so that a screen being put together again can't stop it halfway and leave the page loading for good.
        await Task { await more() }.value
    }

    private func more() async {
        guard !loading, let client = session.client else { return }
        // A collapsed page can be shorter than asked for, so only an empty one is the end.
        if let total, items.count >= total { return }
        loading = true
        let mine = generation
        do {
            let page = try await client.items(library: library.id, sort: sort, order: sort == "title" ? "asc" : "desc", status: status.isEmpty ? nil : status, collapse: each == nil, offset: items.count)
            guard mine == generation else { return }
            let have = Set(items.map(\.id))
            let new = page.items.filter { !have.contains($0.id) }
            items += new
            total = new.isEmpty ? items.count : page.total
        } catch is CancellationError {} catch { if mine == generation { problem = error.localizedDescription; total = total ?? items.count } }
        if mine == generation { loading = false }
    }
}

struct ShelfView: View {
    @Environment(AppSession.self) private var session
    let shelf: Shelf
    @State private var items: [Item]?
    @State private var problem: String?
    var body: some View {
        ScrollView { CoverGrid { ForEach(items ?? []) { ItemCard(item: $0) } }.padding() }
            .overlay {
                if let problem { Problem(message: problem) } else if items == nil { ProgressView() }
                else if items?.isEmpty == true { ContentUnavailableView("This shelf is empty", systemImage: "square.stack") }
            }
            .navigationTitle(shelf.name)
            .task { do { items = try await session.client?.shelfItems(shelf.id).items } catch { problem = error.localizedDescription } }
    }
}

struct SearchView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    private var text: String { router.search }
    @State private var results: [Item]?
    @State private var music: MusicFound?
    @State private var problem: String?

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 22) {
                if let m = music, !m.isEmpty {
                    let songs = Array(m.tracks.prefix(5))
                    Button { router.go(.music(text.trimmingCharacters(in: .whitespaces))) } label: { HStack { Text("Music").font(.title2.bold()); Image(systemName: "chevron.right").font(.subheadline.bold()).foregroundStyle(.secondary) } }.buttonStyle(.plain).accessibilityAddTraits(.isHeader)
                    if !m.artists.isEmpty { ScrollView(.horizontal, showsIndicators: false) { HStack(alignment: .top, spacing: 14) { ForEach(m.artists.prefix(8)) { ArtistCard(artist: $0, width: 96) } } } }
                    if !m.albums.isEmpty { ScrollView(.horizontal, showsIndicators: false) { HStack(alignment: .top, spacing: 14) { ForEach(m.albums.prefix(8)) { AlbumCard(album: $0, width: 124) } } } }
                    ForEach(Array(songs.enumerated()), id: \.element.id) { i, s in SongRow(song: s, under: "\(s.artist) · \(s.album)") { session.songs.play(songs, at: i) } }
                    if results?.isEmpty == false { Text("Books, comics and podcasts").font(.title2.bold()).accessibilityAddTraits(.isHeader) }
                }
                CoverGrid { ForEach(results ?? []) { ItemCard(item: $0) } }
            }.padding()
        }
            .overlay {
                if let problem { Problem(message: problem) }
                else if results?.isEmpty == true, music?.isEmpty != false { ContentUnavailableView.search(text: text) }
                else if results == nil { ContentUnavailableView("Search your library", systemImage: "magnifyingglass", description: Text("Titles, authors and series.")) }
            }
            .navigationTitle("Search")
            #if os(iOS)
            .searchable(text: Bindable(router).search, placement: .navigationBarDrawer(displayMode: .always), prompt: "Titles, authors, series")
            .textInputAutocapitalization(.never)
            #else
            .searchable(text: Bindable(router).search, prompt: "Titles, authors, series")
            #endif
            .autocorrectionDisabled()
            .task(id: text) {
                let q = text.trimmingCharacters(in: .whitespaces)
                problem = nil
                guard !q.isEmpty else { results = nil; music = nil; return }
                try? await Task.sleep(for: .milliseconds(300))
                guard !Task.isCancelled else { return }
                async let songs = session.hasMusic ? session.client?.searchMusic(q) : nil
                do { results = try await session.client?.items(q: q).items } catch is CancellationError {} catch { if !Task.isCancelled { problem = error.localizedDescription } }
                let heard = try? await songs
                if !Task.isCancelled { music = heard ?? nil }
            }
    }
}

struct PodcastsView: View {
    @Environment(AppSession.self) private var session
    /// One library's shows, or all of them.
    var library: Library?
    @State private var feeds: [PodcastFeed]?
    @State private var problem: String?
    var body: some View {
        ScrollView {
            CoverGrid {
                ForEach(feeds ?? []) { f in
                    NavigationLink(value: Route.podcast(f)) {
                        VStack(alignment: .leading, spacing: 6) {
                            Cover(url: f.imageUrl.flatMap(URL.init(string:)), title: f.title ?? "Podcast", ratio: 1)
                            Text(f.title ?? "Podcast").font(.subheadline.weight(.medium)).lineLimit(2)
                            Text(f.episodes == 1 ? "1 episode" : "\(f.episodes) episodes").font(.caption).foregroundStyle(.secondary)
                        }
                    }.buttonStyle(.plain)
                }
            }.padding()
        }
        .overlay {
            if let problem { Problem(message: problem) } else if feeds == nil { ProgressView() }
            else if feeds?.isEmpty == true { ContentUnavailableView("No podcasts yet", systemImage: "mic", description: Text("An admin can add them on your Trove server.")) }
        }
        .navigationTitle(library?.name ?? "Podcasts")
        .task { do { feeds = try await session.client?.podcasts(library: library?.id) } catch { problem = error.localizedDescription } }
    }
}

struct PodcastView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let feed: PodcastFeed
    @State private var episodes: [Item]?
    @State private var problem: String?
    /// Episodes ticked to download, or nil when not choosing.
    @State private var picked: Set<Int>?
    @State private var removing: Item?

    var body: some View {
        List {
            if let d = feed.description, !d.isEmpty { Text(plain(d)).font(.subheadline).foregroundStyle(.secondary).lineLimit(5) }
            ForEach(episodes ?? []) { e in
                if let now = picked {
                    Button { if wants(e) { picked = now.symmetricDifference([e.id]) } } label: {
                        HStack(spacing: 12) {
                            if wants(e) { Image(systemName: now.contains(e.id) ? "checkmark.circle.fill" : "circle").font(.title2).foregroundStyle(now.contains(e.id) ? Theme.accent : .secondary) } else { DownloadMark(id: e.id) }
                            about(e)
                            Spacer(minLength: 0)
                        }.contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).accessibilityAddTraits(now.contains(e.id) ? .isSelected : [])
                } else {
                    HStack(spacing: 12) {
                        Button { router.open(e, session) } label: {
                            Image(systemName: session.player.item?.id == e.id && session.player.playing ? "speaker.wave.2.circle.fill" : "play.circle.fill").font(.title).foregroundStyle(Theme.accent)
                        }.buttonStyle(.plain).accessibilityLabel("Play \(e.title)")
                        NavigationLink(value: Route.item(e.id)) { HStack { about(e); Spacer(minLength: 0) } }
                        save(e)
                    }
                    .contextMenu {
                        if wants(e) { Button("Download", systemImage: "arrow.down.circle") { fetch([e]) } }
                        if session.downloads.state(e.id) == .done { Button("Remove download", systemImage: "trash", role: .destructive) { session.downloads.remove(e.id) } }
                    }
                }
            }
        }
        .overlay { if episodes == nil { if let problem { Problem(message: problem) } else { ProgressView() } } }
        .navigationTitle(picked.map { "\($0.count) chosen" } ?? feed.title ?? "Podcast")
        .toolbar {
            if let now = picked {
                Button(now.count == left.count ? "None" : "All") { picked = now.count == left.count ? [] : Set(left.map(\.id)) }
                Button("Download") { fetch(left.filter { now.contains($0.id) }) }.disabled(now.isEmpty)
                Button("Cancel") { picked = nil }
            } else if episodes?.isEmpty == false {
                let fresh = left.filter { $0.progress?.status != "finished" }
                Menu("Download episodes", systemImage: "arrow.down.circle") {
                    Button("Newest 5 unplayed") { fetch(Array(fresh.prefix(5))) }.disabled(fresh.isEmpty)
                    Button("All unplayed (\(fresh.count))") { fetch(fresh) }.disabled(fresh.isEmpty)
                    Button("Choose episodes…") { picked = [] }.disabled(left.isEmpty)
                    if let id = feed.seriesId, session.downloads.asks.contains(where: { $0.series == id }) || !session.downloads.chapters(of: id).isEmpty { Divider(); NavigationLink("See downloads", value: Route.downloaded(id, feed.title ?? "Podcast")) }
                }
            }
        }
        .confirmationDialog("Remove this download?", isPresented: .init(get: { removing != nil }, set: { if !$0 { removing = nil } }), presenting: removing) { e in Button("Remove download", role: .destructive) { session.downloads.remove(e.id) } } message: { Text("“\($0.title)” stays on your server.") }
        .task(id: router.closed) {
            guard let id = feed.seriesId else { episodes = []; return }
            do { episodes = try await session.client?.episodes(of: id) } catch is CancellationError {} catch {
                // With no connection the episodes kept here are still worth listing.
                let here = session.downloads.chapters(of: id).map(\.item)
                if episodes == nil { if here.isEmpty { problem = error.localizedDescription } else { episodes = here } }
            }
        }
    }

    private func about(_ e: Item) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(e.title).lineLimit(2)
            HStack {
                if let d = e.publishedAt { Text(d.formatted(date: .abbreviated, time: .omitted)) }
                if let d = e.durationSeconds, d > 0 { Text(length(d)) }
                if e.progress?.status == "finished" { Text("Played") } else if let p = e.progress?.percent, p > 0 { Text("\(Int(p))%") }
            }.font(.caption).foregroundStyle(.secondary)
        }
    }
    @ViewBuilder private func save(_ e: Item) -> some View {
        let d = session.downloads
        switch d.state(e.id) {
        case .none: Button("Download \(e.title)", systemImage: "arrow.down.circle") { fetch([e]) }.labelStyle(.iconOnly).buttonStyle(.plain).foregroundStyle(.secondary)
        case .failed(let m): Button("Download failed. \(m) Try \(e.title) again", systemImage: "exclamationmark.arrow.circlepath") { fetch([e]) }.labelStyle(.iconOnly).buttonStyle(.plain).foregroundStyle(.red).help(m)
        case .done: Button { removing = e } label: { DownloadMark(id: e.id) }.buttonStyle(.plain).accessibilityLabel("Downloaded. Remove \(e.title)")
        case .waiting, .running: Button { d.cancel(e.id) } label: { DownloadMark(id: e.id) }.buttonStyle(.plain).accessibilityLabel("Cancel downloading \(e.title)")
        }
    }
    /// Not here, not on the way, or worth another try.
    private func wants(_ e: Item) -> Bool { switch session.downloads.state(e.id) { case .none, .failed: true; default: false } }
    private var left: [Item] { (episodes ?? []).filter(wants) }
    private func fetch(_ list: [Item]) { picked = nil; if let c = session.client { session.downloads.start(list.map { Downloads.Ask($0) }, client: c) } }
}
