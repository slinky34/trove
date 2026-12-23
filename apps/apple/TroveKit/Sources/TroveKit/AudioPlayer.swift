import AVFoundation
import MediaPlayer
import Observation

/// Plays audiobooks and podcast episodes. `position` is always seconds from the start of the
/// whole book, however many files it's in.
@MainActor @Observable
public final class AudioPlayer {
    public enum Sleep: Equatable, Sendable { case off, at(Date), endOfChapter }

    public private(set) var item: Item?
    public private(set) var timeline: Timeline?
    public private(set) var playing = false
    public private(set) var loading = false
    public private(set) var position = 0.0
    public private(set) var error: String?
    public private(set) var queue: [Item] = []
    public private(set) var sleep: Sleep = .off
    public var rate: Float {
        didSet {
            UserDefaults.standard.set(rate, forKey: "player.rate")
            player.defaultRate = rate
            if playing { player.rate = rate }
            updateNowPlaying()
        }
    }

    public var duration: Double { timeline?.duration ?? 0 }
    public var chapterIndex: Int? { timeline?.chapterIndex(at: position) }
    public var chapter: Chapter? { chapterIndex.flatMap { timeline?.chapters[$0] } }

    private let player = AVPlayer()
    private var client: TroveClient?
    private var outbox: ProgressOutbox?
    private var downloads: Downloads?
    private var track = 0
    private var remote: URL?
    private var generation = 0
    private var recoveries = 0
    private var lastSave = Date.distantPast
    private var sleepChapter: Int?
    private var watchers: [NSObjectProtocol] = []
    private var statusWatch: NSKeyValueObservation?
    private var artwork: MPMediaItemArtwork?
    /// Turns image data into lock-screen art; the app supplies it so this file needs no UIKit.
    public var makeArtwork: ((Data) -> MPMediaItemArtwork?)?

    /// Something is about to play here, so the music makes way.
    var willPlay: (() -> Void)?
    /// Takes it to the TV instead, when this device is a TV's remote.
    var divert: ((Item, Double?) -> Bool)?
    /// For the Mac's AirPlay button, which has to be told what it sends.
    public var airplay: AVPlayer { player }

    public init() {
        let saved = UserDefaults.standard.float(forKey: "player.rate")
        rate = saved > 0 ? saved : 1
        player.defaultRate = rate
        player.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 2), queue: .main) { [weak self] t in
            MainActor.assumeIsolated { self?.tick(t.seconds) }
        }
        let center = NotificationCenter.default
        watchers.append(center.addObserver(forName: AVPlayerItem.didPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] n in
            let ended = n.object as? AVPlayerItem
            MainActor.assumeIsolated { if let self, ended === self.player.currentItem { self.trackEnded() } }
        })
        watchers.append(center.addObserver(forName: AVPlayerItem.failedToPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] n in
            let failed = n.object as? AVPlayerItem
            MainActor.assumeIsolated { if let self, failed === self.player.currentItem { self.recover() } }
        })
        #if !os(macOS)
        watchers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] n in
            let type = (n.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init)
            let options = AVAudioSession.InterruptionOptions(rawValue: n.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0)
            MainActor.assumeIsolated {
                if type == .began { self?.pause() } else if type == .ended, options.contains(.shouldResume) { self?.resume() }
            }
        })
        watchers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { [weak self] n in
            let reason = (n.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt).flatMap(AVAudioSession.RouteChangeReason.init)
            // Headphones pulled out: don't carry on out loud.
            if reason == .oldDeviceUnavailable { MainActor.assumeIsolated { self?.pause() } }
        })
        #endif
        wireRemote()
    }

    public func attach(client: TroveClient?, outbox: ProgressOutbox?, downloads: Downloads?) {
        if client == nil { close() }
        self.client = client; self.outbox = outbox; self.downloads = downloads
    }

    // MARK: Starting

    public func play(_ summary: Item, at start: Double? = nil) async {
        if divert?(summary, start) == true { return }
        if item?.id == summary.id, timeline != nil {
            if let start { seek(start) }
            resume()
            return
        }
        guard let client else { return }
        willPlay?()
        SystemPlayer.commands(songs: false)
        save(force: true)
        player.pause()
        generation += 1
        let mine = generation
        item = summary; timeline = nil; position = 0; error = nil; loading = true; playing = false; recoveries = 0; artwork = nil
        if sleep == .endOfChapter { sleep = .off }
        do {
            let local = downloads?.saved[summary.id]
            var detail = local?.item ?? summary
            let info: AudioInfo
            if let audio = local?.audio {
                info = audio
                if let p = try? await client.progress(summary.id) { detail.progress = p }
            } else {
                async let d = client.item(summary.id)
                async let a = client.audio(summary.id)
                (detail, info) = try await (d, a)
            }
            guard mine == generation else { return }
            let place = await outbox?.resume(summary.id, server: detail.progress) ?? detail.progress ?? ReadProgress()
            guard mine == generation else { return }
            item = detail
            let line = Timeline(info)
            timeline = line
            remote = info.tracks.isEmpty ? info.remoteUrl.flatMap(URL.init(string:)) : nil
            let from = start ?? (place.status == "finished" ? 0 : place.audioPositionSeconds ?? 0)
            position = line.clamp(from)
            activateSession()
            try await load(position, autoplay: true)
            Task { await loadArtwork(detail, mine) }
        } catch {
            guard mine == generation else { return }
            loading = false
            self.error = error.localizedDescription
        }
    }

    private func load(_ seconds: Double, autoplay: Bool) async throws {
        guard let item, let timeline, let client else { return }
        let mine = generation
        let (index, offset) = timeline.locate(seconds)
        let url: URL
        if timeline.tracks.isEmpty, let file = downloads?.file(item.id) {
            url = file
        } else if timeline.tracks.isEmpty {
            guard let remote, ["http", "https"].contains(remote.scheme ?? "") else { throw TroveError.http(404, "There's no audio for this yet.") }
            url = remote
        } else if let file = downloads?.file(item.id, sequence: timeline.tracks[index].sequence) {
            url = file
        } else {
            url = try await client.streamURL(item.id, sequence: timeline.tracks[index].sequence)
        }
        guard mine == generation else { return }
        track = index
        loading = true
        let next = AVPlayerItem(url: url)
        next.audioTimePitchAlgorithm = .timeDomain
        statusWatch = next.observe(\.status) { [weak self] i, _ in
            let failed = i.status == .failed, ready = i.status == .readyToPlay
            Task { @MainActor in
                guard let self, i === self.player.currentItem else { return }
                if failed { self.recover() } else if ready { self.loading = false; self.updateNowPlaying() }
            }
        }
        player.replaceCurrentItem(with: next)
        if offset > 0.1 { await player.seek(to: CMTime(seconds: offset, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero) }
        guard mine == generation, player.currentItem === next else { return }
        if autoplay { playing = true; player.playImmediately(atRate: rate) }
        updateNowPlaying()
    }

    /// A stream's sign-in lasts an hour and home networks drop. Pick up where it stopped
    /// with a fresh address, but don't hammer a server that's really gone.
    private func recover() {
        guard let client, item != nil, timeline != nil else { return }
        let wasPlaying = playing, at = position, mine = generation
        guard recoveries < 3 else {
            playing = false; loading = false; recoveries = 0
            error = "Playback stopped. Check your connection to Trove."
            save(force: true)
            return
        }
        recoveries += 1
        loading = true
        let wait = recoveries
        Task {
            try? await Task.sleep(for: .seconds(wait))
            guard mine == generation else { return }
            if let token = try? await client.accessToken() { _ = try? await client.accessToken(rejecting: token) }
            do { try await load(at, autoplay: wasPlaying) } catch {
                guard mine == generation else { return }
                recover()
            }
        }
    }

    // MARK: Controls

    public func toggle() { playing ? pause() : resume() }

    public func resume() {
        guard item != nil, timeline != nil else { return }
        error = nil
        if player.currentItem == nil || player.currentItem?.status == .failed {
            recoveries = 0
            playing = true
            recover()
            return
        }
        activateSession()
        playing = true
        player.playImmediately(atRate: rate)
        updateNowPlaying()
    }

    public func pause() {
        guard playing else { return }
        playing = false
        player.pause()
        save(force: true)
        updateNowPlaying()
    }

    public func seek(_ seconds: Double) {
        guard let timeline else { return }
        let target = timeline.clamp(seconds)
        let (index, offset) = timeline.locate(target)
        position = target
        if sleep == .endOfChapter { sleepChapter = timeline.chapterIndex(at: target) }
        if index == track, player.currentItem != nil {
            player.seek(to: CMTime(seconds: offset, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
            updateNowPlaying()
        } else {
            let on = playing
            Task { do { try await load(target, autoplay: on) } catch { recover() } }
        }
    }

    public func skip(_ delta: Double) { seek(position + delta) }
    public func nextChapter() { if let t = timeline?.nextChapter(from: position) { seek(t) } }
    public func previousChapter() { if let timeline { seek(timeline.previousChapter(from: position)) } }

    public func setSleep(minutes: Int?) { sleep = minutes.map { .at(Date().addingTimeInterval(Double($0) * 60)) } ?? .off }
    public func sleepAtChapterEnd() { sleep = .endOfChapter; sleepChapter = chapterIndex }

    public func enqueue(_ new: Item) { if new.id != item?.id, !queue.contains(where: { $0.id == new.id }) { queue.append(new) } }
    public func dequeue(_ id: Int) { queue.removeAll { $0.id == id } }

    public func close() {
        guard item != nil else { return }
        save(force: true)
        generation += 1
        player.pause(); player.replaceCurrentItem(with: nil)
        item = nil; timeline = nil; playing = false; loading = false; position = 0; sleep = .off; error = nil; queue = []
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
    }

    // MARK: Time

    private func tick(_ seconds: Double) {
        guard playing, !loading, seconds.isFinite, let timeline else { return }
        position = timeline.position(track: track, offset: seconds)
        if player.timeControlStatus == .playing { recoveries = 0 }
        switch sleep {
        case .at(let date) where date <= Date(): sleep = .off; pause()
        case .endOfChapter where timeline.chapterIndex(at: position - 0.5) != sleepChapter: sleep = .off; pause()
        default: break
        }
        save()
    }

    private func trackEnded() {
        guard let timeline else { return }
        if timeline.tracks.indices.contains(track + 1) {
            let next = timeline.tracks[track + 1].start
            position = next
            Task { do { try await load(next, autoplay: playing) } catch { recover() } }
            return
        }
        playing = false
        position = duration
        if let item { send(item.id, ProgressUpdate(percent: 100, audioPositionSeconds: duration.rounded(.down), status: "finished")) }
        let stopHere = sleep == .endOfChapter
        sleep = .off
        updateNowPlaying()
        if !stopHere, !queue.isEmpty {
            let next = queue.removeFirst()
            Task { await play(next) }
        }
    }

    @ObservationIgnored private var saving: Task<Void, Never>?
    /// Saves your place now, and hands back the save so a screen can wait for it.
    public func saveNow() -> Task<Void, Never>? { save(force: true); return saving }

    private func save(force: Bool = false) {
        guard let item, timeline != nil, position > 0, force || Date().timeIntervalSince(lastSave) >= 15 else { return }
        // An end-of-book save already went out as finished.
        if duration > 0, position >= duration { return }
        lastSave = Date()
        send(item.id, ProgressUpdate(percent: duration > 0 ? position / duration * 100 : nil, audioPositionSeconds: position.rounded(.down)))
    }

    private func send(_ id: Int, _ update: ProgressUpdate) {
        guard let outbox, let client else { return }
        saving = Task { await outbox.save(id, update, with: client) }
    }

    // MARK: System

    private func activateSession() {
        #if !os(macOS)
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playback, mode: .spokenAudio, policy: .longFormAudio)
        try? s.setActive(true)
        #endif
    }

    private func wireRemote() {
        let c = MPRemoteCommandCenter.shared()
        func on(_ command: MPRemoteCommand, _ run: @escaping @MainActor (AudioPlayer, MPRemoteCommandEvent) -> Void) {
            command.addTarget { [weak self] event in
                Task { @MainActor in if let self { run(self, event) } }
                return .success
            }
        }
        on(c.playCommand) { p, _ in p.resume() }
        on(c.pauseCommand) { p, _ in p.pause() }
        on(c.togglePlayPauseCommand) { p, _ in p.toggle() }
        c.skipForwardCommand.preferredIntervals = [30]
        c.skipBackwardCommand.preferredIntervals = [15]
        on(c.skipForwardCommand) { p, _ in p.skip(30) }
        on(c.skipBackwardCommand) { p, _ in p.skip(-15) }
        on(c.changePlaybackPositionCommand) { p, e in
            if let e = e as? MPChangePlaybackPositionCommandEvent { p.seek(e.positionTime) }
        }
    }

    private func updateNowPlaying() {
        guard let item else { return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: chapter?.title ?? item.title,
            MPMediaItemPropertyAlbumTitle: item.title,
            MPMediaItemPropertyArtist: item.byline,
            MPMediaItemPropertyPlaybackDuration: duration,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: position,
            MPNowPlayingInfoPropertyPlaybackRate: playing ? Double(rate) : 0,
            MPNowPlayingInfoPropertyDefaultPlaybackRate: Double(rate),
        ]
        if let artwork { info[MPMediaItemPropertyArtwork] = artwork }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
        #if os(macOS)
        MPNowPlayingInfoCenter.default().playbackState = playing ? .playing : .paused
        #endif
    }

    private func loadArtwork(_ item: Item, _ mine: Int) async {
        var data: Data?
        if let local = downloads?.cover(item.id) { data = try? Data(contentsOf: local) }
        if data == nil, item.hasCover { data = try? await client?.data("/items/\(item.id)/cover", ["w": "800"]) }
        guard mine == generation, let data, let art = makeArtwork?(data) else { return }
        artwork = art
        updateNowPlaying()
    }
}
