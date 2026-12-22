import Foundation

/// What the home-screen widgets show. They run apart from the app, so they borrow its sign-in and ask the server themselves.
public enum WidgetFeed: String, Sendable {
    case going, chapters

    public struct Book: Codable, Sendable, Identifiable, Equatable {
        public let id: Int
        public let title: String
        public let detail: String
        /// 0 to 100, or nil when there's no place to show.
        public let percent: Double?
        public let audio: Bool
        public var cover: Data?

        public init(id: Int, title: String, detail: String, percent: Double? = nil, audio: Bool = false, cover: Data? = nil) {
            self.id = id; self.title = title; self.detail = detail; self.percent = percent; self.audio = audio; self.cover = cover
        }
        init(_ item: Item, _ cover: Data?) {
            let p = item.progress?.percent ?? 0
            self.init(id: item.id, title: item.cardTitle, detail: item.cardDetail, percent: p > 0 ? p : nil, audio: item.mediaType.isAudio, cover: cover)
        }
        public var link: URL { URL(string: "trove://open/\(id)")! }
    }

    public enum Answer: Sendable, Equatable { case signedOut, unreachable, books([Book]) }

    /// The book a widget's link asks for.
    public static func opened(_ url: URL) -> Int? {
        url.scheme == "trove" && url.host() == "open" ? Int(url.lastPathComponent) : nil
    }

    /// Up to `limit` books with their covers. When the server can't be reached, the last answer stands in.
    public func load(limit: Int, vault: Vault = KeychainVault(), session: URLSession = WidgetFeed.quick, cache: URL? = nil) async -> Answer {
        let file = (cache ?? FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]).appending(path: "widget-\(rawValue).json")
        guard let (base, credential) = AppSession.saved(in: vault) else {
            try? FileManager.default.removeItem(at: file)
            return .signedOut
        }
        // A renewed sign-in isn't kept: the app's own stays good, and it's the app that looks after it.
        let client = TroveClient(baseURL: base, credential: credential, session: session)
        do {
            let items = try await self == .going ? client.continueItems(limit: limit) : Array(client.newChapters().prefix(limit))
            let books = await withTaskGroup(of: (Int, Data?).self) { group in
                for (n, item) in items.enumerated() { group.addTask { (n, await Self.cover(item, client)) } }
                var covers: [Int: Data] = [:]
                for await (n, d) in group { covers[n] = d }
                return items.enumerated().map { Book($1, covers[$0]) }
            }
            try? JSONEncoder().encode(Kept(base: base, books: books)).write(to: file, options: .atomic)
            return .books(books)
        } catch TroveError.signedOut {
            try? FileManager.default.removeItem(at: file)
            return .signedOut
        } catch {
            guard let data = try? Data(contentsOf: file), let kept = try? JSONDecoder().decode(Kept.self, from: data), kept.base == base else { return .unreachable }
            return .books(Array(kept.books.prefix(limit)))
        }
    }

    private struct Kept: Codable { let base: URL; let books: [Book] }

    /// Small, because a widget only has a little memory. A chapter is shown as its story.
    private static func cover(_ item: Item, _ client: TroveClient) async -> Data? {
        if let story = item.comicSeriesId, let d = try? await client.data("/series/\(story)/cover", ["w": "240"]) { return d }
        return item.hasCover ? try? await client.data("/items/\(item.id)/cover", ["w": "240"]) : nil
    }

    /// Widgets get a few seconds, not the app's 45.
    public static let quick: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 10
        c.httpCookieStorage = nil
        c.httpAdditionalHeaders = ["User-Agent": "Trove for Apple"]
        return URLSession(configuration: c)
    }()
}
