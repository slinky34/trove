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
                if session.client != nil { NavigationLink(value: Route.mine) { Label("My libraries", systemImage: "folder.badge.person.crop") } }
            }
            if !shelves.isEmpty {
                Section("Shelves") {
                    ForEach(shelves) { s in NavigationLink(value: Route.shelf(s)) { LabeledContent { Text("\(s.count)") } label: { Label(s.name, systemImage: "square.stack") } } }
                }
            }
            Section { NavigationLink(value: Route.downloads) { Label("Downloads", systemImage: "arrow.down.circle") } }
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
    @State private var problem: String?

    var body: some View {
        ScrollView { CoverGrid { ForEach(results ?? []) { ItemCard(item: $0) } }.padding() }
            .overlay {
                if let problem { Problem(message: problem) }
                else if results?.isEmpty == true { ContentUnavailableView.search(text: text) }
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
                guard !q.isEmpty else { results = nil; return }
                try? await Task.sleep(for: .milliseconds(300))
                guard !Task.isCancelled else { return }
                do { results = try await session.client?.items(q: q).items } catch is CancellationError {} catch { if !Task.isCancelled { problem = error.localizedDescription } }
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
                            Text("\(f.episodes) episodes").font(.caption).foregroundStyle(.secondary)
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
    var body: some View {
        List {
            if let d = feed.description, !d.isEmpty { Text(plain(d)).font(.subheadline).foregroundStyle(.secondary).lineLimit(5) }
            ForEach(episodes ?? []) { e in
                HStack(spacing: 12) {
                    Button { router.open(e, session) } label: {
                        Image(systemName: session.player.item?.id == e.id && session.player.playing ? "speaker.wave.2.circle.fill" : "play.circle.fill").font(.title).foregroundStyle(Theme.accent)
                    }.buttonStyle(.plain).accessibilityLabel("Play \(e.title)")
                    NavigationLink(value: Route.item(e.id)) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(e.title).lineLimit(2)
                            HStack {
                                if let d = e.durationSeconds, d > 0 { Text(length(d)) }
                                if e.progress?.status == "finished" { Text("Played") } else if let p = e.progress?.percent, p > 0 { Text("\(Int(p))%") }
                            }.font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .overlay { if let problem { Problem(message: problem) } else if episodes == nil { ProgressView() } }
        .navigationTitle(feed.title ?? "Podcast")
        .task(id: router.closed) {
            guard let id = feed.seriesId else { episodes = []; return }
            do { episodes = try await session.client?.items(series: id, sort: "published", order: "desc", collapse: false, limit: 200).items } catch { problem = error.localizedDescription }
        }
    }
}

struct DownloadsView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    var body: some View {
        let d = session.downloads
        let saved = d.saved.values.sorted { $0.item.title < $1.item.title }
        List {
            ForEach(d.active.keys.sorted(), id: \.self) { id in
                HStack {
                    switch d.state(id) {
                    case .running(let f): ProgressView(value: f) { Text("Downloading…") }
                    case .failed(let m): Label(m, systemImage: "exclamationmark.triangle").foregroundStyle(.red)
                    default: ProgressView("Waiting…")
                    }
                    Button("Cancel", systemImage: "xmark.circle.fill") { d.cancel(id) }.labelStyle(.iconOnly).buttonStyle(.plain).foregroundStyle(.secondary)
                }
            }
            ForEach(saved) { m in
                Button { router.open(m.item, session) } label: {
                    HStack(spacing: 12) {
                        Cover(url: Cover.url(m.item, session), title: m.item.cardTitle, ratio: m.item.mediaType.coverRatio, radius: 5).frame(width: 44)
                        VStack(alignment: .leading) {
                            Text(m.item.cardTitle).lineLimit(2)
                            if m.item.comicSeriesId != nil { Text(m.item.cardDetail).font(.subheadline).foregroundStyle(.secondary).lineLimit(1) }
                            Text(m.bytes.formatted(.byteCount(style: .file))).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                    }.contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .contextMenu { Button("Remove download", systemImage: "trash", role: .destructive) { d.remove(m.id) } }
                .swipeActions { Button("Remove", role: .destructive) { d.remove(m.id) } }
            }
        }
        .overlay { if saved.isEmpty, d.active.isEmpty { ContentUnavailableView("No downloads", systemImage: "arrow.down.circle", description: Text("Download a book, audiobook or chapter to open it without a connection.")) } }
        .navigationTitle("Downloads")
    }
}
