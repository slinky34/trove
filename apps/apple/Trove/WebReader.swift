import SwiftUI
import TroveKit
import WebKit

/// Shows the web app's own book and comic readers (apps/reader/www), so reading here is the same as on the web.
@MainActor @Observable
final class WebReaderModel: NSObject, WKScriptMessageHandler {
    private(set) var ready = false
    private(set) var bars = true
    private(set) var comic: Bool
    private(set) var paper: Color?
    /// Where the page wants to go when it leaves the reader.
    private(set) var left: String?
    @ObservationIgnored private(set) var web: WKWebView!
    @ObservationIgnored let page: ReaderPage
    @ObservationIgnored private let kind: ReaderKind
    @ObservationIgnored private let files: ReaderFiles

    private static let key = "reader.settings"

    init(session: AppSession, book: OpenBook) {
        kind = book.kind; comic = book.kind == .comic
        page = ReaderPage(session: session, id: book.id)
        files = ReaderFiles(page: page)
        super.init()
        let c = WKWebViewConfiguration()
        c.setURLSchemeHandler(files, forURLScheme: "trovebook")
        c.websiteDataStore = .nonPersistent()
        c.userContentController.add(WeakHandler(self), name: "trove")
        web = WKWebView(frame: .zero, configuration: c)
        web.navigationDelegate = files
        // The system can kill a web view to get memory back; open the book again where it was.
        files.died = { [weak self] in self?.ready = false; self?.load() }
        #if DEBUG
        web.isInspectable = true
        #endif
        #if os(iOS)
        web.isOpaque = false
        web.backgroundColor = .clear
        web.scrollView.bounces = false
        web.scrollView.contentInsetAdjustmentBehavior = .never
        #endif
        load()
    }

    /// WebKit holds its message handler strongly; without this the reader never goes away.
    private final class WeakHandler: NSObject, WKScriptMessageHandler {
        weak var target: WebReaderModel?
        init(_ t: WebReaderModel) { target = t }
        func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage) { target?.userContentController(c, didReceive: m) }
    }

    private func load() { web.load(URLRequest(url: URL(string: "trovebook://app/reader.html")!)) }

    private struct Message: Decodable {
        let type: String; let n: Int?; let method: String?; let path: String?; let body: String?
        let key: String?; let value: String?; let shown: Bool?; let paper: String?; let comic: Bool?
    }

    func userContentController(_: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, let text = message.body as? String, let m = try? JSONDecoder().decode(Message.self, from: Data(text.utf8)) else { return }
        switch m.type {
        case "loaded":
            let path = (kind == .comic ? "/comic/" : "/read/") + String(page.current)
            run("TroveApp.start(\(ReaderPage.json(["path": path, "settings": Self.settings(), "foldable": foldable])))")
        case "api":
            guard let n = m.n, let method = m.method, let path = m.path else { return }
            Task {
                let a = await page.answer(method, path, m.body)
                // Sent as a one-item list: that's how to write any text safely as script.
                run("TroveApp.answer(\(n), \(a.status), \(ReaderPage.json([a.body as Any? ?? NSNull()]))[0])")
            }
        case "setting":
            guard let key = m.key, let value = m.value else { return }
            var all = Self.settings(); all[key] = value
            UserDefaults.standard.set(all, forKey: Self.key)
        case "bars":
            if !ready { ready = true; focus() }
            bars = m.shown ?? true; comic = m.comic ?? comic; paper = m.paper.flatMap(Color.init(hex:))
        case "leave": left = m.path ?? "/"
        default: break
        }
    }

    /// Known once the phone has been seen open, and it stays one when it's closed again.
    @ObservationIgnored var foldable = false { didSet { if foldable, !oldValue { run("window.TroveApp && TroveApp.foldable()") } } }

    /// What the page remembers (theme, font, reading direction…). Choices made in earlier versions carry over.
    private static func settings() -> [String: String] {
        let d = UserDefaults.standard
        if let s = d.dictionary(forKey: key) as? [String: String] { return s }
        var s: [String: String] = [:]
        for (k, v) in d.dictionaryRepresentation() where k.hasPrefix("comic.mode") { if let v = v as? String { s["trove.comicmode" + k.dropFirst("comic.mode".count)] = v } }
        if let t = d.string(forKey: "reader.theme") { s["trove.reader"] = ReaderPage.json(["theme": t]) }
        return s
    }

    private func run(_ js: String) { web.evaluateJavaScript("void (\(js))") }
    private func focus() {
        #if os(iOS)
        web.becomeFirstResponder()
        #else
        web.window?.makeFirstResponder(web)
        #endif
    }
}

/// Serves the reader page, and the book, comic pages and fonts it shows. Nothing else.
final class ReaderFiles: NSObject, WKURLSchemeHandler, WKNavigationDelegate {
    private let page: ReaderPage
    var died: (() -> Void)?
    private var live: [ObjectIdentifier: Task<Void, Never>] = [:]
    private static let assets = ["reader.html": "text/html; charset=utf-8", "reader.css": "text/css; charset=utf-8", "reader.js": "text/javascript; charset=utf-8"]

    init(page: ReaderPage) { self.page = page }

    func webView(_: WKWebView, start task: WKURLSchemeTask) {
        let key = ObjectIdentifier(task)
        guard let url = task.request.url, url.host == "app", task.request.httpMethod == "GET" else { task.didFailWithError(URLError(.fileDoesNotExist)); return }
        live[key] = Task { @MainActor [weak self, page] in
            let data: Data?, type: String
            var code = 200
            if let t = Self.assets[url.lastPathComponent], url.pathComponents.count == 2 {
                let parts = url.lastPathComponent.split(separator: ".")
                data = Bundle.main.url(forResource: String(parts[0]), withExtension: String(parts[1])).flatMap { try? Data(contentsOf: $0) }
                type = t
            } else {
                do { let d = try await page.file(url.path); (data, type) = (d, ReaderPage.type(of: d)) } catch {
                    (data, type) = (Data(), "text/plain")
                    if case TroveError.http(let c, _) = error { code = c } else { code = 503 }
                }
            }
            // Speaking to a task the page has given up on is an error.
            guard let self, self.live.removeValue(forKey: key) != nil else { return }
            guard let data else { task.didFailWithError(URLError(.fileDoesNotExist)); return }
            var head = ["Content-Type": type, "Content-Length": "\(data.count)", "X-Content-Type-Options": "nosniff"]
            if type.hasPrefix("image/") { head["Cache-Control"] = "private, max-age=3600" }
            task.didReceive(HTTPURLResponse(url: url, statusCode: code, httpVersion: "HTTP/1.1", headerFields: head)!)
            task.didReceive(data); task.didFinish()
        }
    }
    func webView(_: WKWebView, stop task: WKURLSchemeTask) { live.removeValue(forKey: ObjectIdentifier(task))?.cancel() }

    func webViewWebContentProcessDidTerminate(_: WKWebView) { died?() }

    /// Links out of a book don't get to replace the reader.
    func webView(_: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let u = action.request.url else { return .cancel }
        if action.targetFrame?.isMainFrame == true { return u.scheme == "trovebook" && u.path == "/reader.html" ? .allow : .cancel }
        return ["about", "blob"].contains(u.scheme ?? "") ? .allow : .cancel
    }
}

private extension Color {
    init?(hex: String) {
        guard hex.count == 7, hex.hasPrefix("#"), let v = UInt32(hex.dropFirst(), radix: 16) else { return nil }
        self.init(red: Double(v >> 16 & 255) / 255, green: Double(v >> 8 & 255) / 255, blue: Double(v & 255) / 255)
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

struct WebReader: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let book: OpenBook
    @State private var model: WebReaderModel?

    var body: some View {
        ZStack {
            Rectangle().fill(backdrop).ignoresSafeArea()
            if let model {
                WebHost(web: model.web).ignoresSafeArea().opacity(model.ready ? 1 : 0)
                if !model.ready {
                    ProgressView("Opening…")
                    // The page has its own way back once it's up.
                    Button("Close", systemImage: "xmark") { router.closeReader() }.labelStyle(.iconOnly).buttonStyle(.plain).font(.title3.bold())
                        .padding(20).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                }
            }
        }
        .background { GeometryReader { g in let folds = Fold.exists(g); Color.clear.onChange(of: [folds, model != nil], initial: true) { if folds { model?.foldable = true } } } }
        .preferredColorScheme(book.kind == .comic ? .dark : nil)
        .task { if model == nil { model = WebReaderModel(session: session, book: book) } }
        .onChange(of: model?.left) { _, path in
            guard let path else { return }
            if path.hasPrefix("/pdf/"), let id = Int(path.dropFirst(5)) { router.reading = OpenBook(id: id, kind: .pdf) } else { router.closeReader() }
        }
        .onDisappear { router.saved(model?.page.saving) }
        #if os(iOS)
        .statusBarHidden(model.map { !$0.bars } ?? false)
        .persistentSystemOverlays(model?.bars == false ? .hidden : .automatic)
        #endif
    }

    private var backdrop: AnyShapeStyle {
        if let c = model?.paper { return AnyShapeStyle(c) }
        return book.kind == .comic ? AnyShapeStyle(Color.black) : AnyShapeStyle(.background)
    }
}
