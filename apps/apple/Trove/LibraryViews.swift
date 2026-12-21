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
                    NavigationLink(value: Route.library(l)) { LabeledContent { Text("\(l.itemCount)") } label: { Label(l.name, systemImage: l.mediaType.symbol) } }
                }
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

/// Every title in a library, a page at a time.
struct LibraryView: View {
    @Environment(AppSession.self) private var session
    let library: Library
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
                Picker("Sort", selection: $sort) { Text("Title").tag("title"); Text("Recently updated").tag("updated"); Text("Recently added").tag("added"); Text("Published").tag("published") }
                Picker("Show", selection: $status) { Text("Everything").tag(""); Text("In progress").tag("reading"); Text("Not started").tag("unread"); Text("Finished").tag("finished"); Text("Want to read").tag("want_to_read") }
            }
        }
        .refreshable { await reload() }
        .task(id: sort + status) { await reload() }
    }

    private func reload() async {
        generation += 1
        items = []; total = nil; problem = nil; loading = false
        await more()
    }

    private func more() async {
        guard !loading, let client = session.client else { return }
        // A collapsed page can be shorter than asked for, so only an empty one is the end.
        if let total, items.count >= total { return }
        loading = true
        let mine = generation
        do {
            let page = try await client.items(library: library.id, sort: sort, order: sort == "title" ? "asc" : "desc", status: status.isEmpty ? nil : status, offset: items.count)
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
    @State private var text = ""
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
            .searchable(text: $text, placement: .navigationBarDrawer(displayMode: .always), prompt: "Titles, authors, series")
            .textInputAutocapitalization(.never)
            #else
            .searchable(text: $text, prompt: "Titles, authors, series")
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
        .navigationTitle("Podcasts")
        .task { do { feeds = try await session.client?.podcasts() } catch { problem = error.localizedDescription } }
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
                        Cover(url: Cover.url(m.item, session), title: m.item.title, ratio: m.item.mediaType.coverRatio, radius: 5).frame(width: 44)
                        VStack(alignment: .leading) {
                            Text(m.item.title).lineLimit(2)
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
