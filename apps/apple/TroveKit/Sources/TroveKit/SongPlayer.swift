import AVFoundation
import MediaPlayer
import Observation

/// The lock screen, headphones and Control Center show either book buttons or song buttons.
@MainActor enum SystemPlayer {
    static func commands(songs: Bool) {
        let c = MPRemoteCommandCenter.shared()
        for x in [c.skipForwardCommand, c.skipBackwardCommand] as [MPRemoteCommand] { x.isEnabled = !songs }
        for x in [c.nextTrackCommand, c.previousTrackCommand, c.changeShuffleModeCommand, c.changeRepeatModeCommand] as [MPRemoteCommand] { x.isEnabled = songs }
    }
}

/// Plays songs. The next one is made ready while this one plays, so there's no wait between them.
@MainActor @Observable
public final class SongPlayer {
    public private(set) var queue = SongQueue()
    /// What the lock screen and headphones control: songs, or else a book.
    public private(set) var active = false
    public private(set) var playing = false
    public private(set) var loading = false
    public private(set) var position = 0.0
    public private(set) var error: String?
    public private(set) var mode = Repeat.off
    /// Favourites marked here since the lists were loaded.
    private var marked: [Int: Bool] = [:]
    /// Goes up when a playlist changes here, so lists load again.
    public var changes = 0

    public var song: Song? { queue.current?.song }
    public var duration: Double { song?.duration ?? 0 }
    public var hasNext: Bool { queue.following(mode, onItsOwn: false) != nil }

    /// Turns image data into lock-screen art; the app supplies it so this file needs no UIKit.
    @ObservationIgnored public var makeArtwork: ((Data) -> MPMediaItemArtwork?)?
    @ObservationIgnored var willPlay: (() -> Void)?
    /// Takes them to the TV instead, when this device is a TV's remote.
    @ObservationIgnored var divert: (([Song], Int, Bool) -> Bool)?
    public var airplay: AVPlayer { player }

    @ObservationIgnored private let player = AVQueuePlayer()
    @ObservationIgnored private var client: TroveClient?
    /// Songs that are on this device play from it.
    @ObservationIgnored private var store: KeptMusic?
    @ObservationIgnored private var heard: HeardSongs?
    @ObservationIgnored private var file: URL?
    @ObservationIgnored private var now: AVPlayerItem?
    @ObservationIgnored private var upcoming: (item: AVPlayerItem, key: Int)?
    @ObservationIgnored private var generation = 0
    @ObservationIgnored private var lineup = 0
    @ObservationIgnored private var retries = 0
    @ObservationIgnored private var skipped = 0
    @ObservationIgnored private var seeks = 0
    @ObservationIgnored private var counting: (song: Song, at: Date)?
    @ObservationIgnored private var seconds = 0.0
    @ObservationIgnored private var lastTick: ContinuousClock.Instant?
    @ObservationIgnored private var lastSave = Date.distantPast
    @ObservationIgnored private var interrupted = false
    @ObservationIgnored private var watchers: [NSObjectProtocol] = []
    @ObservationIgnored private var watches: [NSKeyValueObservation] = []
    @ObservationIgnored private var states: [ObjectIdentifier: NSKeyValueObservation] = [:]
    @ObservationIgnored private var art: (cover: String, image: MPMediaItemArtwork)?

    public init() {
        player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.5, preferredTimescale: 600), queue: .main) { [weak self] t in
            MainActor.assumeIsolated { self?.tick(t.seconds) }
        }
        watches.append(player.observe(\.timeControlStatus) { [weak self] _, _ in Task { @MainActor in self?.waiting() } })
        let center = NotificationCenter.default
        watchers.append(center.addObserver(forName: AVPlayerItem.didPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] n in
            let done = n.object as? AVPlayerItem
            MainActor.assumeIsolated { if let self, let done, done === self.now { self.ended() } }
        })
        watchers.append(center.addObserver(forName: AVPlayerItem.failedToPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] n in
            let failed = n.object as? AVPlayerItem
            MainActor.assumeIsolated { if let self, let failed, failed === self.now { self.trouble() } }
        })
        #if !os(macOS)
        watchers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] n in
            let type = (n.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init)
            let options = AVAudioSession.InterruptionOptions(rawValue: n.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0)
            MainActor.assumeIsolated {
                guard let self, self.active else { return }
                if type == .began { self.interrupted = self.playing; self.pause() }
                else if type == .ended, self.interrupted { self.interrupted = false; if options.contains(.shouldResume) { self.resume() } }
            }
        })
        watchers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { [weak self] n in
            let reason = (n.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt).flatMap(AVAudioSession.RouteChangeReason.init)
            if reason == .oldDeviceUnavailable { MainActor.assumeIsolated { self?.pause() } }
        })
        #endif
        wireRemote()
        #if DEBUG
        // Simulators play out loud on the Mac they run on: launch with "-quiet YES".
        if UserDefaults.standard.bool(forKey: "quiet") { mute() }
        #endif
    }

    /// For tests on a machine someone is using.
    func mute() { player.volume = 0 }

    // MARK: Signing in and out

    private struct Kept: Codable { var queue: SongQueue; var position: Double; var mode: Repeat }

    func attach(client: TroveClient, folder: URL, kept store: KeptMusic? = nil) {
        self.store = store
        rest()
        self.client = client; marked = [:]
        file = folder.appending(path: "music.json"); heard = HeardSongs(file: folder.appending(path: "plays.json"))
        let kept = file.flatMap { try? Data(contentsOf: $0) }.flatMap { try? JSONDecoder().decode(Kept.self, from: $0) }
        queue = kept?.queue ?? SongQueue(); position = kept?.position ?? 0; mode = kept?.mode ?? .off
        // Shown and ready to carry on, but silent until asked.
        active = queue.current != nil
    }
    /// Nothing of it is for the next person.
    func detach(forget: Bool) {
        rest()
        if forget, let file { for f in [file, file.deletingLastPathComponent().appending(path: "plays.json")] { try? FileManager.default.removeItem(at: f) } }
        client = nil; store = nil; heard = nil; file = nil; queue = SongQueue(); position = 0; error = nil; marked = [:]; art = nil
    }
    func sendHeard() async { if let client { await heard?.send(with: client) } }

    // MARK: Starting

    public func play(_ songs: [Song], at index: Int = 0, shuffle: Bool = false) {
        guard !songs.isEmpty, client != nil, divert?(songs, index, shuffle) != true else { return }
        finish()
        queue = SongQueue(songs, at: index, shuffle: shuffle)
        retries = 0; skipped = 0
        load(from: 0, autoplay: true)
    }

    /// Puts the current song on, from an address with a fresh sign-in.
    private func load(from start: Double, autoplay: Bool) {
        guard let song, let client else { return }
        willPlay?()
        SystemPlayer.commands(songs: true)
        generation += 1
        let mine = generation
        active = true; error = nil; position = start; playing = autoplay; loading = true
        clear()
        if counting == nil { begin(song) }
        activate()
        updateNowPlaying(); loadArt(song); save()
        Task {
            do {
                let url = try await address(song, client)
                guard mine == generation else { return }
                let item = make(url, song)
                now = item
                player.insert(item, after: nil)
                if start > 0.1 { await seekPlayer(start) }
                guard mine == generation else { return }
                if playing { player.play() }
                await lineUp()
            } catch { if mine == generation { trouble() } }
        }
    }
    private func address(_ s: Song, _ client: TroveClient) async throws -> URL { if let f = store?.file(s.id) { return f }; return try await client.songURL(s) }
    private func clear() {
        lineup += 1
        player.pause(); player.removeAllItems(); now = nil; upcoming = nil; states = [:]; lastTick = nil
    }

    private func make(_ url: URL, _ song: Song) -> AVPlayerItem {
        // Told the exact length matters more than a quick start: it keeps the join between two songs clean.
        let item = AVPlayerItem(asset: AVURLAsset(url: url, options: [AVURLAssetPreferPreciseDurationAndTimingKey: true]))
        states[ObjectIdentifier(item)] = item.observe(\.status) { [weak self] i, _ in
            let failed = i.status == .failed, ready = i.status == .readyToPlay
            Task { @MainActor in
                guard let self else { return }
                if i === self.now { if failed { self.trouble() } else if ready { self.waiting(); self.updateNowPlaying() } }
                // Tried again when its turn comes.
                else if failed, i === self.upcoming?.item { self.dropUpcoming() }
            }
        }
        return item
    }

    /// Makes the song that follows ready behind this one, and takes out one that no longer follows.
    private func lineUp() async {
        lineup += 1
        let mine = lineup
        let next = queue.following(mode, onItsOwn: true).map { queue.list[$0] }
        if let u = upcoming { if u.key == next?.key { return }; dropUpcoming() }
        guard let next, let client, let now, let url = try? await address(next.song, client), mine == lineup, now === self.now else { return }
        let item = make(url, next.song)
        guard player.canInsert(item, after: now) else { return }
        player.insert(item, after: now); upcoming = (item, next.key)
    }
    private func dropUpcoming() {
        guard let u = upcoming else { return }
        player.remove(u.item); states[ObjectIdentifier(u.item)] = nil; upcoming = nil
    }

    // MARK: Moving on

    private func ended() {
        finish()
        if let u = upcoming, let at = queue.list.firstIndex(where: { $0.key == u.key }) {
            // The player has gone on to it already.
            if let now { states[ObjectIdentifier(now)] = nil }
            now = u.item; upcoming = nil; queue.index = at; position = 0; retries = 0; lastTick = nil
            if let song { begin(song); loadArt(song) }
            waiting(); updateNowPlaying(); save()
            Task { await lineUp() }
        } else if let next = queue.following(mode, onItsOwn: true) {
            go(next, autoplay: playing)
        } else {
            clear(); playing = false; loading = false; queue.index = 0; position = 0
            if let song { loadArt(song) }
            updateNowPlaying(); save()
        }
    }
    private func go(_ index: Int, autoplay: Bool) { finish(); queue.index = index; retries = 0; load(from: 0, autoplay: autoplay) }

    /// A stream's sign-in lasts an hour and home networks drop: try again from the same place with a fresh address.
    private func trouble() {
        guard active, let song, let client else { return }
        let at = position, on = playing, mine = generation
        clear()
        if retries < 2 {
            retries += 1; loading = true
            let wait = retries
            Task {
                try? await Task.sleep(for: .seconds(wait))
                guard mine == generation else { return }
                if let token = try? await client.accessToken() { _ = try? await client.accessToken(rejecting: token) }
                guard mine == generation else { return }
                load(from: at, autoplay: playing)
            }
            return
        }
        retries = 0
        // One bad file doesn't end the music. Several in a row mean something else is wrong.
        if on, skipped < 2, let next = queue.following(mode, onItsOwn: false), next != queue.index {
            skipped += 1; go(next, autoplay: true); error = "Couldn't play “\(song.title)”."
        } else {
            generation += 1; playing = false; loading = false; error = "Playback stopped. Check your connection to Trove."
            updateNowPlaying(); save()
        }
    }

    // MARK: Controls

    public func toggle() { playing ? pause() : resume() }
    public func resume() {
        guard song != nil else { return }
        interrupted = false
        if now == nil { if loading { playing = true } else { retries = 0; load(from: position, autoplay: true) }; return }
        error = nil; playing = true; activate(); player.play(); updateNowPlaying()
    }
    public func pause() {
        guard playing else { return }
        playing = false; loading = false; lastTick = nil
        player.pause(); updateNowPlaying(); save()
    }
    public func next() { if let n = queue.following(mode, onItsOwn: false) { skipped = 0; go(n, autoplay: playing) } }
    public func previous() {
        if position > 4 || queue.index == 0 { seek(0) } else { skipped = 0; go(queue.index - 1, autoplay: playing) }
    }
    public func jump(_ key: Int) { if let at = queue.list.firstIndex(where: { $0.key == key }) { skipped = 0; go(at, autoplay: true) } }
    public func seek(_ to: Double) {
        position = min(max(0, to), max(0, duration - 0.3))
        if now != nil { let at = position; Task { await seekPlayer(at) } } else if active { save() }
        updateNowPlaying()
    }
    private func seekPlayer(_ to: Double) async {
        seeks += 1
        await player.seek(to: CMTime(seconds: to, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
        seeks -= 1; lastTick = nil
        updateNowPlaying()
    }
    public func setRepeat(_ m: Repeat) { mode = m; changed() }
    public func setShuffle(_ on: Bool) { queue.setShuffle(on); changed() }
    public func add(_ songs: [Song], soon: Bool) { if queue.current == nil { play(songs) } else { queue.add(songs, soon: soon); changed() } }
    public func remove(_ key: Int) { queue.remove(key); changed() }
    /// The current song goes on untouched while what's around it changes.
    private func changed() { updateNowPlaying(); save(); Task { await lineUp() } }

    /// A book is playing now. What's lined up stays, to come back to.
    func rest() {
        guard active else { return }
        finish(); generation += 1; clear(); playing = false; loading = false; interrupted = false; save(); active = false
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
    }
    public func close() { rest(); queue = SongQueue(); position = 0; error = nil; save() }
    /// Something is lined up from before a book took over.
    public var canGoBack: Bool { !active && queue.current != nil }

    public func loved(_ s: Song) -> Bool { marked[s.id] ?? s.loved }
    public func love(_ s: Song, _ on: Bool) {
        guard let client else { return }
        marked[s.id] = on
        Task { do { try await client.love(s.id, on) } catch { marked[s.id] = !on } }
    }

    // MARK: Time

    private func waiting() { loading = playing && player.timeControlStatus == .waitingToPlayAtSpecifiedRate }
    private func tick(_ s: Double) {
        guard playing, now != nil, seeks == 0, s.isFinite, player.timeControlStatus == .playing else { lastTick = nil; return }
        position = duration > 0 ? min(s, duration) : s
        let t = ContinuousClock.now
        if let last = lastTick { let d = last.duration(to: t); seconds += Double(d.components.seconds) + Double(d.components.attoseconds) / 1e18 }
        lastTick = t
        if counting == nil, let song { begin(song) }
        if seconds > 5 { retries = 0; skipped = 0; if error != nil { error = nil } }
        if Date().timeIntervalSince(lastSave) > 15 { save() }
    }
    private func begin(_ song: Song) {
        counting = (song, Date()); seconds = 0
        guard let client else { return }
        Task {
            try? await Task.sleep(for: .seconds(3))
            if self.song?.id == song.id, playing { try? await client.nowPlaying(song.id) }
        }
    }
    /// A song counts once half of it, or four minutes, was heard.
    static func counts(_ seconds: Double, of duration: Double) -> Bool { seconds >= 1 && (seconds >= 240 || seconds >= duration / 2 - 1) }
    private func finish() {
        guard let c = counting else { return }
        counting = nil; lastTick = nil
        guard Self.counts(seconds, of: c.song.duration), let heard else { return }
        let play = SongPlay(c.song.id, at: c.at, seconds: seconds), client = client
        Task { await heard.add(play); if let client { await heard.send(with: client) } }
    }
    private func save() {
        guard let file else { return }
        lastSave = Date()
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(Kept(queue: queue.trimmed(), position: position, mode: mode)).write(to: file, options: .atomic)
    }

    // MARK: System

    private func activate() {
        #if !os(macOS)
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playback, mode: .default, policy: .longFormAudio)
        try? s.setActive(true)
        #endif
    }

    private func wireRemote() {
        let c = MPRemoteCommandCenter.shared()
        func on(_ command: MPRemoteCommand, _ run: @escaping @MainActor (SongPlayer, MPRemoteCommandEvent) -> Void) {
            command.addTarget { [weak self] event in
                Task { @MainActor in if let self, self.active { run(self, event) } }
                return .success
            }
        }
        on(c.playCommand) { p, _ in p.resume() }
        on(c.pauseCommand) { p, _ in p.pause() }
        on(c.togglePlayPauseCommand) { p, _ in p.toggle() }
        on(c.nextTrackCommand) { p, _ in p.next() }
        on(c.previousTrackCommand) { p, _ in p.previous() }
        on(c.changePlaybackPositionCommand) { p, e in if let e = e as? MPChangePlaybackPositionCommandEvent { p.seek(e.positionTime) } }
        on(c.changeShuffleModeCommand) { p, e in if let e = e as? MPChangeShuffleModeCommandEvent { p.setShuffle(e.shuffleType != .off) } }
        on(c.changeRepeatModeCommand) { p, e in if let e = e as? MPChangeRepeatModeCommandEvent { p.setRepeat(e.repeatType == .one ? .one : e.repeatType == .all ? .all : .off) } }
        SystemPlayer.commands(songs: false)
    }

    private func updateNowPlaying() {
        guard active, let song else { return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: song.title, MPMediaItemPropertyArtist: song.artist, MPMediaItemPropertyAlbumTitle: song.album,
            MPMediaItemPropertyPlaybackDuration: duration, MPNowPlayingInfoPropertyElapsedPlaybackTime: position,
            MPNowPlayingInfoPropertyPlaybackRate: playing ? 1.0 : 0.0, MPNowPlayingInfoPropertyDefaultPlaybackRate: 1.0,
            MPNowPlayingInfoPropertyMediaType: MPNowPlayingInfoMediaType.audio.rawValue,
        ]
        if let art, art.cover == key(song) { info[MPMediaItemPropertyArtwork] = art.image }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
        #if os(macOS)
        MPNowPlayingInfoCenter.default().playbackState = playing ? .playing : .paused
        #endif
        let c = MPRemoteCommandCenter.shared()
        c.nextTrackCommand.isEnabled = hasNext
        c.changeShuffleModeCommand.currentShuffleType = queue.shuffle ? .items : .off
        c.changeRepeatModeCommand.currentRepeatType = mode == .one ? .one : mode == .all ? .all : .off
    }
    private func key(_ s: Song) -> String { "\(s.albumId)-\(s.cover ?? "")" }
    private func loadArt(_ s: Song) {
        guard let cover = s.cover, let client, art?.cover != key(s) else { return }
        Task {
            var data = try? await client.data("/music/albums/\(s.albumId)/cover", ["w": "800", "v": cover])
            if data == nil { data = store?.cover(s.albumId).flatMap { try? Data(contentsOf: $0) } }
            guard let data, let image = makeArtwork?(data), let song, key(song) == key(s) else { return }
            art = (key(s), image); updateNowPlaying()
        }
    }
}
