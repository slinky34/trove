import SwiftUI
import TroveKit

struct HomeView: View {
    @Environment(AppSession.self) private var session
    @Environment(Router.self) private var router
    let libraries: [Library]
    /// The server has been asked for its libraries, so having none means there are none.
    let known: Bool
    @State private var going: [Item] = []
    @State private var fresh: [Item] = []
    @State private var wanted: [Item] = []
    @State private var recent: [Int: [Item]] = [:]
    @State private var loaded = false

    private var saved: [Item] { session.downloads.saved.values.sorted { $0.savedAt > $1.savedAt }.map(\.item) }

    var body: some View {
        Group { if session.bookshelf, !session.offline { BookshelfView() } else { dashboard } }
            .navigationTitle("Home")
            .toolbar { if !session.offline { HomeStyleMenu() } }
    }
    private var dashboard: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 28) {
                OfflineNote()
                if session.offline { ShelfRow(title: "On this device", items: saved) }
                ShelfRow(title: "Continue", items: going)
                ShelfRow(title: "New chapters", items: fresh)
                ForEach(libraries) { l in
                    ShelfRow(title: "New in \(l.name)", items: recent[l.id] ?? []) {
                        NavigationLink("See all", value: Route.library(l)).font(.subheadline)
                    }
                }
                ShelfRow(title: "Want to read", items: wanted)
            }
            .padding(.vertical)
        }
        .overlay {
            if !loaded { ProgressView() }
            else if going.isEmpty, recent.values.allSatisfy(\.isEmpty), !session.offline {
                ContentUnavailableView("Nothing here yet", systemImage: "books.vertical", description: Text(session.hasMusic ? "Your songs are under Music. Books, comics and podcasts show up here." : "Add a library on your Trove server and it shows up here."))
            }
        }
        .refreshable { await session.refresh(); await load() }
        .task(id: "\(libraries.map(\.id))\(router.closed)\(session.offline)\(known)") { await load() }
    }

    private func load() async {
        guard let client = session.client else { return }
        async let a = client.continueItems(), b = client.newChapters(), c = client.wantToRead()
        if let v = try? await a { going = v }
        if let v = try? await b { fresh = v }
        if let v = try? await c { wanted = v }
        await withTaskGroup(of: (Int, [Item]?).self) { g in
            for l in libraries { g.addTask { (l.id, try? await client.items(library: l.id, sort: "updated", order: "desc", limit: 20).items) } }
            for await (id, items) in g { if let items { recent[id] = items } }
        }
        if known, !Task.isCancelled { loaded = true }
    }
}
