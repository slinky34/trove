import SwiftUI
import TroveKit

struct TVPlayer: View {
    @Environment(AppSession.self) private var session
    @FocusState private var focus: String?

    var body: some View {
        let p = session.player
        HStack(spacing: 90) {
            if let item = p.item {
                Cover(url: Cover.url(item, session), title: item.title, ratio: 1, radius: 24, maxPixels: 1400).frame(width: 620).shadow(color: .black.opacity(0.4), radius: 40, y: 20)
                VStack(alignment: .leading, spacing: 26) {
                    Text(item.title).font(.title2.bold()).lineLimit(3)
                    Text(item.byline).foregroundStyle(.secondary)
                    if let c = p.chapter { Text(c.title).foregroundStyle(Theme.accent) }
                    if let e = p.error { Text(e).foregroundStyle(.red) }
                    ProgressView(value: min(p.position, p.duration), total: max(1, p.duration)).accessibilityLabel("Position")
                    HStack { Text(clock(p.position)); Spacer(); Text("-" + clock((p.duration - p.position) / Double(p.rate))) }.font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    HStack(spacing: 26) {
                        Button("Previous chapter", systemImage: "backward.end.fill") { p.previousChapter() }
                        Button("Back 15 seconds", systemImage: "gobackward.15") { p.skip(-15) }
                        Button(p.playing ? "Pause" : "Play", systemImage: p.playing ? "pause.fill" : "play.fill") { p.toggle() }.focused($focus, equals: "play")
                        Button("Forward 30 seconds", systemImage: "goforward.30") { p.skip(30) }
                        Button("Next chapter", systemImage: "forward.end.fill") { p.nextChapter() }
                    }.labelStyle(.iconOnly).focusSection()
                    HStack(spacing: 26) {
                        Menu("Speed \(p.rate.formatted())×") { ForEach([0.75, 1, 1.25, 1.5, 1.75, 2] as [Float], id: \.self) { r in Button("\(r.formatted())×") { p.rate = r } } }
                        Menu(p.sleep == .off ? "Sleep timer" : "Sleep timer on") {
                            ForEach([15, 30, 45, 60], id: \.self) { m in Button("\(m) minutes") { p.setSleep(minutes: m) } }
                            if p.chapter != nil { Button("End of chapter") { p.sleepAtChapterEnd() } }
                            if p.sleep != .off { Button("Turn off") { p.setSleep(minutes: nil) } }
                        }
                    }.focusSection()
                }.frame(width: 800)
            } else if let e = p.error { TVProblem(message: e) } else { ProgressView() }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .defaultFocus($focus, "play")
        .onPlayPauseCommand { p.toggle() }
    }
}

/// Comics with the remote: one page on the screen, left and right turn it, up and down move around a page
/// that's taller than the screen, Select shows the controls, Menu goes back.
struct TVComic: View {
    enum Fit: String, CaseIterable, Identifiable { case page, width, spread; var id: String { rawValue }
        var label: String { switch self { case .spread: "Two pages"; case .page: "One page"; case .width: "Fill the width" } } }
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    @Environment(\.dismiss) private var dismiss
    let id: Int
    @State private var model: ComicModel?
    @State private var controls = false
    @State private var pan: CGFloat = 0
    /// The page's width over its height, once it's loaded.
    @State private var ratio: CGFloat = 1
    @State private var screen = CGSize(width: 1920, height: 1080)
    // Was "tv.fit", which started on two pages side by side.
    @AppStorage("tv.layout") private var fit = Fit.page
    @FocusState private var reading: Bool

    private var step: Int { fit == .spread ? 2 : 1 }
    /// A long webtoon strip: whole, it would be a sliver down the middle of the TV.
    private var strip: Bool { fit == .page && ratio < 0.5 }
    private var scrolls: Bool { strip || fit == .width }
    private var wide: CGFloat { strip ? screen.width / 2 : screen.width }
    private var tall: CGFloat { scrolls ? max(screen.height, wide / ratio) : screen.height }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let model {
                if model.count > 0 { pages(model) }
                else if let f = model.failure { TVProblem(message: f) { await model.open() } }
                else { ProgressView("Getting the pages…") }
                if controls, model.count > 0 { panel(model) }
            }
        }
        .preferredColorScheme(.dark)
        .task { if model == nil { let m = ComicModel(session: session, id: id); model = m; follow(m); await m.open(); reading = true } }
        .onExitCommand { if controls { controls = false; reading = true } else { dismiss() } }
        .onDisappear { router.host.comic = nil; router.saved(model?.flush()) }
    }

    /// A phone or computer can turn the pages too.
    private func follow(_ m: ComicModel) {
        router.host.comic = .init(now: {
            var n = NowOnTV()
            n.kind = .comic; n.title = m.item?.title ?? ""; n.subtitle = m.item?.seriesName ?? ""; n.itemId = m.item?.id ?? id
            if m.count > 0 { n.page = m.page + 1; n.pages = m.count }
            return n
        }, turn: { way in controls = false; go(m, way) }, close: { dismiss() })
    }

    private func pages(_ m: ComicModel) -> some View {
        GeometryReader { g in
            Button { controls = true } label: {
                Group {
                    if fit != .spread {
                        TVPage(model: m, page: m.page) { ratio = $0 }.frame(width: wide, height: tall, alignment: .top).offset(y: -pan)
                            .frame(width: g.size.width, height: g.size.height, alignment: .top).clipped()
                    } else {
                        HStack(spacing: 6) {
                            let pair = m.page + 1 < m.count ? [m.page, m.page + 1] : [m.page]
                            ForEach(m.mode == .rtl ? pair.reversed() : pair, id: \.self) { TVPage(model: m, page: $0) { _ in } }
                        }.frame(width: g.size.width, height: g.size.height)
                    }
                }.contentShape(Rectangle())
            }
            .buttonStyle(TVPlain()).focused($reading).disabled(controls)
            .accessibilityLabel("Page \(m.page + 1) of \(m.count)")
            .onMoveCommand { direction in
                let forward = m.mode == .rtl ? -1 : 1
                switch direction {
                case .right: go(m, forward)
                case .left: go(m, -forward)
                case .down: if !move(1) { turn(m, 1) }
                case .up: if !move(-1) { turn(m, -1) }
                @unknown default: break
                }
            }
            .onPlayPauseCommand { go(m, 1) }
            .onChange(of: g.size, initial: true) { _, s in screen = s }
            .onChange(of: m.page, initial: true) { _, p in m.prefetch(around: p + step - 1, maxPixels: 2160) }
        }.ignoresSafeArea()
    }

    /// Up or down a page that's taller than the screen. False at its end.
    private func move(_ way: Int) -> Bool {
        let end = tall - screen.height
        guard scrolls, way > 0 ? pan < end - 1 : pan > 0 else { return false }
        withAnimation { pan = min(end, max(0, pan + CGFloat(way) * screen.height * (strip ? 0.85 : 0.7))) }
        return true
    }

    /// The next thing to read: the rest of a strip comes before the next page.
    private func go(_ m: ComicModel, _ way: Int) { if !(strip && move(way)) { turn(m, way) } }

    private func turn(_ m: ComicModel, _ way: Int) {
        pan = 0
        // On a two-page view the last single page still counts as the end.
        if way > 0, m.page + step >= m.count { if m.page < m.count - 1 { m.page = m.count - 1; return }; if let n = m.next { Task { await m.open(n.id); reading = true } }; return }
        if way < 0, m.page > 0, m.page < step { m.page = 0; return }
        if let c = m.step(way * step) { Task { await m.open(c); reading = true } }
    }

    private func panel(_ m: ComicModel) -> some View {
        @Bindable var m = m
        return VStack(spacing: 30) {
            Text(m.item?.title ?? "").font(.headline)
            Text("Page \(m.page + 1) of \(m.count)").foregroundStyle(.secondary)
            Picker("Layout", selection: $fit) { ForEach(Fit.allCases) { Text($0.label).tag($0) } }.pickerStyle(.segmented).onChange(of: fit) { pan = 0 }
            Picker("Direction", selection: $m.mode) { Text("Left to right").tag(ComicMode.ltr); Text("Right to left").tag(ComicMode.rtl) }.pickerStyle(.segmented)
            HStack {
                Button("Previous chapter") { if let c = m.previous { controls = false; Task { await m.open(c.id); reading = true } } }.disabled(m.previous == nil)
                Button("Keep reading") { controls = false; reading = true }
                Button("Next chapter") { if let c = m.next { controls = false; Task { await m.open(c.id); reading = true } } }.disabled(m.next == nil)
            }
        }
        .padding(60).background(.regularMaterial, in: RoundedRectangle(cornerRadius: 40)).focusSection()
    }
}

private struct TVPlain: ButtonStyle { func makeBody(configuration: Configuration) -> some View { configuration.label } }

private struct TVPage: View {
    let model: ComicModel
    let page: Int
    let sized: (CGFloat) -> Void
    @State private var image: CGImage?
    @State private var failure: String?
    var body: some View {
        ZStack {
            if let image { Image(decorative: image, scale: 1).resizable().scaledToFit() } else if let failure { Text(failure).foregroundStyle(.white) } else { ProgressView() }
        }
        .task(id: "\(model.item?.id ?? 0)-\(page)") {
            image = nil; failure = nil
            do { let i = try await model.image(page, maxPixels: 2160); image = i; sized(CGFloat(i.width) / CGFloat(i.height)) } catch is CancellationError {} catch { failure = error.localizedDescription }
        }
    }
}
