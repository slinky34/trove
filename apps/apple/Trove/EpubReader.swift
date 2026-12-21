import SwiftUI
import TroveKit
import WebKit

struct TocLine: Codable, Hashable { let label: String; let href: String; let depth: Int }

/// Runs the shared reader page (reader/www) and turns what it says into places to save.
@MainActor @Observable
final class EpubModel: NSObject, WKScriptMessageHandler {
    private(set) var item: Item?
    private(set) var toc: [TocLine] = []
    private(set) var ready = false
    private(set) var failure: String?
    private(set) var percent: Double?
    private(set) var chapter: String?
    @ObservationIgnored private(set) var web: WKWebView!

    var theme: String { didSet { UserDefaults.standard.set(theme, forKey: "reader.theme"); style() } }
    var size: Int { didSet { UserDefaults.standard.set(size, forKey: "reader.size"); style() } }
    var serif: Bool { didSet { UserDefaults.standard.set(serif, forKey: "reader.serif"); style() } }

    @ObservationIgnored private let session: AppSession
    @ObservationIgnored private let id: Int
    @ObservationIgnored private let files = BookFiles()
    @ObservationIgnored private var start = ReadProgress()
    @ObservationIgnored private var unsaved: ProgressUpdate?
    @ObservationIgnored private var saver: Task<Void, Never>?
    @ObservationIgnored private var pageLoaded = false

    init(session: AppSession, id: Int) {
        self.session = session; self.id = id
        let d = UserDefaults.standard
        theme = d.string(forKey: "reader.theme") ?? "light"
        size = d.integer(forKey: "reader.size") == 0 ? 110 : d.integer(forKey: "reader.size")
        serif = d.object(forKey: "reader.serif") as? Bool ?? true
        super.init()
        let c = WKWebViewConfiguration()
        c.setURLSchemeHandler(files, forURLScheme: "trovebook")
        c.websiteDataStore = .nonPersistent()
        c.userContentController.add(WeakHandler(self), name: "trove")
        web = WKWebView(frame: .zero, configuration: c)
        web.navigationDelegate = files
        // The system can kill a web view to get memory back; open the book again where it was.
        files.died = { [weak self] in guard let self else { return }; self.flush(); self.ready = false; self.pageLoaded = false; Task { await self.open() } }
        #if DEBUG
        web.isInspectable = true
        #endif
        #if os(iOS)
        web.isOpaque = false
        web.scrollView.isScrollEnabled = false
        web.scrollView.contentInsetAdjustmentBehavior = .never
        #endif
    }

    /// WebKit holds its message handler strongly; without this the reader never goes away.
    private final class WeakHandler: NSObject, WKScriptMessageHandler {
        weak var target: EpubModel?
        init(_ t: EpubModel) { target = t }
        func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) { target?.userContentController(c, didReceive: m) }
    }

    func open() async {
        failure = nil
        do {
            var detail: Item
            if let local = session.downloads.saved[id], let file = session.downloads.file(id) {
                detail = local.item
                if !session.offline, let p = try? await session.client?.progress(id) { detail.progress = p }
                files.book = file
            } else {
                guard let client = session.client else { return }
                async let d = client.item(id)
                async let data = client.data("/items/\(id)/file", ["fmt": "epub"])
                let bytes: Data
                (detail, bytes) = try await (d, data)
                let file = FileManager.default.temporaryDirectory.appending(path: "reading-\(id).epub")
                try bytes.write(to: file, options: .atomic)
                files.book = file
            }
            start = await session.outbox.resume(id, server: detail.progress)
            item = detail
            web.load(URLRequest(url: URL(string: "trovebook://app/reader.html")!))
        } catch { failure = error.localizedDescription }
    }

    private struct Message: Decodable {
        let type: String; let cfi: String?; let percent: Double?; let chapter: String?; let toc: [TocLine]?; let data: String?; let message: String?
    }

    func userContentController(_: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let text = message.body as? String, let m = try? JSONDecoder().decode(Message.self, from: Data(text.utf8)) else { return }
        switch m.type {
        case "loaded": pageLoaded = true; begin()
        case "toc": toc = m.toc ?? []
        case "ready": ready = true; if let p = m.percent { percent = p }; chapter = m.chapter ?? chapter
        case "place":
            if let p = m.percent { percent = p }
            chapter = m.chapter ?? chapter
            unsaved = ProgressUpdate(percent: m.percent, locator: m.cfi)
            saver?.cancel()
            saver = Task { try? await Task.sleep(for: .seconds(2)); if !Task.isCancelled { flush() } }
        case "locations": if let d = m.data { try? Data(d.utf8).write(to: locationsFile, options: .atomic) }
        case "error": failure = m.message ?? "This book couldn't be opened."
        default: break
        }
    }

    /// Working out percentages is slow on a long book, so it's done once per file.
    private var locationsFile: URL {
        let size = item?.files?.first { $0.fmt == "epub" }?.sizeBytes ?? 0
        let host = AppSession.serverKey(session.client?.baseURL)
        return FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appending(path: "locations-\(host)-\(id)-\(size).json")
    }

    private func begin() {
        struct Options: Encodable { let url = "book.epub"; let cfi: String?; let percent: Double; let locations: String?; let look: Look }
        let o = Options(cfi: start.status == "finished" ? nil : start.locator, percent: start.status == "finished" ? 0 : start.percent,
                        locations: try? String(contentsOf: locationsFile, encoding: .utf8), look: look)
        run("TroveReader.open(\(json(o)))")
    }

    private struct Look: Encodable { let theme: String; let size: Int; let line = 1.55; let font: String }
    private var look: Look { Look(theme: theme, size: size, font: serif ? "ui-serif, Georgia, serif" : "-apple-system, sans-serif") }
    private func style() { if ready { run("TroveReader.style(\(json(look)))") } }
    private func json(_ v: some Encodable) -> String { (try? JSONEncoder().encode(v)).flatMap { String(data: $0, encoding: .utf8) } ?? "null" }
    private func run(_ js: String) { guard pageLoaded else { return }; web.evaluateJavaScript("void (\(js))") }

    func next() { run("TroveReader.next()") }
    func previous() { run("TroveReader.prev()") }
    func go(_ href: String) { run("TroveReader.go(\(json(href)))") }
    func go(percent: Double) { run("TroveReader.goPercent(\(percent))") }

    @discardableResult func flush() -> Task<Void, Never>? {
        saver?.cancel()
        guard let u = unsaved, let client = session.client else { return nil }
        unsaved = nil
        let outbox = session.outbox, id = id
        return Task { await outbox.save(id, u, with: client) }
    }
    func close() -> Task<Void, Never>? { web.stopLoading(); return flush() }
}

/// Serves the reader page and the one open book, and nothing else.
final class BookFiles: NSObject, WKURLSchemeHandler, WKNavigationDelegate {
    var book: URL?
    var died: (() -> Void)?
    private static let assets = ["reader.html": "text/html", "reader.css": "text/css", "reader.js": "text/javascript", "epub.min.js": "text/javascript", "jszip.min.js": "text/javascript"]

    func webView(_: WKWebView, start task: WKURLSchemeTask) {
        let name = task.request.url?.lastPathComponent ?? ""
        let file: URL?, type: String
        if name == "book.epub" { (file, type) = (book, "application/epub+zip") }
        else if let t = Self.assets[name] {
            let parts = name.split(separator: ".")
            (file, type) = (Bundle.main.url(forResource: parts.dropLast().joined(separator: "."), withExtension: String(parts.last!)), t)
        } else { (file, type) = (nil, "") }
        guard let url = task.request.url, let file, let data = try? Data(contentsOf: file) else { task.didFailWithError(URLError(.fileDoesNotExist)); return }
        task.didReceive(HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1", headerFields: ["Content-Type": type, "Content-Length": "\(data.count)"])!)
        task.didReceive(data); task.didFinish()
    }
    func webView(_: WKWebView, stop _: WKURLSchemeTask) {}

    func webViewWebContentProcessDidTerminate(_: WKWebView) { died?() }

    /// Links out of a book don't get to replace the reader.
    func webView(_: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let u = action.request.url else { return .cancel }
        return ["trovebook", "about", "blob"].contains(u.scheme ?? "") ? .allow : .cancel
    }
}

/// Keeps the one web view on screen even if SwiftUI rebuilds the view around it.
#if os(iOS)
private struct WebHost: UIViewRepresentable {
    let web: WKWebView
    func makeUIView(context: Context) -> UIView { UIView() }
    func updateUIView(_ box: UIView, context: Context) { if web.superview !== box { web.frame = box.bounds; web.autoresizingMask = [.flexibleWidth, .flexibleHeight]; box.addSubview(web) } }
}
#else
private struct WebHost: NSViewRepresentable {
    let web: WKWebView
    func makeNSView(context: Context) -> NSView { NSView() }
    func updateNSView(_ box: NSView, context: Context) { if web.superview !== box { web.frame = box.bounds; web.autoresizingMask = [.width, .height]; box.addSubview(web) } }
}
#endif

struct EpubReader: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let id: Int
    @State private var model: EpubModel?
    var body: some View {
        ZStack { Rectangle().fill(.background).ignoresSafeArea(); if let model { EpubPages(model: model) } }
            .task { if model == nil { let m = EpubModel(session: session, id: id); model = m; await m.open() } }
            .onDisappear { router.saved(model?.close()) }
    }
}

private struct EpubPages: View {
    @Environment(Router.self) private var router
    @Environment(\.scenePhase) private var scene
    @Bindable var model: EpubModel
    @State private var chrome = true
    @State private var showToc = false
    @State private var showLook = false
    @State private var dragging: Double?
    @FocusState private var focused: Bool

    private var paper: Color {
        switch model.theme { case "sepia": Color(red: 0.965, green: 0.925, blue: 0.85); case "dark": Color(red: 0.082, green: 0.094, blue: 0.122); case "black": .black; default: .white }
    }
    private var dark: Bool { model.theme == "dark" || model.theme == "black" }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 18) {
                Button("Close", systemImage: "xmark") { router.closeReader() }.font(.title3.bold())
                VStack(alignment: .leading) { Text(model.item?.title ?? "").font(.headline).lineLimit(1); Text(model.chapter ?? " ").font(.caption).opacity(0.7).lineLimit(1) }
                Spacer()
                Button("Contents", systemImage: "list.bullet") { showToc = true }.disabled(model.toc.isEmpty)
                Button("Text", systemImage: "textformat.size") { showLook = true }.popover(isPresented: $showLook) { lookPanel }
            }.labelStyle(.iconOnly).padding(.horizontal).padding(.vertical, 10).opacity(chrome ? 1 : 0).allowsHitTesting(chrome)
            ZStack {
                WebHost(web: model.web).padding(.horizontal, 12)
                // Taps are taken here: a book's own page can't run scripts, so it can't pass them on.
                GeometryReader { g in
                    Color.clear.contentShape(Rectangle())
                        .onTapGesture { at in if at.x < g.size.width * 0.3 { model.previous() } else if at.x > g.size.width * 0.7 { model.next() } else { withAnimation { chrome.toggle() } } }
                        .gesture(DragGesture(minimumDistance: 25).onEnded { v in if abs(v.translation.width) > abs(v.translation.height) { v.translation.width < 0 ? model.next() : model.previous() } })
                }
                .accessibilityElement().accessibilityLabel("Page").accessibilityAction(named: "Next page") { model.next() }.accessibilityAction(named: "Previous page") { model.previous() }
                if let f = model.failure { Problem(message: f) { Task { await model.open() } }.background(paper) }
                else if !model.ready { ProgressView("Opening…").padding(24).background(paper, in: RoundedRectangle(cornerRadius: 12)) }
            }
            HStack(spacing: 14) {
                Slider(value: .init(get: { dragging ?? model.percent ?? 0 }, set: { dragging = $0 }), in: 0...100) { editing in if !editing, let d = dragging { model.go(percent: d); dragging = nil } }.disabled(model.percent == nil).accessibilityLabel("Place in the book")
                Text(model.percent == nil ? "…" : "\(Int(dragging ?? model.percent ?? 0))%").font(.callout.monospacedDigit()).frame(width: 46, alignment: .trailing)
            }.padding(.horizontal).padding(.vertical, 8).opacity(chrome ? 1 : 0).allowsHitTesting(chrome)
        }
        .buttonStyle(.plain)
        .background(paper.ignoresSafeArea())
        .preferredColorScheme(dark ? .dark : .light)
        .focusable().focusEffectDisabled().focused($focused).onAppear { focused = true }
        .onKeyPress(.leftArrow) { model.previous(); return .handled }
        .onKeyPress(.rightArrow) { model.next(); return .handled }
        .onKeyPress(.space) { model.next(); return .handled }
        .onKeyPress(.escape) { router.closeReader(); return .handled }
        .onChange(of: scene) { _, now in if now != .active { model.flush() } }
        .sheet(isPresented: $showToc) {
            NavigationStack {
                List(Array(model.toc.enumerated()), id: \.offset) { _, t in Button { model.go(t.href); showToc = false } label: { Text(t.label).padding(.leading, CGFloat(t.depth) * 16).frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle()) }.buttonStyle(.plain) }
                    .navigationTitle("Contents").toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { showToc = false } } }
            }
            #if os(macOS)
            .frame(width: 420, height: 520)
            #endif
        }
        #if os(iOS)
        .statusBarHidden(!chrome)
        #endif
    }

    private var lookPanel: some View {
        VStack(alignment: .leading, spacing: 16) {
            Picker("Theme", selection: $model.theme) { Text("Light").tag("light"); Text("Sepia").tag("sepia"); Text("Dark").tag("dark"); Text("Black").tag("black") }.pickerStyle(.segmented)
            Stepper("Text size \(model.size)%", value: $model.size, in: 70...220, step: 10)
            Toggle("Serif text", isOn: $model.serif)
        }.padding(20).frame(minWidth: 320).presentationCompactAdaptation(.popover)
    }
}
