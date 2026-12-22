import Foundation

/// Answers the reader page: the web app's own book and comic readers, packed into the app.
/// The page has no sign-in of its own. What it may ask for is listed here, and downloads and
/// saved places are used exactly as in the rest of the app.
@MainActor
public final class ReaderPage {
    public struct Answer: Sendable { public let status: Int; public let body: String? }

    private let session: AppSession
    /// The book or chapter that's open now; reading on moves it to the next chapter.
    public private(set) var current: Int
    /// The newest save. Each is sent after the one before, so an older place can't land last.
    public private(set) var saving: Task<Void, Never>?
    private var last: (id: Int, kept: Task<Void, Never>)?

    public init(session: AppSession, id: Int) { self.session = session; current = id }

    nonisolated static let calls: [String: [String]] = [
        "GET": ["/items/N", "/items/N/pages", "/items/N/bookmarks", "/items/N/highlights", "/series/N", "/series/N/bookmarks", "/fonts"],
        "POST": ["/items/N/bookmarks", "/items/N/highlights"],
        "PATCH": ["/bookmarks/N"],
        "DELETE": ["/bookmarks/N"],
        "PUT": ["/progress/N"],
    ]
    /// The numbers in a path swapped for N, and the first of them.
    nonisolated static func shape(_ path: String) -> (String, Int?) {
        var first: Int?
        let parts = path.split(separator: "/", omittingEmptySubsequences: false).map { p -> String in
            guard !p.isEmpty, p.allSatisfy({ $0.isASCII && $0.isNumber }), let n = Int(p) else { return String(p) }
            first = first ?? n
            return "N"
        }
        return (parts.joined(separator: "/"), first)
    }
    nonisolated static func allows(_ method: String, _ path: String) -> Bool { calls[method]?.contains(shape(path).0) == true }

    public func answer(_ method: String, _ path: String, _ body: String?) async -> Answer {
        guard Self.allows(method, path), let client = session.client else { return Answer(status: 403, body: nil) }
        do {
            let (shape, n) = Self.shape(path)
            switch (method, shape, n) {
            case ("GET", "/items/N", let id?): return Answer(status: 200, body: try await item(id, client))
            case ("GET", "/items/N/pages", let id?):
                if let count = session.downloads.saved[id]?.pageCount { return Answer(status: 200, body: #"{"count":\#(count)}"#) }
            case ("PUT", _, let id?):
                save(id, body, client)
                return Answer(status: 200, body: "{}")
            default: break
            }
            let data = try await client.pass(method, path, body.map { Data($0.utf8) })
            return Answer(status: data.isEmpty ? 204 : 200, body: String(data: data, encoding: .utf8))
        } catch let e as TroveError {
            let code: Int
            switch e { case .http(let c, _): code = c == 200 ? 502 : c; case .signedOut: code = 401; default: code = 503 }
            return Answer(status: code, body: Self.json(["detail": e.localizedDescription]))
        } catch { return Answer(status: 503, body: Self.json(["detail": "That was interrupted. Try again."])) }
    }

    private func item(_ id: Int, _ client: TroveClient) async throws -> String {
        current = id
        // A place still on its way from here has to land before the server is asked for it.
        await last?.kept.value
        if last?.id == id, !session.offline { await saving?.value }
        var data: Data, place: ReadProgress?
        if let local = session.downloads.saved[id]?.item {
            data = try TroveJSON.encoder.encode(local)
            place = local.progress
            if !session.offline, let now = try? await client.progress(id) { place = now }
        } else {
            data = try await client.pass("GET", "/items/\(id)", nil)
            place = (try TroveJSON.decoder.decode(Item.self, from: data)).progress
        }
        place = await session.outbox.resume(id, server: place)
        guard var o = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw TroveError.http(502, "The server's answer wasn't what the app expected.") }
        o["progress"] = try JSONSerialization.jsonObject(with: TroveJSON.encoder.encode(place))
        return Self.json(o)
    }

    private struct Place: Decodable { let percent: Double?; let locator: String?; let page: Int?; let status: String? }
    private func save(_ id: Int, _ body: String?, _ client: TroveClient) {
        guard let p = body.flatMap({ try? TroveJSON.decoder.decode(Place.self, from: Data($0.utf8)) }) else { return }
        // The page always says a book is being read; without that, one read to the end counts as finished.
        let update = ProgressUpdate(percent: p.percent, locator: p.locator, page: p.page, status: p.locator == nil ? p.status : nil)
        let outbox = session.outbox, before = saving, at = Date()
        let kept = Task { await outbox.keep(id, update, at: at) }
        last = (id, kept)
        saving = Task { await kept.value; await before?.value; await outbox.post(id, with: client) }
    }

    /// A file the page shows: the book, a comic page or one of the server's fonts.
    public func file(_ path: String) async throws -> Data {
        guard path.hasPrefix("/api/v1/"), let client = session.client else { throw TroveError.http(404, "Not found") }
        let p = String(path.dropFirst("/api/v1".count)), (shape, n) = Self.shape(p)
        switch (shape, n) {
        case ("/items/N/file", let id?):
            if let f = session.downloads.file(id) { return try Data(contentsOf: f, options: .mappedIfSafe) }
            let detail = try await client.item(id)
            return try await client.data("/items/\(id)/file", ["fmt": detail.ebookFormat ?? "epub"])
        case ("/items/N/pages/N", let id?):
            if let page = Int(p.split(separator: "/").last ?? ""), let f = session.downloads.file(id, sequence: page) { return try Data(contentsOf: f) }
            return try await client.data(p)
        default:
            let parts = p.split(separator: "/")
            guard parts.count == 3, parts[0] == "fonts", parts[2] == "file", parts[1].allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }) else { throw TroveError.http(404, "Not found") }
            return try await client.data(p)
        }
    }

    /// Images are told apart by their first bytes, since a downloaded page has no type.
    public nonisolated static func type(of d: Data) -> String {
        let b = [UInt8](d.prefix(12))
        if b.starts(with: [0xFF, 0xD8]) { return "image/jpeg" }
        if b.starts(with: [0x89, 0x50, 0x4E, 0x47]) { return "image/png" }
        if b.starts(with: [0x47, 0x49, 0x46]) { return "image/gif" }
        if b.count == 12, b[0...3].elementsEqual("RIFF".utf8), b[8...11].elementsEqual("WEBP".utf8) { return "image/webp" }
        if b.count == 12, b[4...7].elementsEqual("ftyp".utf8) { return b[8...10].elementsEqual("avi".utf8) ? "image/avif" : "image/heic" }
        return "application/octet-stream"
    }

    public nonisolated static func json(_ o: Any) -> String {
        (try? JSONSerialization.data(withJSONObject: o)).flatMap { String(data: $0, encoding: .utf8) } ?? "null"
    }
}
