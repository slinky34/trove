import SwiftUI
import TroveKit

/// "Sync this series to MangaUpdates" on a story or book page, the same as the web app's: off keeps it
/// out of every tracker. Shows nothing until a tracker for this kind of book is connected.
struct TrackingToggle: View {
    @Environment(AppSession.self) private var session
    let what: TroveClient.Tracked
    let media: MediaType
    let library: Int?
    @State private var all: [Tracker] = []
    @State private var state: TrackingState?
    @State private var problem: String?

    private var isSeries: Bool { if case .series = what { true } else { false } }

    var body: some View {
        Group {
            if let state, !all.isEmpty {
                let on = all.filter { $0.covers(library) }
                if on.isEmpty {
                    Text("Not synced to \(names(all)): this library is turned off for \(all.count == 1 ? "it" : "them") in Settings, under Tracking.")
                        .font(.footnote).foregroundStyle(.secondary)
                } else {
                    let whole = state.bySeries == true
                    VStack(alignment: .leading, spacing: 4) {
                        Toggle(isSeries ? "Sync this series to \(names(on))" : "Sync to \(names(on))", isOn: .init(get: { !state.excluded }, set: { flip($0) })).disabled(whole).tint(Theme.accent)
                        if whole { Text("Off for the whole series.").font(.footnote).foregroundStyle(.secondary) }
                        ForEach(on.filter { $0.lastError != nil }) { t in Text("\(t.label): \(t.lastError ?? "")").font(.footnote).foregroundStyle(.red) }
                        if let problem { Text(problem).font(.footnote).foregroundStyle(.red) }
                    }.font(.subheadline).frame(maxWidth: 420)
                }
            } else { Color.clear.frame(height: 0) }
        }
        .task(id: what) { await load() }
    }

    private func names(_ list: [Tracker]) -> String { list.map { $0.label }.formatted(.list(type: .and)) }
    private func load() async {
        guard let client = session.client, let rows = try? await client.trackers() else { return }
        all = rows.filter { $0.handles(media) }
        if !all.isEmpty { state = try? await client.tracking(what) }
    }
    private func flip(_ on: Bool) {
        let before = state
        state = TrackingState(excluded: !on, bySeries: before?.bySeries); problem = nil
        Task { do { try await session.client?.setTracking(what, on: on) } catch { state = before; problem = error.localizedDescription } }
    }
}

/// Settings → Tracking: your own accounts, kept on the server.
struct TrackingView: View {
    @Environment(AppSession.self) private var session
    @State private var trackers: [Tracker]?
    @State private var libraries: [Library] = []
    @State private var connecting: Tracker?
    @State private var leaving: Tracker?
    @State private var busy: String?
    @State private var notes: [String: String] = [:]
    @State private var problem: String?

    var body: some View {
        Form {
            if let trackers {
                ForEach(trackers) { t in section(t) }
            }
        }
        .formStyle(.grouped).navigationTitle("Tracking")
        .overlay { if trackers == nil { if let problem { Problem(message: problem) { Task { await load() } } } else { ProgressView() } } }
        .task { await load() }
        .refreshable { await load() }
        .sheet(item: $connecting) { t in ConnectTracker(tracker: t) { await load() } }
        .confirmationDialog("Disconnect \(leaving?.label ?? "")?", isPresented: .init(get: { leaving != nil }, set: { if !$0 { leaving = nil } }), presenting: leaving) { t in
            Button("Disconnect", role: .destructive) { act(t) { try await $0.disconnectTracker(t.provider) } }
        } message: { _ in Text("What's already on your list there stays.") }
        .alert("That didn't work", isPresented: .init(get: { problem != nil && trackers != nil }, set: { if !$0 { problem = nil } })) {} message: { Text(problem ?? "") }
    }

    private func section(_ t: Tracker) -> some View {
        Section {
            if t.connected {
                LabeledContent("Account", value: t.username ?? "Connected")
                if let d = t.lastSyncAt { LabeledContent("Last sync", value: d.formatted(date: .abbreviated, time: .shortened)) }
                Toggle("Sync", isOn: .init(get: { t.sync }, set: { on in act(t) { try await $0.updateTracker(t.provider, sync: on, libraries: t.libraryIds) } })).tint(Theme.accent)
                let kinds = libraries.filter { t.media.contains($0.mediaType.rawValue) }
                if t.sync, kinds.count > 1 {
                    ForEach(kinds) { l in
                        Toggle(l.name, isOn: .init(get: { t.covers(l.id) }, set: { choose(t, kinds.map(\.id), l.id, $0) })).tint(Theme.accent)
                            .disabled(t.libraryIds == [l.id])
                    }
                }
                if t.sync { Button(busy == t.provider ? "Syncing…" : "Sync now") { syncNow(t) }.disabled(busy != nil) }
                Button("Disconnect", role: .destructive) { leaving = t }
            } else {
                Button("Connect") { connecting = t }
            }
        } header: { Text(t.label) } footer: {
            VStack(alignment: .leading, spacing: 4) {
                if !t.connected { Text(t.note) }
                if let e = t.lastError { Text(e).foregroundStyle(.red) }
                if let n = notes[t.provider] { Text(n) }
            }
        }
        .disabled(busy == t.provider)
    }

    private func choose(_ t: Tracker, _ every: [Int], _ id: Int, _ on: Bool) {
        var now = Set(t.libraryIds ?? every)
        if on { now.insert(id) } else { now.remove(id) }
        guard !now.isEmpty else { return }
        let list = now.isSuperset(of: every) ? nil : now.sorted()
        act(t) { try await $0.updateTracker(t.provider, sync: t.sync, libraries: list) }
    }
    private func syncNow(_ t: Tracker) {
        act(t) {
            let r = try await $0.syncTracker(t.provider)
            notes[t.provider] = r.checked == 0 ? "Nothing read yet to send." : "Checked your \(r.checked) most recent titles: \(r.sent) sent, \(r.skipped) skipped\(r.failed > 0 ? ", \(r.failed) failed" : "")."
        }
    }
    private func act(_ t: Tracker, _ work: @escaping (TroveClient) async throws -> Void) {
        guard busy == nil, let client = session.client else { return }
        busy = t.provider
        Task { do { try await work(client) } catch { problem = error.localizedDescription }; await load(); busy = nil }
    }
    private func load() async {
        guard let client = session.client else { return }
        if libraries.isEmpty { libraries = (try? await client.libraries()) ?? [] }
        do { trackers = try await client.trackers() } catch is CancellationError {} catch { problem = error.localizedDescription }
    }
}

private struct ConnectTracker: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let tracker: Tracker
    let done: () async -> Void
    @State private var values: [String: String] = [:]
    @State private var busy = false
    @State private var problem: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    ForEach(tracker.fields, id: \.self) { f in
                        let text = Binding(get: { values[f] ?? "" }, set: { values[f] = $0 })
                        Group {
                            if f == "username" { TextField("Username", text: text).textContentType(.username) } else { SecureField(Self.label(f), text: text).textContentType(f == "password" ? .password : nil) }
                        }
                        .autocorrectionDisabled()
                        #if os(iOS)
                        .textInputAutocapitalization(.never)
                        #endif
                    }
                } footer: {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(tracker.note)
                        if let (title, url) = Self.help(tracker.provider) { Link(title, destination: url) }
                    }
                }
                if let problem { Section { Text(problem).foregroundStyle(.red) } }
            }
            .formStyle(.grouped).navigationTitle(tracker.label)
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Connect", action: connect).disabled(busy || tracker.fields.contains { (values[$0] ?? "").isEmpty }) }
            }
        }
        #if os(macOS)
        .frame(minWidth: 420, minHeight: 300)
        #endif
    }

    private func connect() {
        guard let client = session.client else { return }
        busy = true; problem = nil
        Task {
            do { try await client.connectTracker(tracker.provider, values); values = [:]; await done(); dismiss() } catch { problem = error.localizedDescription }
            busy = false
        }
    }
    private static func label(_ f: String) -> String { ["token": "Access token", "password": "Password", "remember_token": "remember_user_token cookie"][f] ?? f }
    private static func help(_ p: String) -> (String, URL)? {
        switch p {
        case "hardcover": ("Get your token from Hardcover", URL(string: "https://hardcover.app/account/api")!)
        case "readwise": ("Get your token from Readwise", URL(string: "https://readwise.io/access_token")!)
        case "anilist": ("Make a token on AniList", URL(string: "https://anilist.co/settings/developer")!)
        default: nil
        }
    }
}
