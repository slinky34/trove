import Foundation

public struct Song: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let title: String
    public let artist: String
    public let artistId: Int
    public let album: String
    public let albumId: Int
    public var cover: String?
    public var disc: Int
    public var number: Int?
    public var duration: Double
    public var fmt: String
    public var bitrate: Int?
    public var sampleRate: Int?
    public var bitDepth: Int?
    public var lossless: Bool
    public var loved: Bool

    /// "FLAC 24-bit / 96 kHz", "MP3 320 kbps".
    public var quality: String {
        if lossless {
            let depth = bitDepth.map { "\($0)-bit" }, rate = sampleRate.map { "\((Double($0 / 100) / 10).formatted(.number.grouping(.never).locale(Locale(identifier: "en_US")))) kHz" }
            return [fmt.uppercased(), [depth, rate].compactMap { $0 }.joined(separator: " / ")].filter { !$0.isEmpty }.joined(separator: " ")
        }
        return [fmt == "m4a" ? "AAC" : fmt.uppercased(), bitrate.map { "\(($0 + 500) / 1000) kbps" } ?? ""].filter { !$0.isEmpty }.joined(separator: " ")
    }
    /// What the server should turn it into first, or nil when Apple's players take it as it is.
    public var converted: String? { ["mp3", "m4a", "alac", "aac", "flac", "wav", "aiff", "aif"].contains(fmt) ? nil : lossless ? "flac" : "mp3" }
}

public struct Album: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let title: String
    public let artist: String
    public let artistId: Int
    public let year: Int?
    public let genre: String?
    public let cover: String?
    public let duration: Double?
    public let tracks: [Song]?
}
public struct CoverRef: Codable, Sendable, Hashable {
    public let albumId: Int
    public let cover: String
    public init(albumId: Int, cover: String) { self.albumId = albumId; self.cover = cover }
}
public struct Artist: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let name: String
    public let cover: CoverRef?
}
public struct ArtistList: Codable, Sendable { public let total: Int; public let artists: [Artist] }
public struct AlbumList: Codable, Sendable { public let total: Int; public let albums: [Album] }
public struct SongList: Codable, Sendable { public let total: Int; public let tracks: [Song] }
public struct ArtistDetail: Codable, Sendable {
    public let id: Int
    public let name: String
    public let albums: [Album]
    public let appearsOn: [Album]
    public let top: [Song]
}
public struct MusicHome: Codable, Sendable {
    public struct Count: Codable, Sendable { public let songs, albums, artists, loved: Int }
    public let added: [Album]
    public let recent: [Album]
    public let artists: [Artist]
    public let count: Count
}
public struct MusicFound: Codable, Sendable {
    public let artists: [Artist]
    public let albums: [Album]
    public let tracks: [Song]
    public var isEmpty: Bool { artists.isEmpty && albums.isEmpty && tracks.isEmpty }
}
public struct Playlist: Codable, Sendable, Identifiable, Hashable {
    /// No `track`: its file isn't in the library yet.
    public struct Entry: Codable, Sendable, Identifiable, Hashable {
        public let id: Int
        public let title: String
        public let artist: String?
        public let waiting: Bool?
        public let track: Song?
    }
    public let id: Int
    public let name: String
    public let description: String?
    public let shared: Bool
    public let mine: Bool
    public let owner: String?
    public let source: String?
    public let follow: Bool?
    public let canFollow: Bool?
    public let lastError: String?
    public let songs: Int
    public let duration: Double?
    public let waiting: Int?
    public let covers: [CoverRef]?
    public var entries: [Entry]?

    /// Where it was brought in from.
    public var from: String? { source.flatMap { ["plex": "Plex", "spotify": "Spotify", "apple": "Apple Music", "deezer": "Deezer"][$0] } }
}

public struct SongPlay: Codable, Sendable, Equatable {
    public let trackId: Int
    public let playedAt: String
    public let seconds: Int
    public init(_ id: Int, at: Date, seconds: Double) { trackId = id; playedAt = at.formatted(.iso8601); self.seconds = Int(seconds) }
}

public enum Repeat: String, Codable, Sendable, CaseIterable { case off, all, one }

/// What's lined up, in the order it plays. Kept apart from the player so it can be tested without one.
public struct SongQueue: Codable, Sendable, Equatable {
    /// The same song can be in it twice, so each place has a key. `place` is where it goes when nothing is shuffled.
    public struct Entry: Codable, Sendable, Equatable, Identifiable {
        public let key: Int
        public let song: Song
        let place: Double
        public var id: Int { key }
    }
    public private(set) var list: [Entry] = []
    public var index = 0
    public private(set) var shuffle = false
    private var next = 1

    public init() {}
    public init(_ songs: [Song], at index: Int = 0, shuffle: Bool = false) {
        list = songs.enumerated().map { Entry(key: $0 + 1, song: $1, place: Double($0 + 1)) }
        next = list.count + 1
        if shuffle { list.shuffle() } else { self.index = min(max(0, index), max(0, list.count - 1)) }
        self.shuffle = shuffle
    }
    public var current: Entry? { list.indices.contains(index) ? list[index] : nil }

    /// The place that follows, going by itself (`onItsOwn`) or because Next was pressed.
    public func following(_ mode: Repeat, onItsOwn: Bool) -> Int? {
        if list.isEmpty { return nil }
        if onItsOwn, mode == .one { return index }
        return index + 1 < list.count ? index + 1 : mode == .all ? 0 : nil
    }
    public mutating func setShuffle(_ on: Bool, mix: ([Entry]) -> [Entry] = { $0.shuffled() }) {
        shuffle = on
        guard let now = current else { return }
        if on { list = [now] + mix(list.filter { $0.key != now.key }); index = 0 } else { list.sort { $0.place < $1.place }; index = list.firstIndex { $0.key == now.key } ?? 0 }
    }
    public mutating func add(_ songs: [Song], soon: Bool) {
        let at = soon && !list.isEmpty ? index + 1 : list.count, places = list.map(\.place).sorted()
        let after = soon ? current?.place ?? 0 : places.last ?? 0
        let until = places.first { $0 > after } ?? after + Double(songs.count + 1)
        let step = (until - after) / Double(songs.count + 1)
        list.insert(contentsOf: songs.enumerated().map { Entry(key: next + $0, song: $1, place: after + step * Double($0 + 1)) }, at: at)
        next += songs.count
    }
    /// What's playing can't be taken out.
    public mutating func remove(_ key: Int) {
        guard let at = list.firstIndex(where: { $0.key == key }), at != index else { return }
        list.remove(at: at)
        if at < index { index -= 1 }
    }
    /// A very long queue isn't worth keeping whole: what's around now is.
    public func trimmed(_ most: Int = 1000) -> SongQueue {
        guard list.count > most else { return self }
        let from = min(max(0, index - 50), list.count - most)
        var q = self
        q.list = Array(list[from..<from + most]); q.index = index - from
        return q
    }
}

/// Stretches of a list that's too long to show at once.
public enum CarStretch {
    public static func split(from: Int, count: Int, into most: Int) -> [(from: Int, count: Int)] {
        let parts = max(1, min(most, count)), size = count / parts, extra = count % parts
        var at = from
        return (0..<parts).map { n in
            defer { at += size + (n < extra ? 1 : 0) }
            return (at, size + (n < extra ? 1 : 0))
        }
    }
}

/// Songs heard, kept until the server has them, so being offline loses nothing. The server ignores one it already has.
public actor HeardSongs {
    private let file: URL
    private var waiting: [SongPlay]
    private var sending = false
    public init(file: URL) { self.file = file; waiting = (try? JSONDecoder().decode([SongPlay].self, from: Data(contentsOf: file))) ?? [] }
    public var count: Int { waiting.count }
    public func add(_ play: SongPlay) { waiting = (waiting + [play]).suffix(5000); keep() }
    public func send(with client: TroveClient) async {
        guard !sending else { return }
        sending = true
        defer { sending = false }
        while !waiting.isEmpty {
            let some = Array(waiting.prefix(200))
            do { try await client.sendPlays(some) } catch let e as TroveError {
                if case .http(let code, _) = e, code != 401, !e.isTemporary {} else { return } // refused for good: don't send it for ever
            } catch { return }
            waiting.removeFirst(some.count); keep()
        }
    }
    private func keep() {
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(waiting).write(to: file, options: .atomic)
    }
}

/// Music. Trove 0.40 and later.
extension TroveClient {
    private struct AnyLibrary: Decodable { let mediaType: String; let enabled: Bool? }
    private struct Songs: Encodable { let trackIds: [Int] }
    private struct NewPlaylist: Encodable { let name: String; let trackIds: [Int] }
    private struct PlaylistChange: Encodable { var name: String?; var shared: Bool?; var follow: Bool? }
    private struct Order: Encodable { let entryIds: [Int] }
    private struct Plays: Encodable { let plays: [SongPlay] }
    private struct Now: Encodable { let trackId: Int }
    public enum MusicOrder: String, Sendable, CaseIterable { case title, artist, added, year, loved, random }

    /// Asked for by name, because versions of the app from before music can't read this kind of library.
    public func hasMusic() async throws -> Bool { (try await get("/libraries", ["music": "1"]) as [AnyLibrary]).contains { $0.mediaType == "music" && $0.enabled != false } }
    public func musicHome() async throws -> MusicHome { try await get("/music/home") }
    public func artists(_ q: String? = nil, offset: Int = 0, limit: Int = 100) async throws -> ArtistList { try await get("/music/artists", ["q": q, "offset": "\(offset)", "limit": "\(limit)"]) }
    public func artist(_ id: Int) async throws -> ArtistDetail { try await get("/music/artists/\(id)") }
    public func albums(_ sort: MusicOrder = .title, _ q: String? = nil, offset: Int = 0, limit: Int = 100) async throws -> AlbumList { try await get("/music/albums", ["sort": sort.rawValue, "q": q, "offset": "\(offset)", "limit": "\(limit)"]) }
    public func album(_ id: Int) async throws -> Album { try await get("/music/albums/\(id)") }
    public func songs(_ sort: MusicOrder = .title, _ q: String? = nil, loved: Bool = false, artist: Int? = nil, offset: Int = 0, limit: Int = 100) async throws -> SongList {
        try await get("/music/tracks", ["sort": sort.rawValue, "q": q, "loved": loved ? "true" : nil, "artist_id": artist.map(String.init), "offset": "\(offset)", "limit": "\(limit)"])
    }
    public func searchMusic(_ q: String) async throws -> MusicFound { try await get("/music/search", ["q": q]) }
    public func love(_ id: Int, _ on: Bool) async throws { try await callVoid(on ? "PUT" : "DELETE", "/music/tracks/\(id)/love") }
    func sendPlays(_ plays: [SongPlay]) async throws { try await callVoid("POST", "/music/plays", Plays(plays: plays)) }
    func nowPlaying(_ id: Int) async throws { try await callVoid("POST", "/music/now", Now(trackId: id)) }

    public func playlists() async throws -> [Playlist] { try await get("/music/playlists") }
    public func playlist(_ id: Int) async throws -> Playlist { try await get("/music/playlists/\(id)") }
    public func createPlaylist(_ name: String, _ songs: [Int] = []) async throws -> Playlist { try await call("POST", "/music/playlists", NewPlaylist(name: name, trackIds: songs)) }
    public func updatePlaylist(_ id: Int, name: String? = nil, shared: Bool? = nil, follow: Bool? = nil) async throws { try await callVoid("PATCH", "/music/playlists/\(id)", PlaylistChange(name: name, shared: shared, follow: follow)) }
    /// Looks for changes where it was brought in from.
    public func checkPlaylist(_ id: Int) async throws { try await callVoid("POST", "/music/playlists/\(id)/check", [String: String]()) }
    public func deletePlaylist(_ id: Int) async throws { try await callVoid("DELETE", "/music/playlists/\(id)") }
    public func addToPlaylist(_ id: Int, _ songs: [Int]) async throws { try await callVoid("POST", "/music/playlists/\(id)/tracks", Songs(trackIds: songs)) }
    public func removeFromPlaylist(_ id: Int, entry: Int) async throws { try await callVoid("DELETE", "/music/playlists/\(id)/entries/\(entry)") }
    public func orderPlaylist(_ id: Int, _ entries: [Int]) async throws { try await callVoid("PUT", "/music/playlists/\(id)/order", Order(entryIds: entries)) }

    /// `v` changes with the picture, so a new cover isn't hidden behind the old one.
    public func albumCoverURL(_ id: Int, _ cover: String) -> URL { url("/music/albums/\(id)/cover", ["w": "600", "v": cover]) }
    /// Good for a song that starts a while from now: the sign-in in the address lasts an hour.
    func songURL(_ song: Song) async throws -> URL { url("/music/tracks/\(song.id)/stream", ["as": song.converted, "access_token": try await accessToken(goodFor: 1200)]) }
    /// Where Plex, Spotify and Last.fm are joined.
    public var musicConnections: URL { baseURL.appending(path: "music/connections") }
}
