import Foundation
import Observation

/// Music kept on the device: albums, playlists, favourites and single songs. A song in several of
/// them is one file, named after its id, and goes when nothing here holds it any more.
@MainActor @Observable
public final class KeptMusic {
    public struct Group: Codable, Sendable, Identifiable, Hashable {
        public let key: String, title: String, under: String
        public var songs: [Song]
        public var album: Album?
        public var playlist: Playlist?
        public var id: String { key }
        public var cover: CoverRef? { playlist?.covers?.first ?? songs.first { $0.cover != nil }.map { CoverRef(albumId: $0.albumId, cover: $0.cover!) } }

        public init(_ a: Album) { key = "album-\(a.id)"; title = a.title; under = a.artist; songs = a.tracks ?? []; album = a }
        public init(_ p: Playlist) { key = "playlist-\(p.id)"; title = p.name; under = "Playlist"; songs = (p.entries ?? []).compactMap(\.track); playlist = p }
        public init(loved: [Song]) { key = KeptMusic.loved; title = "Favourites"; under = "Kept up to date"; songs = loved }
        public init(single: [Song]) { key = KeptMusic.singles; title = "Songs"; under = "One at a time"; songs = single }
    }
    public nonisolated static let singles = "songs", loved = "loved"
    private nonisolated static let spare: Int64 = 300 << 20

    public private(set) var groups: [Group] = []
    /// The files here, by song, and how big each is.
    public private(set) var files: [Int: URL] = [:]
    private var sizes: [Int: Int64] = [:]
    /// Songs that can't be had, and why.
    public private(set) var failed: [Int: String] = [:]
    /// Why nothing more is coming for now.
    public private(set) var stopped: String?

    private let root: URL
    @ObservationIgnored private var jobs: [Int: Task<Void, Never>] = [:]
    @ObservationIgnored private var client: TroveClient?
    @ObservationIgnored private var checked = Date.distantPast
    private var list: URL { root.appending(path: "kept.json") }
    private var covers: URL { root.appending(path: "covers", directoryHint: .isDirectory) }

    public init(root: URL) {
        self.root = root
        groups = (try? JSONDecoder().decode([Group].self, from: Data(contentsOf: list))) ?? []
        for f in (try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: [.fileSizeKey])) ?? [] {
            guard let id = Int(f.deletingPathExtension().lastPathComponent) else { continue }
            files[id] = f; sizes[id] = Int64((try? f.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
        }
    }

    public func group(_ key: String) -> Group? { groups.first { $0.key == key } }
    public func file(_ song: Int) -> URL? { files[song] }
    public func cover(_ album: Int) -> URL? {
        let u = covers.appending(path: "\(album)")
        return !groups.isEmpty && FileManager.default.fileExists(atPath: u.path) ? u : nil
    }
    public func done(_ g: Group) -> Int { g.songs.reduce(0) { $0 + (files[$1.id] == nil ? 0 : 1) } }
    public func size(_ g: Group) -> Int64 { Set(g.songs.map(\.id)).reduce(0) { $0 + (sizes[$1] ?? 0) } }
    public var total: Int64 { sizes.values.reduce(0, +) }
    /// Every song that's here, for playing them all.
    public var here: [Song] { var seen = Set<Int>(); return groups.flatMap(\.songs).filter { files[$0.id] != nil && seen.insert($0.id).inserted } }
    public var busy: Bool { stopped == nil && groups.contains { $0.songs.contains { files[$0.id] == nil && failed[$0.id] == nil } } }

    public func keep(_ g: Group, client: TroveClient) {
        self.client = client; stopped = nil
        for s in g.songs { failed[s.id] = nil }
        put(g); next()
    }
    public func keep(_ song: Song, client: TroveClient) {
        keep(Group(single: (group(Self.singles)?.songs ?? []).filter { $0.id != song.id } + [song]), client: client)
    }
    public func remove(song: Int) {
        guard let g = group(Self.singles) else { return }
        let left = g.songs.filter { $0.id != song }
        if left.isEmpty { remove(Self.singles) } else { put(Group(single: left)) }
    }
    public func remove(_ key: String) { groups.removeAll { $0.key == key }; note(); sweep() }
    public func removeAll() { groups = []; note(); sweep() }
    /// The list may have changed on the server since.
    public func update(_ g: Group) { if let old = group(g.key), old != g { put(g); next() } }

    /// Every favourite, however many.
    public nonisolated static func allLoved(_ client: TroveClient) async throws -> [Song] {
        var all: [Song] = []
        while all.count < 20_000 {
            let p = try await client.songs(.loved, loved: true, offset: all.count, limit: 1000)
            all += p.tracks
            if p.tracks.isEmpty || all.count >= p.total { break }
        }
        var seen = Set<Int>()
        return all.filter { seen.insert($0.id).inserted }
    }

    /// Goes on with what was left, and brings what's kept up to date with the server.
    public func carryOn(_ client: TroveClient) {
        self.client = client; stopped = nil; failed = [:]; next()
        guard !groups.isEmpty, Date().timeIntervalSince(checked) > 600 else { return }
        checked = Date()
        Task {
            for g in groups {
                do {
                    if g.key == Self.loved { update(Group(loved: try await Self.allLoved(client))) } else if let p = g.playlist { update(Group(try await client.playlist(p.id))) }
                } catch TroveError.http(404, _) { remove(g.key) } catch { return }
            }
        }
    }
    func pause() { client = nil; for j in jobs.values { j.cancel() } }

    private func put(_ g: Group) { if let at = groups.firstIndex(where: { $0.key == g.key }) { groups[at] = g } else { groups.append(g) }; note(); sweep() }
    private func note() {
        ready()
        try? JSONEncoder().encode(groups).write(to: list, options: .atomic)
    }
    private func ready() {
        guard !FileManager.default.fileExists(atPath: covers.path) else { return }
        try? FileManager.default.createDirectory(at: covers, withIntermediateDirectories: true)
        // Can always be downloaded again, so keep it out of the person's backups.
        var r = root, v = URLResourceValues(); v.isExcludedFromBackup = true
        try? r.setResourceValues(v)
    }
    private func sweep() {
        let songs = Set(groups.flatMap(\.songs).map(\.id)), albums = Set(groups.flatMap(\.songs).map { "\($0.albumId)" })
        for (id, j) in jobs where !songs.contains(id) { j.cancel() }
        for (id, f) in files where !songs.contains(id) { try? FileManager.default.removeItem(at: f); files[id] = nil; sizes[id] = nil }
        for f in (try? FileManager.default.contentsOfDirectory(at: covers, includingPropertiesForKeys: nil)) ?? [] where !albums.contains(f.lastPathComponent) { try? FileManager.default.removeItem(at: f) }
    }

    private func next() {
        guard let client, stopped == nil else { return }
        for g in groups {
            for s in g.songs {
                if jobs.count >= 3 { return }
                if files[s.id] != nil || jobs[s.id] != nil || failed[s.id] != nil { continue }
                jobs[s.id] = Task {
                    do {
                        let f = try await fetch(s, client)
                        if groups.contains(where: { $0.songs.contains { $0.id == s.id } }) {
                            sizes[s.id] = Int64((try? f.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0); files[s.id] = f
                        } else { try? FileManager.default.removeItem(at: f) }
                    } catch is CancellationError {} catch TroveError.http(let code, let why) where code < 500 && code != 408 && code != 429 {
                        if code == 403 { stopped = why } else { failed[s.id] = why }
                    } catch {
                        if !Task.isCancelled { stopped = room() ? "The connection dropped. Downloads go on when it's back." : "This device is nearly full." }
                    }
                    jobs[s.id] = nil
                    next()
                }
            }
        }
    }
    private func room() -> Bool { ((try? URL(filePath: root.path).resourceValues(forKeys: [.volumeAvailableCapacityKey]).volumeAvailableCapacity).map { Int64($0) } ?? .max) > Self.spare }

    private func fetch(_ s: Song, _ client: TroveClient) async throws -> URL {
        ready()
        guard room() else { throw CocoaError(.fileWriteOutOfSpace) }
        // Apple's players go by the file's name.
        let ext = Downloads.safe(s.converted ?? (s.fmt == "alac" ? "m4a" : s.fmt)), target = root.appending(path: "\(s.id).\(ext)")
        let temp = try await client.download("/music/tracks/\(s.id)/stream", ["as": s.converted, "download": "true"])
        try Task.checkCancellation()
        try? FileManager.default.removeItem(at: target)
        try FileManager.default.moveItem(at: temp, to: target)
        let art = covers.appending(path: "\(s.albumId)")
        if let c = s.cover, !FileManager.default.fileExists(atPath: art.path), let d = try? await client.data("/music/albums/\(s.albumId)/cover", ["w": "800", "v": c]) { try? d.write(to: art, options: .atomic) }
        return target
    }
}
