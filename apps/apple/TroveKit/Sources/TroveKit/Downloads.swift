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

    public private(set) var saved: [Int: Manifest] = [:]
    public private(set) var active: [Int: State] = [:]

    private let root: URL
    private var jobs: [Int: Task<Void, Never>] = [:]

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
    }

    public func state(_ id: Int) -> State { active[id] ?? (saved[id] != nil ? .done : .none) }
    public var totalBytes: Int64 { saved.values.reduce(0) { $0 + $1.bytes } }

    public func file(_ id: Int, sequence: Int = 0) -> URL? {
        guard let name = saved[id]?.files[sequence] else { return nil }
        let u = folder(id).appending(path: name)
        return FileManager.default.fileExists(atPath: u.path) ? u : nil
    }

    private func folder(_ id: Int) -> URL { root.appending(path: String(id), directoryHint: .isDirectory) }

    public func start(_ item: Item, client: TroveClient) {
        guard jobs[item.id] == nil, saved[item.id] == nil else { return }
        active[item.id] = .waiting
        jobs[item.id] = Task {
            do {
                try await fetch(item, client)
                active[item.id] = nil
            } catch is CancellationError {
                active[item.id] = nil
                try? FileManager.default.removeItem(at: folder(item.id))
            } catch {
                active[item.id] = .failed(error.localizedDescription)
                try? FileManager.default.removeItem(at: folder(item.id))
            }
            jobs[item.id] = nil
        }
    }

    public func cancel(_ id: Int) { jobs[id]?.cancel(); if jobs[id] == nil { active[id] = nil } }

    public func remove(_ id: Int) {
        cancel(id)
        saved[id] = nil
        try? FileManager.default.removeItem(at: folder(id))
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

    public func removeAll() { for id in Array(saved.keys) + Array(jobs.keys) { remove(id) } }

    private func fetch(_ summary: Item, _ client: TroveClient) async throws {
        let item = try await client.item(summary.id)
        let dir = folder(item.id)
        try? FileManager.default.removeItem(at: dir)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var m = Manifest(item: item, files: [:], bytes: 0, savedAt: Date())
        var parts: [(key: Int, url: URL, name: String, size: Int64)] = []

        switch item.readerKind {
        case .audio:
            let audio = try await client.audio(item.id)
            guard !audio.tracks.isEmpty else {
                throw TroveError.http(409, "This episode isn't on your server yet, so it can only be streamed.")
            }
            m.audio = audio
            for t in audio.tracks {
                let size = item.files?.first { $0.sequence == t.sequence && !$0.missing }?.sizeBytes ?? 0
                parts.append((t.sequence, client.fileURL(item.id, sequence: t.sequence), "track-\(t.sequence).\(Self.safe(t.fmt))", size))
            }
        case .comic:
            // Kept as pages, so any archive type opens the same way.
            let n = try await client.pageCount(item.id)
            m.pageCount = n
            for p in 0..<n { parts.append((p, client.pageURL(item.id, p), "page-\(p)", 0)) }
        case .epub, .pdf:
            let fmt = item.readerKind == .epub ? item.ebookFormat ?? "epub" : "pdf"
            let size = item.files?.first { $0.fmt == fmt && !$0.missing }?.sizeBytes ?? 0
            parts.append((0, client.fileURL(item.id, format: fmt), "book.\(fmt)", size))
        case nil:
            throw TroveError.http(415, "This format can't be opened in the app.")
        }

        let known = parts.allSatisfy { $0.size > 0 }
        let total = Double(known ? parts.reduce(0) { $0 + $1.size } : Int64(parts.count))
        var done = 0.0
        active[item.id] = .running(0)
        for part in parts {
            try Task.checkCancellation()
            let base = done, weight = known ? Double(part.size) : 1
            let target = dir.appending(path: part.name)
            m.bytes += try await transfer(part.url, to: target, client) { [weak self] f in
                Task { @MainActor in
                    guard case .running = self?.active[item.id] else { return }
                    self?.active[item.id] = .running(min(1, (base + weight * f) / max(total, 1)))
                }
            }
            m.files[part.key] = part.name
            done += weight
        }
        if item.hasCover, let art = try? await client.data("/items/\(item.id)/cover", ["w": "800"]) {
            try? art.write(to: dir.appending(path: "cover.jpg"))
        }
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

    private func transfer(_ url: URL, to target: URL, _ client: TroveClient, progress: @escaping @Sendable (Double) -> Void) async throws -> Int64 {
        var retried = false
        while true {
            let token = try await client.accessToken()
            var r = URLRequest(url: url)
            r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            r.cachePolicy = .reloadIgnoringLocalCacheData
            let watcher = Watcher(progress)
            let temp: URL, response: URLResponse
            do { (temp, response) = try await client.session.download(for: r, delegate: watcher) } catch let e as URLError {
                if e.code == .cancelled { throw CancellationError() }
                throw TroveError.offline(e.localizedDescription)
            }
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            if code == 401, !retried {
                retried = true
                _ = try await client.accessToken(rejecting: token)
                continue
            }
            guard (200..<300).contains(code) else {
                throw TroveError.http(code, code == 403 ? "Your account isn't allowed to download this." : "The download failed (\(code)).")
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
