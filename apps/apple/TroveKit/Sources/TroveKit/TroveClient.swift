import CryptoKit
import Foundation

public enum Credential: Codable, Sendable, Equatable {
    case tokens(TokenPair, expires: Date)
    case apiKey(String)

    var needsOwnPassword: Bool { if case .tokens(let p, _) = self { p.mustChangePassword == true } else { false } }
}

public enum TroveError: LocalizedError, Equatable {
    case signedOut
    case http(Int, String)
    case offline(String)
    case badAddress
    case notTrove

    public var errorDescription: String? {
        switch self {
        case .signedOut: return "Your sign-in has expired. Sign in again."
        case .http(_, let message): return message
        case .offline(let message): return message
        case .badAddress: return "That doesn't look like a server address."
        case .notTrove: return "There's no Trove server at that address."
        }
    }

    /// The server never got (or never answered) the request, so it's worth sending again later.
    public var isTemporary: Bool {
        switch self {
        case .offline: return true
        case .http(let code, _): return code >= 500 || code == 429
        default: return false
        }
    }
}

/// Keeps the credential, and makes sure an expired token is refreshed once however many
/// requests notice at the same moment.
actor CredentialBox {
    private(set) var value: Credential
    private var refreshing: Task<Credential, Error>?
    private let onChange: @Sendable (Credential?) -> Void

    init(_ value: Credential, onChange: @escaping @Sendable (Credential?) -> Void) {
        self.value = value; self.onChange = onChange
    }

    func bearer(refresh: @escaping @Sendable (TokenPair) async throws -> TokenPair, rejecting: String? = nil, goodFor: TimeInterval = 60) async throws -> String {
        switch value {
        case .apiKey(let key):
            if rejecting != nil { throw TroveError.signedOut }
            return key
        case .tokens(let pair, let expires):
            if pair.accessToken != rejecting, expires.timeIntervalSinceNow > min(goodFor, max(60, Double(pair.expiresIn) / 2)) { return pair.accessToken }
            let task = refreshing ?? Task {
                let fresh = try await refresh(pair)
                return Credential.tokens(fresh, expires: Date().addingTimeInterval(TimeInterval(fresh.expiresIn)))
            }
            refreshing = task
            defer { refreshing = nil }
            do {
                value = try await task.value
                onChange(value)
            } catch let error as TroveError {
                if case .http(let code, _) = error, code == 401 || code == 403 {
                    onChange(nil)
                    throw TroveError.signedOut
                }
                throw error
            }
            guard case .tokens(let now, _) = value else { throw TroveError.signedOut }
            return now.accessToken
        }
    }
}

public final class TroveClient: Sendable {
    public let baseURL: URL
    let session: URLSession
    let box: CredentialBox

    public init(baseURL: URL, credential: Credential, session: URLSession = TroveClient.makeSession(),
                onCredentialChange: @escaping @Sendable (Credential?) -> Void = { _ in }) {
        self.baseURL = baseURL
        self.session = session
        self.box = CredentialBox(credential, onChange: onCredentialChange)
    }

    public static func makeSession() -> URLSession {
        let c = URLSessionConfiguration.default
        c.timeoutIntervalForRequest = 45
        c.httpCookieStorage = nil
        c.urlCache = URLCache(memoryCapacity: 32 << 20, diskCapacity: 256 << 20)
        c.httpAdditionalHeaders = ["User-Agent": "Trove for Apple"]
        return URLSession(configuration: c)
    }

    // MARK: Addresses

    /// "trove.local:11881", "192.168.1.5:11881" or a full URL. Home addresses default to
    /// http (Trove has no certificate of its own); everything else defaults to https.
    public static func parseAddress(_ text: String) -> URL? {
        var t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, !t.contains(" ") else { return nil }
        if !t.contains("://") {
            let host = t.split(separator: "/").first?.split(separator: ":").first.map(String.init) ?? ""
            t = (isLocalHost(host) ? "http://" : "https://") + t
        }
        guard var c = URLComponents(string: t), let scheme = c.scheme?.lowercased(),
              ["http", "https"].contains(scheme), c.host?.isEmpty == false, c.user == nil else { return nil }
        c.query = nil; c.fragment = nil
        while c.path.hasSuffix("/") { c.path.removeLast() }
        return c.url
    }

    public static func isLocalHost(_ host: String) -> Bool {
        let h = host.lowercased()
        if h == "localhost" || h.hasSuffix(".local") || h.hasSuffix(".lan") || h.hasSuffix(".home.arpa") { return true }
        let p = h.split(separator: ".").compactMap { UInt8($0) }
        if p.count == 4, h.split(separator: ".").count == 4 {
            return p[0] == 10 || p[0] == 127 || (p[0] == 192 && p[1] == 168) || (p[0] == 172 && (16...31).contains(p[1]))
        }
        return !h.contains(".")
    }

    public func url(_ path: String, _ query: [String: String?] = [:]) -> URL {
        Self.url(baseURL, path, query)
    }

    static func url(_ base: URL, _ path: String, _ query: [String: String?] = [:]) -> URL {
        var c = URLComponents(url: base, resolvingAgainstBaseURL: false)!
        c.path += "/api/v1" + path
        let items = query.compactMap { k, v in v.map { URLQueryItem(name: k, value: $0) } }.sorted { $0.name < $1.name }
        if !items.isEmpty {
            c.queryItems = items
            // URLComponents leaves "+" alone, and the server reads it as a space.
            c.percentEncodedQuery = c.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        return c.url!
    }

    // MARK: Signing in

    private struct Login: Encodable { let username: String; let password: String }
    private struct Refresh: Encodable { let refreshToken: String }
    private struct NewPassword: Encodable { let newPassword: String }
    private struct Exchange: Encodable { let code: String; let verifier: String }
    private struct Status: Decodable { let setupRequired: Bool }

    /// Confirms there's a Trove at this address before anything secret is typed.
    public static func probe(_ base: URL, session: URLSession = makeSession()) async throws -> SSOConfig {
        do {
            let _: Status = try await send(session, URLRequest(url: url(base, "/auth/status")))
        } catch let e as TroveError where !e.isTemporary { throw TroveError.notTrove }
        return (try? await send(session, URLRequest(url: url(base, "/auth/oidc/config"))))
            ?? SSOConfig(enabled: false, name: "", app: nil)
    }

    public static func signIn(_ base: URL, username: String, password: String, session: URLSession = makeSession()) async throws -> Credential {
        try await tokens(session, post(url(base, "/auth/login"), Login(username: username, password: password)))
    }

    /// Replaces the password someone was given, with the sign-in that password got them.
    static func choosePassword(_ base: URL, _ credential: Credential, _ password: String, session: URLSession = makeSession()) async throws -> Credential {
        guard case .tokens(let pair, _) = credential else { throw TroveError.signedOut }
        var r = post(url(base, "/me/password"), NewPassword(newPassword: password), method: "PUT")
        r.setValue("Bearer \(pair.accessToken)", forHTTPHeaderField: "Authorization")
        return try await tokens(session, r)
    }

    /// A key is checked by using it.
    public static func signIn(_ base: URL, apiKey: String, session: URLSession = makeSession()) async throws -> Credential {
        var r = URLRequest(url: url(base, "/auth/me"))
        r.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
        let _: User = try await send(session, r)
        return .apiKey(apiKey)
    }

    /// One single sign-on attempt: the page to open, and the secret that proves the answer is ours.
    public struct SSOAttempt: Sendable {
        public let url: URL
        let verifier: String
    }

    public static func ssoAttempt(_ base: URL) -> SSOAttempt {
        let (verifier, challenge) = proof()
        return SSOAttempt(url: url(base, "/auth/oidc/login", ["app_challenge": challenge]), verifier: verifier)
    }

    /// `callback` is the trove:// link the sign-in page ended on.
    public static func finishSSO(_ base: URL, _ attempt: SSOAttempt, callback: URL, session: URLSession = makeSession()) async throws -> Credential {
        try await tokens(session, post(url(base, "/auth/oidc/exchange"), Exchange(code: try code(callback), verifier: attempt.verifier)))
    }

    /// A secret, and what to show of it beforehand.
    private static func proof() -> (verifier: String, challenge: String) {
        let verifier = base64url(Data((0..<32).map { _ in UInt8.random(in: .min ... .max) }))
        return (verifier, base64url(Data(SHA256.hash(data: Data(verifier.utf8)))))
    }
    static func code(_ callback: URL) throws -> String {
        let q = URLComponents(url: callback, resolvingAgainstBaseURL: false)?.queryItems ?? []
        if let message = q.first(where: { $0.name == "error" })?.value { throw TroveError.http(400, message) }
        guard let code = q.first(where: { $0.name == "code" })?.value else { throw TroveError.http(400, "Sign-in was cancelled") }
        return code
    }

    private static func base64url(_ d: Data) -> String {
        d.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }

    private static func tokens(_ session: URLSession, _ request: URLRequest) async throws -> Credential {
        let pair: TokenPair = try await send(session, request)
        return .tokens(pair, expires: Date().addingTimeInterval(TimeInterval(pair.expiresIn)))
    }

    static func post(_ url: URL, _ body: some Encodable, method: String = "POST") -> URLRequest {
        var r = URLRequest(url: url)
        r.httpMethod = method
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try? TroveJSON.encoder.encode(body)
        return r
    }

    // MARK: Transport

    /// A token that's good for at least the next minute. Pass the one that was refused to force a new one.
    public func accessToken(rejecting: String? = nil, goodFor: TimeInterval = 60) async throws -> String {
        try await box.bearer(refresh: { [baseURL, session] pair in
            try await Self.send(session, Self.post(Self.url(baseURL, "/auth/refresh"), Refresh(refreshToken: pair.refreshToken)))
        }, rejecting: rejecting, goodFor: goodFor)
    }

    public func authorized(_ url: URL) async throws -> URLRequest {
        var r = URLRequest(url: url)
        // Never hand the sign-in to another site (podcast art, request covers).
        if url.scheme == baseURL.scheme, url.host == baseURL.host, url.port == baseURL.port {
            r.setValue("Bearer \(try await accessToken())", forHTTPHeaderField: "Authorization")
        }
        return r
    }

    private func perform(_ request: URLRequest) async throws -> Data {
        var r = request
        let token = try await accessToken()
        r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        do { return try await Self.raw(session, r) } catch TroveError.http(401, _) {
            r.setValue("Bearer \(try await accessToken(rejecting: token))", forHTTPHeaderField: "Authorization")
            return try await Self.raw(session, r)
        }
    }

    static func raw(_ session: URLSession, _ request: URLRequest) async throws -> Data {
        let data: Data, response: URLResponse
        do { (data, response) = try await session.data(for: request) } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            throw TroveError.offline(e.localizedDescription)
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else { throw TroveError.http(code, message(data, code)) }
        return data
    }

    static let update = "Your Trove server doesn't know this page. It needs an update."

    /// FastAPI's "detail" is a sentence for our own errors and a list for validation errors.
    private static func message(_ data: Data, _ code: Int) -> String {
        if let o = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            // Said only for an address the server doesn't have at all.
            if let s = o["detail"] as? String { return code == 404 && s == "Not Found" ? update : s }
            if let l = o["detail"] as? [[String: Any]], let s = l.first?["msg"] as? String { return s }
        }
        return "The server answered with an error (\(code))."
    }

    /// An older server answers a page it doesn't have with its website.
    static func unreadable(_ data: Data) -> String {
        let first = data.first { !($0 == 32 || (9...13).contains($0)) }
        return first == UInt8(ascii: "<") ? update : "The server's answer wasn't what the app expected."
    }

    static func send<T: Decodable>(_ session: URLSession, _ request: URLRequest) async throws -> T {
        let data = try await raw(session, request)
        do { return try TroveJSON.decoder.decode(T.self, from: data) } catch {
            throw TroveError.http(200, Self.unreadable(data))
        }
    }

    public func get<T: Decodable>(_ path: String, _ query: [String: String?] = [:]) async throws -> T {
        try decode(try await perform(URLRequest(url: url(path, query))))
    }
    public func data(_ path: String, _ query: [String: String?] = [:]) async throws -> Data {
        try await perform(URLRequest(url: url(path, query)))
    }
    /// A request the reader page made, passed on as it is. Only for paths `ReaderPage.allows`.
    func pass(_ method: String, _ path: String, _ body: Data?) async throws -> Data {
        var r = URLRequest(url: url(path)); r.httpMethod = method
        if let body { r.httpBody = body; r.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        return try await perform(r)
    }
    func call<T: Decodable>(_ method: String, _ path: String, _ body: some Encodable) async throws -> T {
        try decode(try await perform(Self.post(url(path), body, method: method)))
    }
    func callVoid(_ method: String, _ path: String, _ body: (some Encodable)? = String?.none) async throws {
        var r = URLRequest(url: url(path)); r.httpMethod = method
        if let body { r = Self.post(url(path), body, method: method) }
        _ = try await perform(r)
    }
    private func decode<T: Decodable>(_ data: Data) throws -> T {
        do { return try TroveJSON.decoder.decode(T.self, from: data) } catch {
            throw TroveError.http(200, Self.unreadable(data))
        }
    }

    // MARK: Catalogue

    /// The server's own version, like "0.41.0".
    public func version() async throws -> String { (try await get("/version") as [String: String])["version"] ?? "" }
    /// What the newest parts of these apps need.
    public static let needs = "0.41.0"
    public static func older(_ version: String, than: String = needs) -> Bool {
        func parts(_ v: String) -> [Int] { v.split(separator: ".").map { Int($0.filter(\.isNumber)) ?? 0 } + [0, 0, 0] }
        for (a, b) in zip(parts(version).prefix(3), parts(than).prefix(3)) where a != b { return a < b }
        return false
    }
    /// Home as shelves or as a bookshelf, chosen here or on the website. Nil when nobody chose.
    public func bookshelf() async throws -> Bool? {
        let p = try JSONSerialization.jsonObject(with: try await data("/me/preferences")) as? [String: Any]
        return (p?["home_style"] as? String).map { $0 == "bookshelf" }
    }
    public func setBookshelf(_ on: Bool) async throws {
        var p = try JSONSerialization.jsonObject(with: try await data("/me/preferences")) as? [String: Any] ?? [:]
        p["home_style"] = on ? "bookshelf" : "dashboard"
        _ = try await pass("PUT", "/me/preferences", try JSONSerialization.data(withJSONObject: p))
    }
    /// A file from the server, somewhere temporary that's yours to move.
    func download(_ path: String, _ query: [String: String?]) async throws -> URL {
        var token = try await accessToken()
        for again in [false, true] {
            var r = URLRequest(url: url(path, query)); r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization"); r.cachePolicy = .reloadIgnoringLocalCacheData
            let temp: URL, response: URLResponse
            do { (temp, response) = try await session.download(for: r) } catch let e as URLError {
                if e.code == .cancelled { throw CancellationError() }
                throw TroveError.offline(e.localizedDescription)
            }
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            if (200..<300).contains(code) { return temp }
            try? FileManager.default.removeItem(at: temp)
            if code == 401, !again { token = try await accessToken(rejecting: token); continue }
            throw TroveError.http(code, code == 403 ? "Your account isn't allowed to download." : code == 410 ? "Its file isn't on the server any more." : "The server answered with an error (\(code)).")
        }
        throw TroveError.signedOut
    }

    public func me() async throws -> User { try await get("/auth/me") }
    public func libraries() async throws -> [Library] { try await get("/libraries") }
    public func item(_ id: Int) async throws -> Item { try await get("/items/\(id)") }
    public func similar(_ id: Int) async throws -> [Item] { try await get("/items/\(id)/similar") }

    public func items(library: Int? = nil, series: Int? = nil, type: MediaType? = nil, types: [MediaType] = [], formats: [String] = [], tag: String? = nil, q: String? = nil, sort: String = "title",
                      order: String = "asc", status: String? = nil, collapse: Bool = true, home: Bool = false, offset: Int = 0, limit: Int = 60) async throws -> ItemPage {
        try await get("/items", ["library_id": library.map(String.init), "series_id": series.map(String.init), "media_type": type?.rawValue,
                                 "media_types": types.isEmpty ? nil : types.map(\.rawValue).joined(separator: ","), "formats": formats.isEmpty ? nil : formats.joined(separator: ","),
                                 "tags": tag, "q": q, "sort": sort, "order": order, "statuses": status,
                                 "collapse_series": collapse ? "true" : nil, "home": home ? "true" : nil, "offset": "\(offset)", "limit": "\(limit)"])
    }
    /// Every episode of a show, newest first.
    public func episodes(of show: Int) async throws -> [Item] {
        var all = [Item](), seen = Set<Int>(), at = 0
        while at < 5000 {
            let p = try await items(series: show, sort: "published", order: "desc", collapse: false, offset: at, limit: 200)
            all += p.items.filter { seen.insert($0.id).inserted }; at += p.items.count
            if p.items.isEmpty || at >= p.total { break }
        }
        return all
    }
    /// What's being read, last read first. Trove lists every part-read chapter, so a comic is kept once, at the chapter read last.
    /// Libraries you turned off for Home are left out, unless it's from `everywhere`.
    public func continueItems(limit: Int = 20, everywhere: Bool = false) async throws -> [Item] {
        let all: [Item] = try await get("/dashboard/continue", ["limit": "\(min(200, limit * 5))", "everywhere": everywhere ? "true" : nil])
        var seen = Set<Int>()
        return Array(all.filter { $0.comicSeriesId.map { seen.insert($0).inserted } ?? true }.prefix(limit))
    }
    public func newChapters() async throws -> [Item] { try await get("/dashboard/new-chapters") }
    public func wantToRead(home: Bool = false) async throws -> [Item] { try await get("/want-to-read", ["home": home ? "true" : nil]) }
    public func series(library: Int? = nil, q: String? = nil, sort: String = "name", read: String? = nil, home: Bool = false, offset: Int = 0, limit: Int = 60) async throws -> SeriesPage {
        try await get("/series", ["library_id": library.map(String.init), "q": q, "sort": sort, "read": read, "home": home ? "true" : nil, "offset": "\(offset)", "limit": "\(limit)"])
    }
    public func seriesDetail(_ id: Int) async throws -> SeriesDetail { try await get("/series/\(id)") }
    public func shelves() async throws -> [Shelf] { try await get("/shelves") }
    public func shelfItems(_ id: Int) async throws -> ItemPage { try await get("/shelves/\(id)/items", ["limit": "200"]) }
    /// The shows in your podcast libraries. Trove's own list has only the ones it follows by feed, not files you added yourself.
    public func podcasts(library: Int? = nil) async throws -> [PodcastFeed] {
        let feeds: [PodcastFeed] = try await get("/podcasts/feeds")
        var from = [Int]()
        if let library { from = [library] } else { from = try await libraries().filter { $0.enabled && $0.mediaType == .podcast }.map(\.id) }
        var shows = [SeriesCard]()
        for l in from {
            var at = 0
            while at < 2000 {
                let p = try await series(library: l, offset: at, limit: 200)
                shows += p.items; at += p.items.count
                if p.items.isEmpty || at >= p.total { break }
            }
        }
        var seen = Set<Int>()
        var all = [PodcastFeed]()
        // The show with the newest episode first.
        for s in shows.sorted(by: { $0.newest > $1.newest }) where seen.insert(s.id).inserted {
            let f: PodcastFeed? = feeds.first { $0.seriesId == s.id }
            let cover: String? = s.hasCover ? seriesCoverURL(s.id).absoluteString : nil
            all.append(PodcastFeed(id: f?.id ?? -s.id, seriesId: s.id, title: f?.title ?? s.name, author: f?.author, description: f?.description, imageUrl: f?.imageUrl ?? cover, episodes: s.itemCount))
        }
        return all
    }
    public func audio(_ id: Int) async throws -> AudioInfo { try await get("/items/\(id)/audio") }
    public func pageCount(_ id: Int) async throws -> Int { (try await get("/items/\(id)/pages") as PageCount).count }

    private struct ReadBody: Encodable { let read: Bool; let itemIds: [Int]? }
    public func markSeries(_ id: Int, read: Bool, items: [Int]? = nil) async throws {
        try await callVoid("POST", "/series/\(id)/read", ReadBody(read: read, itemIds: items))
    }
    private struct StatusBody: Encodable { let itemIds: [Int]; let status: String?; let rating: Double? }
    public func setStatus(_ ids: [Int], status: String? = nil, rating: Double? = nil) async throws {
        try await callVoid("POST", "/items/status", StatusBody(itemIds: ids, status: status, rating: rating))
    }

    // MARK: Progress and bookmarks

    public func progress(_ id: Int) async throws -> ReadProgress { try await get("/progress/\(id)") }
    public func setProgress(_ id: Int, _ update: ProgressUpdate) async throws -> ReadProgress {
        try await call("PUT", "/progress/\(id)", update)
    }
    public func bookmarks(_ id: Int) async throws -> [Bookmark] { try await get("/items/\(id)/bookmarks") }
    private struct NewBookmark: Encodable { let locator: String; let title: String?; let percent: Double? }
    public func addBookmark(_ id: Int, locator: String, title: String?, percent: Double?) async throws -> Bookmark {
        try await call("POST", "/items/\(id)/bookmarks", NewBookmark(locator: locator, title: title, percent: percent.map { min(100, max(0, $0)) }))
    }
    public func deleteBookmark(_ id: Int) async throws { try await callVoid("DELETE", "/bookmarks/\(id)") }

    // MARK: Tracking

    public enum Tracked: Sendable, Hashable {
        case item(Int), series(Int)
        var path: String { switch self { case .item(let i): "/items/\(i)/tracking"; case .series(let i): "/series/\(i)/tracking" } }
    }
    private struct Excluded: Encodable { let excluded: Bool }
    private struct ConnectBody: Encodable { let fields: [String: String] }
    private struct TrackerBody: Encodable {
        let sync: Bool; let libraryIds: [Int]?
        enum CodingKeys: CodingKey { case sync, libraryIds }
        // "Every library" is a null the server has to see, so it can't be left out.
        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: CodingKeys.self)
            try c.encode(sync, forKey: .sync); try c.encode(libraryIds, forKey: .libraryIds)
        }
    }
    public func trackers() async throws -> [Tracker] { try await get("/tracking") }
    public func tracking(_ what: Tracked) async throws -> TrackingState { try await get(what.path) }
    public func setTracking(_ what: Tracked, on: Bool) async throws { try await callVoid("PUT", what.path, Excluded(excluded: !on)) }
    public func connectTracker(_ provider: String, _ fields: [String: String]) async throws { try await callVoid("PUT", "/tracking/\(provider)", ConnectBody(fields: fields)) }
    public func updateTracker(_ provider: String, sync: Bool, libraries: [Int]?) async throws { try await callVoid("PATCH", "/tracking/\(provider)", TrackerBody(sync: sync, libraryIds: libraries)) }
    public func disconnectTracker(_ provider: String) async throws { try await callVoid("DELETE", "/tracking/\(provider)") }
    public func syncTracker(_ provider: String) async throws -> SyncResult { try await call("POST", "/tracking/\(provider)/sync", [String: String]()) }

    // MARK: Your own libraries

    private struct NewLibrary: Encodable { let name: String; let mediaType: String; let shared: Bool }
    private struct LibraryChange: Encodable { let name: String?; let shared: Bool? }
    private struct FolderChoice: Encodable { let folderId: String }
    private struct Watch: Encodable { let watch: Bool }
    private struct Challenge: Encodable { let challenge: String }
    private struct Page: Decodable { let url: URL }

    public func myLibraries() async throws -> MyLibraries { try await get("/my/libraries") }
    public func createLibrary(name: String, type: MediaType, shared: Bool) async throws { try await callVoid("POST", "/my/libraries", NewLibrary(name: name, mediaType: type.rawValue, shared: shared)) }
    public func updateLibrary(_ id: Int, name: String? = nil, shared: Bool? = nil) async throws { try await callVoid("PATCH", "/my/libraries/\(id)", LibraryChange(name: name, shared: shared)) }
    public func deleteLibrary(_ id: Int) async throws { try await callVoid("DELETE", "/my/libraries/\(id)") }
    public func deleteMyItem(_ id: Int) async throws { try await callVoid("DELETE", "/my/items/\(id)") }
    public func deleteMySeries(_ id: Int) async throws { try await callVoid("DELETE", "/my/series/\(id)") }

    /// Sends a file from disk, so its size doesn't matter to memory. `group` is the series or audiobook it belongs to.
    public func upload(_ file: URL, as name: String? = nil, to library: Int, group: String = "", progress: @escaping @Sendable (Double) -> Void) async throws {
        var r = try await authorized(url("/my/libraries/\(library)/upload"))
        r.httpMethod = "POST"
        r.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        r.setValue(Self.headerSafe(name ?? file.lastPathComponent), forHTTPHeaderField: "X-Filename")
        if !group.isEmpty { r.setValue(Self.headerSafe(group), forHTTPHeaderField: "X-Group") }
        let data: Data, response: URLResponse
        do { (data, response) = try await session.upload(for: r, fromFile: file, delegate: Sent(progress)) } catch let e as URLError {
            if e.code == .cancelled { throw CancellationError() }
            throw TroveError.offline(e.localizedDescription)
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else { throw TroveError.http(code, Self.message(data, code)) }
    }
    static func headerSafe(_ s: String) -> String {
        s.precomposedStringWithCanonicalMapping.addingPercentEncoding(withAllowedCharacters: CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")) ?? "file"
    }
    private final class Sent: NSObject, URLSessionTaskDelegate {
        let progress: @Sendable (Double) -> Void
        init(_ progress: @escaping @Sendable (Double) -> Void) { self.progress = progress }
        func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64, totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
            if totalBytesExpectedToSend > 0 { progress(Double(totalBytesSent) / Double(totalBytesExpectedToSend)) }
        }
    }

    public func drive() async throws -> DriveStatus { try await get("/drive") }
    /// Google's page to open. It ends on a trove:// link, for `finishDrive`.
    public func connectDrive() async throws -> SSOAttempt {
        let (verifier, challenge) = Self.proof()
        let page: Page = try await call("POST", "/drive/connect", Challenge(challenge: challenge))
        return SSOAttempt(url: page.url, verifier: verifier)
    }
    public func finishDrive(_ attempt: SSOAttempt, callback: URL) async throws {
        try await callVoid("POST", "/drive/finish", Exchange(code: try Self.code(callback), verifier: attempt.verifier))
    }
    public func disconnectDrive() async throws { try await callVoid("DELETE", "/drive") }
    public func driveFolders(in parent: String) async throws -> [DriveEntry] { try await get("/drive/folders", ["parent": parent]) }
    public func setDriveFolder(_ library: Int, _ folder: String) async throws { try await callVoid("PUT", "/my/libraries/\(library)/drive", FolderChoice(folderId: folder)) }
    public func watchDrive(_ library: Int, _ on: Bool) async throws { try await callVoid("PATCH", "/my/libraries/\(library)/drive", Watch(watch: on)) }
    public func syncDrive(_ library: Int) async throws { try await callVoid("POST", "/my/libraries/\(library)/drive/sync") }
    public func removeDriveFolder(_ library: Int) async throws { try await callVoid("DELETE", "/my/libraries/\(library)/drive") }

    // MARK: Requests

    public func searchRequests(_ kind: RequestKind, _ q: String) async throws -> SearchResults {
        try await get("/requests/search", ["kind": kind.rawValue, "q": q])
    }
    public func requests() async throws -> [MediaRequest] { try await get("/requests") }
    private struct NewRequest: Encodable {
        let kind: String; let title: String; let creator: String?; let coverUrl: String?; let year: String?; let payload: JSONValue?
    }
    public func request(_ kind: RequestKind, _ hit: SearchHit) async throws -> MediaRequest {
        try await call("POST", "/requests", NewRequest(kind: kind.rawValue, title: hit.title, creator: hit.creator, coverUrl: hit.cover, year: hit.year, payload: hit.payload))
    }
    private struct Decision: Encodable { let note: String? }
    public func decide(_ id: Int, approve: Bool, note: String? = nil) async throws -> MediaRequest {
        try await call("POST", "/requests/\(id)/\(approve ? "approve" : "decline")", Decision(note: note))
    }
    /// It's in the library already: nothing is downloaded.
    public func markAvailable(_ id: Int) async throws { try await callVoid("POST", "/requests/\(id)/status", ["status": "available"]) }
    public func withdraw(_ id: Int) async throws { try await callVoid("DELETE", "/requests/\(id)") }

    // MARK: Media addresses

    public func coverURL(_ id: Int, width: Int = 400) -> URL { url("/items/\(id)/cover", ["w": "\(width)"]) }
    public func seriesCoverURL(_ id: Int, width: Int = 600) -> URL { url("/series/\(id)/cover", ["w": "\(width)"]) }
    public func pageURL(_ id: Int, _ page: Int) -> URL { url("/items/\(id)/pages/\(page)") }
    public func fileURL(_ id: Int, format: String? = nil, sequence: Int? = nil) -> URL {
        url("/items/\(id)/file", ["fmt": format, "sequence": sequence.map(String.init)])
    }
    /// AVPlayer can't be given a header, so Trove takes the short-lived token in the address here.
    public func streamURL(_ id: Int, sequence: Int) async throws -> URL {
        url("/items/\(id)/file", ["sequence": "\(sequence)", "access_token": try await accessToken()])
    }
}

public struct ProgressUpdate: Codable, Sendable, Equatable {
    public var percent: Double?
    public var locator: String?
    public var page: Int?
    public var audioPositionSeconds: Double?
    public var status: String?
    public var source = "app"
    public init(percent: Double? = nil, locator: String? = nil, page: Int? = nil, audioPositionSeconds: Double? = nil, status: String? = nil) {
        self.percent = percent.map { min(100, max(0, ($0 * 10).rounded() / 10)) }
        self.locator = locator; self.page = page; self.audioPositionSeconds = audioPositionSeconds; self.status = status
    }
}
