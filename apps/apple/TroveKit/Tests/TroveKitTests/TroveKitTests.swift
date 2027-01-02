import XCTest
@testable import TroveKit

/// Answers requests from a closure, so nothing here touches a network.
final class MemoryVault: Vault, @unchecked Sendable {
    private var kept: [String: Data] = [:]
    func read(_ key: String) -> Data? { kept[key] }
    func write(_ data: Data?, _ key: String) { kept[key] = data }
}

final class Stub: URLProtocol {
    nonisolated(unsafe) static var answer: (URLRequest) -> (Int, String) = { _ in (200, "{}") }
    static let lock = NSLock()
    nonisolated(unsafe) static var seen: [URLRequest] = []
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        Self.lock.withLock { Self.seen.append(request) }
        let (code, body) = Self.answer(request)
        if code == 0 { client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost)); return }
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: nil)!, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
    static func session() -> URLSession {
        lock.withLock { seen = [] }
        let c = URLSessionConfiguration.ephemeral; c.protocolClasses = [Stub.self]
        return URLSession(configuration: c)
    }
}

final class TroveKitTests: XCTestCase {
    /// URLSession hands a stub its body as a stream.
    static func body(_ r: URLRequest) -> Data {
        guard let s = r.httpBodyStream else { return r.httpBody ?? Data() }
        s.open(); defer { s.close() }
        var out = Data(), chunk = [UInt8](repeating: 0, count: 4096)
        while case let n = s.read(&chunk, maxLength: chunk.count), n > 0 { out.append(contentsOf: chunk[0..<n]) }
        return out
    }
    let base = URL(string: "http://trove.test")!
    func client(_ expires: TimeInterval = 3600) -> TroveClient {
        TroveClient(baseURL: base, credential: .tokens(TokenPair(accessToken: "old", refreshToken: "r", expiresIn: 3600), expires: Date().addingTimeInterval(expires)), session: Stub.session())
    }
    func temp() -> URL { FileManager.default.temporaryDirectory.appending(path: UUID().uuidString) }

    /// A chapter with no cover of its own still shows as its story, with the chapter under it.
    func testComicCards() async throws {
        let c = client()
        Stub.answer = { _ in (200, #"{"total":2,"items":[{"id":3,"library_id":1,"media_type":"comic","title":"Chapter 7","series_id":2,"series_name":"Tidal City","authors":["A"],"narrators":[],"formats":[],"has_cover":false},{"id":4,"library_id":1,"media_type":"comic","title":"Chapter 1","series_id":2,"series_name":"Tidal City","series_item_count":9,"authors":[],"narrators":[],"formats":[],"has_cover":false}]}"#) }
        let items = try await c.items(library: 1).items
        XCTAssertEqual(items.map(\.cardTitle), ["Tidal City", "Tidal City"])
        XCTAssertEqual(items.map(\.cardDetail), ["Chapter 7", "9 chapters"])
        XCTAssertEqual(items.map(\.comicSeriesId), [2, 2])
        Stub.answer = { _ in (200, #"{"total":1,"items":[{"id":2,"library_id":1,"name":"Tidal City","status":null,"item_count":9,"read_count":4,"unread_count":5,"percent":44.4,"has_cover":true}]}"#) }
        let page = try await c.series(library: 1, read: "reading")
        XCTAssertEqual(page.items.first?.unread, 5)
        XCTAssertTrue(Stub.seen.last!.url!.query!.contains("read=reading"))
    }

    /// Apple TV leaves out what it can't open by this, and asks the server for the comics kept in a book library.
    func testWhatOpensATitle() async throws {
        XCTAssertEqual(ReaderKind(.book, ["epub"]), .epub)
        XCTAssertEqual(ReaderKind(.book, ["pdf", "cbz"]), .comic)
        XCTAssertEqual(ReaderKind(.comic, ["pdf"]), .pdf)
        XCTAssertEqual(ReaderKind(.comic, []), .comic)
        XCTAssertEqual(ReaderKind(.podcast, []), .audio)
        XCTAssertNil(ReaderKind(.book, []))
        let c = client()
        Stub.answer = { _ in (200, #"{"total":0,"items":[]}"#) }
        _ = try await c.items(types: [.audiobook, .comic], formats: ["cbz", "cbr"], q: "x")
        let asked = URLComponents(url: Stub.seen.last!.url!, resolvingAgainstBaseURL: false)!.queryItems!
        XCTAssertEqual(asked.first { $0.name == "media_types" }?.value, "audiobook,comic")
        XCTAssertEqual(asked.first { $0.name == "formats" }?.value, "cbz,cbr")
    }

    func testContinueShowsAStoryOnce() async throws {
        func item(_ id: Int, _ type: String, _ series: Int?) -> String { #"{"id":\#(id),"library_id":1,"media_type":"\#(type)","title":"T\#(id)","series_id":\#(series.map(String.init) ?? "null"),"series_name":"S","authors":[],"narrators":[],"formats":[],"has_cover":false}"# }
        let body = "[" + [item(9, "comic", 2), item(7, "comic", 2), item(5, "book", 3), item(4, "book", 3), item(3, "comic", nil), item(2, "comic", nil), item(1, "comic", 6)].joined(separator: ",") + "]"
        let c = client()
        Stub.answer = { _ in (200, body) }
        // The chapter read last stays; books in a series and comics without one are each their own.
        let all = try await c.continueItems().map(\.id), two = try await c.continueItems(limit: 2).map(\.id)
        XCTAssertEqual(all, [9, 5, 4, 3, 2, 1])
        XCTAssertEqual(two, [9, 5])
    }

    func testAddresses() {
        XCTAssertEqual(TroveClient.parseAddress("192.168.0.5:11881")?.absoluteString, "http://192.168.0.5:11881")
        XCTAssertEqual(TroveClient.parseAddress(" trove.example.com/ ")?.absoluteString, "https://trove.example.com")
        XCTAssertEqual(TroveClient.parseAddress("172.32.0.1")?.scheme, "https")
        XCTAssertEqual(TroveClient.parseAddress("http://x.com/books/")?.absoluteString, "http://x.com/books")
        for bad in ["", "ftp://x", "a b", "https://user:pw@x.com"] { XCTAssertNil(TroveClient.parseAddress(bad), bad) }
    }

    func testPlusSurvivesInSearch() {
        XCTAssertTrue(client().url("/items", ["q": "C++ & co"]).absoluteString.hasSuffix("q=C%2B%2B%20%26%20co"))
    }

    func testATagIsAskedForByItsWholeName() async throws {
        let c = client()
        Stub.answer = { _ in (200, #"{"total":0,"items":[]}"#) }
        _ = try await c.items(tag: "Fiction, romance & more")
        let q = URLComponents(url: Stub.seen.last!.url!, resolvingAgainstBaseURL: false)!.queryItems!
        XCTAssertEqual(q.first { $0.name == "tags" }?.value, "Fiction, romance & more")
        XCTAssertFalse(q.contains { $0.name == "library_id" })
    }

    func testDates() {
        XCTAssertEqual(TroveJSON.parseDate("2026-12-21T21:19:54.500000")!.timeIntervalSince(TroveJSON.parseDate("2026-12-21T21:19:54Z")!), 0.5, accuracy: 0.001)
        XCTAssertEqual(TroveJSON.parseDate("2026-12-21T16:19:54-05:00"), TroveJSON.parseDate("2026-12-21T21:19:54"))
        XCTAssertNil(TroveJSON.parseDate("soon"))
    }

    func testSearchPayloadKeepsItsKeys() throws {
        let hit = try TroveJSON.decoder.decode(SearchHit.self, from: Data(#"{"id":"1","title":"t","payload":{"manga_id":"x","deep":{"a_b":[1,null,true,1.5]}}}"#.utf8))
        let out = String(data: try TroveJSON.encoder.encode(hit.payload), encoding: .utf8)!
        XCTAssertTrue(out.contains("manga_id") && out.contains("a_b"), out)
    }

    func testTimeline() {
        let t = Timeline(AudioInfo(itemId: 1, duration: 120, tracks: [.init(sequence: 0, fmt: "m4b", start: 0, duration: 60), .init(sequence: 1, fmt: "m4b", start: 60, duration: 60)],
                                   chapters: [.init(title: "a", start: 0), .init(title: "b", start: 60)]))
        XCTAssertEqual(t.locate(59).track, 0)
        XCTAssertEqual(t.locate(60).track, 1); XCTAssertEqual(t.locate(75).offset, 15)
        XCTAssertEqual(t.locate(-5).offset, 0); XCTAssertEqual(t.clamp(999), 119.5)
        XCTAssertEqual(t.previousChapter(from: 70), 60); XCTAssertEqual(t.previousChapter(from: 61), 0)
        XCTAssertEqual(t.nextChapter(from: 10), 60); XCTAssertNil(t.nextChapter(from: 70))
    }

    func testExpiredTokenRefreshesOnceForManyRequests() async throws {
        let c = client(-10)
        Stub.answer = { r in r.url!.path.hasSuffix("/refresh") ? (200, #"{"access_token":"new","refresh_token":"r2","expires_in":3600}"#) : (200, "[]") }
        try await withThrowingTaskGroup(of: Void.self) { g in
            for _ in 0..<8 { g.addTask { _ = try await c.libraries() } }
            try await g.waitForAll()
        }
        XCTAssertEqual(Stub.seen.filter { $0.url!.path.hasSuffix("/refresh") }.count, 1)
        XCTAssertTrue(Stub.seen.filter { $0.url!.path.hasSuffix("/libraries") }.allSatisfy { $0.value(forHTTPHeaderField: "Authorization") == "Bearer new" })
    }

    func testRefusedTokenRetriesOnceAndDeadRefreshSignsOut() async {
        Stub.answer = { r in r.url!.path.hasSuffix("/refresh") ? (401, #"{"detail":"Invalid refresh token"}"#) : (401, "{}") }
        do { _ = try await client().me(); XCTFail() } catch { XCTAssertEqual(error as? TroveError, .signedOut) }
    }

    func testOfflineIsNotSignedOut() async {
        Stub.answer = { _ in (0, "") }
        do { _ = try await client(-10).me(); XCTFail() } catch { XCTAssertTrue((error as? TroveError)?.isTemporary == true) }
    }

    func testTokenStaysHome() async throws {
        let c = client()
        let other = try await c.authorized(URL(string: "https://covers.example.com/a.jpg")!)
        XCTAssertNil(other.value(forHTTPHeaderField: "Authorization"))
        let samehost = try await c.authorized(URL(string: "http://trove.test:81/a.jpg")!)
        XCTAssertNil(samehost.value(forHTTPHeaderField: "Authorization"))
        let ours = try await c.authorized(c.coverURL(1))
        XCTAssertEqual(ours.value(forHTTPHeaderField: "Authorization"), "Bearer old")
    }

    func testOutboxWaitsThenSendsAndSurvivesRestart() async {
        let file = temp(), c = client()
        Stub.answer = { _ in (0, "") }
        let box = ProgressOutbox(file: file)
        await box.save(7, ProgressUpdate(percent: 40, page: 3), with: c)
        let again = ProgressOutbox(file: file)
        var n = await again.count; XCTAssertEqual(n, 1)
        let place = await again.resume(7, server: ReadProgress(status: "reading", percent: 10, page: 1, lastReadAt: .distantPast))
        XCTAssertEqual(place.page, 3)
        Stub.answer = { _ in (200, #"{"status":"reading","percent":40}"#) }
        await again.flush(with: c)
        n = await again.count; XCTAssertEqual(n, 0)
        XCTAssertEqual(Stub.seen.last?.httpMethod, "PUT")
    }

    func testOutboxGivesWayToNewerReadingElsewhere() async {
        let c = client(), box = ProgressOutbox(file: temp())
        Stub.answer = { _ in (0, "") }
        await box.save(7, ProgressUpdate(percent: 40), with: c, at: Date(timeIntervalSince1970: 1000))
        Stub.answer = { _ in (200, #"{"status":"reading","percent":80,"last_read_at":"2026-01-01T00:00:00"}"#) }
        await box.flush(with: c)
        XCTAssertFalse(Stub.seen.suffix(1).contains { $0.httpMethod == "PUT" })
        let n = await box.count; XCTAssertEqual(n, 0)
    }

    func testStatusWithoutAConnection() async {
        func after(_ was: String, _ percent: Double, _ u: ProgressUpdate) async -> String {
            let c = client(), box = ProgressOutbox(file: temp())
            Stub.answer = { _ in (0, "") }
            await box.save(7, u, with: c)
            return await box.resume(7, server: ReadProgress(status: was, percent: percent, lastReadAt: .distantPast)).status
        }
        func ebook(_ p: Double) -> ProgressUpdate { ProgressUpdate(percent: p, locator: "epubcfi(/6/8)", status: "reading") }
        var s = await after("reading", 40, ebook(99)); XCTAssertEqual(s, "finished")
        s = await after("on_hold", 40, ebook(41)); XCTAssertEqual(s, "reading")
        s = await after("rereading", 0, ebook(5)); XCTAssertEqual(s, "rereading")
        s = await after("finished", 100, ebook(95)); XCTAssertEqual(s, "finished")
        s = await after("finished", 100, ebook(5)); XCTAssertEqual(s, "rereading")
        s = await after("finished", 100, ProgressUpdate(percent: 5, page: 1, status: "reading")); XCTAssertEqual(s, "reading")
    }

    @MainActor func testDownloadKeepsUpWithYourPlace() async throws {
        let root = temp(), dir = root.appending(path: "7"), c = client()
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let item = #"{"id":7,"libraryId":1,"mediaType":"book","title":"T","authors":[],"narrators":[],"hasCover":false,"formats":["pdf"],"progress":{"status":"reading","percent":60,"page":3}}"#
        try Data(#"{"item":\#(item),"files":{},"bytes":1,"savedAt":0}"#.utf8).write(to: dir.appending(path: "manifest.json"))
        let d = Downloads(root: root); XCTAssertEqual(d.saved[7]?.item.progress?.page, 3)
        let box = ProgressOutbox(file: temp()) { [weak d] id, place in d?.keep(id, place) }
        Stub.answer = { _ in (200, #"{"status":"finished","percent":100}"#) }
        // Read to the end while online: sent, so nothing is waiting, and the copy on disk knows.
        await box.save(7, ProgressUpdate(percent: 100, page: 5), with: c)
        let n = await box.count; XCTAssertEqual(n, 0)
        let kept = Downloads(root: root).saved[7]?.item.progress
        XCTAssertEqual(kept?.page, 5); XCTAssertEqual(kept?.status, "finished")
        // Read further somewhere else, then opened here online.
        _ = await box.resume(7, server: ReadProgress(status: "reading", percent: 20, page: 1, lastReadAt: Date()))
        XCTAssertEqual(Downloads(root: root).saved[7]?.item.progress?.page, 1)
    }

    /// The reader page can ask only for what reading needs.
    func testReaderPageRules() {
        for (m, p) in [("GET", "/items/7"), ("GET", "/items/7/pages"), ("PUT", "/progress/7"), ("POST", "/items/7/highlights"), ("DELETE", "/bookmarks/3"), ("GET", "/fonts")] { XCTAssertTrue(ReaderPage.allows(m, p), p) }
        for (m, p) in [("DELETE", "/items/7"), ("GET", "/auth/me"), ("GET", "/items/7/../../auth/me"), ("GET", "/items/7?x=1"), ("POST", "/progress/7"), ("GET", "//evil.example")] { XCTAssertFalse(ReaderPage.allows(m, p), p) }
        XCTAssertEqual(ReaderPage.type(of: Data("RIFF1234WEBP".utf8)), "image/webp")
        XCTAssertEqual(ReaderPage.type(of: Data([0xFF, 0xD8, 0xFF])), "image/jpeg")
        XCTAssertEqual(ReaderPage.type(of: Data()), "application/octet-stream")
    }

    /// "Every library" is a null the server has to be told; left out, it would keep the old choice.
    func testTrackers() async throws {
        let c = client(); nonisolated(unsafe) var sent: [String] = []
        Stub.answer = { r in
            sent.append("\(r.httpMethod ?? "") \(r.url?.path ?? "") \(String(decoding: Self.body(r), as: UTF8.self))")
            return (200, #"[{"provider":"mangaupdates","label":"MangaUpdates","note":"","experimental":false,"media":["comic"],"fields":["username","password"],"connected":true,"username":"reader","sync":true,"library_ids":[2],"last_sync_at":"2026-12-22T04:00:00","last_error":null}]"#)
        }
        let t = try await c.trackers()[0]
        XCTAssertTrue(t.handles(.comic)); XCTAssertFalse(t.handles(.book)); XCTAssertTrue(t.covers(2)); XCTAssertFalse(t.covers(3)); XCTAssertNotNil(t.lastSyncAt)
        try await c.updateTracker("mangaupdates", sync: true, libraries: nil)
        XCTAssertTrue(sent.last!.contains(#""library_ids":null"#), sent.last!)
        try await c.setTracking(.series(4), on: false)
        XCTAssertTrue(sent.last!.hasSuffix(#"/series/4/tracking {"excluded":true}"#), sent.last!)
    }

    func testAnOlderPlaceNeverReplacesANewerOne() async {
        let c = client(), box = ProgressOutbox(file: temp()), now = Date()
        Stub.answer = { _ in (0, "") }
        await box.keep(7, ProgressUpdate(percent: 50, page: 5), at: now)
        await box.keep(7, ProgressUpdate(percent: 40, page: 4), at: now.addingTimeInterval(-1))
        let page = await box.waiting(7)?.update.page; XCTAssertEqual(page, 5)
        Stub.answer = { _ in (200, "{}") }
        await box.post(7, with: c)
        let n = await box.count; XCTAssertEqual(n, 0)
    }

    func testProgressStaysInRange() { XCTAssertEqual(ProgressUpdate(percent: 100.04).percent, 100); XCTAssertEqual(ProgressUpdate(percent: -1).percent, 0) }
    @MainActor func testDownloadsWaitTheirTurnAndCarryOn() async throws {
        let root = temp(), c = client()
        func item(_ id: Int) -> String { #"{"id":\#(id),"libraryId":1,"mediaType":"comic","title":"Chapter \#(id)","seriesId":4,"seriesName":"Story","authors":[],"narrators":[],"hasCover":false,"formats":["cbz"]}"# }
        let asks = try (1...4).map { Downloads.Ask(try TroveJSON.decoder.decode(Item.self, from: Data(item($0).utf8))) }
        XCTAssertEqual(asks[0].title, "Story"); XCTAssertEqual(asks[0].detail, "Chapter 1"); XCTAssertEqual(asks[0].series, 4)
        Stub.answer = { _ in (500, "{}") }
        let d = Downloads(root: root); d.start(asks, client: c); d.start(asks, client: c)
        XCTAssertEqual(d.asks.map(\.id), [1, 2, 3, 4])
        XCTAssertEqual(d.state(1), .running(0)); XCTAssertEqual(d.state(2), .running(0)); XCTAssertEqual(d.state(3), .waiting)
        d.cancel(3); XCTAssertEqual(d.state(3), .none)
        for _ in 0..<200 where [1, 2, 4].contains(where: { if case .failed = d.state($0) { false } else { true } }) { try await Task.sleep(for: .milliseconds(10)) }
        if case .failed = d.state(4) {} else { XCTFail("the last one never had its turn") }
        // Closed and opened again: the ones not finished are still listed, and one put back in the list goes last.
        let again = Downloads(root: root); XCTAssertEqual(again.asks.map(\.id), [1, 2, 4]); XCTAssertEqual(again.state(1), .waiting)
        again.remove([1, 2, 4]); XCTAssertTrue(Downloads(root: root).asks.isEmpty)
    }

    func testFolderPlan() {
        let cases: [(MediaType, String, [String], [String])] = [
            (.comic, "One Piece", ["Ch 1.cbz", "Ch 2.cbz"], ["One Piece|Ch 1.cbz", "One Piece|Ch 2.cbz"]),
            (.comic, "Manga", ["Scorched/1.cbz", "BL City/1.cbz", "loose.cbz"], ["Scorched|1.cbz", "BL City|1.cbz", "|loose.cbz"]),
            (.comic, "Manga", ["Scorched/Volume 1/1.cbz", "Scorched/Volume 2/1.cbz", "Scorched/Volume 2/9.cbz"], ["Scorched|Volume 01 - 1.cbz", "Scorched|Volume 02 - 1.cbz", "Scorched|9.cbz"]),
            (.audiobook, "Audio", ["Ann/Dusk/CD 1/01.mp3", "Ann/Dusk/CD 2/01.mp3", "Ben/Whole.m4b"], ["Dusk|CD 01 - 01.mp3", "Dusk|CD 02 - 01.mp3", "|Whole.m4b"]),
            (.audiobook, "Audio", ["Ann/Book 1/a.mp3", "Ben/Book 1/a.mp3"], ["Ann - Book 1|a.mp3", "Ben - Book 1|a.mp3"]),
            (.book, "Books", ["Ann/Dusk.epub"], ["|Dusk.epub"]),
        ]
        for (type, chosen, files, want) in cases {
            XCTAssertEqual(FolderPlan.places(files.map { $0.split(separator: "/").map(String.init) }, in: chosen, type: type).map { $0.group + "|" + $0.name }, want)
        }
        XCTAssertEqual(FolderPlan.places([["a", "1.cbz"]], in: "x", type: .comic, group: "Mine"), [.init(group: "Mine", name: "1.cbz")])
        XCTAssertTrue(FolderPlan.accepts("A.EPUB", .book)); XCTAssertFalse(FolderPlan.accepts("._A.epub", .book)); XCTAssertFalse(FolderPlan.accepts("readme.txt", .book)); XCTAssertFalse(FolderPlan.accepts("mp3", .audiobook))
    }

    func testFormatsCannotShapeAPath() { XCTAssertEqual(Downloads.safe("../../x"), "x"); XCTAssertEqual(Downloads.safe("//"), "bin") }

    @MainActor func testOwnPasswordFirst() async throws {
        nonisolated(unsafe) var sent: [URLRequest] = []; nonisolated(unsafe) var bodies: [String] = []
        let base = URL(string: "http://trove.test")!
        Stub.answer = { r in
            sent.append(r); bodies.append(String(decoding: Self.body(r), as: UTF8.self))
            if r.url!.path.hasSuffix("/me/password") { return (200, #"{"access_token":"mine","refresh_token":"r2","expires_in":900,"must_change_password":false}"#) }
            return (200, #"{"access_token":"given","refresh_token":"r","expires_in":900,"must_change_password":true}"#)
        }
        let net = Stub.session()
        let c = try await TroveClient.signIn(base, username: "ana", password: "given-to-her", session: net)
        let vault = MemoryVault(); let s = AppSession(vault: vault, home: temp())
        await s.start(); await s.signIn(base, c)
        // Not in yet, and the half-finished sign-in isn't kept.
        XCTAssertTrue(s.choosing); XCTAssertNil(s.client); XCTAssertNil(vault.read("server"))
        let mine = try await TroveClient.choosePassword(base, c, "her-own-words", session: net)
        XCTAssertEqual(sent.last!.httpMethod, "PUT"); XCTAssertEqual(bodies.last, #"{"new_password":"her-own-words"}"#)
        XCTAssertEqual(sent.last!.value(forHTTPHeaderField: "Authorization"), "Bearer given")
        XCTAssertFalse(mine.needsOwnPassword)
        s.stopChoosing(); XCTAssertFalse(s.choosing)
    }

    func testMyLibraries() async throws {
        let c = client(); nonisolated(unsafe) var sent: [URLRequest] = []; nonisolated(unsafe) var bodies: [String] = []
        Stub.answer = { r in
            sent.append(r); bodies.append(String(decoding: Self.body(r), as: UTF8.self))
            if r.url!.path.hasSuffix("/drive/connect") { return (200, #"{"url":"https://accounts.example/auth?x=1"}"#) }
            return (200, #"{"allowed":true,"used_bytes":5,"limit_bytes":null,"libraries":[{"id":3,"name":"Mine","media_type":"comic","icon":null,"shared":false,"item_count":2,"size_bytes":5,"scanning":false,"last_scan_at":null,"drive":{"folder_id":"f","folder_name":"Comics","watch":true,"last_sync_at":"2026-12-22T04:00:00.123456","last_error":null,"syncing":true}}]}"#)
        }
        let l = try await c.myLibraries().libraries[0]
        XCTAssertTrue(l.busy); XCTAssertNotNil(l.drive?.lastSyncAt)
        try await c.updateLibrary(3, shared: true)
        XCTAssertEqual(bodies.last, #"{"shared":true}"#)
        // Names go in headers, so anything but plain letters is escaped, line breaks included.
        let dir = temp(); try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let file = dir.appending(path: "Café & 1+1.cbz"); try Data("x".utf8).write(to: file)
        try await c.upload(file, to: 3, group: "A\nB: c") { _ in }
        XCTAssertEqual(sent.last!.value(forHTTPHeaderField: "X-Filename"), "Caf%C3%A9%20%26%201%2B1.cbz")
        XCTAssertEqual(sent.last!.value(forHTTPHeaderField: "X-Group"), "A%0AB%3A%20c")
        XCTAssertEqual(sent.last!.value(forHTTPHeaderField: "Authorization"), "Bearer old")
        // Connecting Drive: only the public half goes first, the secret with the code.
        let a = try await c.connectDrive()
        XCTAssertEqual(a.url.host, "accounts.example"); XCTAssertFalse(bodies.last!.contains(a.verifier))
        try await c.finishDrive(a, callback: URL(string: "trove://drive?code=abc")!)
        XCTAssertTrue(bodies.last!.contains(a.verifier) && bodies.last!.contains("abc"))
        do { try await c.finishDrive(a, callback: URL(string: "trove://drive?error=No")!); XCTFail() } catch { XCTAssertEqual(error.localizedDescription, "No") }
        XCTAssertFalse(DriveEntry.top[0].usable); XCTAssertTrue(DriveEntry(id: "f", name: "x").usable)
    }

    /// Widgets use the app's sign-in, keep their last answer for when the server's away, and drop it on signing out.
    @MainActor func testWidgets() async throws {
        let vault = MemoryVault(), cache = temp()
        try FileManager.default.createDirectory(at: cache, withIntermediateDirectories: true)
        let net = Stub.session()
        func load(_ limit: Int = 4) async -> WidgetFeed.Answer { await WidgetFeed.going.load(limit: limit, vault: vault, session: net, cache: cache) }
        var answer = await load(); XCTAssertEqual(answer, .signedOut)

        Stub.answer = { r in
            r.url!.path.hasSuffix("/dashboard/continue") ? (200, #"[{"id":7,"library_id":1,"media_type":"comic","title":"Chapter 3","series_id":2,"series_name":"Tidal City","authors":[],"narrators":[],"formats":["cbz"],"has_cover":true,"progress":{"status":"reading","percent":40}},{"id":8,"library_id":1,"media_type":"book","title":"Orbit","authors":["Mae"],"narrators":[],"formats":["epub"],"has_cover":false}]"#)
                : r.url!.path.hasSuffix("/cover") ? (200, "art") : (200, #"{"id":1,"username":"a","is_admin":false}"#)
        }
        let app = AppSession(vault: vault, home: temp())
        await app.signIn(base, .apiKey("k"))
        let both: [WidgetFeed.Book] = [.init(id: 7, title: "Tidal City", detail: "Chapter 3", percent: 40, cover: Data("art".utf8)), .init(id: 8, title: "Orbit", detail: "Mae")]
        answer = await load(); XCTAssertEqual(answer, .books(both))
        Stub.answer = { _ in (0, "") }
        answer = await load(1); XCTAssertEqual(answer, .books([both[0]]))
        app.signOut(removeDownloads: false)
        answer = await load(); XCTAssertEqual(answer, .signedOut)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: cache.path), [])

        XCTAssertEqual(WidgetFeed.opened(both[0].link), 7)
        XCTAssertNil(WidgetFeed.opened(URL(string: "trove://sso?code=7")!))
    }

    func testOlderServer() {
        XCTAssertTrue(TroveClient.unreadable(Data("\n<!doctype html><html>".utf8)).contains("update"))
        XCTAssertFalse(TroveClient.unreadable(Data("{\"a\": 1}".utf8)).contains("update"))
    }

    func testSSOChallengeMatchesVerifier() throws {
        let a = TroveClient.ssoAttempt(base)
        let ch = URLComponents(url: a.url, resolvingAgainstBaseURL: false)!.queryItems!.first { $0.name == "app_challenge" }!.value!
        XCTAssertEqual(ch.count, 43); XCTAssertEqual(a.verifier.count, 43); XCTAssertNotEqual(ch, a.verifier)
    }
}

final class RemoteTests: XCTestCase {
    func testTheTVOnlySpeaksUpWhenSomethingChanged() {
        var a = NowOnTV(); a.kind = .audio; a.playing = true; a.position = 100; a.rate = 2
        var b = a; b.position = 110
        XCTAssertFalse(TVHost.differs(a, b, after: 5))
        b.position = 140; XCTAssertTrue(TVHost.differs(a, b, after: 5))
        b.position = 110; b.playing = false; XCTAssertTrue(TVHost.differs(a, b, after: 5))
    }
    func testAnOldServerIsAskedRarely() {
        XCTAssertEqual(TVHost.pause(TroveError.http(405, "")), 60)
        XCTAssertEqual(TVHost.pause(TroveError.http(200, "")), 60)
        XCTAssertEqual(TVHost.pause(TroveError.offline("")), 5)
        // The TV hasn't said what's on yet.
        XCTAssertEqual(TVHost.pause(TroveError.http(404, ""), soon: 1), 1)
    }
    func testCodes() throws {
        XCTAssertEqual(TroveClient.tidyCode(" ab2-cd3x"), "AB2CD3")
        let code = try TroveJSON.decoder.decode(TVCode.self, from: Data(#"{"code":"ABC-D23","secret":"s","expires_in":600}"#.utf8))
        XCTAssertEqual(TroveClient.approvalPage(URL(string: "http://trove.lan:11881/books")!, code).absoluteString, "http://trove.lan:11881/books/tv?code=ABCD23")
    }
    @MainActor func testATVThatHasGoneIsLetGo() throws {
        let tv = TVRemote()
        let here = try TroveJSON.decoder.decode(TroveClient.Screens.self, from: Data(#"{"version":2,"screens":[{"id":"aaaaaaaa","name":"Den","now":{"kind":"song","title":"T","subtitle":"","chapter":"","item_id":null,"album_id":4,"cover":"c","playing":true,"position":5,"duration":9,"rate":1,"page":null,"pages":null}}]}"#.utf8))
        tv.took(here); tv.pick("bbbbbbbb"); XCTAssertNil(tv.picked)
        // From before 1.9, with a song on: it is still found, and can be stopped.
        tv.pick("aaaaaaaa"); XCTAssertEqual(tv.screen?.now.kind, .audio)
        XCTAssertEqual(tv.position(tv.screen!, at: Date().addingTimeInterval(60)), 9)
        tv.took(try TroveJSON.decoder.decode(TroveClient.Screens.self, from: Data(#"{"version":3,"screens":[]}"#.utf8)))
        XCTAssertNil(tv.picked)
    }

    func testABooksTitleComesFirstAndAComicsNumberDoes() throws {
        func lines(_ media: String, _ title: String, _ kind: String, official: String? = nil) throws -> [String?] {
            let o = official.map { "\"\($0)\"" } ?? "null"
            let e = try TroveJSON.decoder.decode(SeriesEntry.self, from: Data(#"{"id":1,"media_type":"\#(media)","title":"\#(title)","official_title":\#(o),"kind":"\#(kind)","number":6,"side":false,"read":false,"streamed":false,"has_cover":false,"formats":[],"progress":null}"#.utf8))
            return [e.heading, e.subheading]
        }
        XCTAssertEqual(try lines("book", "Her Fated Mates", "volume"), ["Her Fated Mates", "Book 6"])
        XCTAssertEqual(try lines("audiobook", "Her Fated Mates", "volume"), ["Her Fated Mates", "Book 6"])
        XCTAssertEqual(try lines("book", "Book 6", "volume"), ["Book 6", nil])
        XCTAssertEqual(try lines("comic", "c006", "chapter", official: "The Return"), ["Chapter 6", "The Return"])
    }
}

final class ReadingLogTests: XCTestCase {
    func testABookFromTheServer() throws {
        let b = try TroveJSON.decoder.decode(LogBook.self, from: Data(#"{"id":9,"item_id":null,"format":"paper","title":"The Glass Orchard","authors":["Ana Petrov"],"series_name":null,"series_index":null,"genres":[],"isbn13":null,"published_year":2019,"page_count":312,"duration_seconds":null,"cover":"/log/9/cover","status":"rereading","percent":12.5,"page":39,"rating":3.75,"review":null,"notes":null,"moods":["sad"],"pace":"slow","driven":null,"traits":{"development":"yes"},"warnings":{"Panic attacks/disorders":"minor"},"next":false,"started_on":"2026-02-20","finished_on":null,"added_at":"2026-02-20T10:00:00","reads":[{"id":1,"started_on":"2026-02-20","ended_on":null,"outcome":"reading"}],"journal":[{"id":2,"at":"2026-02-21T09:00:00Z","percent":12.5,"page":39,"note":"Hm"}],"in_library":[]}"#.utf8))
        XCTAssertEqual(b.id, 9); XCTAssertEqual(b.state, .rereading); XCTAssertTrue(b.going)
        XCTAssertEqual(b.warnings["Panic attacks/disorders"], "minor")
        XCTAssertEqual(b.reads?.first?.label, "Reading now")
        let now = b.with(["moods": .array([.string("sad"), .string("tense")]), "pace": .null, "warnings": .object([:]), "rating": .double(4.25)])
        XCTAssertEqual(now.moods, ["sad", "tense"]); XCTAssertNil(now.pace); XCTAssertTrue(now.warnings.isEmpty); XCTAssertEqual(now.rating, 4.25)
        XCTAssertEqual(now.traits, b.traits)
    }
    func testADayStaysThatDay() {
        XCTAssertEqual(LogDay.date("2026-05-04").map(LogDay.text), "2026-05-04")
        XCTAssertNil(LogDay.date("soon"))
    }
    func testCoversFromTheServerAndFromElsewhere() {
        let c = TroveClient(baseURL: URL(string: "http://trove.lan:11881")!, credential: .apiKey("k"))
        XCTAssertEqual(c.logCover("/log/9/cover", width: 200)?.absoluteString, "http://trove.lan:11881/api/v1/log/9/cover?w=200")
        XCTAssertEqual(c.logCover("https://covers.example/a.jpg")?.host, "covers.example")
        XCTAssertNil(c.logCover(nil))
    }
}
