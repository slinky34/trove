import SwiftUI
import TroveKit

/// Picks the TV to play on. There only while a TV has Trove open.
struct TVButton: View {
    @Environment(AppSession.self) private var session
    var body: some View {
        let tv = session.tv
        if !tv.screens.isEmpty {
            Menu {
                ForEach(tv.screens) { s in Button { tv.pick(s.id) } label: { Label(s.name, systemImage: s.id == tv.picked ? "checkmark" : "appletv") } }
                Button { tv.pick(nil) } label: { Label("This device", systemImage: tv.picked == nil ? "checkmark" : "speaker.wave.2") }
            } label: {
                Label(tv.screen.map { "Playing on \($0.name)" } ?? "Play on a TV", systemImage: tv.picked == nil ? "appletv" : "appletv.fill").labelStyle(.iconOnly).foregroundStyle(tv.picked == nil ? Color.primary : Theme.accent)
            }.menuIndicator(.hidden).fixedSize()
        }
    }
}

extension AppSession {
    func picture(_ n: NowOnTV) -> URL? {
        if let id = n.albumId { return art(id, n.cover) }
        return n.itemId.flatMap { client?.coverURL($0) }
    }
}
extension NowOnTV {
    var ratio: CGFloat { kind == .comic ? 2 / 3 : 1 }
    var isSound: Bool { kind == .audio || kind == .song }
}

/// Under every page while this device is a TV's remote.
struct RemoteBar: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let screen: TVScreen
    var body: some View {
        let tv = session.tv, n = screen.now
        HStack(spacing: 16) {
            Button { router.showPlayer = true } label: {
                HStack(spacing: 12) {
                    if n.kind == .none { Image(systemName: "appletv").font(.title3).frame(width: 42, height: 42) }
                    else { Cover(url: session.picture(n), title: "", ratio: n.ratio, radius: 6, maxPixels: 200).frame(width: n.kind == .comic ? 30 : 42) }
                    VStack(alignment: .leading, spacing: 1) {
                        Text(n.kind == .none ? "Nothing is on yet" : n.title).font(.subheadline.weight(.medium)).lineLimit(1)
                        Text(tv.problem ?? "On \(screen.name)").font(.caption).foregroundStyle(tv.problem == nil ? Theme.accent : .red).lineLimit(1)
                    }
                    Spacer(minLength: 0)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityHint("Opens the remote")
            if n.isSound { Button(n.playing ? "Pause" : "Play", systemImage: n.playing ? "pause.fill" : "play.fill") { tv.tap(.init(.toggle)) }.font(.title2).frame(width: 28) }
            TVButton()
        }
        .labelStyle(.iconOnly).buttonStyle(.plain).font(.title3).padding(.horizontal, 12).padding(.vertical, 8)
        .background(.regularMaterial)
    }
}

/// The player's screen while this device is a TV's remote.
struct RemoteView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let screen: TVScreen
    @State private var dragging: Double?

    var body: some View {
        let tv = session.tv, n = screen.now
        GeometryReader { g in
            ScrollView {
                VStack(spacing: 20) {
                    ZStack {
                        Text("On \(screen.name)").font(.subheadline).foregroundStyle(.secondary).lineLimit(1).padding(.horizontal, 50)
                        HStack {
                            Button("Close", systemImage: "chevron.down") { dismiss() }.labelStyle(.iconOnly).font(.title3.bold()).keyboardShortcut(.cancelAction)
                            Spacer()
                            TVButton().font(.title3)
                        }.buttonStyle(.plain)
                    }
                    if n.kind == .none {
                        ContentUnavailableView("Nothing is on yet", systemImage: "appletv", description: Text("Pick something in Trove here and it plays on \(screen.name).")).padding(.top, 60)
                    } else {
                        Cover(url: session.picture(n), title: n.title, ratio: n.ratio, radius: 16, maxPixels: 1000).frame(maxWidth: min(340, max(120, g.size.height * 0.42)) * n.ratio).shadow(color: .black.opacity(0.4), radius: 24, y: 12)
                        VStack(spacing: 4) {
                            Text(n.title).font(.title2.bold()).lineLimit(2).multilineTextAlignment(.center)
                            if !n.subtitle.isEmpty { Text(n.subtitle).foregroundStyle(.secondary).lineLimit(1) }
                            if !n.chapter.isEmpty { Text(n.chapter).font(.subheadline).foregroundStyle(Theme.accent).lineLimit(1) }
                        }
                    }
                    if let p = tv.problem { Text(p).font(.footnote).foregroundStyle(.red).multilineTextAlignment(.center) }
                    if n.isSound { sound(tv, n) }
                    if n.kind == .comic { pages(tv, n) }
                    if n.kind != .none {
                        HStack(spacing: 26) {
                            if n.kind == .audio {
                                Menu("\(n.rate.formatted())×") { ForEach([0.75, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3], id: \.self) { r in Button("\(r.formatted())×") { tv.tap(.init(.rate, value: r)) } } }.accessibilityLabel("Speed, \(n.rate.formatted()) times")
                            }
                            Button("Stop on the TV", systemImage: "stop.fill") { tv.tap(.init(.close)) }
                        }.fixedSize()
                    }
                }
                .frame(maxWidth: 520).padding(24).frame(maxWidth: .infinity)
            }
        }
    }

    @ViewBuilder private func sound(_ tv: TVRemote, _ n: NowOnTV) -> some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { t in
            let at = dragging ?? tv.position(screen, at: t.date)
            VStack(spacing: 2) {
                Slider(value: .init(get: { min(at, max(1, n.duration)) }, set: { dragging = $0 }), in: 0...max(1, n.duration)) { editing in
                    if !editing, let d = dragging { tv.tap(.init(.seek, value: d)); dragging = nil }
                }.accessibilityLabel("Position").accessibilityValue("\(clock(at)) of \(clock(n.duration))")
                HStack { Text(clock(at)); Spacer(); Text(clock(n.duration)) }.font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
        }
        HStack(spacing: 30) {
            Button(n.kind == .song ? "Previous" : "Previous chapter", systemImage: "backward.end.fill") { tv.tap(.init(.previous)) }
            Button("Back 15 seconds", systemImage: "gobackward.15") { tv.tap(.init(.skip, value: -15)) }.font(.title)
            Button(n.playing ? "Pause" : "Play", systemImage: n.playing ? "pause.fill" : "play.fill") { tv.tap(.init(.toggle)) }.font(.system(size: 46)).frame(width: 60, height: 60)
            Button("Forward 30 seconds", systemImage: "goforward.30") { tv.tap(.init(.skip, value: 30)) }.font(.title)
            Button(n.kind == .song ? "Next" : "Next chapter", systemImage: "forward.end.fill") { tv.tap(.init(.next)) }
        }.labelStyle(.iconOnly).buttonStyle(.plain).font(.title3)
    }

    @ViewBuilder private func pages(_ tv: TVRemote, _ n: NowOnTV) -> some View {
        if let p = n.page { Text("Page \(p)" + (n.pages.map { " of \($0)" } ?? "")).foregroundStyle(.secondary) }
        HStack(spacing: 12) {
            Button { tv.tap(.init(.previous)) } label: { Label("Back", systemImage: "chevron.left").frame(maxWidth: .infinity, minHeight: 80) }.buttonStyle(.bordered).keyboardShortcut(.leftArrow, modifiers: [])
            Button { tv.tap(.init(.next)) } label: { Label("Next", systemImage: "chevron.right").frame(maxWidth: .infinity, minHeight: 80) }.buttonStyle(.borderedProminent).keyboardShortcut(.rightArrow, modifiers: [])
        }
    }
}

/// Approves the code an Apple TV shows, so nothing is typed with its remote.
struct TVCodeView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var code = ""
    @State private var name: String?
    @State private var problem: String?
    @State private var busy = false
    var body: some View {
        NavigationStack {
            Form {
                if let name {
                    Section { Text("Sign in “\(name)”?").font(.headline); Button("Sign it in") { act { try await $0.approveTV(code, true); dismiss() } }; Button("Don't", role: .destructive) { act { try await $0.approveTV(code, false); dismiss() } } }
                        footer: { Text("It will be signed in as \(session.user?.name ?? "you"). Only approve a TV you're looking at.") }.disabled(busy)
                } else {
                    Section {
                        TextField("Code", text: $code).font(.title2.monospaced()).autocorrectionDisabled()
                            #if os(iOS)
                            .textInputAutocapitalization(.characters)
                            #endif
                            .onSubmit(check) // tidied when it's used: changing it while someone types fast loses letters
                        Button("Check", action: check).disabled(TroveClient.tidyCode(code).count != 6 || busy)
                    } footer: { Text("Open Trove on your Apple TV and type the code it shows.") }
                }
                if let problem { Text(problem).foregroundStyle(.red) }
            }
            .formStyle(.grouped).navigationTitle("Sign in a TV")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        }
        #if os(macOS)
        .frame(width: 420, height: 300)
        #endif
    }
    private func check() { if TroveClient.tidyCode(code).count == 6 { act { name = try await $0.waitingTV(code) } } }
    private func act(_ work: @escaping (TroveClient) async throws -> Void) {
        guard let client = session.client else { return }
        busy = true; problem = nil
        Task {
            do { try await work(client) } catch TroveError.http(404, _) { problem = "There's no TV waiting with that code. Check it, or get a new one on the TV."; name = nil } catch { problem = error.localizedDescription }
            busy = false
        }
    }
}
