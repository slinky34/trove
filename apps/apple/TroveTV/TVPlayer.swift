import SwiftUI
import TroveKit

struct TVPlayer: View {
    @Environment(AppSession.self) private var session
    @FocusState private var focus: String?

    var body: some View {
        if session.songs.active, let song = session.songs.song { TVSongPlayer(song: song) } else { book }
    }
    @ViewBuilder private var book: some View {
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

/// Comics with the remote: left and right turn pages, up and down move around a page that fills
/// the width, Select shows the controls, Menu goes back.
struct TVComic: View {
    enum Fit: String, CaseIterable, Identifiable { case spread, page, width; var id: String { rawValue }
        var label: String { switch self { case .spread: "Two pages"; case .page: "One page"; case .width: "Fill the width" } } }
    @Environment(AppSession.self) private var session
    @Environment(TVRouter.self) private var router
    @Environment(\.dismiss) private var dismiss
    let id: Int
    @State private var model: ComicModel?
    @State private var controls = false
    @State private var pan: CGFloat = 0
    @State private var tall: CGFloat = 0
    @AppStorage("tv.fit") private var fit = Fit.spread
    @FocusState private var reading: Bool

    private var step: Int { fit == .spread ? 2 : 1 }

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
        }, turn: { way in controls = false; turn(m, way) }, close: { dismiss() })
    }

    private func pages(_ m: ComicModel) -> some View {
        GeometryReader { g in
            Button { controls = true } label: {
                Group {
                    if fit == .width {
                        TVPage(model: m, page: m.page) { ratio in tall = g.size.width / ratio }.frame(width: g.size.width, height: max(g.size.height, tall), alignment: .top).offset(y: -pan)
                            .frame(width: g.size.width, height: g.size.height, alignment: .top).clipped()
                    } else {
                        HStack(spacing: 6) {
                            let pair = fit == .spread && m.page + 1 < m.count ? [m.page, m.page + 1] : [m.page]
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
                case .right: turn(m, forward)
                case .left: turn(m, -forward)
                case .down: if fit == .width, pan < tall - g.size.height - 1 { withAnimation { pan = min(tall - g.size.height, pan + g.size.height * 0.7) } } else { turn(m, 1) }
                case .up: if fit == .width, pan > 0 { withAnimation { pan = max(0, pan - g.size.height * 0.7) } } else { turn(m, -1) }
                @unknown default: break
                }
            }
            .onPlayPauseCommand { turn(m, 1) }
            .onChange(of: m.page, initial: true) { _, p in m.prefetch(around: p + step - 1, maxPixels: 2160) }
        }.ignoresSafeArea()
    }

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
