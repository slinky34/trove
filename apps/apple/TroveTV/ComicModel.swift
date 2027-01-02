import Observation
import SwiftUI
import TroveKit

enum ComicMode: String, CaseIterable, Identifiable {
    case ltr, rtl, webtoon
    var id: String { rawValue }
    var label: String { switch self { case .ltr: "Left to right"; case .rtl: "Right to left"; case .webtoon: "Webtoon" } }
    var symbol: String { switch self { case .ltr: "arrow.right"; case .rtl: "arrow.left"; case .webtoon: "arrow.down" } }
}

/// One open chapter: its pages, your place in it, and what comes before and after.
@MainActor @Observable
final class ComicModel {
    private(set) var item: Item?
    private(set) var count = 0
    private(set) var failure: String?
    private(set) var previous: SeriesEntry?
    private(set) var next: SeriesEntry?
    var mode: ComicMode = .ltr { didSet { if let item { UserDefaults.standard.set(mode.rawValue, forKey: Self.modeKey(item)); UserDefaults.standard.set(mode.rawValue, forKey: "comic.mode") } } }
    var page = 0 { didSet { if page != oldValue { place() } } }

    private let session: AppSession
    private var id: Int
    private var saver: Task<Void, Never>?
    private var unsaved: ProgressUpdate?

    init(session: AppSession, id: Int) { self.session = session; self.id = id }

    private static func modeKey(_ item: Item) -> String { item.seriesId.map { "comic.mode.series.\($0)" } ?? "comic.mode" }

    func open(_ newID: Int? = nil) async {
        flush()
        if let newID { id = newID }
        let mine = id
        item = nil; count = 0; failure = nil; previous = nil; next = nil
        do {
            let local = session.downloads.saved[mine]
            let detail: Item, pages: Int
            if let local, let n = local.pageCount {
                var d = local.item
                if !session.offline, let p = try? await session.client?.progress(mine) { d.progress = p }
                (detail, pages) = (d, n)
            } else {
                guard let client = session.client else { return }
                async let d = client.item(mine)
                async let n = client.pageCount(mine)
                (detail, pages) = try await (d, n)
            }
            let place = await session.outbox.resume(mine, server: detail.progress)
            guard mine == id else { return }
            guard pages > 0 else { throw TroveError.http(404, "This chapter has no pages.") }
            let defaults = UserDefaults.standard
            mode = (defaults.string(forKey: Self.modeKey(detail)) ?? defaults.string(forKey: "comic.mode")).flatMap(ComicMode.init) ?? .ltr
            page = place.status == "finished" ? 0 : min(max(0, place.page ?? 0), pages - 1)
            item = detail; count = pages
            place_()
            await neighbours(detail, mine)
        } catch {
            if mine == id { failure = error.localizedDescription }
        }
    }

    private func neighbours(_ detail: Item, _ mine: Int) async {
        guard let sid = detail.seriesId, let order = try? await session.client?.seriesDetail(sid).readingOrder,
              mine == id, let i = order.firstIndex(where: { $0.id == mine }) else { return }
        previous = i > 0 ? order[i - 1] : nil
        next = order.indices.contains(i + 1) ? order[i + 1] : nil
        // Online sources are slow to list a chapter, so have the next one ready.
        if let next, session.downloads.saved[next.id] == nil { _ = try? await session.client?.pageCount(next.id) }
    }

    func url(_ page: Int) -> URL? { session.downloads.file(id, sequence: page) ?? session.client?.pageURL(id, page) }

    func image(_ page: Int, maxPixels: Int) async throws -> CGImage {
        guard let url = url(page) else { throw TroveError.signedOut }
        return try await ImageLoader.shared.image(url, client: session.client, maxPixels: maxPixels, stripWidth: 1440)
    }

    func prefetch(around page: Int, maxPixels: Int) {
        for p in [page + 1, page + 2, page - 1] where p >= 0 && p < count {
            Task { _ = try? await image(p, maxPixels: maxPixels) }
        }
    }

    /// Returns the chapter to open when stepping past either end.
    func step(_ delta: Int) -> Int? {
        let to = page + delta
        if to >= count { return next?.id }
        if to < 0 { return previous?.id }
        page = to
        return nil
    }

    private func place() { if item != nil { place_() } }
    private func place_() {
        guard count > 0 else { return }
        unsaved = ProgressUpdate(percent: count > 1 ? Double(page) / Double(count - 1) * 100 : 100, page: page, status: page >= count - 1 ? "finished" : "reading")
        saver?.cancel()
        saver = Task { try? await Task.sleep(for: .milliseconds(700)); if !Task.isCancelled { flush() } }
    }

    @discardableResult func flush() -> Task<Void, Never>? {
        saver?.cancel()
        guard let update = unsaved, let client = session.client else { return nil }
        unsaved = nil
        let outbox = session.outbox, id = id
        return Task { await outbox.save(id, update, with: client) }
    }
}
