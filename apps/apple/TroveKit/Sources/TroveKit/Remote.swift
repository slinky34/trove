import Foundation
import Observation

/// What a TV has on, as the server passes it to the phones and computers of the same account.
public struct NowOnTV: Codable, Sendable, Equatable {
    public enum Kind: String, Codable, Sendable {
        case none, audio, comic
        /// A TV with Trove from before 1.9 can still say it plays a song.
        public init(from decoder: Decoder) throws { self = Kind(rawValue: try decoder.singleValueContainer().decode(String.self)) ?? .audio }
    }
    public var kind = Kind.none
    public var title = ""
    public var subtitle = ""
    public var chapter = ""
    public var itemId: Int?
    public var cover: String?
    public var playing = false
    public var position = 0.0
    public var duration = 0.0
    public var rate = 1.0
    public var page: Int?
    public var pages: Int?
    public init() {}
}

public struct TVScreen: Decodable, Sendable, Identifiable, Equatable {
    public let id: String
    public let name: String
    public var now: NowOnTV
}

public struct RemoteCommand: Sendable {
    public enum Action: String, Codable, Sendable { case open, toggle, play, pause, seek, skip, next, previous, rate, close }
    public var action: Action
    public var value: Double?
    public var itemId: Int?
    public init(_ action: Action, value: Double? = nil, item: Int? = nil) {
        self.action = action; self.value = value; itemId = item
    }
}

/// A command as the TV gets it.
struct ReceivedCommand: Decodable, Sendable {
    let id: Int
    let `do`: String
    let value: Double?
    let itemId: Int?
}

/// A code shown on a TV, waiting for someone signed in elsewhere to approve it.
public struct TVCode: Decodable, Sendable, Equatable {
    public let code: String
    public let expiresIn: Int
    let secret: String
}

extension TroveClient {
    private struct Named: Codable { let name: String }
    private struct Secret: Encodable { let secret: String }
    private struct Allow: Encodable { let allow: Bool }
    private struct Here: Encodable { let name: String; let now: NowOnTV }
    private struct Commands: Decodable { let commands: [ReceivedCommand] }
    private struct Send: Encodable { let `do`: String; let value: Double?; let itemId: Int? }
    struct Screens: Decodable { let version: Int; let screens: [TVScreen] }

    // MARK: Signing in a TV

    public static func newCode(_ base: URL, name: String, session: URLSession = makeSession()) async throws -> TVCode {
        try await send(session, post(url(base, "/auth/code"), Named(name: name)))
    }
    /// The sign-in, once it's been approved; nil while it hasn't.
    public static func claim(_ base: URL, _ code: TVCode, session: URLSession = makeSession()) async throws -> Credential? {
        let data = try await raw(session, post(url(base, "/auth/code/claim"), Secret(secret: code.secret)))
        if data.isEmpty { return nil }
        let pair = try TroveJSON.decoder.decode(TokenPair.self, from: data)
        return .tokens(pair, expires: Date().addingTimeInterval(TimeInterval(pair.expiresIn)))
    }
    /// The page to approve it on, with the code filled in.
    public static func approvalPage(_ base: URL, _ code: TVCode? = nil) -> URL {
        let page = base.appending(path: "tv")
        return code.map { page.appending(queryItems: [.init(name: "code", value: $0.code.replacingOccurrences(of: "-", with: ""))]) } ?? page
    }
    /// Six letters and digits, however they were typed.
    public static func tidyCode(_ typed: String) -> String { String(typed.uppercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }.prefix(6)) }
    public func waitingTV(_ code: String) async throws -> String { (try await get("/auth/code/\(Self.tidyCode(code))") as Named).name }
    public func approveTV(_ code: String, _ allow: Bool) async throws { try await callVoid("POST", "/auth/code/\(Self.tidyCode(code))", Allow(allow: allow)) }

    // MARK: Remote

    func onTV(_ id: String, name: String, _ now: NowOnTV) async throws { try await callVoid("PUT", "/remote/screens/\(id)", Here(name: name, now: now)) }
    func leaveTV(_ id: String) async throws { try await callVoid("DELETE", "/remote/screens/\(id)") }
    func commands(_ id: String, after: Int) async throws -> [ReceivedCommand] {
        (try await get("/remote/screens/\(id)/commands", ["after": "\(after)", "wait": "20"]) as Commands).commands
    }
    func screens(since: Int, wait: Int) async throws -> Screens { try await get("/remote/screens", ["since": "\(since)", "wait": "\(wait)"]) }
    func command(_ screen: String, _ c: RemoteCommand) async throws {
        try await callVoid("POST", "/remote/screens/\(screen)/commands", Send(do: c.action.rawValue, value: c.value, itemId: c.itemId))
    }
}

/// On the TV: says what's on, and does what the remotes ask.
@MainActor
public final class TVHost {
    /// A comic that's open. Turning pages is the screen's own business.
    public struct Comic {
        let now: () -> NowOnTV
        let turn: (Int) -> Void
        let close: () -> Void
        public init(now: @escaping () -> NowOnTV, turn: @escaping (Int) -> Void, close: @escaping () -> Void) { self.now = now; self.turn = turn; self.close = close }
    }
    public var comic: Comic?
    /// Shows something that was picked on a remote.
    public var open: ((Item, Double?) -> Void)?
    public var showPlayer: (() -> Void)?

    private let id: String
    private let name: String
    private weak var session: AppSession?
    private var work: [Task<Void, Never>] = []
    private var done = 0

    public init(name: String) {
        self.name = name
        let key = "remote.screen"
        id = UserDefaults.standard.string(forKey: key) ?? UUID().uuidString
        UserDefaults.standard.set(id, forKey: key)
    }

    public func start(_ session: AppSession) {
        guard work.isEmpty else { return }
        self.session = session
        work = [Task { [weak self] in await self?.tell() }, Task { [weak self] in await self?.listen() }]
    }
    /// `leaving`: tells the remotes at once, rather than letting them find out.
    public func stop(leaving: Bool = false) {
        if leaving, !work.isEmpty, let client = session?.client { Task { [id] in try? await client.leaveTV(id) } }
        work.forEach { $0.cancel() }; work = []
    }

    private func now() -> NowOnTV {
        if let comic { return comic.now() }
        guard let session else { return NowOnTV() }
        var n = NowOnTV()
        if let i = session.player.item {
            let p = session.player
            n.kind = .audio; n.title = i.title; n.subtitle = i.byline; n.chapter = p.chapter?.title ?? ""; n.itemId = i.id
            n.playing = p.playing; n.position = p.position; n.duration = p.duration; n.rate = Double(p.rate)
        }
        return n
    }

    /// Whether the remotes would show something wrong if they weren't told.
    nonisolated static func differs(_ a: NowOnTV, _ b: NowOnTV, after seconds: Double) -> Bool {
        var a = a
        if a.playing { a.position += seconds * a.rate }
        let jumped = abs(a.position - b.position) > 2.5
        a.position = b.position
        return jumped || a != b
    }

    private func tell() async {
        var last: (now: NowOnTV, at: Date)?
        while !Task.isCancelled {
            let n = now(), gap = last.map { Date().timeIntervalSince($0.at) } ?? .infinity
            if gap > 20 || last.map({ Self.differs($0.now, n, after: gap) }) ?? true, let client = session?.client {
                do { try await client.onTV(id, name: name, n); last = (n, Date()) } catch {
                    last = nil
                    try? await Task.sleep(for: .seconds(Self.pause(error)))
                }
            }
            try? await Task.sleep(for: .milliseconds(500))
        }
    }

    private func listen() async {
        while !Task.isCancelled {
            guard let client = session?.client else { return }
            do {
                for c in try await client.commands(id, after: done) where c.id > done && !Task.isCancelled { done = c.id; await run(c) }
            } catch { try? await Task.sleep(for: .seconds(Self.pause(error, soon: 1))) }
        }
    }
    /// A server from before remotes has nothing here, so it's asked rarely.
    nonisolated static func pause(_ error: Error, soon: Double = 5) -> Double {
        if case TroveError.http(let code, _) = error, code < 500, code != 404 || soon > 1 { return 60 }
        return error is CancellationError ? 0 : soon
    }

    func run(_ c: ReceivedCommand) async {
        guard let session else { return }
        let book = session.player
        switch RemoteCommand.Action(rawValue: c.do) {
        case .open:
            guard let id = c.itemId, let item = try? await session.client?.item(id) else { return }
            open?(item, c.value)
        case .toggle: if comic == nil { book.toggle() }
        case .play: if comic == nil { book.resume() }
        case .pause: book.pause()
        case .seek: if let v = c.value { book.seek(v) }
        case .skip: if let v = c.value { book.skip(v) }
        case .next: if let comic { comic.turn(1) } else { book.nextChapter() }
        case .previous: if let comic { comic.turn(-1) } else { book.previousChapter() }
        case .rate: if let v = c.value, (0.5...3).contains(v) { book.rate = Float(v) }
        case .close: if let comic { comic.close() } else { book.close() }
        case nil: break
        }
    }
}

/// On a phone or computer: the TVs that are on, and the one this device is the remote for.
@MainActor @Observable
public final class TVRemote {
    public private(set) var screens: [TVScreen] = []
    /// While one is picked, what you play goes there.
    public private(set) var picked: String?
    public private(set) var problem: String?
    /// When `screens` was true, to show the time running on.
    private var heard = Date()
    @ObservationIgnored private var version = 0
    @ObservationIgnored private var work: Task<Void, Never>?
    @ObservationIgnored weak var session: AppSession?

    public init() {}

    public var screen: TVScreen? { screens.first { $0.id == picked } }
    public func position(_ s: TVScreen, at date: Date = Date()) -> Double {
        guard s.now.playing else { return s.now.position }
        let at = s.now.position + max(0, date.timeIntervalSince(heard)) * s.now.rate
        return s.now.duration > 0 ? min(at, s.now.duration) : at
    }

    /// Looks for TVs while the app is in front.
    public func start() {
        guard work == nil, session?.client != nil else { return }
        work = Task { [weak self] in
            while !Task.isCancelled {
                guard let self, let client = self.session?.client else { return }
                do {
                    let s = try await client.screens(since: self.version, wait: self.version == 0 ? 0 : 20)
                    if Task.isCancelled { return }
                    self.took(s)
                } catch {
                    if Task.isCancelled { return }
                    // The picked TV stays through a dropped connection; the list says so when it's back.
                    self.version = 0
                    try? await Task.sleep(for: .seconds(TVHost.pause(error)))
                }
            }
        }
    }
    public func stop() { work?.cancel(); work = nil; version = 0 }
    func forget() { stop(); screens = []; picked = nil; problem = nil }

    func took(_ s: TroveClient.Screens) {
        version = s.version; screens = s.screens; heard = Date()
        if let picked, !screens.contains(where: { $0.id == picked }) { self.picked = nil; problem = nil }
    }

    /// Makes this device the TV's remote. What's playing here carries on there.
    public func pick(_ id: String?) {
        problem = nil
        guard let id, screens.contains(where: { $0.id == id }) else { picked = nil; return }
        picked = id
        guard let session else { return }
        if let item = session.player.item, session.player.playing {
            let at = session.player.position
            session.player.pause()
            Task { if await send(.init(.open, value: at, item: item.id)) { session.player.close() } }
        }
    }

    @discardableResult public func send(_ c: RemoteCommand, to id: String? = nil) async -> Bool {
        guard let client = session?.client, let id = id ?? picked else { return false }
        do { try await client.command(id, c); problem = nil; return true } catch { problem = error.localizedDescription; return false }
    }
    public func tap(_ c: RemoteCommand) { Task { await send(c) } }

    /// Sends it to the picked TV, and says whether there is one.
    func divert(_ item: Item, at start: Double?) -> Bool {
        guard picked != nil else { return false }
        tap(.init(.open, value: start, item: item.id))
        return true
    }
}
