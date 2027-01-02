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
        VStack(alignment: .leading, spacing: 16, content: content)
            .padding(18).frame(maxWidth: .infinity, alignment: .leading)
            .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 22, style: .continuous))
    }
}

/// What each mood looks like, the same as on the website.
enum Mood {
    static let gold = Color(hex: 0xF5A93B)
    private static let looks: [String: (String, UInt32)] = [
        "adventurous": ("🧭", 0xF59E0B), "challenging": ("🧗", 0xF97316), "dark": ("🕯️", 0x6366F1), "emotional": ("💗", 0xEC4899), "funny": ("😄", 0xEAB308),
        "hopeful": ("🌱", 0x22C55E), "informative": ("💡", 0x0EA5E9), "inspiring": ("✨", 0xA855F7), "lighthearted": ("🎈", 0xFB7185), "mysterious": ("🔍", 0x8B5CF6),
        "reflective": ("🌊", 0x06B6D4), "relaxing": ("🍃", 0x14B8A6), "sad": ("🌧️", 0x3B82F6), "tense": ("⚡", 0xEF4444)]
    static func face(_ m: String) -> String { looks[m]?.0 ?? "" }
    static func tint(_ m: String) -> Color { looks[m].map { Color(hex: $0.1) } ?? Theme.accent }
}
private extension Color {
    init(hex: UInt32) { self.init(red: Double(hex >> 16 & 255) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255) }
}

/// A mood in its own colour once it's picked.
private struct MoodChip: View {
    let mood: String
    var on = true
    var body: some View {
        HStack(spacing: 6) { Text(Mood.face(mood)).accessibilityHidden(true); Text(mood.capitalized).fontWeight(.medium) }
            .font(.subheadline).padding(.horizontal, 13).padding(.vertical, 8)
            .background(on ? AnyShapeStyle(Mood.tint(mood).opacity(0.22)) : AnyShapeStyle(.quaternary), in: Capsule())
            .overlay { if on { Capsule().strokeBorder(Mood.tint(mood), lineWidth: 1.5) } }
            .contentShape(Capsule())
    }
}

/// A few answers side by side. The same one again takes it back.
private struct Answers: View {
    let name: String
    let values: [String]
    let now: String?
    var names: [String: String] = [:]
    let set: (String?) -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(name).font(.subheadline.weight(.semibold))
            HStack(spacing: 3) {
                ForEach(values, id: \.self) { v in
                    let on = v == now
                    Button { set(on ? nil : v) } label: {
                        Text(names[v] ?? v.capitalized).font(.subheadline.weight(on ? .semibold : .regular)).multilineTextAlignment(.center).minimumScaleFactor(0.8)
                            .frame(maxWidth: .infinity, minHeight: 38).foregroundStyle(on ? .white : .primary)
                            .background { if on { RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Theme.accent) } }.contentShape(Rectangle())
                    }.buttonStyle(.plain).accessibilityLabel("\(name): \(names[v] ?? v)").accessibilityAddTraits(on ? .isSelected : [])
                }
            }.padding(3).background(.quaternary, in: RoundedRectangle(cornerRadius: 13, style: .continuous))
        }
    }
}

/// One stop on a line going down: a time you read it, or a journal entry.
private struct Stop<Content: View>: View {
    var tint = Theme.accent
    let last: Bool
    @ViewBuilder var content: () -> Content
    var body: some View {
        content().frame(maxWidth: .infinity, alignment: .leading).padding(.leading, 26).padding(.bottom, last ? 0 : 18)
            .background(alignment: .topLeading) {
                ZStack(alignment: .top) {
                    if !last { Rectangle().fill(.quaternary).frame(width: 2).padding(.top, 12) }
                    Circle().fill(tint).frame(width: 10, height: 10).padding(4).background(tint.opacity(0.2), in: Circle())
                }.frame(width: 18).accessibilityHidden(true)
            }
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
            VStack(alignment: .leading, spacing: 16) { opinion(b); feel(b); reads(b); journal(b) }
                .sheet(item: $writing) { w in WriteSheet(what: w, book: b) }
                .sheet(item: $read) { r in ReadSheet(read: r.read, log: log) }
                .sheet(isPresented: $describing) { DescribeSheet(log: log) }
                .alert("That didn't work", isPresented: .init(get: { log.problem != nil }, set: { if !$0 { log.problem = nil } })) {} message: { Text(log.problem ?? "") }
        }
    }

    private func head(_ title: String, _ icon: String) -> some View {
        HStack(spacing: 8) { Image(systemName: icon).foregroundStyle(Theme.accent).accessibilityHidden(true); Text(title).font(.title3.bold()).accessibilityAddTraits(.isHeader) }
    }

    private func opinion(_ b: LogBook) -> some View {
        Card {
            HStack {
                Text("Your rating").font(.title3.bold()).accessibilityAddTraits(.isHeader)
                Spacer()
                if ![.reading, .rereading].contains(b.state) {
                    Button(b.next ? "Up next" : "Add to Up next", systemImage: b.next ? "checkmark" : "text.line.first.and.arrowtriangle.forward") { log.change(["next": .bool(!b.next)]) }
                        .buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small).accessibilityHint(b.next ? "Takes it off your Up next list" : "")
                }
            }
            HStack(spacing: 16) {
                Text(b.rating?.formatted() ?? "–").font(.system(size: 44, weight: .heavy, design: .rounded)).monospacedDigit().foregroundStyle(b.rating == nil ? .tertiary : .primary).frame(minWidth: 94, alignment: .leading).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 5) {
                    Stars(rating: b.rating ?? 0, size: 32) { log.change(["rating": $0.map(JSONValue.double) ?? .null]) }
                    if b.rating == nil { Text("Slide along the stars. Quarters count too.").font(.caption).foregroundStyle(.secondary) }
                }
            }
            words("Review", "Others on your server can read it", b.review, "What did you think?", key: "review", icon: "quote.opening")
            words("Private notes", "Only you see these", b.notes, "Anything you want to remember", key: "notes", icon: "lock.fill")
        }
    }

    private func feel(_ b: LogBook) -> some View {
        Card {
            HStack {
                head("How it felt", "heart.fill")
                Spacer()
                Button(b.described ? "Change" : "Add") { describing = true }.buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small).disabled(log.options == nil)
                    .accessibilityLabel(b.described ? "Change mood, pace and warnings" : "Add mood, pace and warnings")
            }
            if !b.described { Text("Its moods, its pace, and anything readers should be warned about.").font(.subheadline).foregroundStyle(.secondary) }
            if !b.moods.isEmpty { Flow { ForEach(b.moods, id: \.self) { MoodChip(mood: $0) } } }
            let facts = [b.pace.map { ("speedometer", "\($0.capitalized) pace") }, b.driven.map { ("point.topleft.down.to.point.bottomright.curvepath", Self.driven[$0] ?? $0) }].compactMap { $0 }
            if !facts.isEmpty { Flow { ForEach(facts, id: \.1) { f in Label(f.1, systemImage: f.0).font(.subheadline.weight(.medium)).padding(.horizontal, 13).padding(.vertical, 8).background(.quaternary, in: Capsule()) } } }
            if !b.warnings.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Content warnings").font(.subheadline.weight(.semibold))
                    Flow {
                        ForEach(b.warnings.sorted { $0.key < $1.key }, id: \.key) { w in
                            HStack(spacing: 6) { Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(w.value == "graphic" ? .red : .orange).accessibilityHidden(true); Text(w.key); Text(w.value).foregroundStyle(.secondary) }
                                .font(.subheadline).padding(.horizontal, 12).padding(.vertical, 7).background((w.value == "graphic" ? Color.red : .orange).opacity(0.15), in: Capsule())
                        }
                    }
                }
            }
        }
    }
    static let driven = ["plot": "Plot driven", "mix": "Plot and characters", "character": "Character driven"]

    private func words(_ title: String, _ note: String, _ text: String?, _ ask: String, key: String, icon: String) -> some View {
        Button {
            writing = Writing(id: key, title: title, note: note, text: text ?? "") { t, _, _ in log.change([key: t.isEmpty ? .null : .string(t)]) }
        } label: {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 7) { Image(systemName: icon).font(.caption).foregroundStyle(Theme.accent); Text(title).font(.subheadline.weight(.semibold)); Spacer(); Text(note).font(.caption).foregroundStyle(.secondary) }
                Text(text ?? ask).foregroundStyle(text == nil ? .secondary : .primary).multilineTextAlignment(.leading).lineSpacing(3)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(14).background(.background.opacity(0.7), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            }.contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityHint("Opens it to write")
    }

    private func reads(_ b: LogBook) -> some View {
        let list = b.reads ?? [], times = list.filter { $0.outcome == "finished" }.count
        return Card {
            HStack {
                head((b.media == .audiobook ? "Times listened" : "Times read") + (times > 0 ? " · \(times)" : ""), "calendar")
                Spacer()
                Button("Add", systemImage: "plus") { read = ReadEdit(id: 0, read: nil) }.buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small)
            }
            if list.isEmpty { Text("Read it before? Add when, and it counts in that year.").font(.subheadline).foregroundStyle(.secondary) } else {
                VStack(spacing: 0) {
                    ForEach(list) { r in
                        Stop(tint: r.outcome == "finished" ? .green : r.outcome == "abandoned" ? .gray : Theme.accent, last: r.id == list.last?.id) {
                            Button { read = ReadEdit(id: r.id, read: r) } label: {
                                HStack { VStack(alignment: .leading, spacing: 2) { Text(r.label).fontWeight(.semibold); if !r.when.isEmpty { Text(r.when).font(.subheadline).foregroundStyle(.secondary) } }; Spacer(); Image(systemName: "pencil").foregroundStyle(.secondary) }.contentShape(Rectangle())
                            }.buttonStyle(.plain).accessibilityHint("Changes the dates")
                        }
                    }
                }
            }
        }
    }

    private func journal(_ b: LogBook) -> some View {
        let list = b.journal ?? []
        return Card {
            HStack {
                head("Journal", "book.pages")
                Spacer()
                Button(b.itemId == nil ? "Update" : "Write", systemImage: "square.and.pencil") {
                    writing = Writing(id: "new", title: "Journal", note: "Only you see this", text: "", asksPlace: b.itemId == nil) { t, page, percent in
                        var body = LogChange()
                        if !t.isEmpty { body["note"] = .string(t) }
                        if let page { body["page"] = .int(page) }
                        if let percent { body["percent"] = .double(percent) }
                        if !body.isEmpty { log.withId { try await $0.writeJournal($1, body) } }
                    }
                }.buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small)
            }
            if list.isEmpty { Text(b.itemId == nil ? "Say how far you are, or write down a thought." : "Write down a thought, a quote or a guess at the ending.").font(.subheadline).foregroundStyle(.secondary) } else {
                VStack(spacing: 0) { ForEach(list) { e in Stop(last: e.id == list.last?.id) { entry(e) } } }
            }
        }
    }
    private func entry(_ e: LogEntry) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 6) {
                Text(e.at.formatted(date: .abbreviated, time: .omitted)).foregroundStyle(.secondary).lineLimit(1)
                ForEach([e.page.map { "Page \($0)" }, e.percent.map { "\(Int($0.rounded()))%" }].compactMap { $0 }, id: \.self) { Text($0).fontWeight(.semibold).padding(.horizontal, 8).padding(.vertical, 2).background(.quaternary, in: Capsule()) }
                Spacer()
                Menu {
                    Button("Edit", systemImage: "pencil") {
                        writing = Writing(id: "e\(e.id)", title: "Journal", note: "Only you see this", text: e.note ?? "") { t, _, _ in log.withId { try await $0.rewriteJournal($1, e.id, note: t) } }
                    }
                    Button("Delete", systemImage: "trash", role: .destructive) { log.withId { try await $0.removeJournal($1, e.id) } }
                } label: { Label("Options", systemImage: "ellipsis").labelStyle(.iconOnly).frame(width: 36, height: 30).contentShape(Rectangle()) }.buttonStyle(.borderless).fixedSize()
            }.font(.caption)
            if let n = e.note { Text(n).lineSpacing(3) }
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
            ScrollView {
                if let b = log.book, let o = log.options {
                    VStack(alignment: .leading, spacing: 22) {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("Mood").font(.subheadline.weight(.semibold))
                            Flow {
                                ForEach(o.moods, id: \.self) { m in
                                    let on = b.moods.contains(m)
                                    Button { log.change(["moods": .array((on ? b.moods.filter { $0 != m } : b.moods + [m]).map(JSONValue.string))]) } label: { MoodChip(mood: m, on: on) }
                                        .buttonStyle(.plain).accessibilityAddTraits(on ? .isSelected : [])
                                }
                            }
                        }
                        Answers(name: "Pace", values: o.paces, now: b.pace) { log.change(["pace": $0.map(JSONValue.string) ?? .null]) }
                        Answers(name: "Driven by", values: o.driven, now: b.driven, names: ["plot": "The plot", "mix": "A mix", "character": "Characters"]) { log.change(["driven": $0.map(JSONValue.string) ?? .null]) }
                        ForEach(o.traits, id: \.key) { t in
                            Answers(name: t.label, values: o.answers, now: b.traits[t.key], names: ["complicated": "It's mixed"]) { a in
                                var all = b.traits; all[t.key] = a
                                log.change(["traits": .object(all.mapValues(JSONValue.string))])
                            }
                        }
                        VStack(alignment: .leading, spacing: 10) {
                            Text("Content warnings").font(.subheadline.weight(.semibold))
                            ForEach(b.warnings.sorted { $0.key < $1.key }, id: \.key) { w in
                                HStack {
                                    Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(w.value == "graphic" ? .red : .orange).accessibilityHidden(true)
                                    Text(w.key); Spacer(); Text(w.value.capitalized).foregroundStyle(.secondary)
                                    Button("Remove \(w.key)", systemImage: "xmark.circle.fill") { var all = b.warnings; all[w.key] = nil; log.change(["warnings": .object(all.mapValues(JSONValue.string))]) }
                                        .labelStyle(.iconOnly).buttonStyle(.borderless).foregroundStyle(.secondary)
                                }.padding(12).background(.quaternary.opacity(0.6), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                            }
                            Menu("Add a warning", systemImage: "plus") {
                                ForEach(o.warnings.filter { b.warnings[$0] == nil }, id: \.self) { name in
                                    Menu(name) { ForEach(o.warningLevels, id: \.self) { level in Button(level.capitalized) { var all = b.warnings; all[name] = level; log.change(["warnings": .object(all.mapValues(JSONValue.string))]) } } }
                                }
                            }.fixedSize()
                        }
                    }.padding(20).frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .navigationTitle("How it felt").inline()
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .sheetSize()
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

    private var ordering: Bool { shelf == "next" && q.isEmpty }

    var body: some View {
        Group {
            if ordering {
                // A list, to drag them into order.
                List {
                    top.listRowInsets(EdgeInsets(top: 8, leading: 0, bottom: 8, trailing: 0)).listRowSeparator(.hidden).listRowBackground(Color.clear)
                    ForEach(Array(rows.enumerated()), id: \.element.id) { n, b in
                        NavigationLink(value: route(b)) { NextRow(place: n + 1, book: b) }.listRowSeparator(.hidden).listRowBackground(Color.clear)
                            .onAppear { if b.id == rows.last?.id { Task { await more() } } }
                    }.onMove(perform: move)
                    nothing.listRowSeparator(.hidden).listRowBackground(Color.clear)
                }.listStyle(.plain)
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 18) {
                        top
                        if shelf == "reading" {
                            LazyVGrid(columns: [GridItem(.adaptive(minimum: 320), spacing: 16, alignment: .top)], spacing: 16) { ForEach(rows) { b in link(b) { NowCard(book: b) } } }.padding(.horizontal)
                        } else {
                            ForEach(years, id: \.0) { name, books in
                                if !name.isEmpty { Text(name).font(.title2.bold()).padding(.horizontal).padding(.top, 6).accessibilityAddTraits(.isHeader) }
                                CoverGrid { ForEach(books) { b in link(b) { Tile(book: b, all: shelf == "all") } } }.padding(.horizontal)
                            }
                        }
                        nothing
                    }.padding(.vertical, 8)
                }
            }
        }
        .overlay { if let problem, rows.isEmpty { Problem(message: problem) { Task { await load() } }.background() } }
        .navigationTitle("My books")
        .searchable(text: $q, prompt: "Find in this list")
        .toolbar {
            Button("Add a book", systemImage: "plus") { adding = true }
            #if os(iOS)
            if ordering, rows.count > 1 { EditButton() }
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

    private func route(_ b: LogBook) -> Route { b.itemId.map(Route.item) ?? .logBook(b.id) }
    private func link(_ b: LogBook, @ViewBuilder _ label: () -> some View) -> some View {
        NavigationLink(value: route(b), label: label).buttonStyle(.plain).onAppear { if b.id == rows.last?.id { Task { await more() } } }
    }
    /// Finished books under the year each was finished; anything else in one piece.
    private var years: [(String, [LogBook])] {
        guard shelf == "finished" else { return rows.isEmpty ? [] : [("", rows)] }
        var out: [(String, [LogBook])] = []
        for b in rows {
            let name = b.finishedOn.map { String($0.prefix(4)) } ?? "No date"
            if let i = out.firstIndex(where: { $0.0 == name }) { out[i].1.append(b) } else { out.append((name, [b])) }
        }
        return out
    }
    private var top: some View {
        VStack(alignment: .leading, spacing: 16) {
            if let g = goals, q.isEmpty { GoalRings(goals: g) { aiming = true } }
            ScrollViewReader { scroll in
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(Self.shelves, id: \.0) { s in
                            let on = s.0 == shelf
                            Button { shelf = s.0 } label: {
                                HStack(spacing: 6) { Text(s.1).fontWeight(.semibold); if let n = page?.counts[s.0], n > 0 { Text("\(n)").opacity(0.7) } }
                                    .font(.subheadline).padding(.horizontal, 15).padding(.vertical, 9).foregroundStyle(on ? .white : .primary)
                                    .background(on ? AnyShapeStyle(Theme.accent) : AnyShapeStyle(.quaternary.opacity(0.7)), in: Capsule()).contentShape(Capsule())
                            }.buttonStyle(.plain).id(s.0).accessibilityAddTraits(on ? .isSelected : [])
                        }
                    }.padding(.horizontal)
                }.onAppear { scroll.scrollTo(shelf, anchor: .center) }.onChange(of: page == nil) { scroll.scrollTo(shelf, anchor: .center) }
            }
        }
    }
    @ViewBuilder private var nothing: some View {
        if let page, page.total == 0 {
            ContentUnavailableView { Label(q.isEmpty ? "No books here" : "Nothing matches", systemImage: "book.closed") } description: { if q.isEmpty { Text(Self.empty[shelf] ?? "") } } actions: {
                if q.isEmpty { Button("Add a book") { adding = true }.buttonStyle(.borderedProminent) }
            }
        }
        if page == nil, problem == nil { ProgressView().frame(maxWidth: .infinity).padding(40) }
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

private extension LogBook {
    var facts: String { [authors.joined(separator: ", "), itemId == nil ? formatLabel : ""].filter { !$0.isEmpty }.joined(separator: " · ") }
    var finished: Bool { [.finished, .skimmed].contains(state) }
}

/// A cover's colours, blurred, to fill whatever it's behind.
private struct Glow: View {
    let url: URL?
    let title: String
    var body: some View {
        GeometryReader { g in
            Cover(url: url, title: title, ratio: 2 / 3, radius: 0, maxPixels: 120).frame(width: max(g.size.width + 160, g.size.height), height: max(g.size.width + 160, g.size.height) * 1.5).blur(radius: 40).position(x: g.size.width / 2, y: g.size.height / 2)
        }.clipped().accessibilityHidden(true).allowsHitTesting(false)
    }
}

/// A book you're in the middle of, on its cover's own colours.
private struct NowCard: View {
    @Environment(AppSession.self) private var session
    let book: LogBook
    var body: some View {
        let b = book, art = session.client?.logCover(b.cover, width: 400)
        HStack(spacing: 18) {
            Cover(url: art, title: b.title, ratio: 2 / 3, radius: 10, maxPixels: 500).frame(width: 104).shadow(color: .black.opacity(0.35), radius: 10, y: 6)
            VStack(alignment: .leading, spacing: 4) {
                Text(b.state.label(b.media)).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                Text(b.title).font(.title3.bold()).lineLimit(2).multilineTextAlignment(.leading)
                Text(b.facts).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
                Spacer(minLength: 8)
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("\(Int(b.percent.rounded()))%").font(.system(.title, design: .rounded).weight(.heavy)).monospacedDigit()
                    if let p = b.page { Text("Page \(p)" + (b.pageCount.map { " of \($0)" } ?? "")).font(.caption).foregroundStyle(.secondary) }
                }
                ProgressBar(value: b.percent / 100, track: .primary.opacity(0.15), height: 7)
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(16)
        .background { Glow(url: art, title: b.title).opacity(0.35) }
        .background(.quaternary.opacity(0.5))
        .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous)).contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

private struct Tile: View {
    @Environment(AppSession.self) private var session
    let book: LogBook
    let all: Bool
    var body: some View {
        let b = book
        VStack(alignment: .leading, spacing: 3) {
            Cover(url: session.client?.logCover(b.cover, width: 400), title: b.title, ratio: 2 / 3, radius: 10, maxPixels: 500)
                .overlay(alignment: .bottom) { if b.going { ProgressBar(value: b.percent / 100).padding(8) } }
                .shadow(color: .black.opacity(0.22), radius: 7, y: 4).padding(.bottom, 5)
            Text(b.title).font(.subheadline.weight(.semibold)).lineLimit(2).multilineTextAlignment(.leading)
            Text(b.authors.joined(separator: ", ")).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            if let r = b.rating { Stars(rating: r, size: 12) }
            if all || !b.finished { Text(b.state.label(b.media)).font(.caption).foregroundStyle(.secondary).lineLimit(1) } else if let d = b.finishedOn { Text(LogDay.show(d)).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
        }.contentShape(Rectangle()).accessibilityElement(children: .combine)
    }
}

private struct NextRow: View {
    @Environment(AppSession.self) private var session
    let place: Int
    let book: LogBook
    var body: some View {
        HStack(spacing: 14) {
            Text("\(place)").font(.system(.title, design: .rounded).weight(.heavy)).monospacedDigit().foregroundStyle(place == 1 ? AnyShapeStyle(Theme.accent) : AnyShapeStyle(.tertiary)).frame(minWidth: 30)
            Cover(url: session.client?.logCover(book.cover, width: 200), title: book.title, ratio: 2 / 3, radius: 7, maxPixels: 260).frame(width: 54).shadow(color: .black.opacity(0.2), radius: 5, y: 3)
            VStack(alignment: .leading, spacing: 3) {
                Text(book.title).font(.headline).lineLimit(2)
                Text(book.facts).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
            }
        }.padding(.vertical, 4)
    }
}

/// This year's goals as rings.
private struct GoalRings: View {
    let goals: LogGoals
    let change: () -> Void
    private var set: [(String, LogGoals.One, Color)] { [("books", goals.books, Theme.accent), ("pages", goals.pages, Mood.gold), ("hours", goals.hours, .teal)].filter { $0.1.target > 0 } }
    var body: some View {
        Button(action: change) {
            VStack(alignment: .leading, spacing: 14) {
                HStack { Text("\(String(goals.year)) goals").font(.headline); Spacer(); Text(set.isEmpty ? "Set a goal" : "Change").font(.subheadline).foregroundStyle(Theme.accent) }
                if !set.isEmpty {
                    HStack(alignment: .top, spacing: 12) {
                        ForEach(set, id: \.0) { name, g, tint in
                            let part = min(1, g.done / Double(g.target))
                            VStack(spacing: 8) {
                                ZStack {
                                    Circle().stroke(.quaternary, lineWidth: 8)
                                    Circle().trim(from: 0, to: part).stroke(tint, style: .init(lineWidth: 8, lineCap: .round)).rotationEffect(.degrees(-90))
                                    Text("\(Int(part * 100))%").font(.subheadline.bold()).monospacedDigit()
                                }.frame(width: 70, height: 70).accessibilityHidden(true)
                                VStack(spacing: 1) { Text(g.done.formatted()).font(.headline); Text("of \(g.target.formatted()) \(name)").font(.caption).foregroundStyle(.secondary) }.accessibilityElement(children: .combine)
                            }.frame(maxWidth: .infinity)
                        }
                    }
                }
            }
            .padding(18).background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 22, style: .continuous)).contentShape(Rectangle())
        }.buttonStyle(.plain).frame(maxWidth: 560).padding(.horizontal)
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
                .background(alignment: .top) {
                    Glow(url: session.client?.logCover(b.cover, width: 200), title: b.title).frame(height: 640).opacity(0.45)
                        .mask { LinearGradient(colors: [.black, .clear], startPoint: .top, endPoint: .bottom) }.offset(y: -200)
                }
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
            if b.going { HStack { ProgressBar(value: b.percent / 100, track: .primary.opacity(0.15), height: 7).frame(maxWidth: 260); Text((b.page.map { "Page \($0) · " } ?? "") + "\(Int(b.percent.rounded()))%").font(.caption).foregroundStyle(.secondary) } }
            StatusMenu(progress: ReadProgress(status: b.status, percent: b.percent), media: b.media) { s in log.change(["status": .string(s.rawValue)]) }
            ForEach(b.inLibrary ?? [], id: \.itemId) { c in
                Button("Use the \(c.mediaType == .audiobook ? "audiobook" : "ebook") in your library", systemImage: "link") { log.withId { try await $0.linkLog($1, to: c.itemId) } }
                    .buttonStyle(.bordered).accessibilityHint("Keeps everything you wrote here")
            }
            if let i = b.itemId { NavigationLink(value: Route.item(i)) { Label("Open it in your library", systemImage: "book") } }
        }
    }
}
