import Foundation

/// A book in the reading log, whether Trove has it or not. Trove 0.46 and later.
public struct LogBook: Codable, Sendable, Identifiable, Hashable {
    /// Nil for a library book nothing has been said about yet.
    public let logId: Int?
    /// Nil for a book Trove doesn't have.
    public let itemId: Int?
    public let format: String
    public let title: String
    public let authors: [String]
    public let seriesName: String?
    public let seriesIndex: Double?
    public let publishedYear: Int?
    public let pageCount: Int?
    public let durationSeconds: Double?
    /// Its path after /api/v1.
    public let cover: String?
    public let status: String
    public let percent: Double
    public let page: Int?
    public private(set) var rating: Double?
    public let review: String?
    public let notes: String?
    public private(set) var moods: [String]
    public private(set) var pace: String?
    public private(set) var driven: String?
    public private(set) var traits: [String: String]
    public private(set) var warnings: [String: String]
    public let next: Bool
    /// Days, like "2026-05-04".
    public let startedOn: String?
    public let finishedOn: String?
    // Only on the book's own page.
    public let reads: [LogRead]?
    public let journal: [LogEntry]?
    public let inLibrary: [LogCopy]?

    public var id: Int { logId ?? -(itemId ?? 0) }
    public var media: MediaType { format == "audiobook" ? .audiobook : .book }
    public var state: ReadingStatus { ReadingStatus(rawValue: status) ?? .unread }
    public var going: Bool { [.reading, .rereading, .onHold].contains(state) && percent > 0 }
    public var formatLabel: String { ["paper": "Paper", "ebook": "Ebook", "audiobook": "Audiobook"][format] ?? format }
    /// Anything said about how it felt or what's in it.
    public var described: Bool { !moods.isEmpty || pace != nil || driven != nil || !traits.isEmpty || !warnings.isEmpty }

    /// How it looks once the server has taken this, to show while it does.
    public func with(_ change: LogChange) -> LogBook {
        var b = self
        func text(_ v: JSONValue) -> String? { if case .string(let s) = v { s } else { nil } }
        func map(_ v: JSONValue) -> [String: String] { if case .object(let o) = v { o.compactMapValues(text) } else { [:] } }
        for (key, v) in change {
            switch key {
            case "rating": if case .double(let d) = v { b.rating = d } else { b.rating = nil }
            case "moods": if case .array(let a) = v { b.moods = a.compactMap(text) } else { b.moods = [] }
            case "pace": b.pace = text(v)
            case "driven": b.driven = text(v)
            case "traits": b.traits = map(v)
            case "warnings": b.warnings = map(v)
            default: break
            }
        }
        return b
    }

    enum CodingKeys: String, CodingKey {
        case logId = "id", itemId, format, title, authors, seriesName, seriesIndex, publishedYear, pageCount, durationSeconds, cover, status
        case percent, page, rating, review, notes, moods, pace, driven, traits, warnings, next, startedOn, finishedOn, reads, journal, inLibrary
    }
}

/// One time through a book.
public struct LogRead: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let startedOn: String?
    public let endedOn: String?
    public let outcome: String

    public var label: String { ["reading": "Reading now", "finished": "Finished", "abandoned": "Stopped"][outcome] ?? outcome }
    public var when: String {
        let start = startedOn.map(LogDay.show), end = endedOn.map(LogDay.show)
        if outcome == "reading" { return start.map { "since \($0)" } ?? "" }
        if let start, let end { return start == end ? end : "\(start) to \(end)" }
        return end ?? start.map { "started \($0)" } ?? "No dates"
    }
}

public struct LogEntry: Codable, Sendable, Identifiable, Hashable {
    public let id: Int
    public let at: Date
    public let percent: Double?
    public let page: Int?
    public let note: String?
}

public struct LogCopy: Codable, Sendable, Hashable { public let itemId: Int; public let title: String; public let mediaType: MediaType }

public struct LogPage: Codable, Sendable {
    public let total: Int
    public let counts: [String: Int]
    public let items: [LogBook]
}

public struct LogOptions: Codable, Sendable {
    public struct Trait: Codable, Sendable, Hashable { public let key: String; public let label: String }
    public let moods: [String]
    public let paces: [String]
    public let driven: [String]
    public let traits: [Trait]
    public let answers: [String]
    public let warnings: [String]
    public let warningLevels: [String]
}

public struct LogSearch: Codable, Sendable {
    public struct Here: Codable, Sendable, Hashable { public let itemId: Int; public let title: String; public let authors: [String]; public let mediaType: MediaType; public let cover: String? }
    public struct Match: Codable, Sendable, Hashable {
        public var title: String
        public var authors: [String]
        public var isbn13: String?
        public var pageCount: Int?
        public var durationSeconds: Double?
        public var publishedYear: Int?
        public var seriesName: String?
        public var seriesIndex: Double?
        public var genres: [String]?
        public var coverUrl: String?
        public init(title: String, authors: [String], pageCount: Int? = nil, publishedYear: Int? = nil) {
            self.title = title; self.authors = authors; self.pageCount = pageCount; self.publishedYear = publishedYear
        }
    }
    public let library: [Here]
    public let matches: [Match]
    public let problem: String?
}

public struct LogGoals: Codable, Sendable, Equatable {
    public struct One: Codable, Sendable, Equatable { public let target: Int; public let done: Double }
    public let year: Int
    public let books: One
    public let pages: One
    public let hours: One
}

/// The server's days have no time and no zone: they're the day it was where you were.
public enum LogDay {
    public static func date(_ s: String) -> Date? {
        let p = s.prefix(10).split(separator: "-").compactMap { Int($0) }
        guard p.count == 3 else { return nil }
        return Calendar(identifier: .gregorian).date(from: DateComponents(year: p[0], month: p[1], day: p[2], hour: 12))
    }
    public static func text(_ d: Date) -> String {
        let c = Calendar(identifier: .gregorian).dateComponents([.year, .month, .day], from: d)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }
    public static func show(_ s: String) -> String { date(s)?.formatted(date: .abbreviated, time: .omitted) ?? s }
}

/// What to change about a book. Only what's in it changes; `.null` takes something back.
public typealias LogChange = [String: JSONValue]

extension TroveClient {
    /// The server version the reading log came with.
    public static let logNeeds = "0.46.0"

    public func myBooks(_ shelf: String, q: String = "", sort: String? = nil, offset: Int = 0, limit: Int = 60) async throws -> LogPage {
        try await get("/log", ["shelf": shelf, "q": q.isEmpty ? nil : q, "sort": sort, "offset": "\(offset)", "limit": "\(limit)"])
    }
    public func logOptions() async throws -> LogOptions { try await get("/log/options") }
    public func logBook(_ id: Int) async throws -> LogBook { try await get("/log/\(id)") }
    public func itemLog(_ item: Int) async throws -> LogBook { try await get("/items/\(item)/log") }
    public func changeLog(_ id: Int, _ body: LogChange) async throws -> LogBook { try await call("PATCH", "/log/\(id)", body) }
    public func changeItemLog(_ item: Int, _ body: LogChange) async throws -> LogBook { try await call("PATCH", "/items/\(item)/log", body) }
    public func removeLog(_ id: Int) async throws { try await callVoid("DELETE", "/log/\(id)") }
    public func linkLog(_ id: Int, to item: Int) async throws -> LogBook { try await call("POST", "/log/\(id)/link", ["item_id": item]) }
    public func searchLog(_ q: String, audiobook: Bool) async throws -> LogSearch { try await get("/log/search", ["q": q, "audiobook": audiobook ? "true" : "false"]) }

    private struct NewBook: Encodable {
        var itemId: Int?
        var match: LogSearch.Match?
        var format: String?
        let status: String
        enum CodingKeys: CodingKey { case itemId, format, status }
        func encode(to encoder: Encoder) throws {
            try match?.encode(to: encoder)
            var c = encoder.container(keyedBy: CodingKeys.self)
            try c.encodeIfPresent(itemId, forKey: .itemId); try c.encodeIfPresent(format, forKey: .format); try c.encode(status, forKey: .status)
        }
    }
    public func addToLog(item: Int, status: String) async throws -> LogBook { try await call("POST", "/log", NewBook(itemId: item, status: status)) }
    public func addToLog(_ b: LogSearch.Match, format: String, status: String) async throws -> LogBook {
        try await call("POST", "/log", NewBook(match: b, format: format, status: status))
    }

    private struct Order: Encodable { let ids: [Int] }
    public func orderNext(_ ids: [Int]) async throws { try await callVoid("PUT", "/log/next", Order(ids: ids)) }

    public func addRead(_ book: Int, _ body: LogChange) async throws -> LogBook { try await call("POST", "/log/\(book)/reads", body) }
    public func changeRead(_ book: Int, _ read: Int, _ body: LogChange) async throws -> LogBook { try await call("PATCH", "/log/\(book)/reads/\(read)", body) }
    public func removeRead(_ book: Int, _ read: Int) async throws -> LogBook { try await call("DELETE", "/log/\(book)/reads/\(read)", LogChange()) }

    public func writeJournal(_ book: Int, _ body: LogChange) async throws -> LogBook { try await call("POST", "/log/\(book)/journal", body) }
    public func rewriteJournal(_ book: Int, _ entry: Int, note: String) async throws -> LogBook { try await call("PATCH", "/log/\(book)/journal/\(entry)", ["note": note]) }
    public func removeJournal(_ book: Int, _ entry: Int) async throws -> LogBook { try await call("DELETE", "/log/\(book)/journal/\(entry)", LogChange()) }

    /// With nothing to change, just how they're going.
    public func goals(_ body: [String: Int] = [:]) async throws -> LogGoals { try await call("PATCH", "/log/goals", body) }

    /// A cover address from the log. One on another site is left as it is.
    public func logCover(_ path: String?, width: Int = 300) -> URL? {
        guard let path, path.hasPrefix("/") else { return path.flatMap(URL.init(string:)) }
        return url(path, ["w": "\(width)"])
    }
}
