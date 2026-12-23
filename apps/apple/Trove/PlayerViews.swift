import AVKit
import SwiftUI
import TroveKit

struct MiniPlayer: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    var body: some View {
        let p = session.player
        if let s = session.tv.screen { RemoteBar(screen: s) } else if session.songs.active, let song = session.songs.song { SongBar(song: song) } else if let item = p.item {
            HStack(spacing: 12) {
                Button { router.showPlayer = true } label: {
                    HStack(spacing: 12) {
                        Cover(url: Cover.url(item, session), title: item.title, ratio: 1, radius: 6).frame(width: 42)
                        VStack(alignment: .leading, spacing: 1) {
                            Text(item.title).font(.subheadline.weight(.medium)).lineLimit(1)
                            Text(p.error ?? p.chapter?.title ?? item.byline).font(.caption).foregroundStyle(p.error == nil ? Color.secondary : .red).lineLimit(1)
                        }
                        Spacer(minLength: 0)
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityLabel("Now playing: \(item.title)").accessibilityHint("Opens the player")
                Button("Back 15 seconds", systemImage: "gobackward.15") { p.skip(-15) }
                PlayButton().font(.title2)
                AirPlay(player: p.airplay).frame(width: 26, height: 26)
                TVButton()
                Button("Close player", systemImage: "xmark") { p.close() }.foregroundStyle(.secondary)
            }
            .labelStyle(.iconOnly).buttonStyle(.plain).font(.title3).padding(.horizontal, 12).padding(.vertical, 8)
            .background(.regularMaterial)
            .overlay(alignment: .top) { GeometryReader { g in Rectangle().fill(Theme.accent).frame(width: p.duration > 0 ? g.size.width * p.position / p.duration : 0, height: 2) }.frame(height: 2) }
        }
    }
}

struct PlayButton: View {
    @Environment(AppSession.self) private var session
    var body: some View {
        let p = session.player
        Button { p.toggle() } label: {
            if p.loading { ProgressView() } else { Image(systemName: p.playing ? "pause.fill" : "play.fill").contentTransition(.symbolEffect(.replace)) }
        }.buttonStyle(.plain).accessibilityLabel(p.playing ? "Pause" : "Play")
    }
}

struct PlayerView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var dragging: Double?
    @State private var showChapters = false
    @State private var showMarks = false
    @State private var showQueue = false
    /// Songs, when they're what's on.
    private var song: Song? { session.songs.active ? session.songs.song : nil }
    private var something: Bool { song != nil || session.player.item != nil }

    var body: some View {
        Group { if let s = session.tv.screen { RemoteView(screen: s) } else { here } }
        #if os(macOS)
        .frame(width: 460, height: 700)
        #endif
    }
    private var here: some View {
        GeometryReader { g in
            let size = g.size, fold = Fold.active(g)
            // Side by side when lying down, but not in an iPad's nearly square sheet: a half of that is too narrow.
            if something, fold != nil || (size.width >= (size.height < 560 ? 560 : 700) && size.width > size.height * 0.85) {
                // Stood half open on a table, the cover is on the upright half and the controls lie flat.
                Halves {
                    VStack(spacing: 12) { top; Spacer(minLength: 0); art.frame(maxWidth: 460); Spacer(minLength: 0) }.padding(24)
                } second: {
                    ViewThatFits(in: .vertical) { VStack(spacing: 20) { controls }; ScrollView { VStack(spacing: 14) { controls } } }.padding(24).frame(maxHeight: .infinity)
                }
            } else {
                VStack(spacing: 20) {
                    top
                    if something { art.frame(maxWidth: min(340, max(120, size.height * 0.42))); controls }
                    else { ContentUnavailableView("Nothing playing", systemImage: "headphones") }
                    Spacer(minLength: 0)
                }
                .padding(24).frame(width: size.width)
            }
        }
        .sheet(isPresented: $showChapters) { ChapterList().environment(session) }
        .sheet(isPresented: $showMarks) { BookmarkList().environment(session) }
        .sheet(isPresented: $showQueue) { SongQueueList().environment(session) }
        .modifier(MusicExtras(inPlayer: true))
    }

    private var top: some View {
        HStack {
            Button("Close", systemImage: "chevron.down") { dismiss() }.labelStyle(.iconOnly).font(.title3.bold()).keyboardShortcut(.cancelAction)
            Spacer()
            TVButton().font(.title3)
            AirPlay(player: song == nil ? session.player.airplay : session.songs.airplay).frame(width: 34, height: 34)
        }.buttonStyle(.plain)
    }

    private var art: some View {
        let url: URL? = if let song { session.art(song.albumId, song.cover) } else { session.player.item.flatMap { Cover.url($0, session) } }
        return Cover(url: url, title: song?.album ?? session.player.item?.title ?? "", ratio: 1, radius: 16, maxPixels: 1000).shadow(color: .black.opacity(0.4), radius: 24, y: 12)
    }

    @ViewBuilder private var controls: some View { if let song { SongControls(song: song, showQueue: $showQueue) } else if let item = session.player.item { controls(item) } }
    @ViewBuilder private func controls(_ item: Item) -> some View {
        let p = session.player
        VStack(spacing: 4) {
            Text(item.title).font(.title2.bold()).lineLimit(2).multilineTextAlignment(.center)
            Text(item.byline).foregroundStyle(.secondary).lineLimit(1)
            if let c = p.chapter { Text(c.title).font(.subheadline).foregroundStyle(Theme.accent).lineLimit(1) }
            if let e = p.error { Text(e).font(.footnote).foregroundStyle(.red).multilineTextAlignment(.center) }
        }
        VStack(spacing: 2) {
            Slider(value: .init(get: { dragging ?? p.position }, set: { dragging = $0 }), in: 0...max(1, p.duration)) { editing in
                if !editing, let d = dragging { p.seek(d); dragging = nil }
            }.accessibilityLabel("Position").accessibilityValue("\(clock(p.position)) of \(clock(p.duration))")
            HStack { Text(clock(dragging ?? p.position)); Spacer(); Text("-" + clock((p.duration - (dragging ?? p.position)) / Double(p.rate))) }.font(.caption.monospacedDigit()).foregroundStyle(.secondary)
        }
        HStack(spacing: 30) {
            Button("Previous chapter", systemImage: "backward.end.fill") { p.previousChapter() }.disabled((p.timeline?.chapters.count ?? 0) < 2)
            Button("Back 15 seconds", systemImage: "gobackward.15") { p.skip(-15) }.font(.title)
            PlayButton().font(.system(size: 46)).frame(width: 60, height: 60)
            Button("Forward 30 seconds", systemImage: "goforward.30") { p.skip(30) }.font(.title)
            Button("Next chapter", systemImage: "forward.end.fill") { p.nextChapter() }.disabled(p.timeline?.nextChapter(from: p.position) == nil)
        }.labelStyle(.iconOnly).buttonStyle(.plain).font(.title3)
        HStack(spacing: 22) {
            Menu("\(p.rate.formatted())×") {
                ForEach([0.75, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3] as [Float], id: \.self) { r in Button { p.rate = r } label: { if r == p.rate { Label("\(r.formatted())×", systemImage: "checkmark") } else { Text("\(r.formatted())×") } } }
            }.accessibilityLabel("Speed, \(p.rate.formatted()) times")
            Menu {
                ForEach([5, 15, 30, 45, 60], id: \.self) { m in Button("\(m) minutes") { p.setSleep(minutes: m) } }
                if p.chapter != nil { Button("End of chapter") { p.sleepAtChapterEnd() } }
                if p.sleep != .off { Button("Turn off", role: .destructive) { p.setSleep(minutes: nil) } }
            } label: {
                switch p.sleep {
                case .off: Label("Sleep", systemImage: "moon")
                case .at(let d): Label { Text(d, style: .timer).monospacedDigit() } icon: { Image(systemName: "moon.fill") }
                case .endOfChapter: Label("End of chapter", systemImage: "moon.fill")
                }
            }
            if (p.timeline?.chapters.count ?? 0) > 1 || !p.queue.isEmpty { Button("Chapters", systemImage: "list.bullet") { showChapters = true } }
            Button("Bookmarks", systemImage: "bookmark") { showMarks = true }.labelStyle(.iconOnly).disabled(p.timeline == nil)
        }.fixedSize()
    }
}

struct ChapterList: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        let p = session.player
        NavigationStack {
            ScrollViewReader { scroll in
                List {
                    if !p.queue.isEmpty {
                        Section("Up next") { ForEach(p.queue) { i in HStack { Text(i.title); Spacer(); Button("Remove", systemImage: "minus.circle") { p.dequeue(i.id) }.labelStyle(.iconOnly).buttonStyle(.plain) } } }
                    }
                    Section("Chapters") {
                        ForEach(Array((p.timeline?.chapters ?? []).enumerated()), id: \.offset) { i, c in
                            Button { p.seek(c.start); p.resume(); dismiss() } label: {
                                HStack { Text(c.title).fontWeight(i == p.chapterIndex ? .bold : .regular).foregroundStyle(i == p.chapterIndex ? Theme.accent : .primary); Spacer(); Text(clock(c.start)).monospacedDigit().foregroundStyle(.secondary) }.contentShape(Rectangle())
                            }.buttonStyle(.plain).id(i)
                        }
                    }
                }.onAppear { scroll.scrollTo(p.chapterIndex, anchor: .center) }
            }
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        #if os(macOS)
        .frame(width: 420, height: 520)
        #endif
    }
}

/// Bookmarks in what's playing, the same ones as in the web player.
struct BookmarkList: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var marks: [Bookmark]?
    @State private var problem: String?
    var body: some View {
        let p = session.player
        NavigationStack {
            List {
                Section { Button("Bookmark \(clock(p.position))", systemImage: "bookmark") { add() } } footer: { if let problem { Text(problem).foregroundStyle(.red) } }
                ForEach(marks ?? []) { m in
                    HStack {
                        Button { p.seek(m.seconds ?? 0); p.resume(); dismiss() } label: {
                            HStack { Text(m.title ?? "Bookmark"); Spacer(); Text(clock(m.seconds ?? 0)).monospacedDigit().foregroundStyle(.secondary) }.contentShape(Rectangle())
                        }.buttonStyle(.plain)
                        Button("Delete", systemImage: "trash") { change { try await $0.deleteBookmark(m.id) } }.labelStyle(.iconOnly).buttonStyle(.borderless).foregroundStyle(.secondary)
                    }
                }
            }
            .overlay { if marks == nil, problem == nil { ProgressView() } }
            .navigationTitle("Bookmarks")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .task { await load() }
        #if os(macOS)
        .frame(width: 420, height: 520)
        #endif
    }
    private func add() {
        let p = session.player, at = p.position.rounded(.down)
        guard let id = p.item?.id else { return }
        let title = (p.chapter.map { "\($0.title) · " } ?? "") + clock(at), percent = p.duration > 0 ? at / p.duration * 100 : nil
        change { _ = try await $0.addBookmark(id, locator: "audio:\(Int(at))", title: title, percent: percent) }
    }
    private func change(_ work: @escaping (TroveClient) async throws -> Void) {
        guard let client = session.client else { return }
        Task { do { try await work(client); problem = nil; await load() } catch { problem = error.localizedDescription } }
    }
    private func load() async {
        guard let client = session.client, let id = session.player.item?.id else { return }
        do { marks = try await client.bookmarks(id).filter { $0.seconds != nil }.sorted { $0.seconds! < $1.seconds! } } catch is CancellationError {} catch { problem = error.localizedDescription }
    }
}

/// Sends the sound to a speaker or TV with AirPlay.
#if os(iOS)
struct AirPlay: UIViewRepresentable {
    /// Only the Mac needs to know which one.
    let player: AVPlayer
    func makeUIView(context: Context) -> AVRoutePickerView { let v = AVRoutePickerView(); v.activeTintColor = UIColor(Theme.accent); v.tintColor = .label; return v }
    func updateUIView(_: AVRoutePickerView, context: Context) {}
}
#else
struct AirPlay: NSViewRepresentable {
    let player: AVPlayer
    func makeNSView(context: Context) -> AVRoutePickerView {
        let v = AVRoutePickerView()
        v.isRoutePickerButtonBordered = false
        v.setRoutePickerButtonColor(NSColor(Theme.accent), for: .active)
        v.setRoutePickerButtonColor(.labelColor, for: .normal)
        v.player = player
        return v
    }
    func updateNSView(_ v: AVRoutePickerView, context: Context) { if v.player !== player { v.player = player } }
}
#endif
