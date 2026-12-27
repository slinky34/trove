import PDFKit
import SwiftUI
import TroveKit

/// PDFs, using the system viewer. Pages are saved counting from 1, as Trove's web reader does.
struct PdfReader: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @Environment(\.scenePhase) private var scene
    let id: Int
    @State private var document: PDFDocument?
    @State private var title = ""
    @State private var page = 1
    @State private var opened: Int?
    @State private var problem: String?
    @State private var saver: Task<Void, Never>?

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 16) {
                Button("Close", systemImage: "xmark") { router.closeReader() }.labelStyle(.iconOnly).font(.title3.bold()).buttonStyle(.plain).keyboardShortcut(.cancelAction)
                Text(title).font(.headline).lineLimit(1)
                Spacer()
                if let document { Text("\(page) / \(document.pageCount)").font(.callout.monospacedDigit()) }
            }.padding().background(.bar)
            if let document, let opened { PDFHost(document: document, start: opened, page: $page) }
            else if let problem { Problem(message: problem) { Task { await open() } } }
            else { ProgressView("Opening…").frame(maxWidth: .infinity, maxHeight: .infinity) }
        }
        .background(.background)
        .task { await open() }
        .onChange(of: page) { _, p in
            guard let opened, p != opened || saver != nil else { return }
            saver?.cancel()
            saver = Task { try? await Task.sleep(for: .seconds(1)); if !Task.isCancelled { save(p) } }
        }
        .onChange(of: scene) { _, now in if now != .active, saver != nil { save(page) } }
        .onDisappear { router.saved(saver == nil ? nil : save(page)) }
    }

    @discardableResult private func save(_ p: Int) -> Task<Void, Never>? {
        guard let client = session.client, let n = document?.pageCount, n > 0 else { return nil }
        let outbox = session.outbox
        return Task { await outbox.save(id, ProgressUpdate(percent: Double(p) / Double(n) * 100, page: p), with: client) }
    }

    private func open() async {
        problem = nil
        do {
            var item: Item, doc: PDFDocument?
            if let local = session.downloads.saved[id], let file = session.downloads.file(id) {
                item = local.item; doc = PDFDocument(url: file)
                if !session.offline, let p = try? await session.client?.progress(id) { item.progress = p }
            } else {
                guard let client = session.client else { return }
                async let i = client.item(id)
                async let d = client.data("/items/\(id)/file", ["fmt": "pdf"])
                item = try await i; doc = PDFDocument(data: try await d)
            }
            guard let doc, !doc.isLocked, doc.pageCount > 0 else { throw TroveError.http(415, "This PDF can't be opened. It may be locked with a password.") }
            let place = await session.outbox.resume(id, server: item.progress)
            title = item.title
            page = place.status == "finished" ? 1 : min(max(1, place.page ?? 1), doc.pageCount)
            opened = page; document = doc
        } catch is CancellationError {} catch { problem = error.localizedDescription }
    }
}

private final class PDFWatcher {
    var token: NSObjectProtocol?
    deinit { if let token { NotificationCenter.default.removeObserver(token) } }
}

private struct PDFHost {
    let document: PDFDocument
    let start: Int
    @Binding var page: Int

    func makeCoordinator() -> PDFWatcher { PDFWatcher() }
    @MainActor func make(_ watcher: PDFWatcher) -> PDFView {
        let v = PDFView()
        v.document = document; v.autoScales = true; v.displayMode = .singlePageContinuous
        if let p = document.page(at: start - 1) { DispatchQueue.main.async { v.go(to: p) } }
        let page = $page
        watcher.token = NotificationCenter.default.addObserver(forName: .PDFViewPageChanged, object: v, queue: .main) { [weak v] _ in
            MainActor.assumeIsolated { if let v, let now = v.currentPage, let i = v.document?.index(for: now) { page.wrappedValue = i + 1 } }
        }
        return v
    }
}
#if os(iOS)
extension PDFHost: UIViewRepresentable { func makeUIView(context: Context) -> PDFView { make(context.coordinator) }; func updateUIView(_: PDFView, context: Context) {} }
#else
extension PDFHost: NSViewRepresentable { func makeNSView(context: Context) -> PDFView { make(context.coordinator) }; func updateNSView(_: PDFView, context: Context) {} }
#endif
