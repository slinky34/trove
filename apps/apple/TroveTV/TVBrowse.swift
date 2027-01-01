import SwiftUI
import TroveKit

struct TVCard: View {
    @Environment(AppSession.self) private var session
    let item: Item
    var width: CGFloat = 230
    private var title: String { item.cardTitle }
    private var detail: String { item.cardDetail }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            NavigationLink(value: item.comicSeriesId.map(TVRoute.series) ?? .item(item.id)) {
                Cover(url: Cover.url(item, session), title: title, ratio: item.mediaType.coverRatio, radius: 12)
                    .frame(width: width)
                    .overlay(alignment: .bottom) {
                        if !item.isSeriesCard, let p = item.progress, p.going {
                            Capsule().fill(.black.opacity(0.55)).frame(height: 8).overlay(alignment: .leading) { Capsule().fill(Theme.accent).frame(width: max(8, (width - 24) * min(1, p.percent / 100))) }.padding(12)
                        }
                    }
            }
            .buttonStyle(.card)
            .accessibilityLabel("\(title), \(detail)")
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.caption).lineLimit(1)
                Text(detail).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            }.frame(width: width, alignment: .leading).accessibilityHidden(true)
        }
    }
}

struct TVShelf: View {
    let title: String
    let items: [Item]
    var body: some View {
        if !items.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                Text(title).font(.headline)
                ScrollView(.horizontal, showsIndicators: false) {
                    // Not lazy: a lazy row is as tall as its first card, so a square audiobook squashed the covers after it.
                    HStack(alignment: .top, spacing: 44) { ForEach(items) { TVCard(item: $0, width: $0.mediaType.isAudio ? 270 : 220) } }.padding(.vertical, 24)
                }.scrollClipDisabled()
            }.focusSection()
        }
    }
}

struct TVProblem: View {
    let message: String
    var retry: (() async -> Void)?
    var body: some View {
        ContentUnavailableView { Label("That didn't load", systemImage: "wifi.exclamationmark") } description: { Text(message) } actions: { if let retry { Button("Try again") { Task { await retry() } } } }
    }
}

struct TVHome: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    let libraries: [Library]
    private var shown: [Library] { libraries.filter { $0.onHome != false } }
    @State private var going: [Item] = []
    @State private var fresh: [Item] = []
    @State private var recent: [Int: [Item]] = [:]
    @State private var loaded = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 40) {
                TVShelf(title: "Continue", items: going)
                TVShelf(title: "New chapters", items: fresh)
                ForEach(shown) { l in TVShelf(title: "New in \(l.name)", items: recent[l.id] ?? []) }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
        .overlay {
            if session.offline, going.isEmpty { TVProblem(message: "Trove can't reach your server.") { await session.refresh() } }
            else if !loaded { ProgressView() }
        }
        .task(id: "\(shown.map(\.id))\(router.closed)\(session.offline)") {
            guard let client = session.client else { return }
            if let v = try? await client.continueItems() { going = v.filter(\.opensOnTV) }
            if let v = try? await client.newChapters() { fresh = v.filter(\.opensOnTV) }
            await withTaskGroup(of: (Int, [Item]?).self) { g in
                for l in shown { g.addTask { (l.id, try? await client.tvItems(l, sort: "updated", order: "desc", limit: 20).items) } }
                for await (id, items) in g { if let items { recent[id] = items } }
            }
            loaded = true
        }
    }
}

private struct TVGrid: View {
    let items: [Item]
    var reachedEnd: () -> Void = {}
    var body: some View {
        LazyVGrid(columns: Array(repeating: GridItem(.fixed(240), spacing: 44, alignment: .top), count: 6), spacing: 60) {
            ForEach(items) { i in TVCard(item: i, width: 240).onAppear { if i.id == items.last?.id { reachedEnd() } } }
        }.padding(.vertical, 40)
    }
}

struct TVLibrary: View {
    @Environment(AppSession.self) private var session
    let library: Library
    @State private var items: [Item] = []
    @State private var total: Int?
    @State private var read = 0
    @State private var loading = false
    @State private var problem: String?

    var body: some View {
        ScrollView { TVGrid(items: items) { Task { await more() } } }
            .overlay {
                if items.isEmpty { if let problem { TVProblem(message: problem) { await more() } } else if total == nil { ProgressView() } else { ContentUnavailableView("Nothing here yet", systemImage: library.mediaType.symbol) } }
            }
            .task { if items.isEmpty { await more() } }
    }
    private func more() async {
        guard !loading, let client = session.client else { return }
        if let total, read >= total { return }
        loading = true; problem = nil
        do {
            // A page can hold nothing that opens here: then the next one is read too.
            var new: [Item] = []
            repeat {
                let page = try await client.tvItems(library, sort: "title", order: "asc", offset: read)
                let have = Set(items.map(\.id))
                new = page.items.filter { !have.contains($0.id) }
                items += new; read += page.read; total = page.read == 0 ? read : page.total
            } while new.isEmpty && read < (total ?? 0)
        } catch is CancellationError {} catch { problem = error.localizedDescription }
        loading = false
    }
}

struct TVSearch: View {
    @Environment(AppSession.self) private var session
    @State private var text = ""
    @State private var results: [Item] = []
    var body: some View {
        ScrollView { TVGrid(items: results) }
            .searchable(text: $text, prompt: "Titles, authors, series")
            .task(id: text) {
                let q = text.trimmingCharacters(in: .whitespaces)
                guard !q.isEmpty else { results = []; return }
                try? await Task.sleep(for: .milliseconds(350))
                if !Task.isCancelled, let r = try? await session.client?.tvSearch(q) { results = r }
            }
    }
}

struct TVItem: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    let id: Int
    @State private var item: Item?
    @State private var problem: String?

    var body: some View {
        Group {
            if let item {
                HStack(alignment: .top, spacing: 70) {
                    Cover(url: Cover.url(item, session), title: item.title, ratio: item.mediaType.coverRatio, radius: 20, maxPixels: 1000).frame(width: 460)
                    ScrollView {
                        VStack(alignment: .leading, spacing: 22) {
                            Text(item.title).font(.title2.bold())
                            if !item.authors.isEmpty { Text(item.authors.formatted(.list(type: .and))).foregroundStyle(.secondary) }
                            if !item.narrators.isEmpty { Text("Read by \(item.narrators.formatted(.list(type: .and)))").font(.caption).foregroundStyle(.secondary) }
                            HStack(spacing: 24) {
                                if item.opensOnTV {
                                    Button { router.open(item, session) } label: { Label(verb(item), systemImage: item.mediaType.isAudio ? "play.fill" : "book.fill") }
                                } else { Label("Open this one on your iPhone, iPad or Mac", systemImage: "ipad.and.iphone").foregroundStyle(.secondary) }
                                if let sid = item.seriesId, item.mediaType != .podcast { NavigationLink("Series", value: TVRoute.series(sid)) }
                                let finished = item.progress?.done == true
                                Button(finished ? "Mark as not started" : "Mark as finished") { Task { try? await session.client?.setStatus([id], status: finished ? "unread" : "finished"); await load() } }
                            }.focusSection()
                            if let p = item.progress, p.going { Text("\(Int(p.percent))% done").foregroundStyle(Theme.accent) }
                            ForEach((item.editions ?? []).filter { $0.mediaType.isAudio }) { e in NavigationLink("Listen to the audiobook", value: TVRoute.item(e.id)) }
                            if let d = item.durationSeconds, d > 0 { Text(length(d)).font(.caption).foregroundStyle(.secondary) }
                            if let d = item.description, !d.isEmpty { Text(plain(d)).font(.body).foregroundStyle(.secondary).lineLimit(12) }
                        }.frame(maxWidth: .infinity, alignment: .leading).padding(20)
                    }.scrollClipDisabled()
                }.padding(.top, 40)
            } else if let problem { TVProblem(message: problem) { await load() } } else { ProgressView() }
        }
        .task(id: router.closed) { await load() }
    }
    private func verb(_ i: Item) -> String {
        let going = i.progress?.going == true
        return i.mediaType.isAudio ? (going ? "Resume" : "Play") : (going ? "Continue" : "Read")
    }
    private func load() async {
        do {
            guard var i = try await session.client?.item(id) else { return }
            i.progress = await session.outbox.resume(id, server: i.progress); item = i; problem = nil
        } catch is CancellationError {} catch { if item == nil { problem = error.localizedDescription } }
    }
}

struct TVSeries: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    let id: Int
    @State private var series: SeriesDetail?
    @AppStorage("series.newestFirst") private var newest = false
    @State private var problem: String?

    var body: some View {
        Group {
            if let s = series {
                HStack(alignment: .top, spacing: 70) {
                    VStack(alignment: .leading, spacing: 20) {
                        Cover(url: s.hasCover ? session.client?.seriesCoverURL(id) : nil, title: s.name, ratio: (s.mediaType ?? .comic).coverRatio, radius: 20).frame(width: 400)
                        Text("\(s.readCount) of \(s.itemCount) read").foregroundStyle(.secondary)
                        if let next = s.continueItemId, entries(s).contains(where: { $0.id == next }) { Button("Continue \(s.continueLabel ?? "")") { open(next) } }
                        if entries(s).count > 1 { Button(newest ? "Newest first" : "Oldest first", systemImage: newest ? "arrow.up" : "arrow.down") { newest.toggle() } }
                    }.focusSection()
                    List {
                        Section(s.name) {
                            ForEach(newest ? entries(s).reversed() : entries(s)) { e in
                                Button { open(e.id) } label: {
                                    HStack {
                                        Text(e.heading).lineLimit(1)
                                        if let t = e.mediaType == .comic ? e.officialTitle : e.subheading { Text(t).foregroundStyle(.secondary).lineLimit(1) }
                                        Spacer()
                                        if e.read { Image(systemName: "checkmark").accessibilityLabel("Read") } else if let p = e.progress?.percent, p > 0 { Text("\(Int(p))%").foregroundStyle(Theme.accent) }
                                    }
                                }
                            }
                        }
                    }.focusSection()
                }.padding(.top, 40)
            } else if let problem { TVProblem(message: problem) } else { ProgressView() }
        }
        .task(id: router.closed) { do { series = try await session.client?.seriesDetail(id) } catch is CancellationError {} catch { if series == nil { problem = error.localizedDescription } } }
    }
    private func entries(_ s: SeriesDetail) -> [SeriesEntry] { s.readingOrder.filter(\.opensOnTV) }
    private func open(_ item: Int) { Task { if let i = try? await session.client?.item(item) { router.open(i, session) } } }
}

struct TVPodcasts: View {
    @Environment(AppSession.self) private var session
    @State private var feeds: [PodcastFeed]?
    var body: some View {
        ScrollView {
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(300), spacing: 50, alignment: .top), count: 5), spacing: 60) {
                ForEach(feeds ?? []) { f in
                    VStack(alignment: .leading, spacing: 16) {
                        NavigationLink(value: TVRoute.podcast(f)) { Cover(url: f.imageUrl.flatMap(URL.init(string:)), title: f.title ?? "Podcast", ratio: 1, radius: 12).frame(width: 300) }.buttonStyle(.card).accessibilityLabel(f.title ?? "Podcast")
                        Text(f.title ?? "Podcast").font(.caption).lineLimit(1)
                    }
                }
            }.padding(.vertical, 40)
        }
        .overlay { if feeds == nil { ProgressView() } else if feeds?.isEmpty == true { ContentUnavailableView("No podcasts yet", systemImage: "mic") } }
        .task { feeds = (try? await session.client?.podcasts()) ?? feeds ?? [] }
    }
}

struct TVPodcast: View {
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    let feed: PodcastFeed
    @State private var episodes: [Item] = []
    var body: some View {
        List {
            Section(feed.title ?? "Podcast") {
                ForEach(episodes) { e in
                    Button { router.open(e, session) } label: {
                        HStack {
                            Text(e.title).lineLimit(1)
                            Spacer()
                            if e.progress?.status == "finished" { Image(systemName: "checkmark").accessibilityLabel("Played") } else if let d = e.durationSeconds, d > 0 { Text(length(d)).foregroundStyle(.secondary) }
                        }
                    }
                }
            }
        }
        .task(id: router.closed) { if let id = feed.seriesId, let r = try? await session.client?.items(series: id, sort: "published", order: "desc", collapse: false, limit: 200).items { episodes = r } }
    }
}
