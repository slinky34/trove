import SwiftUI
import TroveKit

extension Downloads {
    /// What a download is doing, in words: "Page 12 of 40".
    func doing(_ id: Int) -> String {
        switch state(id) {
        case .none: ""
        case .waiting: "Waiting"
        case .done: "On this device"
        case .failed(let m): m
        case .running(let f):
            if let w = work[id] { w.parts.count > 1 ? "\(w.parts[w.at].name) of \(w.parts.count)" : "\(Int(f * 100))%" } else { "Starting…" }
        }
    }
    func chapters(of series: Int) -> [Manifest] {
        let all = saved.values.filter { $0.item.shelfSeriesId == series }
        if all.first?.item.mediaType == .podcast { return all.sorted { ($0.item.publishedAt ?? .distantPast) > ($1.item.publishedAt ?? .distantPast) } }
        return all.sorted { ($0.item.seriesIndex ?? .infinity, $0.item.title) < ($1.item.seriesIndex ?? .infinity, $1.item.title) }
    }
}

private func count(_ n: Int, _ media: MediaType?) -> String { let one = media == .podcast ? "episode" : "chapter"; return n == 1 ? "1 \(one)" : "\(n) \(one)s" }
private func size(_ b: Int64) -> String { b.formatted(.byteCount(style: .file)) }

/// How far a download has got, in words with a bar under them.
private struct Doing: View {
    let id: Int, downloads: Downloads
    var body: some View {
        let s = downloads.state(id)
        VStack(alignment: .leading, spacing: 4) {
            if case .failed(let m) = s { Label(m, systemImage: "exclamationmark.triangle").foregroundStyle(.red) } else { Text(downloads.doing(id)).monospacedDigit() }
            if case .running(let f) = s { ProgressView(value: f) }
        }
        .font(.subheadline).foregroundStyle(.secondary)
    }
}

/// A chapter's download in its list: here, on the way, or waiting.
struct DownloadMark: View {
    @Environment(AppSession.self) private var session
    let id: Int
    var body: some View {
        switch session.downloads.state(id) {
        case .none: EmptyView()
        case .done: Image(systemName: "arrow.down.circle.fill").foregroundStyle(.secondary).accessibilityLabel("Downloaded")
        case .waiting: Image(systemName: "clock").foregroundStyle(.secondary).accessibilityLabel("Waiting to download")
        case .running(let f): ProgressView(value: f).progressViewStyle(.circular).controlSize(.small).accessibilityLabel("Downloading")
        case .failed: Image(systemName: "exclamationmark.triangle").foregroundStyle(.red).accessibilityLabel("Download failed")
        }
    }
}

struct DownloadsView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @State private var removing: [Int] = []
    @State private var asking = false
    private struct Story<T>: Identifiable { let id: String, all: [T] }

    var body: some View {
        let d = session.downloads
        // A story is one line, with its chapters inside.
        let coming = stories(d.asks) { $0.series.map { "s\($0)" } ?? "i\($0.id)" }
        let here = stories(d.saved.values.sorted { $0.item.shelfTitle.localizedStandardCompare($1.item.shelfTitle) == .orderedAscending }) { $0.item.shelfSeriesId.map { "s\($0)" } ?? "i\($0.item.id)" }
        List {
            if !coming.isEmpty {
                Section("Downloading") {
                    ForEach(coming) { g in
                        let a = g.all.first { if case .running = d.state($0.id) { true } else { false } } ?? g.all[0]
                        HStack(spacing: 12) {
                            NavigationLink(value: a.series.map { Route.downloaded($0, a.title) } ?? .parts(a.id, a.title)) {
                                HStack(spacing: 12) {
                                    Cover(url: (a.media == .comic ? a.series : nil).flatMap { session.client?.seriesCoverURL($0) } ?? session.client?.coverURL(a.id), title: a.title, ratio: a.media.coverRatio, radius: 5).frame(width: 44)
                                    VStack(alignment: .leading, spacing: 3) {
                                        Text(a.title).lineLimit(2)
                                        if a.series != nil { Text(a.detail).font(.subheadline).foregroundStyle(.secondary).lineLimit(1) }
                                        Doing(id: a.id, downloads: d)
                                        if g.all.count > 1 { Text("\(count(g.all.count, a.media)) to go").font(.caption).foregroundStyle(.secondary) }
                                    }
                                }
                            }
                            Button("Cancel \(a.title)", systemImage: "xmark.circle.fill") { d.cancel(g.all.map(\.id)) }.labelStyle(.iconOnly).buttonStyle(.plain).foregroundStyle(.secondary)
                        }
                    }
                }
            }
            if !here.isEmpty {
                Section(coming.isEmpty ? "" : "On this device") {
                    ForEach(here) { g in
                        let m = g.all[0], ids = g.all.map(\.id)
                        Group {
                            if let series = m.item.shelfSeriesId { NavigationLink(value: Route.downloaded(series, m.item.shelfTitle)) { row(m, count(g.all.count, m.item.mediaType) + " · " + size(g.all.reduce(0) { $0 + $1.bytes })) } }
                            else { Button { router.open(m.item, session) } label: { row(m, size(m.bytes)) }.buttonStyle(.plain) }
                        }
                        .contextMenu { Button("Remove download", systemImage: "trash", role: .destructive) { remove(ids) } }
                        .swipeActions { Button("Remove", role: .destructive) { remove(ids) } }
                    }
                }
            }
        }
        .overlay { if here.isEmpty, coming.isEmpty { ContentUnavailableView("No downloads", systemImage: "arrow.down.circle", description: Text("Download a book, audiobook, episode or chapter to open it without a connection.")) } }
        .navigationTitle("Downloads")
        .confirmationDialog("Remove \(count(removing.count, removing.first.flatMap { d.saved[$0]?.item.mediaType })) from this device?", isPresented: $asking, titleVisibility: .visible) { Button("Remove", role: .destructive) { d.remove(removing) } } message: { Text("They stay on your server.") }
    }

    private func remove(_ ids: [Int]) { if ids.count > 1 { removing = ids; asking = true } else { session.downloads.remove(ids) } }
    private func row(_ m: Downloads.Manifest, _ detail: String) -> some View {
        HStack(spacing: 12) {
            Cover(url: Cover.url(m.item, session), title: m.item.shelfTitle, ratio: m.item.mediaType.coverRatio, radius: 5).frame(width: 44)
            VStack(alignment: .leading) { Text(m.item.shelfTitle).lineLimit(2); Text(detail).font(.subheadline).foregroundStyle(.secondary) }
            Spacer()
        }.contentShape(Rectangle())
    }
    /// Grouped by story, in the order each first comes up.
    private func stories<T>(_ all: [T], _ key: (T) -> String) -> [Story<T>] {
        var order: [String] = [], groups: [String: [T]] = [:]
        for x in all { let k = key(x); if groups[k] == nil { order.append(k) }; groups[k, default: []].append(x) }
        return order.map { Story(id: $0, all: groups[$0]!) }
    }
}

/// One story's chapters or one show's episodes: those on the way, then those here.
struct DownloadedSeriesView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let id: Int, name: String
    @State private var asking = false

    var body: some View {
        let d = session.downloads, coming = d.asks.filter { $0.series == id }, here = d.chapters(of: id)
        let media = coming.first?.media ?? here.first?.item.mediaType, show = media == .podcast
        List {
            NavigationLink(show ? "See the whole show" : "See the whole story", value: show ? Route.podcast(PodcastFeed(id: -id, seriesId: id, title: name)) : Route.series(id))
            if !coming.isEmpty {
                Section {
                    ForEach(coming) { a in
                        HStack(spacing: 12) {
                            NavigationLink(value: Route.parts(a.id, a.detail)) { VStack(alignment: .leading, spacing: 3) { Text(a.detail); Doing(id: a.id, downloads: d) } }
                            if case .failed = d.state(a.id) { Button("Try \(a.detail) again", systemImage: "arrow.clockwise") { if let c = session.client { d.start([a], client: c) } }.labelStyle(.iconOnly).buttonStyle(.plain) }
                            Button("Cancel \(a.detail)", systemImage: "xmark.circle.fill") { d.cancel(a.id) }.labelStyle(.iconOnly).buttonStyle(.plain).foregroundStyle(.secondary)
                        }
                    }
                } header: { HStack { Text("Downloading"); Spacer(); Button("Cancel all") { d.cancel(coming.map(\.id)) }.font(.subheadline).buttonStyle(.borderless) } }
            }
            if !here.isEmpty {
                Section("On this device") {
                    ForEach(here) { m in
                        Button { router.open(m.item, session) } label: {
                            VStack(alignment: .leading, spacing: 3) { Text(m.item.title).lineLimit(2); Text((m.pageCount.map { "\($0) pages · " } ?? (show ? m.item.publishedAt.map { $0.formatted(date: .abbreviated, time: .omitted) + " · " } ?? "" : "")) + size(m.bytes)).font(.subheadline).foregroundStyle(.secondary) }
                                .frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .contextMenu { Button("Remove download", systemImage: "trash", role: .destructive) { d.remove(m.id) } }
                        .swipeActions { Button("Remove", role: .destructive) { d.remove(m.id) } }
                    }
                }
            }
        }
        .navigationTitle(name)
        #if os(iOS)
        .navigationBarTitleDisplayMode(.inline)
        #endif
        .toolbar { if !here.isEmpty { Button(show ? "Remove all episodes" : "Remove all chapters", systemImage: "trash") { asking = true } } }
        .confirmationDialog("Remove \(count(here.count, media)) from this device?", isPresented: $asking, titleVisibility: .visible) { Button("Remove", role: .destructive) { d.remove(here.map(\.id)) } } message: { Text("They stay on your server.") }
    }
}

/// What's inside one download: its tracks, its pages or its file, each with how far it has got.
struct DownloadPartsView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @Environment(\.dismiss) private var dismiss
    let id: Int, name: String

    var body: some View {
        let d = session.downloads, s = d.state(id)
        List {
            Section {
                if s == .none { Text("Not downloaded").foregroundStyle(.secondary) } else { Doing(id: id, downloads: d) }
                if let m = d.saved[id] { LabeledContent("Size", value: size(m.bytes)); Button("Open") { router.open(m.item, session) } }
                if case .failed = s, let a = d.asks.first(where: { $0.id == id }) { Button("Try again") { if let c = session.client { d.start([a], client: c) } } }
            }
            if let w = d.work[id] {
                Section("Inside") {
                    ForEach(Array(w.parts.enumerated()), id: \.offset) { i, p in
                        HStack {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(p.name)
                                if p.size > 0 { Text(size(p.size)).font(.caption).foregroundStyle(.secondary) }
                                if i == w.at { ProgressView(value: w.fraction) }
                            }
                            Spacer()
                            if i < w.at { Image(systemName: "checkmark.circle.fill").foregroundStyle(.secondary).accessibilityLabel("Downloaded") }
                            else if i == w.at { Image(systemName: "arrow.down.circle").foregroundStyle(Theme.accent).accessibilityLabel("Downloading") }
                            else { Image(systemName: "clock").foregroundStyle(.secondary).accessibilityLabel("Waiting") }
                        }
                    }
                }
            }
        }
        .navigationTitle(name)
        #if os(iOS)
        .navigationBarTitleDisplayMode(.inline)
        #endif
        .toolbar { if s != .none, s != .done { Button("Cancel download", systemImage: "xmark") { d.cancel(id); dismiss() } } }
    }
}
