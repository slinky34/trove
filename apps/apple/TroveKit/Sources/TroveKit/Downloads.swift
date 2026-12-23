import Foundation
import Observation

/// Books, audiobooks and comics kept on the device. Each item gets a folder holding its
/// files and a manifest with everything needed to open it with no connection.
@MainActor @Observable
public final class Downloads: NSObject {
    public struct Manifest: Codable, Sendable, Identifiable {
        public var item: Item
        public var audio: AudioInfo?
        public var pageCount: Int?
        /// File name for each track sequence, or the single book/comic file under 0.
        public var files: [Int: String]
        public var bytes: Int64
        public var savedAt: Date
        public var id: Int { item.id }
    }
    public enum State: Equatable, Sendable { case none, waiting, running(Double), done, failed(String) }

    /// Something asked for: enough to name it in a list, and to carry on after the app was closed.
    public struct Ask: Codable, Sendable, Identifiable, Hashable {
        public let id: Int, title: String, detail: String, media: MediaType, series: Int?
        public init(_ i: Item) { id = i.id; title = i.shelfTitle; detail = i.mediaType == .podcast && i.seriesId != nil ? i.title : i.cardDetail; media = i.mediaType; series = i.shelfSeriesId }
        public init(_ e: SeriesEntry, of s: SeriesDetail) {
            id = e.id; media = e.mediaType
            // A book in a series is its own title; a chapter belongs to its story.
            if e.mediaType == .comic { title = s.name; detail = e.label; series = s.id } else { title = e.title; detail = s.name; series = nil }
        }
    }
    /// One file of a download: a track, a page or the book itself.
    public struct Part: Sendable, Hashable { public let name: String, size: Int64 }
    /// What's being fetched right now: which part, and how much of it is here.
    public struct Work: Sendable, Hashable { public var parts: [Part], at: Int, fraction: Double }

    public private(set) var saved: [Int: Manifest] = [:]
    public private(set) var active: [Int: State] = [:]
    /// Everything not finished yet, in the order it was asked for.
    public private(set) var asks: [Ask] = []
    public private(set) var work: [Int: Work] = [:]

    private let root: URL
    private var jobs: [Int: Task<Void, Never>] = [:]
    private var client: TroveClient?
    /// Stopped by the connection, so worth another go by itself.
    private var dropped: Set<Int> = []
    private var list: URL { root.appending(path: "waiting.json") }

    public init(root: URL) {
        self.root = root
        super.init()
        var r = root
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        // Can always be downloaded again, so keep it out of the person's backups.
        var v = URLResourceValues(); v.isExcludedFromBackup = true
        try? r.setResourceValues(v)
        for dir in (try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? [] {
            guard let data = try? Data(contentsOf: dir.appending(path: "manifest.json")),
                  let m = try? JSONDecoder().decode(Manifest.self, from: data) else { continue }
            saved[m.id] = m
        }
        asks = ((try? JSONDecoder().decode([Ask].self, from: Data(contentsOf: list))) ?? []).filter { saved[$0.id] == nil }
        for a in asks { active[a.id] = .waiting }
    }

    public func state(_ id: Int) -> State { active[id] ?? (saved[id] != nil ? .done : .none) }
    public var totalBytes: Int64 { saved.values.reduce(0) { $0 + $1.bytes } }

    public func file(_ id: Int, sequence: Int = 0) -> URL? {
        guard let name = saved[id]?.files[sequence] else { return nil }
        let u = folder(id).appending(path: name)
        return FileManager.default.fileExists(atPath: u.path) ? u : nil
    }

    private func folder(_ id: Int) -> URL { root.appending(path: String(id), directoryHint: .isDirectory) }

    public func start(_ item: Item, client: TroveClient) { start([Ask(item)], client: client) }

    /// Two at a time, in the order they were asked for. The rest wait.
    public func start(_ more: [Ask], client: TroveClient) {
        self.client = client
        for a in more where saved[a.id] == nil {
            if case .failed = state(a.id) {} else if asks.contains(where: { $0.id == a.id }) { continue }
            asks.removeAll { $0.id == a.id }
            asks.append(a); active[a.id] = .waiting; dropped.remove(a.id)
        }
        note(); next()
    }

    /// Goes on with what was left when the app was closed or the connection went.
    public func carryOn(_ client: TroveClient) {
        self.client = client
        for id in dropped { active[id] = .waiting }
        dropped = []
        next()
    }

    /// Stops the work but keeps the list.
    func pause() { client = nil; for j in jobs.values { j.cancel() } }

    private func note() { try? JSONEncoder().encode(asks).write(to: list, options: .atomic) }

    private func next() {
        guard let client else { return }
        for a in asks where jobs.count < 2 && jobs[a.id] == nil && active[a.id] == .waiting {
            active[a.id] = .running(0)
            jobs[a.id] = Task {
                var problem: String?
                do { try await fetch(a.id, client); asks.removeAll { $0.id == a.id }; active[a.id] = nil } catch {
                    try? FileManager.default.removeItem(at: folder(a.id))
                    if !Task.isCancelled, !(error is CancellationError) {
                        problem = error.localizedDescription
                        if case TroveError.offline = error { dropped.insert(a.id) }
                    }
                }
                jobs[a.id] = nil; work[a.id] = nil
                // Asked for again while it was being cancelled: it waits its turn like any other.
                if asks.contains(where: { $0.id == a.id }) { active[a.id] = problem.map { .failed($0) } ?? .waiting }
                note(); next()
            }
        }
    }

    public func cancel(_ id: Int) { cancel([id]) }
    public func cancel(_ ids: [Int]) {
        asks.removeAll { ids.contains($0.id) }
        for id in ids { active[id] = nil; work[id] = nil; dropped.remove(id); jobs[id]?.cancel() }
        note(); next()
    }

    public func remove(_ id: Int) { remove([id]) }
    public func remove(_ ids: [Int]) {
        cancel(ids)
        for id in ids { saved[id] = nil; try? FileManager.default.removeItem(at: folder(id)) }
    }

    /// A download has to open where you are now with no connection, not where you were when you made it.
    func keep(_ id: Int, _ place: (ReadProgress) -> ReadProgress) {
        guard var m = saved[id] else { return }
        let next = place(m.item.progress ?? ReadProgress())
        guard next != m.item.progress else { return }
        m.item.progress = next
        saved[id] = m
        try? JSONEncoder().encode(m).write(to: folder(id).appending(path: "manifest.json"), options: .atomic)
    }

    public func removeAll() { remove(Array(saved.keys) + asks.map(\.id)) }

    private func fetch(_ id: Int, _ client: TroveClient) async throws {
        let item = try await client.item(id)
        let dir = folder(item.id)
        try? FileManager.default.removeItem(at: dir)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var m = Manifest(item: item, files: [:], bytes: 0, savedAt: Date())
        var parts: [(key: Int, url: URL, name: String, size: Int64, label: String)] = []

        switch item.readerKind {
        case .audio:
            let audio = try await client.audio(item.id)
            m.audio = audio
            if audio.tracks.isEmpty {
                // An episode your server hasn't fetched comes from its publisher, as it does when it's played.
                guard let from = audio.remoteUrl.flatMap(URL.init(string:)), ["http", "https"].contains(from.scheme?.lowercased() ?? "") else { throw TroveError.http(404, "There's no audio to download.") }
                parts.append((0, from, "track-0.\(Self.sound(from))", 0, "Audio file"))
            }
            for t in audio.tracks {
                let size = item.files?.first { $0.sequence == t.sequence && !$0.missing }?.sizeBytes ?? 0
                parts.append((t.sequence, client.fileURL(item.id, sequence: t.sequence), "track-\(t.sequence).\(Self.safe(t.fmt))", size, audio.tracks.count == 1 ? "Audio file" : "Part \(parts.count + 1)"))
            }
        case .comic:
            // Kept as pages, so any archive type opens the same way.
            let n = try await client.pageCount(item.id)
            m.pageCount = n
            for p in 0..<n { parts.append((p, client.pageURL(item.id, p), "page-\(p)", 0, "Page \(p + 1)")) }
        case .epub, .pdf:
            let fmt = item.readerKind == .epub ? item.ebookFormat ?? "epub" : "pdf"
            let size = item.files?.first { $0.fmt == fmt && !$0.missing }?.sizeBytes ?? 0
            parts.append((0, client.fileURL(item.id, format: fmt), "book.\(fmt)", size, "\(fmt.uppercased()) file"))
        case nil:
            throw TroveError.http(415, "This format can't be opened in the app.")
        }

        let known = parts.allSatisfy { $0.size > 0 }
        let total = Double(known ? parts.reduce(0) { $0 + $1.size } : Int64(parts.count))
        var done = 0.0
        try Task.checkCancellation()
        work[id] = Work(parts: parts.map { Part(name: $0.label, size: $0.size) }, at: 0, fraction: 0)
        for (i, part) in parts.enumerated() {
            try Task.checkCancellation()
            let base = done, weight = known ? Double(part.size) : 1
            work[id]?.at = i; work[id]?.fraction = 0
            let target = dir.appending(path: part.name)
            m.bytes += try await transfer(part.url, to: target, client, signedIn: part.url.host == client.baseURL.host && part.url.port == client.baseURL.port) { [weak self] f in
                Task { @MainActor in
                    guard case .running = self?.active[item.id], self?.work[id]?.at == i else { return }
                    self?.work[id]?.fraction = f
                    self?.active[item.id] = .running(min(1, (base + weight * f) / max(total, 1)))
                }
            }
            m.files[part.key] = part.name
            done += weight
            active[id] = .running(min(1, done / max(total, 1)))
        }
        if item.hasCover, let art = try? await client.data("/items/\(item.id)/cover", ["w": "800"]) {
            try? art.write(to: dir.appending(path: "cover.jpg"))
        }
        try Task.checkCancellation()
        // The manifest goes last: a folder without one is an unfinished download.
        try JSONEncoder().encode(m).write(to: dir.appending(path: "manifest.json"), options: .atomic)
        saved[item.id] = m
    }

    public func cover(_ id: Int) -> URL? {
        guard saved[id] != nil else { return nil }
        let u = folder(id).appending(path: "cover.jpg")
        return FileManager.default.fileExists(atPath: u.path) ? u : nil
    }

    /// Formats come from the server, so they never get to shape a path.
    nonisolated static func safe(_ fmt: String) -> String {
        let s = String(fmt.lowercased().filter { $0.isASCII && ($0.isLetter || $0.isNumber) }.prefix(5))
        return s.isEmpty ? "bin" : s
    }

    /// The player goes by the file's name, so it needs a real one. Addresses often end in something else.
    nonisolated static func sound(_ url: URL) -> String {
        let e = url.pathExtension.lowercased()
        return ["mp3", "m4a", "mp4", "m4b", "aac", "wav", "flac", "ogg", "opus"].contains(e) ? e : "mp3"
    }

    /// `signedIn` only for your own server: another site never gets the sign-in.
    private func transfer(_ url: URL, to target: URL, _ client: TroveClient, signedIn: Bool, progress: @escaping @Sendable (Double) -> Void) async throws -> Int64 {
        var retried = false
        while true {
            let token = signedIn ? try await client.accessToken() : ""
            var r = URLRequest(url: url)
            if signedIn { r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
            r.cachePolicy = .reloadIgnoringLocalCacheData
            let watcher = Watcher(progress)
            let temp: URL, response: URLResponse
            do { (temp, response) = try await client.session.download(for: r, delegate: watcher) } catch let e as URLError {
                if e.code == .cancelled { throw CancellationError() }
                throw TroveError.offline(e.localizedDescription)
            }
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            if code == 401, signedIn, !retried {
                retried = true
                _ = try await client.accessToken(rejecting: token)
                continue
            }
            guard (200..<300).contains(code) else {
                throw TroveError.http(code, code == 403 && signedIn ? "Your account isn't allowed to download this." : "The download failed (\(code)).")
            }
            try? FileManager.default.removeItem(at: target)
            try FileManager.default.moveItem(at: temp, to: target)
            return Int64((try? target.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
        }
    }

    private final class Watcher: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
        let report: @Sendable (Double) -> Void
        private var last = 0.0
        init(_ report: @escaping @Sendable (Double) -> Void) { self.report = report }
        func urlSession(_: URLSession, downloadTask: URLSessionDownloadTask, didWriteData: Int64, totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
            guard totalBytesExpectedToWrite > 0 else { return }
            let f = Double(totalBytesWritten) / Double(totalBytesExpectedToWrite)
            if f - last > 0.01 || f >= 1 { last = f; report(f) }
        }
        func urlSession(_: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {}
    }
}
