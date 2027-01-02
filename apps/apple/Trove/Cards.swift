import SwiftUI
import TroveKit

struct ItemCard: View {
    @Environment(AppSession.self) private var session
    let item: Item
    var width: CGFloat?

    private var title: String { item.cardTitle }
    private var detail: String { item.cardDetail }

    var body: some View {
        NavigationLink(value: item.comicSeriesId.map(Route.series) ?? .item(item.id)) {
            VStack(alignment: .leading, spacing: 6) {
                Cover(url: Cover.url(item, session), title: title, ratio: item.mediaType.coverRatio)
                    .overlay(alignment: .bottom) {
                        if !item.isSeriesCard, let p = item.progress, p.going { ProgressBar(value: p.percent / 100).padding(6) }
                    }
                    .overlay(alignment: .topTrailing) {
                        if !item.isSeriesCard, item.progress?.done == true {
                            Image(systemName: "checkmark.circle.fill").symbolRenderingMode(.palette).foregroundStyle(.white, Theme.accent).padding(6)
                        }
                    }
                Text(title).font(.subheadline.weight(.medium)).lineLimit(2).multilineTextAlignment(.leading)
                if !detail.isEmpty { Text(detail).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
            }
            .frame(width: width, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([title, detail, item.progress?.done == true ? "finished" : ""].filter { !$0.isEmpty }.joined(separator: ", "))
        .accessibilityAddTraits(.isLink)
    }
}

/// A whole comic series, with how many chapters are left to read.
struct SeriesCardView: View {
    @Environment(AppSession.self) private var session
    let series: SeriesCard
    private var detail: String { (series.itemCount == 1 ? "1 item" : "\(series.itemCount) items") + (series.status.map { " · \($0)" } ?? "") }

    var body: some View {
        NavigationLink(value: Route.series(series.id)) {
            VStack(alignment: .leading, spacing: 6) {
                Cover(url: series.hasCover ? session.client?.seriesCoverURL(series.id) : nil, title: series.name, ratio: MediaType.comic.coverRatio)
                    .overlay(alignment: .bottom) { if series.percent > 0, series.percent < 100 { ProgressBar(value: series.percent / 100).padding(6) } }
                    .overlay(alignment: .topTrailing) {
                        if series.unread > 0 {
                            Text("\(series.unread)").font(.caption2.bold()).monospacedDigit().foregroundStyle(.white).padding(.horizontal, 7).padding(.vertical, 3).background(Theme.accentDeep, in: Capsule()).padding(6)
                        } else {
                            Image(systemName: "checkmark.circle.fill").symbolRenderingMode(.palette).foregroundStyle(.white, Theme.accent).padding(6)
                        }
                    }
                Text(series.name).font(.subheadline.weight(.medium)).lineLimit(2).multilineTextAlignment(.leading)
                Text(detail).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(series.name), \(detail), \(series.unread == 0 ? "all read" : "\(series.unread) unread")")
        .accessibilityAddTraits(.isLink)
    }
}

struct ProgressBar: View {
    let value: Double
    var track = Color.black.opacity(0.55)
    var height: CGFloat = 5
    var body: some View {
        Capsule().fill(track).frame(height: height)
            .overlay(alignment: .leading) { GeometryReader { g in Capsule().fill(Theme.accent).frame(width: max(5, g.size.width * min(1, value))) } }
            .accessibilityHidden(true)
    }
}

struct ShelfRow<Trailing: View>: View {
    let title: String
    let items: [Item]
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        if !items.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                HStack { Text(title).font(.title2.bold()).accessibilityAddTraits(.isHeader); Spacer(); trailing() }.padding(.horizontal)
                ScrollView(.horizontal, showsIndicators: false) {
                    // Not lazy: a lazy row is as tall as its first card, so a square audiobook squashed the covers after it.
                    HStack(alignment: .top, spacing: 14) { ForEach(items) { ItemCard(item: $0, width: $0.mediaType.isAudio ? 150 : 124) } }.padding(.horizontal)
                }
            }
        }
    }
}
extension ShelfRow where Trailing == EmptyView { init(title: String, items: [Item]) { self.init(title: title, items: items) { EmptyView() } } }

struct CoverGrid<Content: View>: View {
    @ViewBuilder var content: () -> Content
    var body: some View { LazyVGrid(columns: [GridItem(.adaptive(minimum: 108, maximum: 170), spacing: 14, alignment: .top)], spacing: 20, content: content) }
}

struct Problem: View {
    let message: String
    var retry: (() -> Void)?
    var body: some View {
        ContentUnavailableView { Label("That didn't load", systemImage: "wifi.exclamationmark") } description: { Text(message) } actions: {
            if let retry { Button("Try again", action: retry).buttonStyle(.bordered) }
        }
    }
}

struct OfflineNote: View {
    @Environment(AppSession.self) private var session
    var body: some View {
        if session.offline {
            HStack {
                Label("Can't reach your server. Downloads still work.", systemImage: "wifi.slash").font(.subheadline)
                Spacer()
                Button("Retry") { Task { await session.refresh() } }
            }
            .padding(12).background(.quaternary, in: RoundedRectangle(cornerRadius: 12)).padding(.horizontal)
        }
    }
}

extension View {
    /// A small title. The Mac has only one kind.
    func inline() -> some View {
        #if os(iOS)
        navigationBarTitleDisplayMode(.inline)
        #else
        self
        #endif
    }
}
