import SwiftUI
import TroveKit

struct ComicReader: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let id: Int
    @State private var model: ComicModel?
    var body: some View {
        ZStack { Color.black.ignoresSafeArea(); if let model { ComicPages(model: model) } }
            .preferredColorScheme(.dark)
            .task { if model == nil { let m = ComicModel(session: session, id: id); model = m; await m.open() } }
            .onDisappear { router.saved(model?.flush()) }
    }
}

private struct ComicPages: View {
    @Environment(Router.self) private var router
    @Environment(\.scenePhase) private var scene
    @Bindable var model: ComicModel
    @State private var chrome = true
    @State private var zoom = 1.0
    @State private var pinch = 1.0
    @State private var pan = CGSize.zero
    @State private var drag = CGSize.zero
    @State private var scrolled: Int?
    @FocusState private var focused: Bool
    private let pixels = 2600

    var body: some View {
        GeometryReader { g in
            ZStack {
                if model.count > 0 { if model.mode == .webtoon { strip(g.size) } else { paged(g.size) } }
                else if let f = model.failure { Problem(message: f) { Task { await model.open() } } }
                else { ProgressView("Getting the pages…").tint(.white).foregroundStyle(.white) }
                if chrome || model.count == 0 { bars }
            }
            .frame(width: g.size.width, height: g.size.height)
        }
        .foregroundStyle(.white)
        .focusable().focusEffectDisabled().focused($focused).onAppear { focused = true }
        .onKeyPress(.leftArrow) { move(model.mode == .rtl ? 1 : -1); return .handled }
        .onKeyPress(.rightArrow) { move(model.mode == .rtl ? -1 : 1); return .handled }
        .onKeyPress(.space) { move(1); return .handled }
        .onKeyPress(.escape) { router.closeReader(); return .handled }
        .onChange(of: scene) { _, now in if now != .active { model.flush() } }
        #if os(iOS)
        .statusBarHidden(!chrome).persistentSystemOverlays(chrome ? .automatic : .hidden)
        #endif
    }

    private func move(_ delta: Int) {
        zoom = 1; pan = .zero
        if let chapter = model.step(delta) { Task { await model.open(chapter); scrolled = model.page } }
        else if model.mode == .webtoon { withAnimation { scrolled = model.page } }
    }

    private func paged(_ size: CGSize) -> some View {
        ComicPage(model: model, page: model.page, maxPixels: pixels).id("\(model.item?.id ?? 0)-\(model.page)")
            .scaledToFit()
            .frame(width: size.width, height: size.height)
            .scaleEffect(zoom * pinch)
            .offset(x: pan.width + drag.width, y: pan.height + drag.height)
            .contentShape(Rectangle())
            .gesture(MagnifyGesture().onChanged { pinch = $0.magnification }.onEnded { _ in
                zoom = min(5, max(1, zoom * pinch)); pinch = 1; if zoom == 1 { withAnimation { pan = .zero } }
            })
            .simultaneousGesture(DragGesture(minimumDistance: 15).onChanged { if zoom > 1 { drag = $0.translation } }.onEnded { v in
                if zoom > 1 { pan.width += v.translation.width; pan.height += v.translation.height; drag = .zero; return }
                guard abs(v.translation.width) > 50, abs(v.translation.width) > abs(v.translation.height) else { return }
                move((v.translation.width < 0) == (model.mode == .ltr) ? 1 : -1)
            })
            .onTapGesture(count: 2) { withAnimation { zoom = zoom > 1 ? 1 : 2.2; pan = .zero } }
            .onTapGesture { at in
                if zoom > 1 { chrome.toggle(); return }
                if at.x < size.width * 0.3 { move(model.mode == .rtl ? 1 : -1) } else if at.x > size.width * 0.7 { move(model.mode == .rtl ? -1 : 1) } else { withAnimation { chrome.toggle() } }
            }
            .onChange(of: model.page, initial: true) { _, p in model.prefetch(around: p, maxPixels: pixels) }
    }

    private func strip(_ size: CGSize) -> some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                ForEach(0..<model.count, id: \.self) { p in ComicPage(model: model, page: p, maxPixels: pixels).scaledToFit().frame(maxWidth: 820).frame(minHeight: 200).id(p) }
                if let next = model.next { Button("Next: \(next.label)") { Task { await model.open(next.id); scrolled = model.page } }.buttonStyle(.borderedProminent).padding(40) }
            }.scrollTargetLayout().frame(maxWidth: .infinity)
        }
        .scrollPosition(id: $scrolled, anchor: .top)
        .onAppear { scrolled = model.page }
        .onChange(of: scrolled) { _, p in if let p { model.page = p } }
        .onTapGesture { withAnimation { chrome.toggle() } }
    }

    private var bars: some View {
        VStack {
            HStack(spacing: 16) {
                Button("Close", systemImage: "xmark") { router.closeReader() }.labelStyle(.iconOnly).font(.title3.bold())
                VStack(alignment: .leading) {
                    Text(model.item?.seriesName ?? model.item?.title ?? "").font(.headline).lineLimit(1)
                    if model.item?.seriesName != nil { Text(model.item?.title ?? "").font(.caption).opacity(0.75).lineLimit(1) }
                }
                Spacer()
                Menu("Reading direction", systemImage: model.mode.symbol) { Picker("Reading direction", selection: $model.mode) { ForEach(ComicMode.allCases) { Label($0.label, systemImage: $0.symbol).tag($0) } } }.labelStyle(.iconOnly).fixedSize()
            }.padding().background(.black.opacity(0.75))
            Spacer()
            if model.count > 0 {
                HStack(spacing: 16) {
                    Button("Previous chapter", systemImage: "backward.end.fill") { if let c = model.previous { Task { await model.open(c.id); scrolled = model.page } } }.disabled(model.previous == nil)
                    if model.count > 1 {
                        Slider(value: .init(get: { Double(model.page) }, set: { model.page = Int($0.rounded()); scrolled = model.page }), in: 0...Double(model.count - 1))
                            .environment(\.layoutDirection, model.mode == .rtl ? .rightToLeft : .leftToRight).accessibilityLabel("Page").accessibilityValue("\(model.page + 1) of \(model.count)")
                    } else { Spacer() }
                    Text("\(model.page + 1) / \(model.count)").font(.callout.monospacedDigit())
                    Button("Next chapter", systemImage: "forward.end.fill") { if let c = model.next { Task { await model.open(c.id); scrolled = model.page } } }.disabled(model.next == nil)
                }.labelStyle(.iconOnly).padding().background(.black.opacity(0.75))
            }
        }.buttonStyle(.plain)
    }
}

private struct ComicPage: View {
    let model: ComicModel
    let page: Int
    let maxPixels: Int
    @State private var image: CGImage?
    @State private var failure: String?
    @State private var attempt = 0
    var body: some View {
        ZStack {
            if let image { Image(image, scale: 1, label: Text("Page \(page + 1)")).resizable() }
            else if let failure { VStack(spacing: 10) { Text(failure).font(.callout); Button("Try again") { attempt += 1 }.buttonStyle(.bordered) }.padding() }
            else { ProgressView().tint(.white) }
        }
        .task(id: attempt) { failure = nil; do { image = try await model.image(page, maxPixels: maxPixels) } catch is CancellationError {} catch { failure = error.localizedDescription } }
    }
}
