import Foundation

public enum MediaType: String, Codable, Sendable, CaseIterable {
    case book, audiobook, comic, podcast
    public var isAudio: Bool { self == .audiobook || self == .podcast }
}

public struct User: Codable, Sendable, Equatable {
    public let id: Int
    public let username: String
    public let displayName: String?
    public let isAdmin: Bool
    /// False when the admin turned personal libraries off for them. Trove 0.41 and later.
    public let ownLibraries: Bool?
    public var name: String { displayName?.isEmpty == false ? displayName! : username }
}

public struct TokenPair: Codable, Sendable, Equatable {
    public var accessToken: String
    public var refreshToken: String
    public var expiresIn: Int
    /// They signed in with a password an admin set, and must choose their own. Trove 0.38 and later.
    public var mustChangePassword: Bool?
}

public struct Library: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let name: String
    public let mediaType: MediaType
    public let enabled: Bool
    public let icon: String?
    public let itemCount: Int
    /// Personal libraries: whose it is, whether that's you, and whether everyone sees it. Trove 0.38 and later.
    public let owner: String?
    public let mine: Bool?
    public let shared: Bool?
    /// False when it's turned off for your home screen, on the website. Newer Trove servers only.
    public var onHome: Bool? = nil
}

/// One of your own libraries.
public struct MyLibrary: Codable, Sendable, Identifiable, Hashable {
    public struct Drive: Codable, Sendable, Hashable {
        public let folderName: String
        public let watch: Bool
        public let lastSyncAt: Date?
        public let lastError: String?
        public let syncing: Bool
    }
    public let id: Int
    public let name: String
    public let mediaType: MediaType
    public let shared: Bool
    public let itemCount: Int
    public let sizeBytes: Int64
    public let scanning: Bool
    public let drive: Drive?
    public var busy: Bool { scanning || drive?.syncing == true }
}

public struct MyLibraries: Codable, Sendable {
    /// The admin lets this account have libraries of its own.
    public let allowed: Bool
    public let libraries: [MyLibrary]
    public let usedBytes: Int64
    public let limitBytes: Int64?
}

public struct DriveStatus: Codable, Sendable {
    /// The server has been set up with Google.
    public let available: Bool
    public let connected: Bool
    public let account: String?
    public let error: String?
    public let checkMinutes: Int
}

public struct DriveEntry: Codable, Sendable, Identifiable, Hashable {
    public let id: String
    public let name: String
    public init(id: String, name: String) { self.id = id; self.name = name }
    /// Where choosing a folder starts.
    public static let top = [DriveEntry(id: "root", name: "My Drive"), DriveEntry(id: "shared", name: "Shared with me")]
    /// The starting places themselves are too much to copy.
    public var usable: Bool { !Self.top.contains { $0.id == id } }
}

/// Your status for a title, in the order they're picked from.
public enum ReadingStatus: String, CaseIterable, Identifiable, Sendable {
    case unread, wantToRead = "want_to_read", reading, rereading, onHold = "on_hold", finished, skimmed, abandoned
    public var id: String { rawValue }

    public static let groups: [(name: String, all: [ReadingStatus])] = [
        ("Not started", [.unread, .wantToRead]), ("In progress", [.reading, .rereading, .onHold]), ("Done", [.finished, .skimmed, .abandoned])]

    /// Only books and audiobooks have them all: a chapter or an episode is just read or not.
    public func fits(_ media: MediaType) -> Bool { media == .book || media == .audiobook || ![.rereading, .onHold, .skimmed].contains(self) }

    public func label(_ media: MediaType) -> String {
        let audio = media.isAudio
        switch self {
        case .unread: return audio ? "Not started" : "Unread"
        case .wantToRead: return audio ? "Want to listen" : "Want to read"
        case .reading: return audio ? "Currently listening" : "Currently reading"
        case .rereading: return audio ? "Listening again" : "Rereading"
        case .onHold: return "On hold"
        case .finished: return "Finished"
        case .skimmed: return "Skimmed"
        case .abandoned: return "Abandoned"
        }
    }

    public var symbol: String {
        switch self {
        case .unread: "circle.dashed"
        case .wantToRead: "bookmark.circle"
        case .reading: "circle.lefthalf.filled"
        case .rereading: "arrow.counterclockwise.circle"
        case .onHold: "pause.circle"
        case .finished: "checkmark.circle"
        case .skimmed: "forward.circle"
        case .abandoned: "xmark.circle"
        }
    }
}

public struct ReadProgress: Codable, Sendable, Hashable {
    public var status: String
    public var percent: Double
    public var rating: Double?
    public var locator: String?
    public var page: Int?
    public var audioPositionSeconds: Double?
    public var lastReadAt: Date?
    public var startedAt: Date?
    public var finishedAt: Date?

    /// Under way, with something to continue.
    public var going: Bool { (status == "reading" || status == "rereading") && percent > 0 }
    /// Finished, or as good as.
    public var done: Bool { status == "finished" || status == "skimmed" }

    public init(status: String = "unread", percent: Double = 0, rating: Double? = nil, locator: String? = nil,
                page: Int? = nil, audioPositionSeconds: Double? = nil, lastReadAt: Date? = nil) {
        self.status = status; self.percent = percent; self.rating = rating; self.locator = locator
        self.page = page; self.audioPositionSeconds = audioPositionSeconds; self.lastReadAt = lastReadAt
    }
}

public struct Item: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let libraryId: Int
    public let mediaType: MediaType
    public let title: String
    public let subtitle: String?
    public let seriesId: Int?
    public let seriesName: String?
    public let seriesIndex: Double?
    public let authors: [String]
    public let narrators: [String]
    public let pageCount: Int?
    public let durationSeconds: Double?
    public let hasCover: Bool
    public let addedAt: Date?
    public let formats: [String]
    public var progress: ReadProgress?
    /// Set when this card stands for a whole comic series.
    public let seriesItemCount: Int?

    /// Only in the detail response.
    public let description: String?
    public let publisher: String?
    public let publishedAt: Date?
    public let language: String?
    public let tags: [String]?
    public let files: [MediaFile]?
    public let chapters: [Chapter]?
    public let enclosureUrl: String?
    public let editions: [Edition]?
    /// In a library of your own.
    public let mine: Bool?

    public var isSeriesCard: Bool { mediaType == .comic && seriesId != nil && (seriesItemCount ?? 0) > 0 }
    /// The series a comic belongs to. Comics are shown as their story, never as a loose chapter.
    public var comicSeriesId: Int? { mediaType == .comic ? seriesId : nil }
    /// What its download is listed under: a comic's story or a podcast's show.
    public var shelfSeriesId: Int? { mediaType == .podcast ? seriesId : comicSeriesId }
    public var shelfTitle: String { shelfSeriesId != nil ? seriesName ?? title : title }
    /// What a card says: for a comic, the story, with the chapter under it.
    public var cardTitle: String { comicSeriesId != nil ? seriesName ?? title : title }
    public var cardDetail: String {
        if isSeriesCard, let n = seriesItemCount { return n == 1 ? "1 chapter" : "\(n) chapters" }
        return comicSeriesId != nil && seriesName != nil ? title : byline
    }
    public var byline: String {
        if !authors.isEmpty { return authors.prefix(2).joined(separator: ", ") }
        return seriesName ?? ""
    }

    /// Kobo's own kind of EPUB opens like any other.
    public var ebookFormat: String? { ["epub", "kepub"].first(where: formats.contains) }
    public var readerKind: ReaderKind? { ReaderKind(mediaType, formats) }
}

public enum ReaderKind: String, Codable, Sendable {
    case audio, comic, epub, pdf
    public static let comicFormats = ["cbz", "zip", "cbr", "rar", "cb7", "7z"]

    /// What opens a title of this type with these files, if anything does.
    public init?(_ type: MediaType, _ formats: [String]) {
        if type.isAudio { self = .audio }
        else if formats.contains(where: Self.comicFormats.contains) { self = .comic }
        else if formats.contains("epub") || formats.contains("kepub") { self = .epub }
        else if formats.contains("pdf") { self = .pdf }
        // A comic chapter with no file is streamed from its source, page by page.
        else if type == .comic && formats.isEmpty { self = .comic }
        else { return nil }
    }
}

public struct MediaFile: Codable, Sendable, Hashable, Identifiable {
    public let id: Int
    public let fmt: String
    public let sizeBytes: Int64
    public let sequence: Int
    public let missing: Bool
}

public struct Edition: Codable, Sendable, Hashable, Identifiable {
    public let id: Int
    public let mediaType: MediaType
    public let title: String
}

public struct Chapter: Codable, Sendable, Hashable {
    public let title: String
    public let start: Double
    public init(title: String, start: Double) { self.title = title; self.start = start }
}

public struct AudioTrack: Codable, Sendable, Hashable {
    public let sequence: Int
    public let fmt: String
    public let start: Double
    public let duration: Double
    public init(sequence: Int, fmt: String, start: Double, duration: Double) {
        self.sequence = sequence; self.fmt = fmt; self.start = start; self.duration = duration
    }
}

public struct AudioInfo: Codable, Sendable, Hashable {
    public let itemId: Int
    public let duration: Double
    public let tracks: [AudioTrack]
    public let chapters: [Chapter]
    public let remoteUrl: String?
    public init(itemId: Int, duration: Double, tracks: [AudioTrack], chapters: [Chapter], remoteUrl: String? = nil) {
        self.itemId = itemId; self.duration = duration; self.tracks = tracks; self.chapters = chapters
        self.remoteUrl = remoteUrl
    }
}

public struct ItemPage: Codable, Sendable { public let total: Int; public let items: [Item] }

public struct SeriesCard: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let libraryId: Int
    public let name: String
    public let itemCount: Int
    public let readCount: Int
    public let percent: Double
    public let hasCover: Bool
    public let status: String?
    public let lastReleased: Date?
    public let lastAdded: Date?
    /// When its newest part came out. Servers before 0.39.1 only say when it was added.
    public var newest: Date { lastReleased ?? lastAdded ?? .distantPast }
    public var unread: Int { max(0, itemCount - readCount) }
}
public struct SeriesPage: Codable, Sendable { public let total: Int; public let items: [SeriesCard] }

public struct SeriesEntry: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let mediaType: MediaType
    public let title: String
    public let officialTitle: String?
    public let kind: String
    public let number: Double?
    public let side: Bool?
    public let read: Bool
    public let streamed: Bool
    public let hasCover: Bool
    public let formats: [String]
    public let progress: ReadProgress?
    public var readerKind: ReaderKind? { ReaderKind(mediaType, formats) }

    public var label: String {
        guard let number else { return title }
        let n = number.formatted(.number.precision(.fractionLength(0...2)).grouping(.never))
        switch kind {
        case "volume": return mediaType == .comic ? "Volume \(n)" : "Book \(n)"
        case "chapter": return "Chapter \(n)"
        default: return title
        }
    }
    private var name: String { officialTitle ?? title }
    /// The top line in a series: a book's title, or a comic's chapter number.
    public var heading: String { mediaType == .comic || name.isEmpty ? label : name }
    /// The small line under it: the other one of the two.
    public var subheading: String? {
        let other = heading == label ? name : label
        return other.isEmpty || other == heading ? nil : other
    }
}

public struct SeriesDetail: Codable, Sendable, Identifiable {
    public let id: Int
    public let libraryId: Int?
    public let name: String
    public let mediaType: MediaType?
    public let description: String?
    public let status: String?
    public let writers: [String]
    public let genres: [String]
    public let itemCount: Int
    public let readCount: Int
    public let hasCover: Bool
    public let continueItemId: Int?
    public let continueLabel: String?
    public let volumes: [SeriesEntry]
    public let chapters: [SeriesEntry]
    public let specials: [SeriesEntry]
    /// In a library of your own.
    public let mine: Bool?
    /// The order the readers page through: volumes, then chapters, then extras.
    public var readingOrder: [SeriesEntry] { volumes + chapters + specials }
}

public struct PodcastFeed: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let seriesId: Int?
    public let title: String?
    public let author: String?
    public let description: String?
    public let imageUrl: String?
    public let episodes: Int
    public init(id: Int, seriesId: Int?, title: String?, author: String? = nil, description: String? = nil, imageUrl: String? = nil, episodes: Int = 0) {
        self.id = id; self.seriesId = seriesId; self.title = title; self.author = author; self.description = description; self.imageUrl = imageUrl; self.episodes = episodes
    }
}

public struct Shelf: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let name: String
    public let count: Int
}

public struct Bookmark: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let itemId: Int
    public let locator: String
    public let title: String?
    public let percent: Double?
    /// The moment it marks, for a bookmark in a recording ("audio:640").
    public var seconds: Double? { locator.hasPrefix("audio:") ? Double(locator.dropFirst(6)) : nil }
}

/// An outside reading list (MangaUpdates, AniList, Hardcover…) the server keeps up to date for you.
public struct Tracker: Codable, Sendable, Identifiable, Hashable {
    public let provider: String
    public let label: String
    public let note: String
    public let media: [String]
    public let fields: [String]
    public let connected: Bool
    public let username: String?
    public let sync: Bool
    /// The libraries it's kept to. Nil is every library.
    public let libraryIds: [Int]?
    public let lastSyncAt: Date?
    public let lastError: String?
    public var id: String { provider }

    public func handles(_ type: MediaType) -> Bool { connected && sync && media.contains(type.rawValue) }
    public func covers(_ library: Int?) -> Bool { libraryIds == nil || library == nil || libraryIds!.contains(library!) }
}

public struct TrackingState: Codable, Sendable, Hashable {
    public let excluded: Bool
    /// The whole series is kept out, so one book of it can't be switched on.
    public let bySeries: Bool?
    public init(excluded: Bool, bySeries: Bool? = nil) { self.excluded = excluded; self.bySeries = bySeries }
}

public struct SyncResult: Codable, Sendable { public let checked, sent, skipped, failed: Int }

public struct PageCount: Codable, Sendable { public let count: Int }

// MARK: Requests

public enum RequestKind: String, Codable, Sendable, CaseIterable, Identifiable {
    case book, audiobook, manga
    public var id: String { rawValue }
}

public struct SearchHit: Codable, Sendable, Identifiable, Hashable {
    public let id: String
    public let title: String
    public let creator: String?
    public let year: String?
    public let cover: String?
    public let subtitle: String?
    /// Sent back exactly as it came: the server uses it to find the same release again.
    public let payload: JSONValue?
}

public struct SearchResults: Codable, Sendable {
    public let source: String?
    public let results: [SearchHit]
    public let errors: [String]?
}

public struct MediaRequest: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let kind: String
    public let title: String
    public let creator: String?
    public let coverUrl: String?
    public let year: String?
    public let status: String
    public let note: String?
    public let userId: Int?
    public let requestedBy: String?
    public let createdAt: Date?
    /// For admins, on waiting requests: the library seems to have it. Trove 0.41 and later.
    public let inLibrary: Bool?
}

// MARK: Sign-in

public struct SSOConfig: Codable, Sendable {
    public let enabled: Bool
    public let name: String
    /// True when the server can hand a sign-in back to an app (Trove 0.37 and later).
    public let app: Bool?
}

/// Any JSON value, kept as it was (keys included).
public enum JSONValue: Codable, Sendable, Hashable {
    case null, bool(Bool), int(Int), double(Double), string(String), array([JSONValue]), object([String: JSONValue])

    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Int.self) { self = .int(v) }
        else if let v = try? c.decode(Double.self) { self = .double(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([JSONValue].self) { self = .array(v) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case .bool(let v): try c.encode(v)
        case .int(let v): try c.encode(v)
        case .double(let v): try c.encode(v)
        case .string(let v): try c.encode(v)
        case .array(let v): try c.encode(v)
        case .object(let v): try c.encode(v)
        }
    }
}

public enum TroveJSON {
    public static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        d.dateDecodingStrategy = .custom { decoder in
            let s = try decoder.singleValueContainer().decode(String.self)
            guard let date = parseDate(s) else {
                throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Bad date \(s)"))
            }
            return date
        }
        return d
    }()

    public static let encoder: JSONEncoder = {
        let e = JSONEncoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        e.dateEncodingStrategy = .custom { date, encoder in
            var c = encoder.singleValueContainer()
            try c.encode(date.formatted(Date.ISO8601FormatStyle(includingFractionalSeconds: true)))
        }
        return e
    }()

    /// Trove sends dates with and without a zone (SQLite drops it) and with up to six
    /// fractional digits. No zone means UTC.
    public static func parseDate(_ s: String) -> Date? {
        var text = s.replacingOccurrences(of: " ", with: "T")
        if text.count == 10 { text += "T00:00:00" }
        guard text.count >= 19 else { return nil }
        let head = String(text.prefix(19))
        var rest = text.dropFirst(19)
        var fraction = 0.0
        if rest.first == "." {
            let digits = rest.dropFirst().prefix { $0.isNumber }
            fraction = Double("0." + digits) ?? 0
            rest = rest.dropFirst(1 + digits.count)
        }
        let zone = rest.isEmpty ? "Z" : String(rest)
        guard let base = try? Date(head + zone, strategy: .iso8601) else { return nil }
        return base.addingTimeInterval(fraction)
    }
}
