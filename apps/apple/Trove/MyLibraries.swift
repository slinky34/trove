import AuthenticationServices
import SwiftUI
import TroveKit
import UniformTypeIdentifiers

extension MediaType {
    fileprivate static let own: [MediaType] = [.book, .comic, .audiobook]
    fileprivate var formats: String {
        switch self { case .comic: "CBZ, CBR, CB7 or ZIP"; case .audiobook: "M4B, MP3, M4A, FLAC or OGG"; default: "EPUB, PDF, MOBI, AZW3 or FB2" }
    }
}
private func size(_ bytes: Int64) -> String { bytes.formatted(.byteCount(style: .file)) }

/// Files on their way to the server. It outlives the screen that started them.
@MainActor @Observable
final class Uploads {
    static let shared = Uploads()
    struct Entry: Identifiable { let id = UUID(); let library: Int; let name: String; var sent = 0.0; var done = false; var problem: String? }
    private(set) var entries: [Entry] = []
    private(set) var running = false
    private(set) var reading = false
    private struct Job { let id: UUID, file: URL, place: FolderPlan.Place, access: Access }
    private var waiting: [Job] = []

    /// Leave to read what was picked, kept until its last file is sent. For a folder it covers what's inside.
    private final class Access: Sendable {
        let url: URL, opened: Bool
        init(_ url: URL) { self.url = url; opened = url.startAccessingSecurityScopedResource() }
        deinit { if opened { url.stopAccessingSecurityScopedResource() } }
    }

    func of(_ library: Int) -> [Entry] { entries.filter { $0.library == library } }
    func clear(_ library: Int) { entries.removeAll { $0.library == library && ($0.done || $0.problem != nil) } }

    /// Files, folders or both. Answers with what to tell the person if a folder held nothing to add.
    func add(_ picked: [URL], to library: Int, type: MediaType, group: String, client: TroveClient) async -> String? {
        reading = true
        var empty: [String] = []
        for url in picked {
            let access = Access(url)
            let found = await Task.detached { Self.look(url, type, group) }.value
            if found.isEmpty { empty.append(url.lastPathComponent) }
            for (file, place) in found {
                let e = Entry(library: library, name: place.name)
                entries.append(e); waiting.append(Job(id: e.id, file: file, place: place, access: access))
            }
        }
        reading = false
        if !waiting.isEmpty { send(client) }
        return empty.isEmpty ? nil : "There are no \(type.label.lowercased()) in \(empty.formatted()). This library takes \(type.formats)."
    }

    nonisolated private static func look(_ url: URL, _ type: MediaType, _ group: String) -> [(URL, FolderPlan.Place)] {
        guard (try? url.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true else { return [(url, .init(group: group, name: url.lastPathComponent))] }
        let base = url.standardizedFileURL.pathComponents.count
        let all = FileManager.default.enumerator(at: url, includingPropertiesForKeys: [.isRegularFileKey], options: [.skipsHiddenFiles, .skipsPackageDescendants])
        let files = (all?.allObjects as? [URL] ?? [])
            .filter { FolderPlan.accepts($0.lastPathComponent, type) && (try? $0.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true }
            .sorted { $0.path.localizedStandardCompare($1.path) == .orderedAscending }
        return Array(zip(files, FolderPlan.places(files.map { Array($0.standardizedFileURL.pathComponents.dropFirst(base)) }, in: url.lastPathComponent, type: type, group: group)))
    }

    private func send(_ client: TroveClient) {
        guard !running else { return }
        running = true; keepAwake(true)
        Task {
            // One after another: they share the connection.
            while let job = waiting.first {
                waiting.removeFirst()
                let id = job.id
                guard let library = entries.first(where: { $0.id == id })?.library else { continue }
                do {
                    try await client.upload(job.file, as: job.place.name, to: library, group: job.place.group) { p in Task { @MainActor in self.change(id) { $0.sent = p } } }
                    change(id) { $0.done = true }
                } catch { change(id) { $0.problem = error.localizedDescription } }
            }
            running = false; keepAwake(false)
        }
    }
    private func change(_ id: UUID, _ edit: (inout Entry) -> Void) { if let i = entries.firstIndex(where: { $0.id == id }) { edit(&entries[i]) } }
    private func keepAwake(_ on: Bool) {
        #if os(iOS)
        UIApplication.shared.isIdleTimerDisabled = on
        #endif
    }
}

/// Libraries of your own: private until you share them.
struct MyLibrariesView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @Environment(\.webAuthenticationSession) private var web
    @State private var mine: MyLibraries?
    @State private var drive: DriveStatus?
    @State private var adding = false
    @State private var leaving = false
    @State private var problem: String?
    @State private var alert: String?

    var body: some View {
        Form {
            if let mine {
                Section {
                    ForEach(mine.libraries) { l in
                        NavigationLink(value: Route.myLibrary(l.id)) {
                            LabeledContent { Image(systemName: l.shared ? "person.2.fill" : "lock.fill").accessibilityLabel(l.shared ? "Shared with everyone" : "Only you") } label: {
                                Label { Text(l.name); Text("\(l.itemCount) \(l.itemCount == 1 ? "item" : "items")").font(.caption).foregroundStyle(.secondary) } icon: { Image(systemName: l.mediaType.symbol) }
                            }
                        }
                    }
                    if mine.allowed { Button("New library", systemImage: "plus") { adding = true } }
                } footer: {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(mine.allowed ? "Only you see your libraries, unless you share one." : "This account can't make or fill libraries of its own. Ask the server's admin.")
                        if mine.usedBytes > 0 { Text("Using \(size(mine.usedBytes))\(mine.limitBytes.map { " of \(size($0))" } ?? "").") }
                    }
                }
                if mine.allowed, let drive { account(drive) }
            }
        }
        .formStyle(.grouped).navigationTitle("My libraries")
        .overlay { if mine == nil { if let problem { Problem(message: problem) { Task { await load() } } } else { ProgressView() } } }
        .task(id: router.changes) { await load() }
        .refreshable { await load() }
        .sheet(isPresented: $adding) { NewLibraryView().environment(session).environment(router) }
        .confirmationDialog("Disconnect Google Drive?", isPresented: $leaving, titleVisibility: .visible) {
            Button("Disconnect", role: .destructive) { act { try await $0.disconnectDrive() } }
        } message: { Text("What was already copied stays in your libraries.") }
        .alert("That didn't work", isPresented: .init(get: { alert != nil }, set: { if !$0 { alert = nil } })) {} message: { Text(alert ?? "") }
    }

    private func account(_ d: DriveStatus) -> some View {
        Section {
            if d.connected {
                LabeledContent("Connected", value: d.account ?? "")
                Button("Disconnect", role: .destructive) { leaving = true }
            } else if d.available {
                Button("Connect Google Drive") { connect() }
            }
        } header: { Text("Google Drive") } footer: {
            VStack(alignment: .leading, spacing: 4) {
                if d.connected { Text("Open a library to pick the folder it's filled from.") }
                else if d.available { Text("Pick a folder for a library, and Trove copies what's in it\(d.checkMinutes > 0 ? " and looks for new files about every \(d.checkMinutes) minutes" : ""). It can only read your Drive.") }
                else { Text("The server's admin hasn't set this up yet. It's in Trove on the web, under Settings, Libraries.") }
                if let e = d.error { Text(e).foregroundStyle(.red) }
            }
        }
    }

    private func connect() {
        act { client in
            let attempt = try await client.connectDrive()
            try await client.finishDrive(attempt, callback: try await web.authenticate(using: attempt.url, callbackURLScheme: "trove", preferredBrowserSession: nil))
        }
    }
    private func act(_ work: @escaping @MainActor (TroveClient) async throws -> Void) {
        Task {
            guard let client = session.client else { return }
            do { try await work(client) } catch let e as ASWebAuthenticationSessionError where e.code == .canceledLogin {} catch { alert = error.localizedDescription }
            await load()
        }
    }
    private func load() async {
        guard let client = session.client else { return }
        do { mine = try await client.myLibraries(); drive = try? await client.drive() } catch is CancellationError {} catch { problem = needsUpdate(error) }
    }
}

/// Servers before 0.38 don't know the address.
private func needsUpdate(_ error: Error) -> String {
    if case TroveError.http(let code, _) = error, code == 404 || code == 405 { return "Libraries of your own need Trove 0.38 or later on your server." }
    return error.localizedDescription
}

private struct NewLibraryView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var type = MediaType.book
    @State private var shared = false
    @State private var busy = false
    @State private var problem: String?

    private var fallback: String { "My \(type.label.lowercased())" }
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Picker("Holds", selection: $type) { ForEach(MediaType.own, id: \.self) { Text($0.label).tag($0) } }.pickerStyle(.segmented).labelsHidden()
                    TextField("Name", text: $name, prompt: Text(fallback))
                }
                Section { Toggle("Share with everyone", isOn: $shared).tint(Theme.accent) } footer: { Text(shareNote(shared)) }
                if let problem { Section { Text(problem).foregroundStyle(.red) } }
            }
            .formStyle(.grouped).navigationTitle("New library")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Make", action: make).disabled(busy) }
            }
        }
        #if os(macOS)
        .frame(minWidth: 420, minHeight: 300)
        #endif
    }
    private func make() {
        guard let client = session.client else { return }
        busy = true; problem = nil
        let title = name.trimmingCharacters(in: .whitespacesAndNewlines)
        Task {
            do { try await client.createLibrary(name: title.isEmpty ? fallback : title, type: type, shared: shared); router.changes += 1; dismiss() } catch { problem = error.localizedDescription }
            busy = false
        }
    }
}
private func shareNote(_ on: Bool) -> String { on ? "Everyone on this server can read and listen. Only you can change it." : "Only you can see what's in it." }

/// One library of your own: add files, share it, fill it from Google Drive.
struct MyLibraryView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @Environment(\.dismiss) private var dismiss
    let id: Int
    @State private var library: MyLibrary?
    @State private var allowed = true
    @State private var drive: DriveStatus?
    @State private var problem: String?
    @State private var alert: String?
    @State private var choosing = false
    /// Which the chooser is for. A Mac's takes both at once.
    @State private var folders = false
    @State private var picking = false
    @State private var renaming = false
    @State private var deleting = false
    @State private var name = ""
    @State private var group = ""
    private let uploads = Uploads.shared

    var body: some View {
        let mine = uploads.of(id)
        Form {
            if let l = library {
                Section {
                    LabeledContent(l.mediaType.label, value: "\(l.itemCount) \(l.itemCount == 1 ? "item" : "items")\(l.sizeBytes > 0 ? ", " + size(l.sizeBytes) : "")")
                    if l.busy { HStack { ProgressView().controlSize(.small); Text("Adding what's new…").foregroundStyle(.secondary) } }
                }
                if allowed { add(l, mine) }
                Section { Toggle("Share with everyone", isOn: .init(get: { l.shared }, set: { on in act { try await $0.updateLibrary(id, shared: on) } })).tint(Theme.accent) } footer: { Text(shareNote(l.shared)) }
                folder(l)
                Section { Button("Rename") { name = l.name; renaming = true }; Button("Delete library", role: .destructive) { deleting = true } }
            }
        }
        .formStyle(.grouped).navigationTitle(library?.name ?? "")
        .overlay { if library == nil { if let problem { Problem(message: problem) { Task { await load() } } } else { ProgressView() } } }
        .task { await load() }
        .refreshable { await load() }
        // While something is being added, keep the count current.
        .task(id: library?.busy) {
            guard library?.busy == true else { return }
            while !Task.isCancelled, library?.busy == true { try? await Task.sleep(for: .seconds(2)); await load() }
            if !Task.isCancelled { router.changes += 1 }
        }
        .onChange(of: mine.filter(\.done).count) { Task { await load() } }
        .fileImporter(isPresented: $choosing, allowedContentTypes: kinds, allowsMultipleSelection: true) { result in
            switch result {
            case .success(let picked): if let c = session.client, let l = library { Task { alert = await uploads.add(picked, to: id, type: l.mediaType, group: group.trimmingCharacters(in: .whitespacesAndNewlines), client: c) } }
            case .failure(let e): alert = e.localizedDescription
            }
        }
        .sheet(isPresented: $picking) { DriveFolderPicker { f in act { try await $0.setDriveFolder(id, f.id) } }.environment(session) }
        .alert("Rename library", isPresented: $renaming) {
            TextField("Name", text: $name)
            Button("Cancel", role: .cancel) {}
            Button("Save") { let n = name.trimmingCharacters(in: .whitespacesAndNewlines); if !n.isEmpty { act { try await $0.updateLibrary(id, name: n) } } }
        }
        .confirmationDialog("Delete “\(library?.name ?? "")” and everything in it?", isPresented: $deleting, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { act({ try await $0.deleteLibrary(id) }, then: { dismiss() }) }
        } message: { Text("The files are deleted from the server and can't be brought back.") }
        .alert("That didn't work", isPresented: .init(get: { alert != nil }, set: { if !$0 { alert = nil } })) {} message: { Text(alert ?? "") }
    }

    private var kinds: [UTType] {
        #if os(macOS)
        [.item, .folder]
        #else
        folders ? [.folder] : [.item]
        #endif
    }

    private func add(_ l: MyLibrary, _ mine: [Uploads.Entry]) -> some View {
        Section {
            if l.mediaType != .book { TextField(l.mediaType == .comic ? "Series (optional)" : "Audiobook name (optional)", text: $group) }
            #if os(macOS)
            Button("Choose files or folders", systemImage: "square.and.arrow.up") { choosing = true }
            #else
            Button("Choose files", systemImage: "square.and.arrow.up") { folders = false; choosing = true }
            Button("Choose a folder", systemImage: "folder") { folders = true; choosing = true }
            #endif
            if uploads.reading { HStack { ProgressView().controlSize(.small); Text("Looking through the folder…").foregroundStyle(.secondary) } }
            if mine.count > 20 { Text("\(mine.filter(\.done).count) of \(mine.count) uploaded").monospacedDigit().foregroundStyle(.secondary) }
            // In a long list, what's left matters more than what's done.
            ForEach(mine.count > 20 ? Array(mine.filter { !$0.done }.prefix(20)) : mine) { u in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(u.name).lineLimit(1).truncationMode(.middle)
                        Spacer()
                        if u.done { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green).accessibilityLabel("Uploaded") }
                        else if u.problem == nil { Text("\(Int(u.sent * 100))%").monospacedDigit().foregroundStyle(.secondary) }
                    }
                    if let p = u.problem { Text(p).font(.footnote).foregroundStyle(.red) } else if !u.done { ProgressBar(value: u.sent) }
                }
            }
            if !uploads.running, !mine.isEmpty { Button("Clear list") { uploads.clear(id) } }
        } header: { Text("Add files or folders") } footer: {
            Text("\(l.mediaType.formats), up to 2 GB each. \(uploads.running ? "Keep Trove open until they're sent." : l.mediaType == .audiobook ? "In a folder, each folder of tracks becomes one audiobook." : l.mediaType == .comic ? "In a folder, each folder of chapters becomes a series." : "A folder can have more folders inside.")")
        }
    }

    @ViewBuilder private func folder(_ l: MyLibrary) -> some View {
        Section {
            if let f = l.drive {
                LabeledContent("Folder", value: f.folderName)
                Toggle("Watch for new files", isOn: .init(get: { f.watch }, set: { on in act { try await $0.watchDrive(id, on) } })).tint(Theme.accent)
                Button(f.syncing ? "Copying…" : "Check now") { act { try await $0.syncDrive(id) } }.disabled(f.syncing || drive?.connected != true)
                Button("Change folder") { picking = true }.disabled(drive?.connected != true)
                Button("Stop using this folder", role: .destructive) { act { try await $0.removeDriveFolder(id) } }
            } else if drive?.connected == true, allowed { Button("Choose folder", systemImage: "folder") { picking = true } }
        } header: { Text("Google Drive") } footer: {
            VStack(alignment: .leading, spacing: 4) {
                if let f = l.drive {
                    if let e = f.lastError, !f.syncing { Text(e).foregroundStyle(.red) }
                    Text(f.lastSyncAt.map { "Checked \($0.formatted(date: .abbreviated, time: .shortened)). " } ?? "") + Text("Deleting a file in Drive doesn't delete it here.")
                } else if drive?.connected == true { Text("Trove copies what's in the folder, and keeps looking for new files.") }
                else { Text(drive?.available == true ? "Connect Google Drive under My libraries to fill this from a folder." : "Google Drive isn't set up on this server yet.") }
            }
        }
    }

    private func act(_ work: @escaping (TroveClient) async throws -> Void, then: (() -> Void)? = nil) {
        Task {
            guard let client = session.client else { return }
            do { try await work(client); router.changes += 1; if let then { then(); return } } catch { alert = error.localizedDescription }
            await load()
        }
    }
    private func load() async {
        guard let client = session.client else { return }
        do {
            let all = try await client.myLibraries()
            allowed = all.allowed; library = all.libraries.first { $0.id == id }
            if library == nil { problem = "This library is gone." }
            if let d = try? await client.drive() { drive = d }
        } catch is CancellationError {} catch { problem = needsUpdate(error) }
    }
}

private struct DriveFolderPicker: View {
    @Environment(\.dismiss) private var dismiss
    let pick: (DriveEntry) -> Void
    @State private var path: [DriveEntry] = []

    var body: some View {
        NavigationStack(path: $path) {
            List(DriveEntry.top) { f in NavigationLink(value: f) { Label(f.name, systemImage: f.id == "root" ? "externaldrive" : "person.2") } }
                .navigationTitle("Choose a folder")
                .navigationDestination(for: DriveEntry.self) { f in FolderList(folder: f) { pick(f); dismiss() } }
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        }
        #if os(macOS)
        .frame(minWidth: 420, minHeight: 420)
        #endif
    }
}

private struct FolderList: View {
    @Environment(AppSession.self) private var session
    let folder: DriveEntry
    let use: () -> Void
    @State private var folders: [DriveEntry]?
    @State private var problem: String?

    var body: some View {
        List(folders ?? []) { f in NavigationLink(value: f) { Label(f.name, systemImage: "folder") } }
            .overlay {
                if let problem { Problem(message: problem) } else if folders == nil { ProgressView() }
                else if folders?.isEmpty == true { ContentUnavailableView("No folders in here", systemImage: "folder") }
            }
            .navigationTitle(folder.name)
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar { if folder.usable { ToolbarItem(placement: .confirmationAction) { Button("Use folder", action: use) } } }
            .task { do { folders = try await session.client?.driveFolders(in: folder.id) } catch is CancellationError {} catch { problem = error.localizedDescription } }
    }
}
