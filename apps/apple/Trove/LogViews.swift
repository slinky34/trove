import SwiftUI
import TroveKit

/// One book's page of the reading log, and every change to it.
@MainActor @Observable
final class LogModel {
    enum Source: Equatable { case item(Int), book(Int) }
    private(set) var book: LogBook?
    private(set) var options: LogOptions?
    var problem: String?
    /// Hears of every change made here.
    @ObservationIgnored var saved: (() -> Void)?
    @ObservationIgnored private var source = Source.item(0)
    @ObservationIgnored private var client: TroveClient?
    @ObservationIgnored private var queue: Task<Void, Never>?
    @ObservationIgnored private var waiting = 0

    /// Says why not, if it can't be had.
    @discardableResult
    func open(_ source: Source, _ client: TroveClient) async -> String? {
        self.source = source; self.client = client
        do {
            switch source {
            case .item(let id): book = try await client.itemLog(id)
            case .book(let id): book = try await client.logBook(id)
            }
        } catch is CancellationError { return nil } catch { return error.localizedDescription }
        if options == nil { options = try? await client.logOptions() }
        return nil
    }

    func change(_ body: LogChange) {
        // Shown at once: the next tap builds on it.
        book = book?.with(body)
        run { client, source in
            switch source {
            case .item(let id): try await client.changeItemLog(id, body)
            case .book(let id): try await client.changeLog(id, body)
            }
        }
    }
    /// For what hangs off the log's own number: a library book gets one the first time.
    func withId(_ work: @escaping (TroveClient, Int) async throws -> LogBook) {
        let known = book?.logId
        run { client, source in
            var id = known
            if id == nil, case .item(let item) = source { id = try await client.changeItemLog(item, [:]).logId }
            guard let id else { throw TroveError.http(404, "That book isn't in your reading log.") }
            return try await work(client, id)
        }
    }
    private func run(_ work: @escaping (TroveClient, Source) async throws -> LogBook) {
        guard let client else { return }
        let source = source, before = queue
        waiting += 1
        // One at a time. Only the last answer is shown, so an earlier one can't undo what was tapped since.
        queue = Task {
            await before?.value
            do { let fresh = try await work(client, source); if waiting == 1 { book = fresh } } catch is CancellationError {} catch {
                problem = error.localizedDescription
                if waiting == 1 { await open(source, client) }
            }
            waiting -= 1
            if waiting == 0 { saved?() }
        }
    }
}

private struct Card<Content: View>: View {
    @ViewBuilder var content: () -> Content
    var body: some View {
        VStack(alignment: .leading, spacing: 14, content: content)
            .padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }
}

/// What you made of a book, when you read it, and a journal.
struct LogCards: View {
    let log: LogModel
    @State private var writing: Writing?
    @State private var read: ReadEdit?
    @State private var describing = false

    struct Writing: Identifiable { let id: String; let title: String; let note: String; let text: String; var asksPlace = false; let save: (String, Int?, Double?) -> Void }
    struct ReadEdit: Identifiable { let id: Int; let read: LogRead? }

    var body: some View {
        if let b = log.book {
            VStack(alignment: .leading, spacing: 16) { opinion(b); reads(b); journal(b) }
                .sheet(item: $writing) { w in WriteSheet(what: w, book: b) }
                .sheet(item: $read) { r in ReadSheet(read: r.read, log: log) }
                .sheet(isPresented: $describing) { DescribeSheet(log: log) }
                .alert("That didn't work", isPresented: .init(get: { log.problem != nil }, set: { if !$0 { log.problem = nil } })) {} message: { Text(log.problem ?? "") }
        }
    }

    private func opinion(_ b: LogBook) -> some View {
        Card {
            HStack {
                Text("Your rating").font(.headline)
                Spacer()
                if ![.reading, .rereading].contains(b.state) {
                    Button(b.next ? "Up next" : "Add to Up next", systemImage: b.next ? "checkmark" : "text.line.first.and.arrowtriangle.forward") { log.change(["next": .bool(!b.next)]) }
                        .buttonStyle(.bordered).controlSize(.small).accessibilityHint(b.next ? "Takes it off your Up next list" : "")
                }
            }
            HStack(spacing: 12) {
                Stars(rating: b.rating ?? 0, size: 30) { log.change(["rating": $0.map(JSONValue.double) ?? .null]) }
                if let r = b.rating { Text(r.formatted()).foregroundStyle(.secondary).monospacedDigit() }
            }
            words("Review", "Others on your server can read it", b.review, "Write a review", key: "review")
            words("Private notes", "Only you see these", b.notes, "Write a note", key: "notes")
            Divider()
            if b.described {
                let feel = b.moods.map(\.capitalized) + [b.pace.map { "\($0.capitalized) pace" }, b.driven.map { Self.driven[$0] ?? $0 }].compactMap { $0 }
                if !feel.isEmpty { Flow(gap: 6) { ForEach(feel, id: \.self) { chip($0) } } }
                if !b.warnings.isEmpty {
                    Text("Content warnings").font(.subheadline.weight(.semibold))
                    Flow(gap: 6) { ForEach(b.warnings.sorted { $0.key < $1.key }, id: \.key) { chip("\($0.key) (\($0.value))") } }
                }
            }
            Button(b.described ? "Change mood, pace and warnings" : "Add mood, pace and warnings") { describing = true }.disabled(log.options == nil)
        }
    }
    static let driven = ["plot": "Plot driven", "mix": "Plot and characters", "character": "Character driven"]

    private func chip(_ t: String) -> some View { Text(t).font(.subheadline).padding(.horizontal, 10).padding(.vertical, 5).background(.quaternary, in: Capsule()) }

    private func words(_ title: String, _ note: String, _ text: String?, _ ask: String, key: String) -> some View {
        Button {
            writing = Writing(id: key, title: title, note: note, text: text ?? "") { t, _, _ in log.change([key: t.isEmpty ? .null : .string(t)]) }
        } label: {
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline) { Text(title).font(.subheadline.weight(.semibold)); Text(note).font(.caption).foregroundStyle(.secondary) }
                if let text { Text(text).multilineTextAlignment(.leading) } else { Text(ask).foregroundStyle(Theme.accent) }
            }.frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityHint("Opens it to write")
    }

    private func reads(_ b: LogBook) -> some View {
        let list = b.reads ?? [], times = list.filter { $0.outcome == "finished" }.count
        return Card {
            HStack {
                Text((b.media == .audiobook ? "Times listened" : "Times read") + (times > 0 ? " · \(times)" : "")).font(.headline)
                Spacer()
                Button("Add", systemImage: "plus") { read = ReadEdit(id: 0, read: nil) }.buttonStyle(.bordered).controlSize(.small)
            }
            if list.isEmpty { Text("Read it before? Add when, and it counts in that year.").font(.subheadline).foregroundStyle(.secondary) }
            ForEach(list) { r in
                Button { read = ReadEdit(id: r.id, read: r) } label: {
                    HStack { Text(r.label).fontWeight(.semibold); Text(r.when).foregroundStyle(.secondary); Spacer(); Image(systemName: "pencil").foregroundStyle(.secondary) }.font(.subheadline).contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityHint("Changes the dates")
            }
        }
    }

    private func journal(_ b: LogBook) -> some View {
        Card {
            HStack {
                Text("Journal").font(.headline)
                Spacer()
                Button(b.itemId == nil ? "Update" : "Write", systemImage: "square.and.pencil") {
                    writing = Writing(id: "new", title: "Journal", note: "Only you see this", text: "", asksPlace: b.itemId == nil) { t, page, percent in
                        var body = LogChange()
                        if !t.isEmpty { body["note"] = .string(t) }
                        if let page { body["page"] = .int(page) }
                        if let percent { body["percent"] = .double(percent) }
                        if !body.isEmpty { log.withId { try await $0.writeJournal($1, body) } }
                    }
                }.buttonStyle(.bordered).controlSize(.small)
            }
            if (b.journal ?? []).isEmpty { Text(b.itemId == nil ? "Say how far you are, or write down a thought." : "Write down a thought, a quote or a guess at the ending.").font(.subheadline).foregroundStyle(.secondary) }
            ForEach(b.journal ?? []) { e in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(([e.at.formatted(date: .abbreviated, time: .shortened)] + [e.page.map { "page \($0)" }, e.percent.map { "\(Int($0.rounded()))%" }].compactMap { $0 }).joined(separator: " · ")).font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        Menu("Options", systemImage: "ellipsis") {
                            Button("Edit", systemImage: "pencil") {
                                writing = Writing(id: "e\(e.id)", title: "Journal", note: "Only you see this", text: e.note ?? "") { t, _, _ in log.withId { try await $0.rewriteJournal($1, e.id, note: t) } }
                            }
                            Button("Delete", systemImage: "trash", role: .destructive) { log.withId { try await $0.removeJournal($1, e.id) } }
                        }.labelStyle(.iconOnly).buttonStyle(.borderless).fixedSize()
                    }
                    if let n = e.note { Text(n) }
                }
            }
        }
    }
}

private extension View {
    /// A sheet's size on a Mac, where it otherwise shrinks to what's in it.
    func sheetSize() -> some View {
        #if os(macOS)
        frame(minWidth: 460, minHeight: 440)
        #else
        self
        #endif
    }
}

private struct WriteSheet: View {
    @Environment(\.dismiss) private var dismiss
    let what: LogCards.Writing
    let book: LogBook
    @State private var text = ""
    @State private var place = ""
    @State private var percent = false
    @FocusState private var focused: Bool

    var body: some View {
        NavigationStack {
            Form {
                if what.asksPlace {
                    Section("How far you are") {
                        Picker("Count in", selection: $percent) { Text(book.pageCount.map { "Page, of \($0)" } ?? "Page").tag(false); Text("Percent").tag(true) }.pickerStyle(.segmented).labelsHidden()
                        TextField(percent ? "Percent" : "Page", text: $place)
                            #if os(iOS)
                            .keyboardType(.decimalPad)
                            #endif
                    }
                }
                Section { TextEditor(text: $text).frame(minHeight: 180).focused($focused).accessibilityLabel(what.title) } footer: { Text(what.note) }
            }
            .formStyle(.grouped).navigationTitle(what.title).inline()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Save") { save() }.disabled(wrong) }
            }
        }
        .sheetSize()
        .interactiveDismissDisabled(text != what.text)
        .onAppear { text = what.text; percent = book.pageCount == nil && book.media == .audiobook; focused = !what.asksPlace }
    }
    private var number: Double? { Double(place.replacingOccurrences(of: ",", with: ".")) }
    private var wrong: Bool {
        if place.isEmpty { return false }
        guard let n = number else { return true }
        return n < 0 || n > (percent ? 100 : 100_000)
    }
    private func save() {
        what.save(text.trimmingCharacters(in: .whitespacesAndNewlines), percent ? nil : number.map { Int($0) }, percent ? number : nil)
        dismiss()
    }
}

private struct ReadSheet: View {
    @Environment(\.dismiss) private var dismiss
    let read: LogRead?
    let log: LogModel
    @State private var started: Date?
    @State private var ended: Date?
    @State private var outcome = "finished"

    private var going: Bool { read?.outcome == "reading" }
    private var wrong: Bool { if let started, let ended { LogDay.text(started) > LogDay.text(ended) } else { false } }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    day("Started", $started)
                    if !going {
                        day(outcome == "finished" ? "Finished" : "Stopped", $ended)
                        Picker("How it ended", selection: $outcome) { Text("Finished it").tag("finished"); Text("Stopped partway").tag("abandoned") }
                    }
                } footer: { Text(wrong ? "It can't be finished before it was started." : "Leave a date off if you don't remember it.").foregroundStyle(wrong ? .red : .secondary) }
                if let read { Button("Remove this", role: .destructive) { log.withId { try await $0.removeRead($1, read.id) }; dismiss() } }
            }
            .formStyle(.grouped).navigationTitle(read == nil ? "Add a time you read it" : "Change the dates").inline()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Save") { save() }.disabled(wrong) }
            }
        }
        .sheetSize()
        .onAppear { started = read?.startedOn.flatMap(LogDay.date); ended = read == nil ? .now : read?.endedOn.flatMap(LogDay.date); outcome = read?.outcome == "abandoned" ? "abandoned" : "finished" }
    }

    @ViewBuilder private func day(_ name: String, _ date: Binding<Date?>) -> some View {
        Toggle(name, isOn: .init(get: { date.wrappedValue != nil }, set: { date.wrappedValue = $0 ? .now : nil })).tint(Theme.accent)
        if date.wrappedValue != nil { DatePicker("\(name) on", selection: .init(get: { date.wrappedValue ?? .now }, set: { date.wrappedValue = $0 }), in: ...Date.now, displayedComponents: .date) }
    }
    private func save() {
        func value(_ d: Date?) -> JSONValue { d.map { .string(LogDay.text($0)) } ?? .null }
        var body: LogChange = ["started_on": value(started)]
        if !going { body["ended_on"] = value(ended); body["outcome"] = .string(outcome) }
        log.withId { c, id in if let read { try await c.changeRead(id, read.id, body) } else { try await c.addRead(id, body) } }
        dismiss()
    }
}

/// Moods, pace, what drives it, its characters, and what to be warned about.
private struct DescribeSheet: View {
    @Environment(\.dismiss) private var dismiss
    let log: LogModel

    var body: some View {
        NavigationStack {
            Form {
                if let b = log.book, let o = log.options {
                    Section("Mood") {
                        Flow {
                            ForEach(o.moods, id: \.self) { m in
                                let on = b.moods.contains(m)
                                Button(m.capitalized) { log.change(["moods": .array((on ? b.moods.filter { $0 != m } : b.moods + [m]).map(JSONValue.string))]) }
                                    .tint(on ? Theme.accent : .secondary).accessibilityAddTraits(on ? .isSelected : [])
                            }
                        }.buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small).padding(.vertical, 4)
                    }
                    Section("How it reads") {
                        pick("Pace", o.paces, b.pace, [:]) { log.change(["pace": $0.map(JSONValue.string) ?? .null]) }
                        pick("Driven by", o.driven, b.driven, ["plot": "The plot", "mix": "A mix", "character": "The characters"]) { log.change(["driven": $0.map(JSONValue.string) ?? .null]) }
                        ForEach(o.traits, id: \.key) { t in
                            pick(t.label, o.answers, b.traits[t.key], ["complicated": "It's complicated"]) { a in
                                var all = b.traits; all[t.key] = a
                                log.change(["traits": .object(all.mapValues(JSONValue.string))])
                            }
                        }
                    }
                    Section("Content warnings") {
                        ForEach(b.warnings.sorted { $0.key < $1.key }, id: \.key) { w in
                            HStack {
                                Text(w.key); Spacer(); Text(w.value.capitalized).foregroundStyle(.secondary)
                                Button("Remove", systemImage: "minus.circle.fill") { var all = b.warnings; all[w.key] = nil; log.change(["warnings": .object(all.mapValues(JSONValue.string))]) }
                                    .labelStyle(.iconOnly).buttonStyle(.borderless).foregroundStyle(.red)
                            }
                        }
                        Menu("Add a warning") {
                            ForEach(o.warnings.filter { b.warnings[$0] == nil }, id: \.self) { name in
                                Menu(name) { ForEach(o.warningLevels, id: \.self) { level in Button(level.capitalized) { var all = b.warnings; all[name] = level; log.change(["warnings": .object(all.mapValues(JSONValue.string))]) } } }
                            }
                        }
                    }
                }
            }
            .formStyle(.grouped).navigationTitle("Mood, pace and warnings").inline()
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .sheetSize()
    }
    private func pick(_ name: String, _ values: [String], _ now: String?, _ names: [String: String], _ set: @escaping (String?) -> Void) -> some View {
        Picker(name, selection: .init(get: { now ?? "" }, set: { set($0.isEmpty ? nil : $0) })) {
            Text("Not said").tag("")
            ForEach(values, id: \.self) { Text(names[$0] ?? $0.capitalized).tag($0) }
        }
    }
}

// MARK: My books

struct MyBooksView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    @AppStorage("log.shelf") private var shelf = "reading"
    @State private var rows: [LogBook] = []
    @State private var page: LogPage?
    @State private var goals: LogGoals?
    @State private var problem: String?
    @State private var q = ""
    @State private var adding = false
    @State private var aiming = false
    @State private var generation = 0

    static let shelves = [("reading", "Reading"), ("next", "Up next"), ("want", "Want to read"), ("finished", "Finished"), ("stopped", "Stopped"), ("all", "All")]
    private static let empty = ["reading": "You're not in the middle of anything.", "next": "Nothing lined up. Add a book to Up next on its page.", "want": "Nothing on your list yet.",
                                "finished": "Nothing finished yet. You can bring in your history from Goodreads, StoryGraph or Hardcover on Trove's website.", "stopped": "Nothing on hold or abandoned.", "all": "Your reading log is empty."]

    var body: some View {
        List {
            if let g = goals, q.isEmpty { Section { GoalRows(goals: g) { aiming = true } } }
            Section {
                Picker("List", selection: $shelf) {
                    ForEach(Self.shelves, id: \.0) { s in Text(s.1 + (page?.counts[s.0].flatMap { $0 > 0 ? " (\($0))" : nil } ?? "")).tag(s.0) }
                }.pickerStyle(.menu)
                ForEach(rows) { b in
                    NavigationLink(value: b.itemId.map(Route.item) ?? .logBook(b.id)) { LogRow(book: b) }
                        .onAppear { if b.id == rows.last?.id { Task { await more() } } }
                }
                .onMove(perform: shelf == "next" && q.isEmpty ? move : nil)
                if let page, page.total == 0 { Text(q.isEmpty ? Self.empty[shelf] ?? "" : "Nothing matches.").foregroundStyle(.secondary) }
                if page == nil, problem == nil { ProgressView().frame(maxWidth: .infinity) }
            }
        }
        .overlay { if let problem, rows.isEmpty { Problem(message: problem) { Task { await load() } }.background() } }
        .navigationTitle("My books")
        .searchable(text: $q, prompt: "Find in this list")
        .toolbar {
            Button("Add a book", systemImage: "plus") { adding = true }
            #if os(iOS)
            if shelf == "next", rows.count > 1 { EditButton() }
            #endif
        }
        .refreshable { await load() }
        .task(id: "\(shelf)|\(q)|\(router.closed)") {
            if !q.isEmpty { try? await Task.sleep(for: .milliseconds(300)); if Task.isCancelled { return } }
            await load()
        }
        .onChange(of: shelf) { rows = []; page = nil }
        .onAppear { if page != nil { Task { await load() } } }
        .sheet(isPresented: $adding) { AddBookView { b in adding = false; router.spot.go(b.itemId.map(Route.item) ?? .logBook(b.id)) } }
        .sheet(isPresented: $aiming) { if let goals { GoalSheet(goals: goals) { self.goals = $0 } } }
    }

    private func load() async {
        guard let client = session.client else { problem = "Your server can't be reached."; return }
        generation += 1
        let mine = generation
        do {
            let p = try await client.myBooks(shelf, q: q, sort: shelf == "finished" ? "finished" : nil, limit: min(200, max(60, rows.count)))
            guard mine == generation else { return }
            rows = p.items; page = p; problem = nil
        } catch is CancellationError { return } catch { if mine == generation { problem = error.localizedDescription } }
        if let g = try? await client.goals() { goals = g }
    }
    private func more() async {
        guard let client = session.client, let page, rows.count < page.total else { return }
        let mine = generation
        guard let p = try? await client.myBooks(shelf, q: q, sort: shelf == "finished" ? "finished" : nil, offset: rows.count), mine == generation else { return }
        let have = Set(rows.map(\.id))
        rows += p.items.filter { !have.contains($0.id) }
    }
    private func move(_ from: IndexSet, _ to: Int) {
        rows.move(fromOffsets: from, toOffset: to)
        let ids = rows.map(\.id)
        Task { do { try await session.client?.orderNext(ids) } catch { await load() } }
    }
}

private struct LogRow: View {
    @Environment(AppSession.self) private var session
    let book: LogBook
    private var line: String {
        var t = book.state.label(book.media)
        if [.finished, .skimmed].contains(book.state), let d = book.finishedOn { t += " \(LogDay.show(d))" }
        if book.going { t += " · \(Int(book.percent))%" }
        return t
    }
    var body: some View {
        HStack(spacing: 12) {
            Cover(url: session.client?.logCover(book.cover, width: 200), title: book.title, ratio: 2 / 3, radius: 5, maxPixels: 240).frame(width: 46)
            VStack(alignment: .leading, spacing: 3) {
                Text(book.title).font(.headline).lineLimit(2)
                Text([book.authors.joined(separator: ", "), book.itemId == nil ? book.formatLabel : ""].filter { !$0.isEmpty }.joined(separator: " · ")).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                Text(line).font(.caption).foregroundStyle(.secondary)
                if book.going { ProgressBar(value: book.percent / 100).frame(maxWidth: 180) }
                if let r = book.rating { Stars(rating: r, size: 13) }
            }
        }.padding(.vertical, 2)
    }
}

private struct GoalRows: View {
    let goals: LogGoals
    let change: () -> Void
    private var set: [(String, LogGoals.One)] { [("books", goals.books), ("pages", goals.pages), ("hours", goals.hours)].filter { $0.1.target > 0 } }
    var body: some View {
        Button(action: change) {
            VStack(alignment: .leading, spacing: 8) {
                HStack { Text("\(String(goals.year)) goals").font(.headline); Spacer(); Text(set.isEmpty ? "Set a goal" : "Change").foregroundStyle(Theme.accent) }
                ForEach(set, id: \.0) { name, g in
                    Text("\(g.done.formatted()) of \(g.target.formatted()) \(name)").font(.subheadline)
                    ProgressBar(value: g.done / Double(g.target))
                }
            }.contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}

private struct GoalSheet: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let goals: LogGoals
    let done: (LogGoals) -> Void
    @State private var values: [String: String] = [:]
    @State private var problem: String?
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    field("Books and audiobooks", "books"); field("Pages in finished books", "pages"); field("Hours in Trove", "hours")
                } footer: { Text(problem ?? "Leave one empty for no goal.").foregroundStyle(problem == nil ? Color.secondary : .red) }
            }
            .formStyle(.grouped).navigationTitle("\(String(goals.year)) goals").inline()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) { Button("Save") { save() } }
            }
        }
        .sheetSize()
        .onAppear { for (k, g) in [("books", goals.books), ("pages", goals.pages), ("hours", goals.hours)] where g.target > 0 { values[k] = "\(g.target)" } }
    }
    private func field(_ name: String, _ key: String) -> some View {
        LabeledContent(name) {
            TextField("None", text: .init(get: { values[key] ?? "" }, set: { values[key] = $0.filter(\.isNumber) })).multilineTextAlignment(.trailing)
                #if os(iOS)
                .keyboardType(.numberPad)
                #endif
        }
    }
    private func save() {
        Task {
            guard let client = session.client else { return }
            do { done(try await client.goals(["books": Int(values["books"] ?? "") ?? 0, "pages": Int(values["pages"] ?? "") ?? 0, "hours": Int(values["hours"] ?? "") ?? 0])); dismiss() } catch { problem = error.localizedDescription }
        }
    }
}

/// A book you're reading anywhere: on paper, from the library, on another reader.
struct AddBookView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let added: (LogBook) -> Void
    @State private var q = ""
    @State private var format = "paper"
    @State private var status = "want_to_read"
    @State private var found: LogSearch?
    @State private var busy = false
    @State private var looking = false
    @State private var problem: String?
    @State private var author = ""
    @State private var pages = ""

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Title, author or ISBN", text: $q).onSubmit(look).submitLabel(.search).autocorrectionDisabled()
                    Picker("How you read it", selection: $format) { Text("Paper").tag("paper"); Text("Ebook").tag("ebook"); Text("Audiobook").tag("audiobook") }
                    Picker("Add it as", selection: $status) { ForEach([ReadingStatus.wantToRead, .reading, .finished, .abandoned]) { Text($0.label(.book)).tag($0.rawValue) } }
                    Button(looking ? "Looking…" : "Search", action: look).disabled(busy || q.trimmingCharacters(in: .whitespaces).count < 2)
                } footer: { if let problem { Text(problem).foregroundStyle(.red) } }
                if let found {
                    if !found.library.isEmpty {
                        Section("In your libraries") {
                            ForEach(found.library, id: \.itemId) { b in row(b.title, b.authors, b.mediaType == .audiobook ? "Audiobook" : "Ebook", b.cover) { add { try await $0.addToLog(item: b.itemId, status: status) } } }
                        }
                    }
                    if !found.matches.isEmpty {
                        Section("Everywhere else") {
                            ForEach(found.matches, id: \.self) { b in
                                row(b.title, b.authors, [b.publishedYear.map(String.init), b.pageCount.map { "\($0) pages" }].compactMap { $0 }.joined(separator: " · "), b.coverUrl) { add { try await $0.addToLog(b, format: format, status: status) } }
                            }
                        }
                    }
                    Section {
                        TextField("Author", text: $author); TextField("Pages", text: $pages)
                            #if os(iOS)
                            .keyboardType(.numberPad)
                            #endif
                        Button("Add “\(q)”") {
                            let names = author.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                            add { try await $0.addToLog(.init(title: q, authors: names, pageCount: Int(pages)), format: format, status: status) }
                        }.disabled(busy || q.trimmingCharacters(in: .whitespaces).isEmpty)
                    } header: { Text("Not there? Add it yourself") } footer: { if let p = found.problem { Text(p) } }
                }
            }
            .formStyle(.grouped).navigationTitle("Add a book").inline()
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } } }
        }
        .sheetSize()
    }

    private func row(_ title: String, _ authors: [String], _ extra: String, _ cover: String?, _ pick: @escaping () -> Void) -> some View {
        Button(action: pick) {
            HStack(spacing: 12) {
                Cover(url: session.client?.logCover(cover, width: 200), title: title, ratio: 2 / 3, radius: 4, maxPixels: 200).frame(width: 38)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).lineLimit(2)
                    Text([authors.joined(separator: ", "), extra].filter { !$0.isEmpty }.joined(separator: " · ")).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                }
                Spacer()
                Image(systemName: "plus.circle").foregroundStyle(Theme.accent)
            }.contentShape(Rectangle())
        }.buttonStyle(.plain).disabled(busy).accessibilityHint("Adds it to your books")
    }
    private func look() {
        let text = q.trimmingCharacters(in: .whitespaces)
        guard !busy, text.count >= 2, let client = session.client else { return }
        busy = true; looking = true; problem = nil
        Task {
            do { found = try await client.searchLog(text, audiobook: format == "audiobook") } catch { problem = error.localizedDescription }
            busy = false; looking = false
        }
    }
    private func add(_ work: @escaping (TroveClient) async throws -> LogBook) {
        guard !busy, let client = session.client else { return }
        busy = true; problem = nil
        Task {
            do { added(try await work(client)) } catch { problem = error.localizedDescription }
            busy = false
        }
    }
}

/// The page of a book Trove doesn't have.
struct LogBookView: View {
    @Environment(AppSession.self) private var session
    @Environment(\.dismiss) private var dismiss
    let id: Int
    @State private var log = LogModel()
    @State private var problem: String?
    @State private var removing = false

    var body: some View {
        ScrollView {
            if let b = log.book {
                VStack(alignment: .leading, spacing: 24) {
                    ViewThatFits(in: .horizontal) {
                        HStack(alignment: .top, spacing: 28) { cover(b).frame(width: 200); info(b).frame(minWidth: 320, maxWidth: .infinity, alignment: .leading) }
                        VStack(alignment: .leading, spacing: 18) { cover(b).frame(maxWidth: 190).frame(maxWidth: .infinity); info(b) }
                    }
                    LogCards(log: log)
                }.padding().frame(maxWidth: 900).frame(maxWidth: .infinity)
            }
        }
        .overlay { if log.book == nil { if let problem { Problem(message: problem) { Task { await load() } } } else { ProgressView() } } }
        .navigationTitle(log.book?.title ?? "").inline()
        .toolbar { Menu("Options", systemImage: "ellipsis.circle") { Button("Remove from my books", systemImage: "trash", role: .destructive) { removing = true } } }
        .confirmationDialog("Remove “\(log.book?.title ?? "")”?", isPresented: $removing, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { Task { do { try await session.client?.removeLog(id); dismiss() } catch { log.problem = error.localizedDescription } } }
        } message: { Text("Its dates, rating, review and journal go too, and can't be brought back.") }
        .task { await load() }
    }
    private func load() async { if let c = session.client { problem = await log.open(.book(id), c) } }
    private func cover(_ b: LogBook) -> some View {
        Cover(url: session.client?.logCover(b.cover, width: 600), title: b.title, ratio: 2 / 3, radius: 14, maxPixels: 900).shadow(color: .black.opacity(0.35), radius: 18, y: 10)
    }
    private func info(_ b: LogBook) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(b.title).font(.title.bold()).accessibilityAddTraits(.isHeader)
            if !b.authors.isEmpty { Text("by \(b.authors.formatted(.list(type: .and)))").foregroundStyle(.secondary) }
            if let s = b.seriesName { Label(s + (b.seriesIndex.map { " · \($0.formatted())" } ?? ""), systemImage: "square.stack").foregroundStyle(.secondary) }
            Text([b.formatLabel, b.publishedYear.map(String.init), b.pageCount.map { "\($0) pages" }, "Not in your library"].compactMap { $0 }.joined(separator: " · ")).font(.subheadline).foregroundStyle(.secondary)
            if b.going { HStack { ProgressBar(value: b.percent / 100).frame(maxWidth: 220); Text((b.page.map { "Page \($0) · " } ?? "") + "\(Int(b.percent))%").font(.caption).foregroundStyle(.secondary) } }
            StatusMenu(progress: ReadProgress(status: b.status, percent: b.percent), media: b.media) { s in log.change(["status": .string(s.rawValue)]) }
            ForEach(b.inLibrary ?? [], id: \.itemId) { c in
                Button("Use the \(c.mediaType == .audiobook ? "audiobook" : "ebook") in your library", systemImage: "link") { log.withId { try await $0.linkLog($1, to: c.itemId) } }
                    .buttonStyle(.bordered).accessibilityHint("Keeps everything you wrote here")
            }
            if let i = b.itemId { NavigationLink(value: Route.item(i)) { Label("Open it in your library", systemImage: "book") } }
        }
    }
}
