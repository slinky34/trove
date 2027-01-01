#if os(iOS)
import CarPlay
import TroveKit

/// Trove on the car's screen: what you're listening to, audiobooks, podcasts and downloads.
@MainActor
final class CarScene: UIResponder, CPTemplateApplicationSceneDelegate, @preconcurrency CPNowPlayingTemplateObserver {
    private var car: CPInterfaceController?
    private let session = AppSession.shared

    func templateApplicationScene(_ scene: CPTemplateApplicationScene, didConnect controller: CPInterfaceController) {
        car = controller
        // In the car, it plays in the car.
        session.tv.pick(nil)
        let now = CPNowPlayingTemplate.shared
        now.add(self)
        show()
        Task { await session.start() }
        watchSignIn()
        watchPlayer()
    }

    func templateApplicationScene(_ scene: CPTemplateApplicationScene, didDisconnectInterfaceController controller: CPInterfaceController) {
        CPNowPlayingTemplate.shared.remove(self)
        car = nil
    }

    // MARK: Following the app

    private func watchSignIn() {
        withObservationTracking { _ = session.phase } onChange: { [weak self] in
            Task { @MainActor in if let self, self.car != nil { self.show(); self.watchSignIn() } }
        }
    }

    private func watchPlayer() {
        withObservationTracking { _ = session.player.timeline?.chapters.count } onChange: { [weak self] in
            Task { @MainActor in if let self, self.car != nil { self.watchPlayer() } }
        }
        let now = CPNowPlayingTemplate.shared
        now.upNextTitle = "Chapters"
        now.isUpNextButtonEnabled = (session.player.timeline?.chapters.count ?? 0) > 1
        now.updateNowPlayingButtons([CPNowPlayingPlaybackRateButton { [weak self] _ in self?.nextSpeed() }])
    }

    private func show() {
        guard session.phase == .ready else {
            let wait = CPListTemplate(title: "Trove", sections: [])
            wait.emptyViewTitleVariants = [session.phase == .starting ? "Opening Trove" : "Sign in to Trove on your iPhone"]
            car?.setRootTemplate(wait, animated: false, completion: nil)
            return
        }
        // A car takes four tabs from an audio app.
        let tabs = [
            list("Continue", "play.circle", empty: "Nothing on the go") { s, _ in s.rows(try await s.heard()) },
            list("Audiobooks", "headphones", empty: "No audiobooks") { s, _ in try await s.books() },
            list("Podcasts", "dot.radiowaves.left.and.right", empty: "No podcasts") { s, _ in try await s.podcasts() },
            list("Downloads", "arrow.down.circle", empty: "No downloads") { s, _ in s.rows(s.saved) },
        ]
        car?.setRootTemplate(CPTabBarTemplate(templates: Array(tabs.prefix(CPTabBarTemplate.maximumTabCount))), animated: false, completion: nil)
    }

    // MARK: Lists

    private typealias Fill = @MainActor (CarScene, CPListTemplate) async throws -> [CPListItem]

    /// A list that fills itself, and again each time it comes back into view.
    private func list(_ title: String, _ symbol: String? = nil, empty: String, fill: @escaping Fill) -> CPListTemplate {
        let t = FillingList(title: title, sections: [])
        if let symbol { t.tabImage = UIImage(systemName: symbol); t.tabTitle = title }
        t.emptyViewTitleVariants = ["Loading"]
        t.fill = { [weak self, weak t] in
            guard let self, let t else { return }
            do {
                let rows = try await fill(self, t)
                t.emptyViewTitleVariants = [empty]
                t.updateSections([CPListSection(items: Array(rows.prefix(CPListTemplate.maximumItemCount)))])
            } catch is CancellationError {} catch {
                t.emptyViewTitleVariants = ["Trove can't be reached"]
                t.emptyViewSubtitleVariants = ["Your downloads still play."]
                t.updateSections([])
            }
        }
        car?.delegate = self
        Task { await t.fill?() }
        return t
    }

    private var saved: [Item] {
        session.downloads.saved.values.map(\.item).filter(\.mediaType.isAudio).sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
    }

    private func client() throws -> TroveClient {
        guard let c = session.client else { throw TroveError.signedOut }
        return c
    }

    private func heard() async throws -> [Item] { try await client().continueItems(limit: 40, everywhere: true).filter(\.mediaType.isAudio) }

    private func books() async throws -> [CPListItem] {
        let libraries = try await client().libraries().filter { $0.mediaType == .audiobook && $0.enabled }
        if libraries.count == 1 { return rows(try await books(in: libraries[0].id)) }
        return libraries.map { l in
            folder(l.name) { s in s.list(l.name, empty: "No audiobooks") { s, _ in s.rows(try await s.books(in: l.id)) } }
        }
    }

    private func books(in library: Int) async throws -> [Item] {
        var all: [Item] = []
        while all.count < CPListTemplate.maximumItemCount {
            let page = try await client().items(library: library, collapse: false, offset: all.count, limit: 200)
            all += page.items
            if page.items.isEmpty || all.count >= page.total { break }
        }
        return all
    }

    private func podcasts() async throws -> [CPListItem] {
        try await client().podcasts().compactMap { f in
            guard let series = f.seriesId else { return nil }
            let name = f.title ?? "Podcast"
            return folder(name) { s in
                s.list(name, empty: "No episodes") { s, _ in
                    s.rows(try await s.client().items(series: series, sort: "published", order: "desc", collapse: false, limit: 200).items)
                }
            }
        }
    }

    private func folder(_ title: String, _ symbol: String? = nil, detail: String? = nil, _ open: @escaping @MainActor (CarScene) -> CPListTemplate) -> CPListItem {
        let row = CPListItem(text: title, detailText: detail, image: symbol.flatMap { UIImage(systemName: $0) })
        row.accessoryType = .disclosureIndicator
        row.handler = { [weak self] _, done in
            if let self { self.car?.pushTemplate(open(self), animated: true, completion: nil) }
            done()
        }
        return row
    }

    private func rows(_ items: [Item]) -> [CPListItem] {
        items.map { i in
            let row = CPListItem(text: i.title, detailText: i.byline, image: UIImage(systemName: i.mediaType == .podcast ? "dot.radiowaves.left.and.right" : "headphones"))
            let finished = i.progress?.done == true
            row.playbackProgress = finished ? 1 : min(1, max(0, (i.progress?.percent ?? 0) / 100))
            row.isPlaying = session.player.item?.id == i.id
            row.handler = { [weak self] _, done in
                guard let self else { return done() }
                Task { await self.play(i); done() }
            }
            Task { [weak self, weak row] in if let art = await self?.cover(i) { row?.setImage(art) } }
            return row
        }
    }

    private static let covers = NSCache<NSNumber, UIImage>()
    private func cover(_ i: Item) async -> UIImage? {
        if let kept = Self.covers.object(forKey: i.id as NSNumber) { return kept }
        var data: Data?
        if let file = session.downloads.cover(i.id) { data = try? Data(contentsOf: file) }
        if data == nil, i.hasCover { data = try? await session.client?.data("/items/\(i.id)/cover", ["w": "300"]) }
        guard let data, let image = UIImage(data: data) else { return nil }
        Self.covers.setObject(image, forKey: i.id as NSNumber)
        return image
    }

    // MARK: Playing

    private func nowPlaying() {
        if car?.topTemplate !== CPNowPlayingTemplate.shared { car?.pushTemplate(CPNowPlayingTemplate.shared, animated: true, completion: nil) }
    }

    private func play(_ i: Item) async {
        await session.player.play(i)
        if let problem = session.player.error {
            let ok = CPAlertAction(title: "OK", style: .cancel) { [weak self] _ in self?.car?.dismissTemplate(animated: true, completion: nil) }
            car?.presentTemplate(CPAlertTemplate(titleVariants: [problem], actions: [ok]), animated: true, completion: nil)
        } else { nowPlaying() }
    }

    private func nextSpeed() {
        let speeds: [Float] = [1, 1.25, 1.5, 1.75, 2]
        session.player.rate = speeds.first { $0 > session.player.rate + 0.01 } ?? 1
    }

    func nowPlayingTemplateUpNextButtonTapped(_ template: CPNowPlayingTemplate) {
        let player = session.player
        guard let chapters = player.timeline?.chapters else { return }
        let current = player.chapterIndex ?? 0
        // A car shows only so many rows, so a long book's list starts just before this chapter.
        let most = CPListTemplate.maximumItemCount, first = chapters.count <= most ? 0 : min(max(0, current - 2), chapters.count - most)
        let rows = chapters.indices.dropFirst(first).prefix(most).map { n in
            let row = CPListItem(text: chapters[n].title, detailText: clock(chapters[n].start))
            row.isPlaying = n == current
            row.handler = { [weak self] _, done in
                player.seek(chapters[n].start); player.resume()
                self?.car?.popTemplate(animated: true, completion: nil)
                done()
            }
            return row
        }
        car?.pushTemplate(CPListTemplate(title: "Chapters", sections: [CPListSection(items: rows)]), animated: true, completion: nil)
    }
}

extension CarScene: CPInterfaceControllerDelegate {
    func templateWillAppear(_ template: CPTemplate, animated: Bool) {
        if let t = template as? FillingList { Task { await t.fill?() } }
    }
}

private final class FillingList: CPListTemplate {
    var fill: (@MainActor () async -> Void)?
}
#endif
