import SwiftUI
import TroveKit

/// Home as the website's bookshelf: what you're reading, then tabs of covers.
struct BookshelfView: View {
    enum Tab: String, CaseIterable { case reading = "Reading", recent = "Recently added", series = "Series", want = "Want to read"
        var symbol: String { switch self { case .reading: "book"; case .recent: "sparkles"; case .series: "square.stack.3d.up"; case .want: "bookmark" } }
        var none: String { switch self { case .reading: "Nothing else in progress."; case .recent: "Nothing added yet."; case .series: "No series yet."; case .want: "Nothing on your want-to-read list." } }
    }
    private struct Rows { var items: [Item] = [], series: [SeriesCard] = []; var count: Int { items.count + series.count } }
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @SceneStorage("bookshelf.tab") private var tab = Tab.reading
    @State private var going: [Item]?
    @State private var rows: [Tab: Rows] = [:]
    @State private var problem: String?
    @State private var turn = 0

    var body: some View {
        let shown = tab == .reading ? going.map { Rows(items: Array($0.dropFirst())) } : rows[tab]
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                if let now = going?.first { NowReading(item: now) }
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) { ForEach(Tab.allCases, id: \.self) { t in
                        Button { tab = t } label: { Label(t.rawValue, systemImage: t.symbol).font(.subheadline.weight(.medium)).padding(.horizontal, 14).padding(.vertical, 9).background(t == tab ? AnyShapeStyle(Theme.accentDeep) : AnyShapeStyle(.quaternary), in: Capsule()).foregroundStyle(t == tab ? .white : .primary) }
                            .buttonStyle(.plain).accessibilityAddTraits(t == tab ? .isSelected : [])
                    } }
                }
                if let s = shown {
                    Text(s.count > 0 ? "\(s.count) \(tab == .series ? "series" : s.count == 1 ? "title" : "titles")" : tab == .reading && going?.isEmpty == true ? "Nothing in progress yet." : tab.none).font(.subheadline).foregroundStyle(.secondary)
                    CoverGrid { ForEach(s.items) { ItemCard(item: $0) }; ForEach(s.series) { SeriesCardView(series: $0) } }
                } else if let problem { Problem(message: problem) { turn += 1 } } else { ProgressView().frame(maxWidth: .infinity, minHeight: 200) }
            }.padding()
        }
        .refreshable { await session.refresh(); await loadGoing(); await load() }
        .task(id: "\(router.closed)\(session.offline)\(turn)") { await loadGoing() }
        .task(id: "\(tab)\(router.closed)\(session.offline)\(turn)") { await load() }
    }
    private func loadGoing() async {
        do { if let v = try await session.client?.continueItems(limit: 40) { going = v; problem = nil } } catch is CancellationError {} catch { if going == nil { problem = error.localizedDescription } }
    }
    private func load() async {
        guard let c = session.client else { return }
        do {
            switch tab {
            case .reading: return
            case .recent: rows[.recent] = Rows(items: try await c.items(sort: "added", order: "desc", home: true, limit: 96).items)
            case .series: rows[.series] = Rows(series: try await c.series(sort: "added", home: true, limit: 96).items)
            case .want: rows[.want] = Rows(items: try await c.wantToRead(home: true))
            }
            problem = nil
        } catch is CancellationError {} catch { if rows[tab] == nil { problem = error.localizedDescription } }
    }
}

private struct NowReading: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let item: Item
    var body: some View {
        let i = item, percent = i.progress?.percent ?? 0
        HStack(spacing: 18) {
            NavigationLink(value: Route.item(i.id)) { Cover(url: Cover.url(i, session), title: i.cardTitle, ratio: i.mediaType.coverRatio, radius: 10, maxPixels: 800).frame(width: i.mediaType.isAudio ? 136 : 116) }.buttonStyle(.plain).accessibilityLabel("Details")
            VStack(alignment: .leading, spacing: 5) {
                Text(i.mediaType.isAudio ? "NOW LISTENING" : "NOW READING").font(.caption.weight(.bold)).foregroundStyle(Theme.accent)
                Text(i.cardTitle).font(.title2.bold()).lineLimit(2).accessibilityAddTraits(.isHeader)
                if i.comicSeriesId != nil, i.seriesName != nil { Text(i.title).lineLimit(1) }
                if !i.authors.isEmpty { Text(i.authors.prefix(2).joined(separator: ", ")).font(.subheadline).foregroundStyle(.secondary).lineLimit(1) }
                if i.comicSeriesId == nil, let s = i.seriesId, let name = i.seriesName { NavigationLink(name, value: Route.series(s)).font(.subheadline).lineLimit(1) }
                ProgressView(value: min(1, percent / 100)).padding(.top, 6)
                HStack {
                    Text("\(Int(percent))%").font(.subheadline.bold().monospacedDigit()); Spacer()
                    if i.readerKind != nil { Button("Continue") { router.open(i, session) }.buttonStyle(.borderedProminent) } else { NavigationLink("Continue", value: Route.item(i.id)).buttonStyle(.borderedProminent) }
                }
            }
        }
        .padding(16).frame(maxWidth: 640, alignment: .leading).background(.quaternary.opacity(0.6), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }
}

/// Dashboard or Bookshelf, the same two as on the website.
struct HomeStyleMenu: View {
    @Environment(AppSession.self) private var session
    var body: some View {
        Menu("Home style", systemImage: "slider.horizontal.3") {
            Picker("Home style", selection: Binding { session.bookshelf } set: { session.choose(bookshelf: $0) }) { Label("Dashboard", systemImage: "rectangle.grid.1x2").tag(false); Label("Bookshelf", systemImage: "books.vertical").tag(true) }.pickerStyle(.inline)
        }
    }
}

/// A report to send to whoever runs the beta. It names no server, no person and nothing from the library.
struct ReportView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var what = ""
    private var text: String {
        let app = Bundle.main.infoDictionary, v = ProcessInfo.processInfo.operatingSystemVersion
        var u = utsname(); uname(&u)
        let model = withUnsafeBytes(of: &u.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        #if os(macOS)
        let system = "macOS"
        #else
        let system = UIDevice.current.systemName
        #endif
        return "What happened:\n\(what.trimmingCharacters(in: .whitespacesAndNewlines))\n\nTrove \(app?["CFBundleShortVersionString"] as? String ?? "") (\(app?["CFBundleVersion"] as? String ?? ""))\nTrove server: \(session.version ?? "not reached")\nDevice: \(model), \(system) \(v.majorVersion).\(v.minorVersion).\(v.patchVersion)"
    }
    var body: some View {
        NavigationStack {
            Form {
                Section { TextField("What did you do, and what went wrong?", text: $what, axis: .vertical).lineLimit(5...12) } footer: { Text("The app and server versions and the kind of device go with it. Your name, your server's address and your library don't.") }
            }
            .formStyle(.grouped).navigationTitle("Report a problem").inline()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { ShareLink(item: text) { Text("Send…") }.disabled(what.trimmingCharacters(in: .whitespaces).isEmpty) }
            }
        }
        #if os(macOS)
        .frame(width: 460, height: 340)
        #endif
    }
}
