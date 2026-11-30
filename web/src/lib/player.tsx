/**
 * The persistent audio player for audiobooks and podcasts.
 *
 * An audiobook can be many files; the player presents them as one timeline.
 * `position` is always seconds from the start of the whole book, and is mapped
 * to (track, offset) when seeking. Progress is saved every 15 seconds, on pause
 * and when the tab is hidden.
 *
 * "Up next" (Audiobookshelf's queue): when an item ends, the next queued one
 * starts. The queue is kept in localStorage so it survives a reload.
 */
import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";

import { api, type AudioInfo, auth, type Chapter, coverUrl, type ItemDetail } from "./api";

interface PlayerState {
  item: ItemDetail | null;
  info: AudioInfo | null;
  playing: boolean;
  position: number;
  duration: number;
  rate: number;
  chapter: Chapter | null;
  /** Start an item; resumes saved progress unless `startAt` (seconds) is given. */
  play: (itemId: number, startAt?: number) => Promise<void>;
  toggle: () => void;
  seek: (seconds: number) => void;
  skip: (delta: number) => void;
  setRate: (rate: number) => void;
  close: () => void;
  queue: QueueEntry[];
  enqueue: (entry: QueueEntry, next?: boolean) => void;
  dequeue: (itemId: number) => void;
  clearQueue: () => void;
}

export interface QueueEntry {
  id: number;
  title: string;
}

function loadQueue(): QueueEntry[] {
  try {
    const q = JSON.parse(localStorage.getItem("trove.queue") || "[]");
    return Array.isArray(q) ? q.filter((e) => typeof e?.id === "number") : [];
  } catch {
    return [];
  }
}

const PlayerContext = createContext<PlayerState | null>(null);

export function usePlayer(): PlayerState {
  const ctx = useContext(PlayerContext);
  if (!ctx) throw new Error("usePlayer outside PlayerProvider");
  return ctx;
}

function trackUrl(itemId: number, sequence: number): string {
  return `/api/v1/items/${itemId}/file?sequence=${sequence}&access_token=${auth.access ?? ""}`;
}

export function PlayerProvider({ children }: { children: ReactNode }) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [item, setItem] = useState<ItemDetail | null>(null);
  const [info, setInfo] = useState<AudioInfo | null>(null);
  const [trackIndex, setTrackIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [rate, setRateState] = useState(() => Number(localStorage.getItem("trove.rate") || 1));
  const pendingSeek = useRef<number | null>(null);
  const [queue, setQueue] = useState<QueueEntry[]>(loadQueue);
  const playRef = useRef<(id: number, startAt?: number) => Promise<void>>();
  const queueRef = useRef(queue);
  queueRef.current = queue;
  useEffect(() => {
    try {
      localStorage.setItem("trove.queue", JSON.stringify(queue));
    } catch {
      /* storage unavailable */
    }
  }, [queue]);
  const lastSaved = useRef(0);

  if (!audio.current && typeof Audio !== "undefined") {
    audio.current = new Audio();
    audio.current.preload = "metadata";
  }

  const duration = info?.duration || audio.current?.duration || 0;

  const save = useCallback(
    (force = false) => {
      if (!item || !info) return;
      const now = Date.now();
      if (!force && now - lastSaved.current < 15000) return;
      lastSaved.current = now;
      const pos = currentPosition();
      const percent = duration ? Math.min(100, (pos / duration) * 100) : 0;
      void api
        .setProgress(item.id, {
          audio_position_seconds: Math.floor(pos),
          percent: Math.round(percent * 10) / 10,
          source: "web",
        })
        .catch(() => undefined);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [item, info, duration, trackIndex],
  );

  function currentPosition(): number {
    const el = audio.current;
    if (!el || !info) return 0;
    const start = info.tracks[trackIndex]?.start ?? 0;
    return start + (el.currentTime || 0);
  }

  function load(index: number, offset: number, autoplay: boolean) {
    const el = audio.current;
    if (!el || !info || !item) return;
    const src = info.tracks.length ? trackUrl(item.id, info.tracks[index].sequence) : (info.remote_url ?? "");
    if (el.src !== new URL(src, location.href).href) {
      el.src = src;
      pendingSeek.current = offset;
    } else {
      el.currentTime = offset;
    }
    setTrackIndex(index);
    el.playbackRate = rate;
    if (autoplay) void el.play().catch(() => setPlaying(false));
  }

  const seek = useCallback(
    (seconds: number) => {
      if (!info) return;
      const target = Math.max(0, Math.min(seconds, (info.duration || Infinity) - 0.5));
      let index = 0;
      info.tracks.forEach((t, i) => {
        if (t.start <= target) index = i;
      });
      const offset = target - (info.tracks[index]?.start ?? 0);
      load(index, offset, playing);
      setPosition(target);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [info, playing, item, rate],
  );

  // Wire element events once per loaded item.
  useEffect(() => {
    const el = audio.current;
    if (!el) return;
    const onTime = () => {
      setPosition(currentPosition());
      save();
    };
    const onLoaded = () => {
      if (pendingSeek.current != null) {
        el.currentTime = pendingSeek.current;
        pendingSeek.current = null;
      }
      el.playbackRate = rate;
    };
    const onEnded = () => {
      if (info && trackIndex < info.tracks.length - 1) {
        load(trackIndex + 1, 0, true);
      } else {
        setPlaying(false);
        save(true);
        const [next, ...rest] = queueRef.current;
        if (next && playRef.current) {
          setQueue(rest);
          void playRef.current(next.id);
        }
      }
    };
    const onPlay = () => setPlaying(true);
    const onPause = () => {
      setPlaying(false);
      save(true);
    };
    el.addEventListener("timeupdate", onTime);
    el.addEventListener("loadedmetadata", onLoaded);
    el.addEventListener("ended", onEnded);
    el.addEventListener("play", onPlay);
    el.addEventListener("pause", onPause);
    return () => {
      el.removeEventListener("timeupdate", onTime);
      el.removeEventListener("loadedmetadata", onLoaded);
      el.removeEventListener("ended", onEnded);
      el.removeEventListener("play", onPlay);
      el.removeEventListener("pause", onPause);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info, trackIndex, save, rate]);

  useEffect(() => {
    const onHide = () => document.visibilityState === "hidden" && save(true);
    document.addEventListener("visibilitychange", onHide);
    return () => document.removeEventListener("visibilitychange", onHide);
  }, [save]);

  const play = useCallback(async (itemId: number, startAt?: number) => {
    if (item?.id === itemId) {
      if (startAt !== undefined) seek(startAt);
      void audio.current?.play();
      return;
    }
    save(true);
    const [detail, audioInfo] = await Promise.all([api.item(itemId), api.audio(itemId)]);
    setItem(detail);
    setInfo(audioInfo);
    const resume = detail.progress?.audio_position_seconds ?? 0;
    const finished = detail.progress?.status === "finished";
    const start = startAt ?? (finished ? 0 : resume);
    let index = 0;
    audioInfo.tracks.forEach((t, i) => {
      if (t.start <= start) index = i;
    });
    const el = audio.current!;
    const src = audioInfo.tracks.length
      ? trackUrl(itemId, audioInfo.tracks[index].sequence)
      : (audioInfo.remote_url ?? "");
    pendingSeek.current = start - (audioInfo.tracks[index]?.start ?? 0);
    el.src = src;
    setTrackIndex(index);
    setPosition(start);
    el.playbackRate = rate;
    void el.play().catch(() => setPlaying(false));

    if ("mediaSession" in navigator) {
      const art = coverUrl(detail);
      navigator.mediaSession.metadata = new MediaMetadata({
        title: detail.title,
        artist: detail.authors.join(", ") || detail.series_name || "",
        album: detail.series_name || "",
        artwork: art ? [{ src: art, sizes: "512x512" }] : [],
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item, rate, save, seek]);

  playRef.current = play;

  const enqueue = useCallback((entry: QueueEntry, next = false) => {
    setQueue((q) => {
      const without = q.filter((e) => e.id !== entry.id);
      return next ? [entry, ...without] : [...without, entry];
    });
  }, []);
  const dequeue = useCallback((id: number) => setQueue((q) => q.filter((e) => e.id !== id)), []);
  const clearQueue = useCallback(() => setQueue([]), []);

  const toggle = useCallback(() => {
    const el = audio.current;
    if (!el) return;
    if (el.paused) void el.play();
    else el.pause();
  }, []);

  const skip = useCallback((delta: number) => seek(currentPosition() + delta),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [seek, info, trackIndex]);

  const setRate = useCallback((r: number) => {
    setRateState(r);
    localStorage.setItem("trove.rate", String(r));
    if (audio.current) audio.current.playbackRate = r;
  }, []);

  const close = useCallback(() => {
    save(true);
    audio.current?.pause();
    if (audio.current) audio.current.removeAttribute("src");
    setItem(null);
    setInfo(null);
    setPlaying(false);
  }, [save]);

  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    navigator.mediaSession.setActionHandler("seekbackward", () => skip(-15));
    navigator.mediaSession.setActionHandler("seekforward", () => skip(30));
    navigator.mediaSession.setActionHandler("play", () => void audio.current?.play());
    navigator.mediaSession.setActionHandler("pause", () => audio.current?.pause());
  }, [skip]);

  const chapters = info?.chapters ?? [];
  let chapter: Chapter | null = null;
  for (const c of chapters) if (c.start <= position + 0.5) chapter = c;

  return (
    <PlayerContext.Provider
      value={{
        item, info, playing, position, duration, rate, chapter, play, toggle, seek, skip, setRate, close,
        queue, enqueue, dequeue, clearQueue,
      }}
    >
      {children}
    </PlayerContext.Provider>
  );
}
