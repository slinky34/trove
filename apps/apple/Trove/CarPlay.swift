#if os(iOS)
import CarPlay
import TroveKit

/// Trove on the car's screen: your music, what you're listening to, audiobooks, podcasts and downloads.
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
        withObservationTracking { _ = session.phase; _ = session.hasMusic } onChange: { [weak self] in
            Task { @MainActor in if let self, self.car != nil { self.show(); self.watchSignIn() } }
        }
    }

    private func watchPlayer() {
        let songs = session.songs
        withObservationTracking {
            _ = session.player.timeline?.chapters.count
            _ = songs.active; _ = songs.queue.list.count; _ = songs.song.map(songs.loved)
        } onChange: { [weak self] in
            Task { @MainActor in if let self, self.car != nil { self.watchPlayer() } }
        }
        let now = CPNowPlayingTemplate.shared
        now.upNextTitle = songs.active ? "Playing Next" : "Chapters"
        now.isUpNextButtonEnabled = (songs.active ? songs.queue.list.count : session.player.timeline?.chapters.count ?? 0) > 1
        if songs.active, let song = songs.song {
            // Shuffle and repeat show what the lock screen is told, which the player keeps right.
            now.updateNowPlayingButtons([
                CPNowPlayingShuffleButton { _ in songs.setShuffle(!songs.queue.shuffle) },
                CPNowPlayingImageButton(image: UIImage(systemName: songs.loved(song) ? "heart.fill" : "heart")!) { _ in if let s = songs.song { songs.love(s, !songs.loved(s)) } },
                CPNowPlayingRepeatButton { _ in songs.setRepeat(songs.mode == .off ? .all : songs.mode == .all ? .one : .off) },
            ])
        } else {
            now.updateNowPlayingButtons([CPNowPlayingPlaybackRateButton { [weak self] _ in self?.nextSpeed() }])
        }
    }

    private func show() {
        guard session.phase == .ready else {
            let wait = CPListTemplate(title: "Trove", sections: [])
            wait.emptyViewTitleVariants = [session.phase == .starting ? "Opening Trove" : "Sign in to Trove on your iPhone"]
            car?.setRootTemplate(wait, animated: false, completion: nil)
            return
        }
        // A car takes four tabs from an audio app, so with music the downloads move into Continue.
        let books = [
            list("Audiobooks", "headphones", empty: "No audiobooks") { s, _ in try await s.books() },
            list("Podcasts", "dot.radiowaves.left.and.right", empty: "No podcasts") { s, _ in try await s.podcasts() },
        ]
        let tabs = session.hasMusic
            ? [list("Music", "music.note", empty: "No music") { s, _ in await s.music() },
               list("Continue", "play.circle", empty: "Nothing on the go") { s, _ in try await s.heardAndSaved() }] + books
            : [list("Continue", "play.circle", empty: "Nothing on the go") { s, _ in s.rows(try await s.heard()) }] + books
                + [downloads()]
        car?.setRootTemplate(CPTabBarTemplate(templates: Array(tabs.prefix(CPTabBarTemplate.maximumTabCount))), animated: false, completion: nil)
    }

    private func downloads() -> CPListTemplate { list("Downloads", "arrow.down.circle", empty: "No downloads") { s, _ in s.rows(s.saved) } }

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

    private func heard() async throws -> [Item] { try await client().continueItems(limit: 40).filter(\.mediaType.isAudio) }

    /// Downloads come first and don't need the server, so they're there on a road without a signal.
    private func heardAndSaved() async throws -> [CPListItem] {
        let kept = saved.isEmpty ? [] : [folder("Downloads", "arrow.down.circle") { $0.downloads() }]
        do { return kept + rows(try await heard()) } catch { if kept.isEmpty { throw error }; return kept }
    }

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
            let finished = i.progress?.status == "finished"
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

    // MARK: Music

    private func music() async -> [CPListItem] {
        var top: [CPListItem] = []
        let songs = session.songs
        if let song = songs.song, !songs.playing {
            let row = CPListItem(text: "Carry On", detailText: "\(song.title) · \(song.artist)", image: UIImage(systemName: "play.fill"))
            row.handler = { [weak self] _, done in songs.resume(); self?.nowPlaying(); done() }
            top.append(row)
        }
        top += [
            folder("Playlists", "music.note.list") { $0.playlists() },
            folder("Favourites", "heart") { s in s.songs("Favourites", empty: "No favourites yet") { try await s.client().songs(.loved, loved: true, limit: 1000).tracks } },
            folder("Artists", "music.mic") { s in
                s.pages("Artists", empty: "No artists") { from, n in
                    let page = try await s.client().artists(offset: from, limit: n)
                    return (page.total, page.artists.map(\.name), page.artists.enumerated().map { i, a in s.folder(a.name, "music.mic", art: i < 100 ? a.cover : nil) { $0.artist(a) } })
                }
            },
            folder("Albums", "square.stack") { s in
                s.pages("Albums", empty: "No albums") { from, n in
                    let page = try await s.client().albums(offset: from, limit: n)
                    return (page.total, page.albums.map(\.title), s.albums(page.albums))
                }
            },
            folder("Recently Added", "clock") { s in s.list("Recently Added", empty: "No albums") { s, _ in s.albums(try await s.client().albums(.added, limit: 50).albums) } },
        ]
        return top
    }

    private func playlists() -> CPListTemplate {
        list("Playlists", empty: "No playlists") { s, _ in
            try await s.client().playlists().map { p in
                s.folder(p.name, "music.note.list", detail: p.songs == 1 ? "1 song" : "\(p.songs) songs", art: p.covers?.first) { s in
                    s.songs(p.name, empty: "No songs") { try await s.client().playlist(p.id).entries?.compactMap(\.track) ?? [] }
                }
            }
        }
    }

    private func artist(_ a: Artist) -> CPListTemplate {
        list(a.name, empty: "No songs") { s, _ in
            let found = try await s.client().artist(a.id)
            let all = s.folder("All Songs", "music.note") { s in
                s.songs(a.name, empty: "No songs") { try await s.client().songs(.title, artist: a.id, limit: 1000).tracks }
            }
            return [all] + s.albums(found.albums + found.appearsOn)
        }
    }

    private func albums(_ list: [Album]) -> [CPListItem] {
        list.enumerated().map { i, a in
            folder(a.title, "square.stack", detail: a.artist, art: i < 100 ? a.cover.map { CoverRef(albumId: a.id, cover: $0) } : nil) { s in
                s.songs(a.title, empty: "No songs") { try await s.client().album(a.id).tracks ?? [] }
            }
        }
    }

    private func folder(_ title: String, _ symbol: String, detail: String? = nil, art: CoverRef?, _ open: @escaping @MainActor (CarScene) -> CPListTemplate) -> CPListItem {
        let row = folder(title, symbol, detail: detail, open)
        if let art { Task { [weak self, weak row] in if let image = await self?.cover(art) { row?.setImage(image) } } }
        return row
    }

    /// Songs to play from any one of them, or shuffled. All of them go in the queue, also those the car has no room to list.
    private func songs(_ title: String, empty: String, _ load: @escaping @MainActor () async throws -> [Song]) -> CPListTemplate {
        list(title, empty: empty) { s, _ in
            let all = try await load(), player = s.session.songs
            guard !all.isEmpty else { return [] }
            let mix = CPListItem(text: "Shuffle", detailText: nil, image: UIImage(systemName: "shuffle"))
            mix.handler = { [weak s] _, done in player.play(all, shuffle: true); s?.nowPlaying(); done() }
            return [mix] + all.prefix(CPListTemplate.maximumItemCount - 1).enumerated().map { n, song in
                let row = CPListItem(text: song.title, detailText: song.artist)
                row.isPlaying = player.active && player.song?.id == song.id
                row.handler = { [weak s] _, done in player.play(all, at: n); s?.nowPlaying(); done() }
                return row
            }
        }
    }

    private typealias Page = @MainActor (_ from: Int, _ count: Int) async throws -> (total: Int, names: [String], rows: [CPListItem])

    /// A list too long for the car opens as stretches of the alphabet, "Abba – Björk", as deep as it takes.
    private func pages(_ title: String, empty: String, from: Int = 0, count: Int? = nil, _ page: @escaping Page) -> CPListTemplate {
        list(title, empty: empty) { s, _ in
            let most = min(500, CPListTemplate.maximumItemCount)
            let first = try await page(from, min(most, count ?? most)), here = count ?? first.total
            if here <= most { return first.rows }
            let parts = CarStretch.split(from: from, count: here, into: min(12, most))
            // Named after its first and last.
            return try await withThrowingTaskGroup(of: (Int, String).self) { group in
                for (n, p) in parts.enumerated() {
                    group.addTask { @MainActor in
                        let start = try await page(p.from, 1).names.first ?? "", end = try await page(p.from + p.count - 1, 1).names.first ?? ""
                        return (n, start == end ? start : "\(start) – \(end)")
                    }
                }
                var names: [Int: String] = [:]
                for try await (n, name) in group { names[n] = name }
                return parts.enumerated().map { n, p in s.folder(names[n] ?? title) { $0.pages(names[n] ?? title, empty: empty, from: p.from, count: p.count, page) } }
            }
        }
    }

    private static let sleeves = NSCache<NSString, UIImage>()
    private func cover(_ c: CoverRef) async -> UIImage? {
        let key = "\(c.albumId)-\(c.cover)" as NSString
        if let kept = Self.sleeves.object(forKey: key) { return kept }
        guard let data = try? await session.client?.data("/music/albums/\(c.albumId)/cover", ["w": "300", "v": c.cover]), let image = UIImage(data: data) else { return nil }
        Self.sleeves.setObject(image, forKey: key)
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

    /// What follows, from the song that's on.
    private func queue() {
        let songs = session.songs
        let rows = songs.queue.list.dropFirst(songs.queue.index).prefix(CPListTemplate.maximumItemCount).map { e in
            let row = CPListItem(text: e.song.title, detailText: e.song.artist)
            row.isPlaying = e.key == songs.queue.current?.key
            row.handler = { [weak self] _, done in songs.jump(e.key); self?.car?.popTemplate(animated: true, completion: nil); done() }
            return row
        }
        car?.pushTemplate(CPListTemplate(title: "Playing Next", sections: [CPListSection(items: Array(rows))]), animated: true, completion: nil)
    }

    func nowPlayingTemplateUpNextButtonTapped(_ template: CPNowPlayingTemplate) {
        if session.songs.active { return queue() }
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
