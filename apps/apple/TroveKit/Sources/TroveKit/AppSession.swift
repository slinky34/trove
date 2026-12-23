import Foundation
import Observation

/// The signed-in server and everything that hangs off it.
@MainActor @Observable
public final class AppSession {
    public enum Phase: Equatable { case starting, signedOut, ready }
    private struct Saved: Codable { var base: URL; var credential: Credential }

    public private(set) var phase: Phase = .starting
    public private(set) var client: TroveClient?
    public private(set) var user: User?
    /// May make libraries of their own: the admin can turn that off.
    public var ownLibraries: Bool { user?.ownLibraries != false }
    public private(set) var offline = false
    public private(set) var notice: String?
    public private(set) var downloads: Downloads
    /// The server's version, once it has said.
    public private(set) var version: String?
    /// Home as shelves, or as the book you're reading and tabs of covers. The website uses the same choice.
    public private(set) var bookshelf = false
    public let player = AudioPlayer()
    /// The TVs this device can be the remote for.
    public let tv = TVRemote()
    public private(set) var outbox: ProgressOutbox

    /// Signed in with a password an admin set: nothing opens until they choose their own.
    public private(set) var choosing = false
    private var waiting: (base: URL, credential: Credential)?

    @ObservationIgnored private var retry: Task<Void, Never>?
    private let vault: Vault
    private let home: URL
    private nonisolated static let key = "server"

    public init(vault: Vault = KeychainVault(), home: URL? = nil) {
        self.vault = vault
        #if os(tvOS)
        // Apple TV only gives apps purgeable storage.
        let base = FileManager.SearchPathDirectory.cachesDirectory
        #else
        let base = FileManager.SearchPathDirectory.applicationSupportDirectory
        #endif
        self.home = home ?? FileManager.default.urls(for: base, in: .userDomainMask)[0].appending(path: "Trove", directoryHint: .isDirectory)
        downloads = Downloads(root: self.home.appending(path: "none"))
        outbox = ProgressOutbox(file: self.home.appending(path: "none.json"))
        tv.session = self
        player.divert = { [weak tv] item, at in tv?.divert(item, at: at) ?? false }
    }

    public func start() async {
        guard phase == .starting else { return }
        if let (base, credential) = Self.saved(in: vault) {
            open(base, credential)
            await refresh()
        } else { phase = .signedOut }
    }

    public func signIn(_ base: URL, _ credential: Credential) async {
        if credential.needsOwnPassword { waiting = (base, credential); choosing = true; notice = nil; return }
        store(base, credential)
        notice = nil
        open(base, credential)
        // On its own: the screen that asked goes away now, and would take this with it.
        await Task { await refresh() }.value
    }

    public func choosePassword(_ password: String, session: URLSession = TroveClient.makeSession()) async throws {
        guard let w = waiting else { return }
        let mine = try await TroveClient.choosePassword(w.base, w.credential, password, session: session)
        stopChoosing()
        await signIn(w.base, mine)
    }
    public func stopChoosing() { waiting = nil; choosing = false }

    nonisolated static func saved(in vault: Vault) -> (URL, Credential)? {
        vault.read(key).flatMap { try? JSONDecoder().decode(Saved.self, from: $0) }.map { ($0.base, $0.credential) }
    }

    private func store(_ base: URL, _ credential: Credential?) {
        vault.write(credential.flatMap { try? JSONEncoder().encode(Saved(base: base, credential: $0)) }, Self.key)
    }

    private func open(_ base: URL, _ credential: Credential) {
        // Each server keeps its own downloads and waiting progress: item numbers mean nothing elsewhere.
        let folder = home.appending(path: Self.folderName(base), directoryHint: .isDirectory)
        downloads = Downloads(root: folder.appending(path: "Downloads", directoryHint: .isDirectory))
        Self.clearMusic(folder)
        outbox = ProgressOutbox(file: folder.appending(path: "progress.json")) { [weak downloads] id, place in downloads?.keep(id, place) }
        let c = TroveClient(baseURL: base, credential: credential) { [weak self] fresh in
            Task { @MainActor in
                guard let self, self.client?.baseURL == base else { return }
                if let fresh { self.store(base, fresh) } else { self.expire() }
            }
        }
        client = c
        player.attach(client: c, outbox: outbox, downloads: downloads)
        bookshelf = UserDefaults.standard.string(forKey: "bookshelf") == Self.serverKey(base)
        phase = .ready
    }

    /// Music left Trove in 1.9. Songs that were downloaded are copies of the server's, and nothing could play or remove them here.
    nonisolated static func clearMusic(_ folder: URL) {
        for name in ["Music", "music.json", "plays.json"] { try? FileManager.default.removeItem(at: folder.appending(path: name)) }
    }

    /// A file-name-safe name for a server.
    public nonisolated static func serverKey(_ base: URL?) -> String { base.map(folderName) ?? "none" }

    nonisolated static func folderName(_ base: URL) -> String {
        String(base.absoluteString.map { $0.isASCII && ($0.isLetter || $0.isNumber) ? $0 : "_" })
    }

    /// Checks the server is there, and sends anything saved while it wasn't.
    public func refresh() async {
        guard let client else { return }
        do {
            user = try await client.me()
            offline = false
            downloads.carryOn(client)
            await outbox.flush(with: client)
            if let v = try? await client.version(), client === self.client { version = v }
            if let on = try? await client.bookshelf(), client === self.client { keep(bookshelf: on) }
        } catch TroveError.signedOut { expire() } catch let e as TroveError {
            if case .http(401, _) = e { expire() } else { offline = true; tryAgainSoon() }
        } catch {}
    }

    /// The server coming back is noticed without anyone asking.
    private func tryAgainSoon() {
        retry?.cancel()
        retry = Task { [weak self] in
            try? await Task.sleep(for: .seconds(20))
            if !Task.isCancelled, let self, self.offline { await self.refresh() }
        }
    }

    private func keep(bookshelf on: Bool) { bookshelf = on; UserDefaults.standard.set(on ? Self.serverKey(client?.baseURL) : nil, forKey: "bookshelf") }
    public func choose(bookshelf on: Bool) {
        guard let client else { return }
        let was = bookshelf
        keep(bookshelf: on)
        Task { do { try await client.setBookshelf(on) } catch TroveError.http { keep(bookshelf: was) } catch {} }
    }

    private func expire() {
        notice = "Your sign-in has expired. Sign in again to carry on; your downloads are still here."
        leave()
    }

    public func signOut(removeDownloads: Bool) {
        if removeDownloads { downloads.removeAll() }
        notice = nil
        leave()
    }

    private func leave() {
        retry?.cancel(); offline = false
        if let base = client?.baseURL { store(base, nil) }
        downloads.pause()
        version = nil
        player.attach(client: nil, outbox: nil, downloads: nil)
        tv.forget()
        client = nil; user = nil; phase = .signedOut
    }
}
