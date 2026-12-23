import XCTest
@testable import TroveKit

final class MusicTests: XCTestCase {
    static func song(_ id: Int, fmt: String = "mp3", lossless: Bool = false, duration: Double = 200) -> Song {
        Song(id: id, title: "Song \(id)", artist: "A", artistId: 1, album: "B", albumId: 1, disc: 1, duration: duration, fmt: fmt, lossless: lossless, loved: false)
    }
    private func ids(_ q: SongQueue) -> [Int] { q.list.map(\.song.id) }

    func testQueue() {
        var q = SongQueue([1, 2, 3, 4].map { Self.song($0) }, at: 1)
        XCTAssertEqual(q.current?.song.id, 2)
        q.setShuffle(true) { $0.reversed() }
        XCTAssertEqual(ids(q), [2, 4, 3, 1]); XCTAssertEqual(q.index, 0)
        q.add([Self.song(9)], soon: true)
        XCTAssertEqual(ids(q), [2, 9, 4, 3, 1])
        q.setShuffle(false)
        XCTAssertEqual(ids(q), [1, 2, 9, 3, 4]); XCTAssertEqual(q.current?.song.id, 2)
        q.add([Self.song(2), Self.song(8)], soon: false)
        XCTAssertEqual(ids(q), [1, 2, 9, 3, 4, 2, 8]); XCTAssertEqual(Set(q.list.map(\.key)).count, 7)
        q.remove(q.list[0].key); XCTAssertEqual(q.current?.song.id, 2)
        q.remove(q.current!.key); XCTAssertEqual(ids(q), [2, 9, 3, 4, 2, 8])
        XCTAssertEqual(SongQueue([1, 2].map { Self.song($0) }, at: 9).index, 1)
        XCTAssertEqual(SongQueue([], at: 0).current, nil)
    }
    func testCarStretches() {
        let parts = CarStretch.split(from: 100, count: 5003, into: 12)
        XCTAssertEqual(parts.count, 12); XCTAssertEqual(parts.map(\.count).reduce(0, +), 5003)
        XCTAssertEqual(parts.first!.from, 100)
        for (a, b) in zip(parts, parts.dropFirst()) { XCTAssertEqual(a.from + a.count, b.from) }
        XCTAssertLessThanOrEqual(parts.map(\.count).max()! - parts.map(\.count).min()!, 1)
        XCTAssertEqual(CarStretch.split(from: 0, count: 3, into: 12).map(\.count), [1, 1, 1])
    }
    func testWhatFollows() {
        var q = SongQueue([1, 2].map { Self.song($0) })
        XCTAssertEqual(q.following(.off, onItsOwn: true), 1)
        XCTAssertEqual(q.following(.one, onItsOwn: true), 0); XCTAssertEqual(q.following(.one, onItsOwn: false), 1)
        q.index = 1
        XCTAssertNil(q.following(.off, onItsOwn: true)); XCTAssertEqual(q.following(.all, onItsOwn: true), 0)
        XCTAssertNil(SongQueue().following(.all, onItsOwn: false))
    }
    func testLongQueueIsTrimmed() {
        var q = SongQueue((1...5000).map { Self.song($0) }, at: 4990)
        XCTAssertEqual(q.trimmed().list.count, 1000); XCTAssertEqual(q.trimmed().current?.song.id, 4991)
        q.index = 10; XCTAssertEqual(q.trimmed().current?.song.id, 11)
    }
    func testQualityAndConversion() {
        var s = Self.song(1, fmt: "flac", lossless: true); s.bitDepth = 24; s.sampleRate = 96000
        XCTAssertEqual(s.quality, "FLAC 24-bit / 96 kHz"); XCTAssertNil(s.converted)
        s.sampleRate = 44100; s.bitDepth = 16; XCTAssertEqual(s.quality, "FLAC 16-bit / 44.1 kHz")
        var m = Self.song(1); m.bitrate = 320000; XCTAssertEqual(m.quality, "MP3 320 kbps")
        XCTAssertEqual(Self.song(1, fmt: "opus").converted, "mp3"); XCTAssertEqual(Self.song(1, fmt: "wma", lossless: true).converted, "flac")
    }
    @MainActor func testWhatCountsAsAPlay() {
        XCTAssertTrue(SongPlayer.counts(100, of: 200)); XCTAssertFalse(SongPlayer.counts(90, of: 200))
        XCTAssertTrue(SongPlayer.counts(240, of: 3000)); XCTAssertFalse(SongPlayer.counts(0, of: 1))
    }
    func testPlaysWaitWhileOffline() async {
        let file = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString), kit = TroveKitTests(), c = kit.client()
        let box = HeardSongs(file: file)
        await box.add(SongPlay(5, at: Date(timeIntervalSince1970: 0), seconds: 101.7))
        Stub.answer = { _ in (0, "") }
        await box.send(with: c)
        let again = HeardSongs(file: file)
        var n = await again.count; XCTAssertEqual(n, 1)
        Stub.answer = { _ in (200, #"{"saved":1}"#) }
        await again.send(with: c)
        n = await again.count; XCTAssertEqual(n, 0)
        XCTAssertEqual(String(decoding: TroveKitTests.body(Stub.seen.last!), as: UTF8.self).contains(#""played_at":"1970-01-01T00:00:00Z""#), true)
        let other = HeardSongs(file: file); n = await other.count; XCTAssertEqual(n, 0)
    }
    func testOlderServerHasNoMusic() async throws {
        let c = TroveKitTests().client()
        Stub.answer = { _ in (200, #"[{"id":1,"name":"Books","media_type":"book","enabled":true}]"#) }
        var has = try await c.hasMusic(); XCTAssertFalse(has)
        Stub.answer = { _ in (200, #"[{"id":2,"name":"Songs","media_type":"music","enabled":true}]"#) }
        has = try await c.hasMusic(); XCTAssertTrue(has)
    }
    func testASoonToExpireSignInIsRenewedForASong() async throws {
        let c = TroveKitTests().client(600)
        Stub.answer = { _ in (200, #"{"access_token":"new","refresh_token":"r2","expires_in":3600}"#) }
        let now = try await c.accessToken(); XCTAssertEqual(now, "old")
        let url = try await c.songURL(Self.song(3, fmt: "ogg"))
        XCTAssertTrue(url.query!.contains("access_token=new") && url.query!.contains("as=mp3"))
    }

    @MainActor func testMusicIsKeptOnceAndGoesWhenNothingHoldsIt() async throws {
        let root = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString), c = TroveKitTests().client()
        Stub.answer = { r in r.url!.path.contains("/tracks/3/") ? (410, #"{"detail":"Gone"}"#) : (200, "sound") }
        let one = Self.song(1), two = Self.song(2, fmt: "opus"), lost = Self.song(3)
        let m = KeptMusic(root: root)
        m.keep(KeptMusic.Group(loved: [one, two, lost]), client: c); m.keep(one, client: c)
        for _ in 0..<300 where m.busy { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertEqual(m.here.map(\.id), [1, 2]); XCTAssertNotNil(m.failed[3]); XCTAssertEqual(m.total, 10)
        XCTAssertEqual(m.file(2)?.lastPathComponent, "2.mp3")
        XCTAssertTrue(Stub.seen.contains { $0.url!.query?.contains("as=mp3") == true && $0.value(forHTTPHeaderField: "Authorization") == "Bearer old" })
        // Still there after the app was closed, and taken out of the favourites elsewhere since.
        let again = KeptMusic(root: root); XCTAssertEqual(again.files.count, 2); XCTAssertEqual(again.groups.count, 2)
        again.update(KeptMusic.Group(loved: [two])); XCTAssertEqual(again.done(again.group(KeptMusic.loved)!), 1); XCTAssertNotNil(again.file(1))
        again.remove(song: 1); XCTAssertNil(again.file(1)); XCTAssertNil(again.group(KeptMusic.singles)); XCTAssertNotNil(again.file(2))
        again.removeAll(); XCTAssertTrue(again.files.isEmpty); XCTAssertTrue(KeptMusic(root: root).groups.isEmpty)
        XCTAssertFalse(try FileManager.default.contentsOfDirectory(atPath: root.path).contains("2.mp3"))
    }
    @MainActor func testADroppedConnectionStopsAndGoesOnLater() async throws {
        let root = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString), c = TroveKitTests().client()
        Stub.answer = { _ in (0, "") }
        let m = KeptMusic(root: root); m.keep(Self.song(1), client: c)
        for _ in 0..<300 where m.stopped == nil { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertNotNil(m.stopped); XCTAssertTrue(m.failed.isEmpty); XCTAssertFalse(m.busy)
        Stub.answer = { _ in (200, "sound") }; m.carryOn(c)
        for _ in 0..<300 where m.busy { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertNotNil(m.file(1))
    }
    func testServerVersions() {
        for v in ["0.40.3", "0.9", "0.40.99"] { XCTAssertTrue(TroveClient.older(v), v) }
        for v in ["0.41.0", "0.41", "v0.41.2", "1.0"] { XCTAssertFalse(TroveClient.older(v), v) }
    }
    func testHomeStyleKeepsTheOtherChoices() async throws {
        let c = TroveKitTests().client()
        Stub.answer = { _ in (200, #"{"home_style":"dashboard","widgets":[{"library_id":4}]}"#) }
        let on = try await c.bookshelf(); XCTAssertEqual(on, false)
        try await c.setBookshelf(true)
        let sent = String(decoding: TroveKitTests.body(Stub.seen.last!), as: UTF8.self)
        XCTAssertTrue(sent.contains("bookshelf") && sent.contains("library_id")); XCTAssertEqual(Stub.seen.last?.httpMethod, "PUT")
    }

    /// Against the throwaway server in apps/testserver, silently: every kind of file plays, and one follows another.
    @MainActor func testPlaysForReal() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let at = env["TROVE_TEST_SERVER"], let base = TroveClient.parseAddress(at), base.host == "127.0.0.1" else { throw XCTSkip("needs the test server") }
        let c = TroveClient(baseURL: base, credential: try await TroveClient.signIn(base, username: env["TROVE_TEST_USER"]!, password: env["TROVE_TEST_PASSWORD"]!))
        let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        let home = try await c.musicHome(); XCTAssertGreaterThan(home.count.songs, 0)
        for a in home.added { _ = try await c.album(a.id); _ = try await c.artist(a.artistId) }
        let all = try await c.songs(limit: 500).tracks
        let p = SongPlayer(); p.mute(); p.attach(client: c, folder: folder)
        func until(_ what: String, _ s: Double = 12, _ ok: () -> Bool) async { let end = Date() + s; while !ok(), Date() < end { try? await Task.sleep(for: .milliseconds(50)) }; XCTAssertTrue(ok(), "\(what): \(p.song?.title ?? "-") \(p.song?.fmt ?? "") at \(p.position), \(p.error ?? "no error")") }
        var kinds = Set<String>()
        for s in all where kinds.insert(s.fmt).inserted {
            p.play([s]); await until("plays \(s.fmt)") { p.position > 0.6 }
            p.seek(max(0, s.duration - 4)); await until("seeks in \(s.fmt)") { p.position > s.duration - 3.8 }
        }
        print("played", kinds.sorted())
        let album = try await c.album(home.added.first { $0.title.lowercased().contains("gap") }?.id ?? all[0].albumId).tracks!
        p.play(album); let first = album[0]
        await until("starts") { p.position > 0.3 }
        p.seek(first.duration - 2); await until("near the end") { p.position > first.duration - 1.8 }
        var gap = 0.0, last = Date()
        await until("goes on by itself") { let on = p.song?.id == album[1].id && p.position > 0.05; if !on, p.song?.id == first.id { last = Date() }; if on { gap = Date().timeIntervalSince(last) }; return on }
        print("next song heard within", gap, "s")
        p.setShuffle(true); p.setRepeat(.all); XCTAssertEqual(p.song?.id, album[1].id); XCTAssertTrue(p.playing)
        p.pause(); let place = p.position
        let again = SongPlayer(); again.attach(client: c, folder: folder)
        XCTAssertEqual(again.song?.id, album[1].id); XCTAssertEqual(again.position, place, accuracy: 0.6); XCTAssertEqual(again.mode, .all); XCTAssertFalse(again.playing)
        // A refused address is replaced without losing the place.
        p.close(); XCTAssertNil(p.song)
        p.detach(forget: true); XCTAssertFalse(FileManager.default.fileExists(atPath: folder.appending(path: "music.json").path))
    }
}
