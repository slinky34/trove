import SwiftUI
import TroveKit
import WidgetKit

@main
struct TroveWidgets: WidgetBundle {
    var body: some Widget {
        ContinueWidget()
        ChaptersWidget()
    }
}

struct ContinueWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "continue", provider: Books(feed: .going)) { BooksView(entry: $0, heading: "Continue", empty: "Books you start show up here.") }
            .configurationDisplayName("Continue")
            .description("Pick up the books, comics and audiobooks you're in the middle of.")
            .supportedFamilies(families)
    }
}

struct ChaptersWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "chapters", provider: Books(feed: .chapters)) { BooksView(entry: $0, heading: "New chapters", empty: "You're all caught up.") }
            .configurationDisplayName("New chapters")
            .description("The latest chapters of the stories you follow.")
            .supportedFamilies(families)
    }
}

#if os(iOS)
private let families: [WidgetFamily] = [.systemSmall, .systemMedium, .systemLarge, .accessoryRectangular]
#else
private let families: [WidgetFamily] = [.systemSmall, .systemMedium, .systemLarge]
#endif

struct BooksEntry: TimelineEntry {
    let date: Date
    let answer: WidgetFeed.Answer
}

struct Books: TimelineProvider {
    let feed: WidgetFeed

    private static let sample = BooksEntry(date: .now, answer: .books([
        .init(id: 1, title: "A Quiet Orbit", detail: "Mae Lindqvist", percent: 62), .init(id: 2, title: "Tidal City", detail: "Chapter 12", percent: 30),
        .init(id: 3, title: "Paper Lanterns", detail: "Tomas Reyl", percent: 85), .init(id: 4, title: "The Harbour Ledger", detail: "Ines Calloway", percent: 15, audio: true),
    ]))

    func placeholder(in context: Context) -> BooksEntry { Self.sample }

    func getSnapshot(in context: Context, completion: @escaping (BooksEntry) -> Void) {
        Task {
            let answer = await feed.load(limit: context.family.count)
            // In the gallery, show what it looks like when there's nothing real to show yet.
            if context.isPreview, answer == .signedOut || answer == .unreachable || answer == .books([]) { completion(Self.sample) }
            else { completion(BooksEntry(date: .now, answer: answer)) }
        }
    }

    func getTimeline(in context: Context, completion: @escaping (WidgetKit.Timeline<BooksEntry>) -> Void) {
        Task {
            let answer = await feed.load(limit: context.family.count)
            // The app asks for a new one whenever you stop reading. This is for what changed elsewhere.
            completion(WidgetKit.Timeline(entries: [BooksEntry(date: .now, answer: answer)], policy: .after(.now.addingTimeInterval(answer == .unreachable ? 600 : 1800))))
        }
    }
}

private extension WidgetFamily {
    var count: Int {
        switch self { case .systemMedium: 4; case .systemLarge: 5; default: 1 }
    }
}

private let ruby = Color(red: 0.98, green: 0.176, blue: 0.282)

struct BooksView: View {
    let entry: BooksEntry
    let heading: String
    let empty: String
    @Environment(\.widgetFamily) private var family

    var body: some View {
        Group {
            switch entry.answer {
            case .signedOut: note("Open Trove to sign in.")
            case .unreachable: note("Can't reach your server.")
            case .books(let books): if let first = books.first { shelf(books, first) } else { note(empty) }
            }
        }
        .containerBackground(.background, for: .widget)
    }

    @ViewBuilder private func shelf(_ books: [WidgetFeed.Book], _ first: WidgetFeed.Book) -> some View {
        switch family {
        case .systemMedium:
            VStack(alignment: .leading, spacing: 8) {
                title
                HStack(alignment: .bottom, spacing: 12) {
                    ForEach(books) { b in
                        Link(destination: b.link) {
                            Cover(book: b).overlay(alignment: .bottom) { Bar(percent: b.percent).offset(y: 9) }.padding(.bottom, 9)
                        }
                        .accessibilityLabel(label(b))
                    }
                    ForEach(books.count..<4, id: \.self) { _ in Color.clear }
                }
            }
        case .systemLarge:
            VStack(alignment: .leading, spacing: 9) {
                title
                ForEach(books) { b in
                    Link(destination: b.link) {
                        HStack(spacing: 11) {
                            Cover(book: b).frame(width: 38)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(b.title).font(.subheadline.weight(.semibold)).lineLimit(1)
                                Text(b.detail).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                Bar(percent: b.percent).padding(.top, 3)
                            }
                            Spacer(minLength: 0)
                        }
                    }
                    .frame(maxHeight: 58)
                    .accessibilityLabel(label(b))
                }
                Spacer(minLength: 0)
            }
        #if os(iOS)
        case .accessoryRectangular:
            VStack(alignment: .leading, spacing: 1) {
                Text(first.title).font(.headline).lineLimit(1).widgetAccentable()
                Text(first.detail).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                if let p = first.percent { ProgressView(value: min(p, 100), total: 100) } else { Text(heading).font(.caption) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .widgetURL(first.link)
        #endif
        default:
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .top) {
                    Cover(book: first)
                    Spacer(minLength: 0)
                    if let p = first.percent { Text("\(Int(p.rounded()))%").font(.caption.weight(.semibold)).foregroundStyle(.secondary) }
                }
                Spacer(minLength: 2)
                Text(first.title).font(.footnote.weight(.semibold)).lineLimit(1)
                Text(first.detail).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                Bar(percent: first.percent)
            }
            .widgetURL(first.link)
        }
    }

    private var title: some View { Text(heading).font(.footnote.weight(.semibold)).foregroundStyle(ruby).widgetAccentable() }

    private func label(_ b: WidgetFeed.Book) -> String { "\(b.title), \(b.detail)" + (b.percent.map { ", \(Int($0.rounded())) percent" } ?? "") }

    private func note(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            title
            Text(text).font(.footnote).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

private struct Bar: View {
    let percent: Double?
    var body: some View {
        // Kept in place when there's nothing to show, so covers line up.
        GeometryReader { g in
            Capsule().fill(.quaternary)
            Capsule().fill(ruby).frame(width: g.size.width * min(percent ?? 0, 100) / 100).widgetAccentable()
        }
        .frame(height: 4)
        .opacity(percent == nil ? 0 : 1)
        .accessibilityHidden(true)
    }
}

private struct Cover: View {
    let book: WidgetFeed.Book

    var body: some View {
        Rectangle().fill(LinearGradient(colors: [Color(red: 0.25, green: 0.29, blue: 0.4), Color(red: 0.14, green: 0.17, blue: 0.26)], startPoint: .top, endPoint: .bottom))
            .aspectRatio(book.audio ? 1 : 2 / 3, contentMode: .fit)
            .overlay {
                if let image {
                    full(image.resizable()).aspectRatio(contentMode: .fill)
                } else {
                    Text(book.title).font(.system(size: 9, weight: .semibold, design: .serif)).foregroundStyle(.white).multilineTextAlignment(.center).padding(3)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 5))
            .accessibilityHidden(true)
    }

    /// Covers keep their colours on a tinted Home Screen.
    @ViewBuilder private func full(_ i: Image) -> some View {
        if #available(iOS 18, macOS 15, *) { i.widgetAccentedRenderingMode(.fullColor) } else { i }
    }

    private var image: Image? {
        guard let data = book.cover else { return nil }
        #if os(macOS)
        return NSImage(data: data).map(Image.init(nsImage:))
        #else
        return UIImage(data: data).map(Image.init(uiImage:))
        #endif
    }
}
