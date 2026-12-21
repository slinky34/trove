import Foundation

/// An audiobook can be many files. This presents them as one line of seconds.
public struct Timeline: Sendable, Equatable {
    public let tracks: [AudioTrack]
    public let chapters: [Chapter]
    public let duration: Double

    public init(_ info: AudioInfo) {
        tracks = info.tracks
        chapters = info.chapters.sorted { $0.start < $1.start }
        duration = info.duration
    }

    public func locate(_ seconds: Double) -> (track: Int, offset: Double) {
        let t = clamp(seconds)
        let i = tracks.lastIndex { $0.start <= t } ?? 0
        return (i, max(0, t - (tracks.indices.contains(i) ? tracks[i].start : 0)))
    }

    public func clamp(_ seconds: Double) -> Double {
        max(0, duration > 0 ? min(seconds, max(0, duration - 0.5)) : seconds)
    }

    public func position(track: Int, offset: Double) -> Double {
        (tracks.indices.contains(track) ? tracks[track].start : 0) + max(0, offset)
    }

    public func chapterIndex(at seconds: Double) -> Int? { chapters.lastIndex { $0.start <= seconds + 0.5 } }

    public func chapterEnd(_ index: Int) -> Double {
        chapters.indices.contains(index + 1) ? chapters[index + 1].start : duration
    }

    /// Back restarts the chapter first, like every other player.
    public func previousChapter(from seconds: Double) -> Double {
        guard let i = chapterIndex(at: seconds) else { return 0 }
        return seconds - chapters[i].start > 4 || i == 0 ? chapters[i].start : chapters[i - 1].start
    }

    public func nextChapter(from seconds: Double) -> Double? {
        guard let i = chapterIndex(at: seconds), chapters.indices.contains(i + 1) else { return nil }
        return chapters[i + 1].start
    }
}
