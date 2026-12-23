import SwiftUI
import TroveKit

struct RequestsView: View {
    @Environment(AppSession.self) private var session
    @State private var kind = RequestKind.book
    @State private var text = ""
    @State private var results: SearchResults?
    @State private var searching = false
    @State private var asked: Set<String> = []
    @State private var requests: [MediaRequest] = []
    @State private var problem: String?

    var body: some View {
        List {
            Section {
                Picker("Kind", selection: $kind) { ForEach(RequestKind.allCases) { Text($0.rawValue.capitalized).tag($0) } }.pickerStyle(.segmented).labelsHidden()
                HStack {
                    TextField("Search for something to add", text: $text).onSubmit { search() }.autocorrectionDisabled()
                    if searching { ProgressView().controlSize(.small) } else { Button("Search") { search() }.disabled(text.trimmingCharacters(in: .whitespaces).isEmpty) }
                }
            }
            if let results {
                Section("Results") {
                    if results.results.isEmpty { Text("Nothing found.").foregroundStyle(.secondary) }
                    ForEach(results.results) { hit in
                        row(cover: hit.cover, title: hit.title, detail: [hit.creator, hit.year, hit.subtitle].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")) {
                            if asked.contains(hit.id) { Label("Requested", systemImage: "checkmark").foregroundStyle(.secondary).font(.caption) }
                            else { Button("Request") { ask(hit) }.buttonStyle(.bordered) }
                        }
                    }
                    ForEach(results.errors ?? [], id: \.self) { Text($0).font(.caption).foregroundStyle(.secondary) }
                }
            }
            let waiting = requests.filter { $0.status == "pending" }, rest = requests.filter { $0.status != "pending" }
            if !waiting.isEmpty {
                Section(session.user?.isAdmin == true ? "Waiting for you" : "Waiting for approval") {
                    ForEach(waiting) { r in
                        row(cover: r.coverUrl, title: r.title, detail: line(r)) {
                            if session.user?.isAdmin == true {
                                HStack {
                                    Button("Mark available", systemImage: "books.vertical.circle.fill") { act { try await $0.markAvailable(r.id) } }.foregroundStyle(Theme.accent)
                                        .help("It's in the library already: nothing is downloaded")
                                    Button("Approve", systemImage: "checkmark.circle.fill") { act { _ = try await $0.decide(r.id, approve: true) } }.foregroundStyle(.green)
                                    Button("Decline", systemImage: "xmark.circle.fill") { act { _ = try await $0.decide(r.id, approve: false) } }.foregroundStyle(.red)
                                }.labelStyle(.iconOnly).buttonStyle(.plain).font(.title2)
                            } else { Button("Withdraw", role: .destructive) { act { try await $0.withdraw(r.id) } }.font(.caption) }
                        }
                    }
                }
            }
            if !rest.isEmpty {
                Section("Requests") { ForEach(rest) { r in row(cover: r.coverUrl, title: r.title, detail: line(r)) { Text(r.status.capitalized).font(.caption.bold()).foregroundStyle(tint(r.status)) } } }
            }
        }
        .navigationTitle("Requests")
        .refreshable { await load() }
        .task { await load() }
        .onChange(of: kind) { results = nil; if !text.isEmpty { search() } }
        .alert("That didn't work", isPresented: .init(get: { problem != nil }, set: { if !$0 { problem = nil } })) {} message: { Text(problem ?? "") }
    }

    private func line(_ r: MediaRequest) -> String {
        [r.kind.capitalized, r.creator, session.user?.isAdmin == true ? r.requestedBy.map { "for \($0)" } : nil, r.inLibrary == true ? "already in the library" : nil, r.status == "failed" || r.status == "declined" ? r.note : nil].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }
    private func tint(_ s: String) -> Color { switch s { case "available": .green; case "failed", "declined": .red; default: .secondary } }

    private func row(cover: String?, title: String, detail: String, @ViewBuilder trailing: () -> some View) -> some View {
        HStack(spacing: 12) {
            Cover(url: cover.flatMap(coverURL), title: title, ratio: 2 / 3, radius: 5, maxPixels: 200).frame(width: 40)
            VStack(alignment: .leading, spacing: 2) { Text(title).lineLimit(2); Text(detail).font(.caption).foregroundStyle(.secondary).lineLimit(2) }
            Spacer(minLength: 8)
            trailing()
        }
    }
    /// Some covers come through the server, as a path.
    private func coverURL(_ s: String) -> URL? {
        guard s.hasPrefix("/"), let base = session.client?.baseURL else { return URL(string: s) }
        return URL(string: base.absoluteString + s)
    }

    private func search() {
        let q = text.trimmingCharacters(in: .whitespaces), k = kind
        guard !q.isEmpty, let client = session.client else { return }
        searching = true
        Task {
            do { let r = try await client.searchRequests(k, q); if k == kind { results = r } } catch { problem = error.localizedDescription }
            searching = false
        }
    }
    private func ask(_ hit: SearchHit) { let k = kind; act { _ = try await $0.request(k, hit); asked.insert(hit.id) } }
    private func act(_ work: @escaping (TroveClient) async throws -> Void) {
        Task { guard let c = session.client else { return }; do { try await work(c) } catch { problem = error.localizedDescription }; await load() }
    }
    private func load() async { if let r = try? await session.client?.requests() { requests = r } }
}

struct SettingsView: View {
    @Environment(AppSession.self) private var session
    @State private var confirm = false
    @State private var tv = false
    @State private var reporting = false
    var body: some View {
        Form {
            Section("Signed in") {
                LabeledContent("Account", value: session.user?.name ?? "—")
                LabeledContent("Server", value: session.client?.baseURL.absoluteString ?? "")
                LabeledContent("Connection", value: session.offline ? "Can't reach the server" : session.version.map { "Trove \($0)" } ?? "Connected")
            }
            if let v = session.version, TroveClient.older(v) {
                Section { Label("Update your server", systemImage: "arrow.up.circle.fill").foregroundStyle(Theme.accent) } footer: { Text("It has Trove \(v). Some of this app needs \(TroveClient.needs) or newer, like signing in a TV and using this device as its remote. Everything else works.") }
            }
            if session.client != nil { Section { Picker("Home style", selection: Binding { session.bookshelf } set: { session.choose(bookshelf: $0) }) { Text("Dashboard").tag(false); Text("Bookshelf").tag(true) } } footer: { Text("The website uses the same choice.") } }
            if session.client != nil {
                Section { NavigationLink("Tracking", value: Route.tracking) } footer: { Text("Keep MangaUpdates, AniList, Hardcover and others up to date as you read.") }
            }
            if session.client != nil, session.ownLibraries {
                Section { NavigationLink("My libraries", value: Route.mine) } footer: { Text("Add your own books, comics and audiobooks, from this device or Google Drive.") }
            }
            if session.client != nil { Section { Button("Sign in a TV") { tv = true } } footer: { Text("Approve the code Trove shows on an Apple TV.") } }
            Section("Downloads") {
                NavigationLink(value: Route.downloads) { LabeledContent("On this device", value: session.downloads.totalBytes.formatted(.byteCount(style: .file))) }
                if session.hasMusic { NavigationLink(value: Route.keptMusic) { LabeledContent("Music", value: session.music.total.formatted(.byteCount(style: .file))) } }
            }
            if let url = session.client?.baseURL { Section { Link("Open Trove on the web", destination: url) } footer: { Text("Libraries, metadata, sources and users are managed there.") } }
            Section { Button("Report a problem") { reporting = true } } footer: { Text("Write what went wrong and send it to whoever invited you.") }
            Section { Button("Sign out", role: .destructive) { confirm = true } }
            Section { LabeledContent("Version", value: "\(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "") (\(Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? ""))") } footer: { Text("EPUBs are laid out with epub.js (BSD) and JSZip (MIT).") }
        }
        .formStyle(.grouped).navigationTitle("Settings")
        .sheet(isPresented: $reporting) { ReportView().environment(session) }
        .sheet(isPresented: $tv) { TVCodeView().environment(session) }
        .confirmationDialog("Sign out of Trove?", isPresented: $confirm) {
            Button("Sign out, keep downloads") { session.signOut(removeDownloads: false) }
            Button("Sign out and remove downloads", role: .destructive) { session.signOut(removeDownloads: true) }
        }
    }
}
