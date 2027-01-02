import SwiftUI
import TroveKit

struct ItemView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let id: Int
    @State private var item: Item?
    @State private var problem: String?
    @State private var actionProblem: String?
    @State private var similar: [Item] = []
    @State private var deleting = false
    @State private var log = LogModel()
    @Environment(\.dismiss) private var dismiss

    /// It has a page in the reading log: a server from before that has only the stars.
    private func logged(_ item: Item) -> Bool { log.book != nil && (item.mediaType == .book || item.mediaType == .audiobook) }

    var body: some View {
        ScrollView {
            if let item {
                VStack(alignment: .leading, spacing: 24) {
                    ViewThatFits(in: .horizontal) {
                        HStack(alignment: .top, spacing: 28) { cover(item).frame(width: 230); info(item).frame(minWidth: 320, maxWidth: .infinity, alignment: .leading) }
                        VStack(alignment: .leading, spacing: 18) { cover(item).frame(maxWidth: 230).frame(maxWidth: .infinity); info(item) }
                    }
                    if let d = item.description, !d.isEmpty { Blurb(text: plain(d)) }
                    if let c = item.chapters, c.count > 1 { chapters(item, c) }
                    if logged(item) { LogCards(log: log) }
                    facts(item)
                }
                .padding().frame(maxWidth: 900).frame(maxWidth: .infinity)
                ShelfRow(title: "More like this", items: similar).padding(.bottom, 24)
            }
        }
        .overlay { if item == nil { if let problem { Problem(message: problem) { Task { await load() } } } else { ProgressView() } } }
        .navigationTitle(item?.title ?? "")
        #if os(iOS)
        .navigationBarTitleDisplayMode(.inline)
        #endif
        .task(id: router.closed) { await load() }
        .confirmationDialog("Delete “\(item?.title ?? "")”?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { remove() }
        } message: { Text("Its file is deleted from the server too, and can't be brought back.") }
        .alert("That didn't work", isPresented: .init(get: { actionProblem != nil }, set: { if !$0 { actionProblem = nil } })) {} message: { Text(actionProblem ?? "") }
    }

    private func load() async {
        do {
            guard let client = session.client else { return }
            var fresh = try await client.item(id)
            fresh.progress = await session.outbox.resume(id, server: fresh.progress)
            item = fresh
            if fresh.mediaType == .book || fresh.mediaType == .audiobook {
                log.saved = { Task { await refresh() } }
                await log.open(.item(id), client)
            }
            if similar.isEmpty { similar = (try? await client.similar(id)) ?? [] }
        } catch is CancellationError {} catch {
            if let local = session.downloads.saved[id]?.item {
                var l = local; l.progress = await session.outbox.resume(id, server: l.progress); item = l
            } else if item == nil { problem = error.localizedDescription }
        }
    }

    /// The status and dates above, after they were changed in the log.
    private func refresh() async {
        guard let client = session.client, var fresh = try? await client.item(id) else { return }
        fresh.progress = await session.outbox.resume(id, server: fresh.progress)
        item = fresh
    }

    private func remove() {
        Task {
            guard let client = session.client else { return }
            do { try await client.deleteMyItem(id); router.changes += 1; dismiss() } catch { actionProblem = error.localizedDescription }
        }
    }

    private func cover(_ item: Item) -> some View {
        Cover(url: Cover.url(item, session), title: item.title, ratio: item.mediaType.coverRatio, radius: 14, maxPixels: 900).shadow(color: .black.opacity(0.35), radius: 18, y: 10)
    }

    private func info(_ item: Item) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(item.title).font(.title.bold()).accessibilityAddTraits(.isHeader)
            if let s = item.subtitle, !s.isEmpty { Text(s).font(.title3).foregroundStyle(.secondary) }
            if !item.authors.isEmpty { Text("by \(item.authors.formatted(.list(type: .and)))").foregroundStyle(.secondary) }
            if !item.narrators.isEmpty { Text("Read by \(item.narrators.formatted(.list(type: .and)))").font(.subheadline).foregroundStyle(.secondary) }
            if let sid = item.seriesId, let name = item.seriesName, item.mediaType != .podcast {
                NavigationLink(value: Route.series(sid)) { Label(name + (item.seriesIndex.map { " · \($0.formatted())" } ?? ""), systemImage: "square.stack") }
            }
            if let p = item.progress, p.going || (p.status == "on_hold" && p.percent > 0) {
                HStack { ProgressBar(value: p.percent / 100).frame(maxWidth: 220); Text("\(Int(p.percent))%").font(.caption).foregroundStyle(.secondary) }
            }
            HStack(spacing: 10) {
                Button { router.open(item, session) } label: { Label(verb(item), systemImage: item.mediaType.isAudio ? "play.fill" : "book.fill").bold().padding(.horizontal, 6) }
                    .buttonStyle(.borderedProminent).disabled(item.readerKind == nil)
                DownloadButton(item: item)
                if item.mediaType.isAudio { TVButton().buttonStyle(.bordered) }
                Menu("More", systemImage: "ellipsis") {
                    if item.mediaType.isAudio { Button("Play after this", systemImage: "text.append") { session.player.enqueue(item) } }
                    if item.readerKind == .comic {
                        ForEach(session.tv.screens) { s in Button("Read on \(s.name)", systemImage: "appletv") { Task {
                            session.tv.pick(s.id)
                            if await session.tv.send(.init(.open, item: id)) { router.showPlayer = true } else { actionProblem = session.tv.problem }
                        } } }
                    }
                    if item.mine == true { Divider(); Button("Delete from my library", systemImage: "trash", role: .destructive) { deleting = true } }
                }.labelStyle(.iconOnly).buttonStyle(.bordered).fixedSize()
            }.controlSize(.large).padding(.top, 4)
            StatusMenu(progress: item.progress, media: item.mediaType) { s in act { try await $0.setStatus([id], status: s.rawValue) } }
            // Books and audiobooks have it with the rest of what you made of them, further down.
            if !logged(item) { Stars(rating: item.progress?.rating ?? 0) { r in act { try await $0.setStatus([id], rating: r ?? 0) } } }
            ForEach(item.editions ?? []) { e in
                NavigationLink(value: Route.item(e.id)) { Label(e.mediaType.isAudio ? "Listen to the audiobook" : "Read the book", systemImage: e.mediaType.symbol) }
            }
            TrackingToggle(what: .item(item.id), media: item.mediaType, library: item.libraryId)
            if item.readerKind == nil { Text("The app can't open \(item.formats.map { $0.uppercased() }.formatted(.list(type: .or))) files.").font(.footnote).foregroundStyle(.secondary) }
        }
    }

    private func verb(_ item: Item) -> String {
        let going = item.progress?.going == true || (item.progress?.status == "on_hold" && (item.progress?.percent ?? 0) > 0)
        return item.mediaType.isAudio ? (going ? "Resume" : "Play") : (going ? "Continue" : "Read")
    }

    private func act(_ work: @escaping (TroveClient) async throws -> Void) {
        Task {
            guard let client = session.client else { return }
            do { try await work(client); await load() } catch { actionProblem = error.localizedDescription }
        }
    }

    private func chapters(_ item: Item, _ list: [Chapter]) -> some View {
        DisclosureGroup {
            ForEach(Array(list.enumerated()), id: \.offset) { _, c in
                Button { Task { await session.player.play(item, at: c.start) }; router.showPlayer = true } label: {
                    HStack { Text(c.title).lineLimit(1); Spacer(); Text(clock(c.start)).monospacedDigit().foregroundStyle(.secondary) }.contentShape(Rectangle()).padding(.vertical, 6)
                }.buttonStyle(.plain)
                Divider()
            }
        } label: { Text("\(list.count) chapters").font(.headline) }
    }

    private func facts(_ item: Item) -> some View {
        let size = (item.files ?? []).filter { !$0.missing }.reduce(Int64(0)) { $0 + $1.sizeBytes }
        let rows: [(String, String)] = [
            ("Length", item.durationSeconds.map { $0 > 0 ? length($0) : "" } ?? ""), ("Pages", item.pageCount.map(String.init) ?? ""),
            ("Publisher", item.publisher ?? ""), ("Published", item.publishedAt?.formatted(date: .abbreviated, time: .omitted) ?? ""),
            ("Language", item.language.flatMap { Locale.current.localizedString(forLanguageCode: $0) ?? $0 } ?? ""),
            ("Format", item.formats.map { $0.uppercased() }.joined(separator: ", ")), ("Size", size > 0 ? size.formatted(.byteCount(style: .file)) : "")].filter { !$0.1.isEmpty }
        return VStack(spacing: 8) { ForEach(rows, id: \.0) { r in LabeledContent(r.0, value: r.1) }
            if let t = item.tags, !t.isEmpty { VStack(alignment: .leading, spacing: 8) { Text("Tags"); Tags(names: t) }.frame(maxWidth: .infinity, alignment: .leading) }
        }
    }
}

/// Each tag opens everything that has it.
struct Tags: View {
    @Environment(Router.self) private var router
    let names: [String]
    @State private var all = false
    private static let few = 12
    var body: some View {
        // The same tag can come from two places.
        let list = names.reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
        Flow {
            ForEach(all || list.count <= Self.few + 1 ? list : Array(list.prefix(Self.few)), id: \.self) { t in
                Button { router.spot.go(.tag(t)) } label: { Text(t).lineLimit(1) }.accessibilityHint("Shows everything with this tag")
            }
            if !all, list.count > Self.few + 1 { Button("\(list.count - Self.few) more") { all = true }.tint(.secondary) }
        }
        .buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small)
    }
}

/// Side by side, carrying on underneath when a row is full.
struct Flow: Layout {
    var gap: CGFloat = 8
    private func places(_ width: CGFloat, _ views: Subviews) -> ([CGRect], CGSize) {
        var x: CGFloat = 0, y: CGFloat = 0, row: CGFloat = 0, widest: CGFloat = 0, out: [CGRect] = []
        for v in views {
            var s = v.sizeThatFits(.unspecified)
            if s.width > width { s = v.sizeThatFits(.init(width: width, height: nil)) }
            if x > 0, x + s.width > width { x = 0; y += row + gap; row = 0 }
            out.append(CGRect(origin: CGPoint(x: x, y: y), size: s))
            x += s.width + gap; row = max(row, s.height); widest = max(widest, x - gap)
        }
        return (out, CGSize(width: widest, height: y + row))
    }
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize { places(proposal.width ?? .infinity, subviews).1 }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (v, r) in zip(subviews, places(bounds.width, subviews).0) { v.place(at: CGPoint(x: bounds.minX + r.minX, y: bounds.minY + r.minY), proposal: .init(r.size)) }
    }
}

/// Your status, to see and to change, with when you started and finished.
struct StatusMenu: View {
    let progress: ReadProgress?
    let media: MediaType
    let pick: (ReadingStatus) -> Void

    private var now: ReadingStatus { progress.flatMap { ReadingStatus(rawValue: $0.status) } ?? .unread }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Menu {
                Picker("Your status", selection: Binding(get: { now }, set: { if $0 != now { pick($0) } })) {
                    ForEach(ReadingStatus.groups, id: \.name) { g in
                        Section(g.name) { ForEach(g.all.filter { $0.fits(media) }) { s in Label(s.label(media), systemImage: s.symbol).tag(s) } }
                    }
                }.pickerStyle(.inline).labelsHidden()
            } label: { Label(now.label(media), systemImage: now.symbol) }
                .buttonStyle(.bordered).fixedSize().accessibilityLabel("Your status").accessibilityValue(now.label(media))
            if !dates.isEmpty { Text(dates).font(.subheadline).foregroundStyle(.secondary) }
        }
    }

    private var dates: String {
        guard let p = progress, now != .unread, now != .wantToRead else { return "" }
        func day(_ d: Date) -> String { d.formatted(date: .abbreviated, time: .omitted) }
        var parts: [String] = []
        if p.done, let d = p.finishedAt { parts.append("\(now.label(media)) \(day(d))") }
        if let d = p.startedAt { parts.append("\(parts.isEmpty ? "Started" : "started") \(day(d))") }
        if now == .rereading, let d = p.finishedAt { parts.append("last finished \(day(d))") }
        return parts.joined(separator: " · ")
    }
}

/// Quarter stars: tap or slide along them. The same value again takes it back, where that's allowed.
struct Stars: View {
    let rating: Double
    var size: CGFloat = 24
    var set: ((Double?) -> Void)?
    @State private var sliding: Double?
    private static let gap: CGFloat = 4

    var body: some View {
        let shown = sliding ?? rating, width = size * 5 + Self.gap * 4
        HStack(spacing: Self.gap) {
            ForEach(0..<5, id: \.self) { n in
                Image(systemName: "star").resizable().scaledToFit().foregroundStyle(.secondary.opacity(0.7))
                    .overlay {
                        Image(systemName: "star.fill").resizable().scaledToFit().foregroundStyle(Mood.gold)
                            .mask(alignment: .leading) { Rectangle().frame(width: size * min(1, max(0, shown - Double(n)))) }
                    }
                    .frame(width: size, height: size)
            }
        }
        .contentShape(Rectangle())
        .modifier(Adjust(rating: rating, set: set))
        .overlay { if set != nil { touch(width) } }
    }
    private func tapped(_ x: CGFloat, _ width: CGFloat) { let v = Self.value(x, width); set?(v == rating ? nil : v) }
    @ViewBuilder private func touch(_ width: CGFloat) -> some View {
        #if os(iOS)
        StarTouch { tapped($0, width) } slid: { x, done in
            if done { if let v = sliding { set?(v) }; sliding = nil } else { sliding = x.map { Self.value($0, width) } }
        }.accessibilityHidden(true)
        #else
        Color.clear.contentShape(Rectangle())
            .gesture(SpatialTapGesture().onEnded { tapped($0.location.x, width) })
            .simultaneousGesture(DragGesture(minimumDistance: 6).onChanged { sliding = Self.value($0.location.x, width) }.onEnded { _ in if let v = sliding { set?(v) }; sliding = nil })
            .accessibilityHidden(true)
        #endif
    }
    /// Swiping up and down changes it with VoiceOver. Stars that only show a rating aren't a control.
    private struct Adjust: ViewModifier {
        let rating: Double
        let set: ((Double?) -> Void)?
        func body(content: Content) -> some View {
            let named = content.accessibilityElement(children: .ignore).accessibilityLabel("Your rating").accessibilityValue(rating > 0 ? "\(rating.formatted()) of 5" : "Not rated")
            if let set { named.accessibilityAdjustableAction { set(min(5, max(0.25, rating + ($0 == .increment ? 0.25 : -0.25)))) } } else { named }
        }
    }
    static func value(_ x: CGFloat, _ width: CGFloat) -> Double { min(5, max(0.25, (x / width * 20).rounded(.up) / 4)) }
}

#if os(iOS)
/// Taps, and slides that start sideways. SwiftUI's own drag keeps the page from scrolling when a finger starts on the stars.
private struct StarTouch: UIViewRepresentable {
    let tapped: (CGFloat) -> Void
    let slid: (CGFloat?, Bool) -> Void
    func makeUIView(context: Context) -> UIView {
        let v = UIView(), pan = UIPanGestureRecognizer(target: context.coordinator, action: #selector(Hand.pan))
        pan.delegate = context.coordinator
        v.addGestureRecognizer(pan)
        v.addGestureRecognizer(UITapGestureRecognizer(target: context.coordinator, action: #selector(Hand.tap)))
        return v
    }
    func updateUIView(_ v: UIView, context: Context) { context.coordinator.view = self }
    func makeCoordinator() -> Hand { Hand(self) }

    final class Hand: NSObject, UIGestureRecognizerDelegate {
        var view: StarTouch
        init(_ view: StarTouch) { self.view = view }
        @objc func tap(_ g: UITapGestureRecognizer) { view.tapped(g.location(in: g.view).x) }
        @objc func pan(_ g: UIPanGestureRecognizer) {
            switch g.state {
            case .began, .changed: view.slid(g.location(in: g.view).x, false)
            case .ended: view.slid(nil, true)
            default: view.slid(nil, false)
            }
        }
        func gestureRecognizerShouldBegin(_ g: UIGestureRecognizer) -> Bool {
            guard let pan = g as? UIPanGestureRecognizer else { return true }
            let v = pan.velocity(in: pan.view)
            return abs(v.x) > abs(v.y)
        }
    }
}
#endif

struct DownloadButton: View {
    @Environment(AppSession.self) private var session
    let item: Item
    @State private var confirm = false
    var body: some View {
        let d = session.downloads
        Group {
            switch d.state(item.id) {
            case .none: Button("Download", systemImage: "arrow.down.circle") { start() }
            case .waiting: NavigationLink(value: Route.parts(item.id, item.title)) { Image(systemName: "clock") }.accessibilityLabel("Waiting to download. See details")
            case .running(let f): NavigationLink(value: Route.parts(item.id, item.title)) { ProgressView(value: f).progressViewStyle(.circular).controlSize(.small) }.accessibilityLabel("Downloading, \(Int(f * 100))% done. See details")
            case .done: Button("Downloaded", systemImage: "checkmark.circle.fill") { confirm = true }
            case .failed(let m): Button("Download failed. \(m) Try again", systemImage: "exclamationmark.arrow.circlepath") { d.cancel(item.id); start() }.help(m)
            }
        }
        .labelStyle(.iconOnly).buttonStyle(.bordered).disabled(item.readerKind == nil)
        .confirmationDialog("Remove this download?", isPresented: $confirm) { Button("Remove download", role: .destructive) { d.remove(item.id) } } message: { Text("It stays on your server.") }
    }
    private func start() { if let c = session.client { session.downloads.start(item, client: c) } }
}

/// A description, three lines at first. Tap it, or More, for the rest.
struct Blurb: View {
    let text: String
    @State private var open = false
    @State private var short: CGFloat = 0
    @State private var full: CGFloat = 0
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(text).lineLimit(open ? nil : 3)
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { if !open { short = $0 } }
                .background(alignment: .top) {
                    Text(text).fixedSize(horizontal: false, vertical: true).hidden().accessibilityHidden(true)
                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { full = $0 }
                }
                .contentShape(Rectangle())
                .onTapGesture { if open || full > short + 1 { open.toggle() } }
            if open || full > short + 1 {
                Button(open ? "Less" : "More") { open.toggle() }.buttonStyle(.borderless).foregroundStyle(Theme.accent)
            }
        }
        .font(.subheadline).foregroundStyle(.secondary)
    }
}

struct SeriesView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let id: Int
    @State private var series: SeriesDetail?
    @State private var problem: String?
    @AppStorage("series.newestFirst") private var newest = false
    @State private var deleting = false
    @State private var actionProblem: String?
    /// Chapters ticked to download, or nil when not choosing.
    @State private var picked: Set<Int>?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        GeometryReader { g in
            // Opened out, the story is on one side and its chapters on the other.
            if series != nil, g.size.width >= 600 { Halves(share: 0.42) { list(about: true, parts: false).padding(.trailing, 20) } second: { list(about: false, parts: true) } }
            else { list(about: true, parts: true) }
        }
        .overlay { if series == nil { if let problem { Problem(message: problem) { Task { await load() } } } else { ProgressView() } } }
        .navigationTitle(picked.map { "\($0.count) chosen" } ?? series?.name ?? "")
        #if os(iOS)
        .navigationBarTitleDisplayMode(.inline)
        #endif
        .toolbar {
            if let now = picked {
                Button(now.count == left.count ? "None" : "All") { picked = now.count == left.count ? [] : Set(left.map(\.id)) }
                Button("Download") { fetch(left.filter { now.contains($0.id) }) }.disabled(now.isEmpty)
                Button("Cancel") { picked = nil }
            } else {
            if let s = series {
                let unread = left.filter { !$0.read }, things = s.mediaType == .comic ? "chapters" : "books"
                Menu("Download \(things)", systemImage: "arrow.down.circle") {
                    Button("All \(things) (\(left.count))") { fetch(left) }.disabled(left.isEmpty)
                    Button("All unread (\(unread.count))") { fetch(unread) }.disabled(unread.isEmpty)
                    Button("Next 5 unread") { fetch(Array(unread.prefix(5))) }.disabled(unread.isEmpty)
                    Button("Choose \(things)…") { picked = [] }.disabled(left.isEmpty)
                    if session.downloads.asks.contains(where: { $0.series == id }) || !session.downloads.chapters(of: id).isEmpty { Divider(); NavigationLink("See downloads", value: Route.downloaded(id, s.name)) }
                }
            }
            Menu("Options", systemImage: "ellipsis.circle") {
                Button("Mark all as read", systemImage: "checkmark.circle") { mark(true, nil) }
                Button("Mark all as unread", systemImage: "circle") { mark(false, nil) }
                if series?.mine == true { Divider(); Button("Delete from my library", systemImage: "trash", role: .destructive) { deleting = true } }
            }
            }
        }
        .confirmationDialog("Delete “\(series?.name ?? "")” and everything in it?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { remove() }
        } message: { Text("The files are deleted from the server too, and can't be brought back.") }
        .alert("That didn't work", isPresented: .init(get: { actionProblem != nil }, set: { if !$0 { actionProblem = nil } })) {} message: { Text(actionProblem ?? "") }
        .task(id: router.closed) { await load() }
    }

    private func list(about: Bool, parts: Bool) -> some View {
        List {
            if let s = series, about {
                VStack(alignment: .leading, spacing: 14) {
                    HStack(alignment: .top, spacing: 18) {
                        Cover(url: s.hasCover ? session.client?.seriesCoverURL(id) : nil, title: s.name, ratio: (s.mediaType ?? .comic).coverRatio, radius: 12).frame(width: 130)
                        VStack(alignment: .leading, spacing: 8) {
                            Text(s.name).font(.title2.bold())
                            if !s.writers.isEmpty { Text(s.writers.prefix(3).joined(separator: ", ")).foregroundStyle(.secondary) }
                            Text("\(s.readCount) of \(s.itemCount) read").font(.subheadline).foregroundStyle(.secondary)
                            if parts { start(s) }
                        }
                    }
                    // Beside its chapters the column is narrow, so the button gets a line of its own.
                    if !parts { start(s) }
                    TrackingToggle(what: .series(id), media: s.mediaType ?? .comic, library: s.libraryId)
                    if let d = s.description, !d.isEmpty { Blurb(text: plain(d)) }
                    if !s.genres.isEmpty { Tags(names: s.genres) }
                }.listRowSeparator(.hidden)
            }
            if let s = series, parts {
                section(s.mediaType == .comic ? "Volumes" : "Books", s.volumes)
                section("Chapters", s.chapters)
                section("Extras", s.specials)
            }
        }
        .listStyle(.plain)
    }

    @ViewBuilder private func start(_ s: SeriesDetail) -> some View {
        if let next = s.continueItemId {
            Button { open(next) } label: { Text(s.readCount == 0 && !s.readingOrder.contains { ($0.progress?.percent ?? 0) > 0 } ? "Start \(s.continueLabel ?? "")" : "Continue \(s.continueLabel ?? "")").bold() }.buttonStyle(.borderedProminent)
        }
    }

    private func read(_ chapter: Int, on screen: String) {
        Task {
            session.tv.pick(screen)
            if await session.tv.send(.init(.open, item: chapter)) { router.showPlayer = true } else { actionProblem = session.tv.problem }
        }
    }

    private func remove() {
        Task {
            guard let client = session.client else { return }
            do { try await client.deleteMySeries(id); router.changes += 1; dismiss() } catch { actionProblem = error.localizedDescription }
        }
    }

    @ViewBuilder private func section(_ title: String, _ entries: [SeriesEntry]) -> some View {
        if !entries.isEmpty {
            Section {
                ForEach(newest ? entries.reversed() : entries) { e in
                    Button { tap(e) } label: {
                        HStack {
                            if let now = picked, wants(e) { Image(systemName: now.contains(e.id) ? "checkmark.circle.fill" : "circle").foregroundStyle(now.contains(e.id) ? Theme.accent : .secondary) }
                            VStack(alignment: .leading, spacing: 2) {
                                Text(e.heading).fontWeight(e.read ? .regular : .semibold)
                                if let t = e.subheading { Text(t).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
                            }
                            Spacer()
                            DownloadMark(id: e.id)
                            if e.read { Image(systemName: "checkmark").foregroundStyle(.secondary).accessibilityLabel("Read") }
                            else if let p = e.progress?.percent, p > 0 { Text("\(Int(p))%").font(.caption).foregroundStyle(Theme.accent) }
                        }.contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(picked?.contains(e.id) == true ? .isSelected : [])
                    .contextMenu {
                        if wants(e) { Button("Download", systemImage: "arrow.down.circle") { fetch([e]) } }
                        if series?.mediaType == .comic {
                            ForEach(session.tv.screens) { t in Button("Read on \(t.name)", systemImage: "appletv") { read(e.id, on: t.id) } }
                        }
                        NavigationLink("Details", value: Route.item(e.id))
                        Button(e.read ? "Mark as unread" : "Mark as read") { mark(!e.read, [e.id]) }
                    }
                }
            } header: {
                HStack {
                    Text(title)
                    Spacer()
                    if entries.count > 1 {
                        Button { newest.toggle() } label: { Label(newest ? "Newest first" : "Oldest first", systemImage: newest ? "arrow.up" : "arrow.down").font(.subheadline) }
                            .buttonStyle(.borderless).tint(Theme.accent).accessibilityHint("Changes the order")
                    }
                }
            }
        }
    }

    private func load() async {
        do { series = try await session.client?.seriesDetail(id) } catch is CancellationError {} catch { if series == nil { problem = error.localizedDescription } }
    }
    private func open(_ item: Int) {
        Task { if let i = session.downloads.saved[item]?.item { router.open(i, session) } else if let i = try? await session.client?.item(item) { router.open(i, session) } }
    }
    private func mark(_ read: Bool, _ items: [Int]?) { Task { try? await session.client?.markSeries(id, read: read, items: items); await load() } }
    /// Not here, not on the way, or worth another try.
    private func wants(_ e: SeriesEntry) -> Bool { switch session.downloads.state(e.id) { case .none, .failed: true; default: false } }
    private var left: [SeriesEntry] { series?.readingOrder.filter(wants) ?? [] }
    private func fetch(_ list: [SeriesEntry]) {
        picked = nil
        if let s = series, let c = session.client { session.downloads.start(list.map { Downloads.Ask($0, of: s) }, client: c) }
    }
    private func tap(_ e: SeriesEntry) {
        guard let now = picked else { return open(e.id) }
        if wants(e) { picked = now.symmetricDifference([e.id]) }
    }
}
