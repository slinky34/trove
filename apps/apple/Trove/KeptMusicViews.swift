import SwiftUI
import TroveKit

/// Downloads an album, a playlist or the favourites, and shows how far that is.
struct KeepButton: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let key: String
    let group: () async throws -> KeptMusic.Group?
    @State private var asking = false
    @State private var busy = false
    var body: some View {
        let kept = session.music.group(key), done = kept.map { session.music.done($0) } ?? 0, all = kept?.songs.count ?? 0
        Button {
            if kept != nil { asking = true; return }
            guard let client = session.client, !busy else { return }
            busy = true
            Task {
                do { if let g = try await group(), !g.songs.isEmpty { session.music.keep(g, client: client) } else { router.say("Nothing to download") } } catch { router.say(error.localizedDescription) }
                busy = false
            }
        } label: {
            if busy { ProgressView().controlSize(.small) }
            else if kept == nil { Image(systemName: "arrow.down.circle") }
            else if done >= all { Image(systemName: "arrow.down.circle.fill").foregroundStyle(Theme.accent) }
            else { ProgressView(value: Double(done), total: Double(max(all, 1))).progressViewStyle(.circular).controlSize(.small) }
        }
        .accessibilityLabel(kept == nil ? "Download" : done >= all ? "Downloaded" : "Downloading, \(done) of \(all)")
        .help(kept == nil ? "Download" : "Remove the download")
        .disabled(session.offline && kept == nil)
        .confirmationDialog(done >= all ? "Remove this download?" : "Stop this download?", isPresented: $asking, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { session.music.remove(key) }
        } message: { Text("The songs stay in your library.") }
    }
}

/// How a download stands, in words.
@MainActor private func standing(_ g: KeptMusic.Group, _ m: KeptMusic) -> String {
    let done = m.done(g), lost = Set(g.songs.map(\.id)).filter { m.failed[$0] != nil }.count
    let size = m.size(g).formatted(.byteCount(style: .file))
    if done >= g.songs.count { return "\(count(done, "song")) · \(size)" }
    return "\(done) of \(count(g.songs.count, "song"))" + (lost > 0 ? " · \(lost) couldn't be downloaded" : "")
}

/// Everything kept here, which plays with no connection.
struct KeptMusicView: View {
    @Environment(AppSession.self) private var session
    @State private var asking = false
    var body: some View {
        let m = session.music
        List {
            if let s = m.stopped { Text(s).font(.subheadline).foregroundStyle(.secondary) }
            if !m.here.isEmpty { Button("Shuffle everything here", systemImage: "shuffle") { session.songs.play(m.here, shuffle: true) } }
            KeptRows()
            if !m.groups.isEmpty { Button("Remove all downloaded music", systemImage: "trash", role: .destructive) { asking = true } }
        }
        .listStyle(.plain)
        .overlay { if m.groups.isEmpty { ContentUnavailableView("No music downloaded", systemImage: "arrow.down.circle", description: Text("Open an album, a playlist or your favourites and tap the download button. A single song has it in its menu.")) } }
        .navigationTitle("Downloaded music")
        .confirmationDialog("Remove all downloaded music?", isPresented: $asking, titleVisibility: .visible) { Button("Remove \(m.total.formatted(.byteCount(style: .file)))", role: .destructive) { m.removeAll() } } message: { Text("The songs stay in your library.") }
    }
}
struct KeptRows: View {
    @Environment(AppSession.self) private var session
    var body: some View {
        let m = session.music
        ForEach(m.groups) { g in
            NavigationLink(value: Route.keptSongs(g.key)) {
                HStack(spacing: 12) {
                    Cover(url: session.art(g.cover), title: g.title, ratio: 1, radius: 6, maxPixels: 200).frame(width: 52)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(g.title).lineLimit(1)
                        Text("\(g.under) · \(standing(g, m))").font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        if m.busy, m.done(g) < g.songs.count { ProgressView(value: Double(m.done(g)), total: Double(max(1, g.songs.count))) }
                    }
                }
            }
        }.onDelete { i in for k in i.map({ m.groups[$0].key }) { m.remove(k) } }
    }
}
struct KeptSongsView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let key: String
    @State private var asking = false
    var body: some View {
        let m = session.music, g = m.group(key), here = (g?.songs ?? []).filter { m.file($0.id) != nil }
        List {
            if let g {
                VStack(alignment: .leading, spacing: 10) { Text("\(g.under) · \(standing(g, m))").font(.subheadline).foregroundStyle(.secondary); PlayButtons(songs: here) }.listRowSeparator(.hidden)
                ForEach(Array(g.songs.enumerated()), id: \.offset) { _, s in
                    if let at = here.firstIndex(where: { $0.id == s.id }) { SongRow(song: s) { session.songs.play(here, at: at) } } else {
                        VStack(alignment: .leading, spacing: 2) { Text(s.title).lineLimit(1); Text(m.failed[s.id] ?? "Waiting to download").font(.caption).lineLimit(2) }.foregroundStyle(.secondary).padding(.leading, 56)
                    }
                }
            }
        }
        .listStyle(.plain).navigationTitle(g?.title ?? "Downloaded music").inline()
        .toolbar { if g != nil { Button("Remove the download", systemImage: "trash") { asking = true } } }
        .confirmationDialog("Remove this download?", isPresented: $asking, titleVisibility: .visible) { Button("Remove", role: .destructive) { m.remove(key); dismiss() } } message: { Text("The songs stay in your library.") }
    }
}
