import Foundation

/// Saves your place. When the server can't be reached the newest place per item waits on
/// disk and is sent later, unless you've since read further on somewhere else.
public actor ProgressOutbox {
    public struct Entry: Codable, Sendable, Equatable {
        public var update: ProgressUpdate
        public var at: Date
    }
    private var pending: [Int: Entry]
    private let file: URL
    private var sending = false
    /// Told each time a place is saved or worked out, so a download can keep up with it.
    public typealias Noted = @MainActor @Sendable (Int, @Sendable (ReadProgress) -> ReadProgress) -> Void
    private let noted: Noted?

    public init(file: URL, noted: Noted? = nil) {
        self.file = file; self.noted = noted
        pending = (try? JSONDecoder().decode([Int: Entry].self, from: Data(contentsOf: file))) ?? [:]
    }

    public func waiting(_ id: Int) -> Entry? { pending[id] }
    public var count: Int { pending.count }

    public func save(_ id: Int, _ update: ProgressUpdate, with client: TroveClient, at: Date = Date()) async {
        await keep(id, update, at: at)
        await post(id, with: client)
    }
    /// The two halves of `save`, for a reader that saves often: written down at once, sent in turn.
    public func keep(_ id: Int, _ update: ProgressUpdate, at: Date) async {
        if let now = pending[id], now.at > at { return }
        pending[id] = Entry(update: update, at: at)
        persist()
        await noted?(id) { $0.with(update, at: at) }
    }
    public func post(_ id: Int, with client: TroveClient) async { await send(id, client, checkServer: false) }

    public func flush(with client: TroveClient) async {
        guard !sending else { return }
        sending = true
        defer { sending = false }
        for id in pending.keys.sorted() { await send(id, client, checkServer: true) }
    }

    private func send(_ id: Int, _ client: TroveClient, checkServer: Bool) async {
        guard let entry = pending[id] else { return }
        do {
            if checkServer, let theirs = try await client.progress(id).lastReadAt, theirs > entry.at {
                drop(id, entry); return
            }
            _ = try await client.setProgress(id, entry.update)
            drop(id, entry)
        } catch let e as TroveError {
            // Deleted items and refused updates would otherwise wait forever.
            if case .http = e, !e.isTemporary { drop(id, entry) }
        } catch {}
    }

    /// Only if nothing newer was saved while this one was on its way.
    private func drop(_ id: Int, _ entry: Entry) {
        if pending[id] == entry { pending[id] = nil; persist() }
    }

    private func persist() {
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(pending).write(to: file, options: .atomic)
    }

    /// The place to open at: what's waiting here if it's newer than what the server knows.
    public func resume(_ id: Int, server: ReadProgress?) async -> ReadProgress {
        var p = server ?? ReadProgress()
        if let e = pending[id], e.at >= (p.lastReadAt ?? .distantPast) { p = p.with(e.update, at: e.at) }
        let place = p
        await noted?(id) { _ in place }
        return place
    }
}

extension ReadProgress {
    /// This place once an update has been saved on top of it, the way the server works it out.
    func with(_ u: ProgressUpdate, at: Date) -> ReadProgress {
        var p = self
        if let v = u.percent { p.percent = v }
        if let v = u.locator { p.locator = v }
        if let v = u.page { p.page = v }
        if let v = u.audioPositionSeconds { p.audioPositionSeconds = v }
        // The ebook reader (the one with a locator) says "reading" on the last page too.
        if let s = u.status, s != "reading" { p.status = s }
        else if p.percent >= 97, u.status == nil || u.locator != nil { p.status = "finished" }
        else if p.percent > 0 || u.status != nil {
            let again = u.page == nil && (p.status == "rereading" || p.done)
            if !(p.done && again && p.percent >= 90) { p.status = again ? "rereading" : "reading" }
        }
        p.lastReadAt = at
        return p
    }
}
