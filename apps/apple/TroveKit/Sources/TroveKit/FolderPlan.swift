import Foundation

/// Where each file of a chosen folder goes. A folder of chapters is one series, a folder of
/// tracks one audiobook, and a folder of those folders is many. The same rules are in
/// `web/src/lib/folderPlan.ts` and Android's `FolderPlan.kt`.
public enum FolderPlan {
    /// `parts` are the folders under the chosen one, then the file's own name.
    public struct Place: Equatable, Sendable {
        public let group: String, name: String
        public init(group: String, name: String) { self.group = group; self.name = name }
    }

    public static func accepts(_ name: String, _ type: MediaType) -> Bool {
        let ext = name.lowercased().split(separator: ".").last.map(String.init) ?? ""
        let known = switch type {
        case .comic: ["cbz", "cbr", "cb7", "zip"]
        case .audiobook: ["m4b", "m4a", "mp3", "flac", "ogg", "opus", "aac", "wav"]
        // Notes that come with books are often .txt, so those are only taken when picked by hand.
        default: ["epub", "kepub", "pdf", "mobi", "azw3", "azw", "fb2", "djvu"]
        }
        return !name.hasPrefix(".") && name.contains(".") && known.contains(ext)
    }

    public static func places(_ files: [[String]], in chosen: String, type: MediaType, group typed: String = "") -> [Place] {
        guard type == .comic || type == .audiobook else { return files.map { Place(group: "", name: $0.last ?? "") } }
        let part = type == .comic ? #"^(volumes|chapters|(vol(ume)?|season|chapters?|ch|part)\W*\d.*)$"# : #"^(cd|dis[ck]|part)\W*\d+$"#
        // Which story each is in, and any "CD 1" or "Volume 2" folders passed on the way.
        let split = files.map { f -> (story: [String], parts: [String]) in
            var story = [chosen] + f.dropLast(), parts: [String] = []
            while story.count > 1, story[story.count - 1].range(of: part, options: [.regularExpression, .caseInsensitive]) != nil { parts.insert(story.removeLast(), at: 0) }
            return (story, parts)
        }
        let stories = Set(split.map(\.story))
        let many = stories.contains { $0.count > 1 }
        var names: [String: Int] = [:]
        for s in stories { names[s[s.count - 1].lowercased(), default: 0] += 1 }
        let groups = zip(files, split).map { f, s -> String in
            if !typed.isEmpty { return typed }
            // An M4B is a whole book, and says which one itself.
            if type == .audiobook, f.last?.lowercased().hasSuffix(".m4b") == true { return "" }
            if s.story.count == 1 { return many ? "" : chosen }
            let own = s.story[s.story.count - 1]
            return names[own.lowercased()]! > 1 ? s.story[s.story.count - 2] + " - " + own : own
        }
        var seen: [String: Int] = [:]
        for (f, g) in zip(files, groups) { seen[g + "/" + (f.last ?? "").lowercased(), default: 0] += 1 }
        return zip(zip(files, split), groups).map { fs, g in
            let (f, s) = fs, name = f.last ?? ""
            // Tracks numbered from 1 on every disc have to stay in order, and chapters apart.
            guard !g.isEmpty, !s.parts.isEmpty, type == .audiobook || seen[g + "/" + name.lowercased()]! > 1 else { return Place(group: g, name: name) }
            return Place(group: g, name: s.parts.map(padded).joined(separator: " ") + " - " + name)
        }
    }

    /// "CD 2" as "CD 02", so it comes before "CD 10".
    private static func padded(_ s: String) -> String {
        guard let r = s.range(of: #"\d+"#, options: .regularExpression), s[r].count == 1 else { return s }
        return s.replacingCharacters(in: r, with: "0" + s[r])
    }
}
