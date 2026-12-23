/** The music library's API, and the player for songs. */
import { useSyncExternalStore } from "react";

import { api, auth, request } from "./api";

export interface Song {
  id: number;
  title: string;
  artist: string;
  artist_id: number;
  album: string;
  album_id: number;
  album_artist: string;
  cover: string | null;
  disc: number;
  number: number | null;
  year: number | null;
  genre: string | null;
  duration: number;
  fmt: string;
  bitrate: number | null;
  sample_rate: number | null;
  bit_depth: number | null;
  lossless: boolean;
  loved: boolean;
  can_edit?: boolean;
}
export interface Album {
  id: number;
  title: string;
  artist: string;
  artist_id: number;
  year: number | null;
  genre: string | null;
  cover: string | null;
}
export interface AlbumDetail extends Album { duration: number; tracks: Song[]; can_edit: boolean; locked: boolean; source: string | null }
/** An album or artist found online. */
export interface AlbumMatch {
  source: string; ref: string; label: string; title: string; artist: string; year: number | null; genre: string | null;
  cover: string | null; thumb: string | null; songs: number | null; kind: string | null; link: string | null; score: number;
}
export interface ArtistMatch { source: string; ref: string; label: string; name: string; picture: string; thumb: string | null; note: string | null }
export interface CoverRef { album_id: number; cover: string }
export interface Artist { id: number; name: string; albums?: number; plays?: number; cover?: CoverRef | null; picture?: string | null }
export interface ArtistDetail { id: number; name: string; picture: string | null; can_edit: boolean; albums: Album[]; appears_on: Album[]; top: Song[] }
export interface MusicHome {
  added: Album[];
  recent: Album[];
  artists: Artist[];
  count: { songs: number; albums: number; artists: number; loved: number };
}
export interface Playlist {
  id: number;
  name: string;
  description: string | null;
  shared: boolean;
  mine: boolean;
  owner: string | null;
  source: string | null;
  follow: boolean;
  can_follow: boolean;
  checked_at: string | null;
  last_error: string | null;
  songs: number;
  duration: number;
  waiting: number;
  covers: CoverRef[];
}
export interface PlaylistEntry {
  id: number;
  title: string;
  artist: string;
  album: string;
  duration: number;
  waiting: boolean;
  track: Song | null;
}
export interface Connection { available: boolean; connected: boolean; account: string | null; error: string | null; redirect_uri?: string; problem?: string | null }
export type Connections = Record<"plex" | "spotify" | "lastfm", Connection>;
/** A playlist somewhere else. */
export interface There { ref: string; name: string; songs: number | null; note?: string | null }
export interface Brought { added: number; removed: number; here: number; note: string | null; playlist: Playlist }
export interface PlaylistDetail extends Playlist { entries: PlaylistEntry[] }

type Query = Record<string, string | number | boolean | undefined>;
const query = (q: Query) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};
const send = (method: string, body?: unknown): RequestInit => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

/** A picture chosen on this device, or the address of one. */
const sendPicture = (p: File | string): RequestInit =>
  typeof p === "string" ? send("POST", { url: p }) : { method: "POST", body: p, headers: { "Content-Type": p.type || "application/octet-stream" } };

/** Fired after a song's details were changed. */
export const MUSIC_EVENT = "trove:music-changed";
/** Fired after a playlist is made, changed or deleted. */
export const PLAYLISTS_EVENT = "trove:playlists-changed";
const changed = <T,>(r: T) => { window.dispatchEvent(new Event(PLAYLISTS_EVENT)); return r; };

export const music = {
  home: () => request<MusicHome>("/music/home"),
  artists: (q: Query = {}) => request<{ total: number; artists: Artist[] }>(`/music/artists${query(q)}`),
  artist: (id: number) => request<ArtistDetail>(`/music/artists/${id}`),
  albums: (q: Query = {}) => request<{ total: number; albums: Album[] }>(`/music/albums${query(q)}`),
  album: (id: number) => request<AlbumDetail>(`/music/albums/${id}`),
  songs: (q: Query = {}) => request<{ total: number; tracks: Song[] }>(`/music/tracks${query(q)}`),
  genres: () => request<{ name: string; songs: number }[]>("/music/genres"),
  search: (q: string) => request<{ artists: Artist[]; albums: Album[]; tracks: Song[] }>(`/music/search${query({ q })}`),
  albumMatches: (id: number, title: string, artist: string) =>
    request<{ matches: AlbumMatch[]; problems: string[]; songs: number }>(`/music/albums/${id}/matches?${new URLSearchParams({ title, artist })}`),
  useMatch: (id: number, body: { source: string; ref: string; replace: boolean; cover: boolean; songs: boolean }) =>
    request<{ album: AlbumDetail; songs_changed: number; no_cover: boolean }>(`/music/albums/${id}/match`, send("POST", body)),
  changeAlbum: (id: number, body: { title?: string; artist?: string; year?: number | null; genre?: string | null; locked?: boolean }) =>
    request<AlbumDetail>(`/music/albums/${id}`, send("PATCH", body)),
  albumPicture: (id: number, picture: File | string) => request<AlbumDetail>(`/music/albums/${id}/cover`, sendPicture(picture)),
  resetAlbum: (id: number) => request<AlbumDetail>(`/music/albums/${id}/reset`, send("POST")),
  artistMatches: (id: number, name: string) => request<{ matches: ArtistMatch[] }>(`/music/artists/${id}/matches${query({ name })}`),
  renameArtist: (id: number, name: string) => request<ArtistDetail>(`/music/artists/${id}`, send("PATCH", { name })),
  artistPicture: (id: number, picture: File | string) => request<ArtistDetail>(`/music/artists/${id}/picture`, sendPicture(picture)),
  changeSong: (id: number, body: { title: string; artist: string; number: number | null; disc: number; genre: string | null }) =>
    request<AlbumDetail>(`/music/tracks/${id}`, send("PATCH", body)).then((r) => { window.dispatchEvent(new Event(MUSIC_EVENT)); return r; }),
  love: (id: number, on: boolean) => request<void>(`/music/tracks/${id}/love`, send(on ? "PUT" : "DELETE")),
  plays: (plays: Play[]) => request<{ saved: number }>("/music/plays", send("POST", { plays })),
  playlists: () => request<Playlist[]>("/music/playlists"),
  playlist: (id: number) => request<PlaylistDetail>(`/music/playlists/${id}`),
  createPlaylist: (name: string, track_ids: number[] = []) =>
    request<Playlist>("/music/playlists", send("POST", { name, track_ids })).then(changed),
  updatePlaylist: (id: number, body: Partial<Pick<Playlist, "name" | "description" | "shared" | "follow">>) =>
    request<Playlist>(`/music/playlists/${id}`, send("PATCH", body)).then(changed),
  deletePlaylist: (id: number) => request<void>(`/music/playlists/${id}`, send("DELETE")).then(changed),
  addToPlaylist: (id: number, track_ids: number[]) =>
    request<{ added: number }>(`/music/playlists/${id}/tracks`, send("POST", { track_ids })).then(changed),
  removeEntry: (id: number, entry: number) => request<void>(`/music/playlists/${id}/entries/${entry}`, send("DELETE")).then(changed),
  reorder: (id: number, entry_ids: number[]) => request<void>(`/music/playlists/${id}/order`, send("PUT", { entry_ids })),
  checkPlaylist: (id: number) => request<Brought>(`/music/playlists/${id}/check`, send("POST")),
  now: (track_id: number) => request<void>("/music/now", send("POST", { track_id })),
  connections: () => request<Connections>("/music/connections"),
  connect: (service: "spotify" | "lastfm") => request<{ url: string }>(`/music/${service}/connect`, send("POST")),
  plexConnect: () => request<{ url: string }>("/music/plex/connect", send("POST")),
  plexFinish: () => request<{ connected: boolean }>("/music/plex/finish", send("POST")),
  disconnect: (service: string) => request<void>(`/music/connections/${service}`, send("DELETE")),
  there: (source: "plex" | "spotify") => request<There[]>(`/music/import/${source}`),
  bring: (body: { link?: string; source?: string; ref?: string; follow: boolean }) => request<Brought>("/music/import", send("POST", body)).then(changed),
  bringFile: (file: File, pick: string[] = []) => {
    const form = new FormData();
    form.append("file", file);
    pick.forEach((p) => form.append("pick", p));
    return request<{ playlists?: There[]; done?: Brought[] }>("/music/import/file", { method: "POST", body: form }).then(changed);
  },
};

export const albumCover = (albumId: number, cover: string | null | undefined, w = 400) =>
  cover ? `/api/v1/music/albums/${albumId}/cover?w=${w}&v=${cover}&access_token=${auth.access ?? ""}` : null;

/** An artist's own picture, else the cover of an album of theirs. */
export const artistPicture = (a: Pick<Artist, "id" | "picture" | "cover">, w = 400) =>
  a.picture ? `/api/v1/music/artists/${a.id}/picture?w=${w}&v=${a.picture}&access_token=${auth.access ?? ""}`
    : a.cover ? albumCover(a.cover.album_id, a.cover.cover, w) : null;

/** 3:07, or 1:02:45. */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${r}` : `${m}:${r}`;
}

/** 48 min, or 3 hr 20 min. */
export function length(seconds: number): string {
  const m = Math.max(1, Math.round(seconds / 60));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} hr${m % 60 ? ` ${m % 60} min` : ""}`;
}

/** "FLAC 24-bit / 96 kHz", "MP3 320 kbps". */
export function quality(s: Song): string {
  const khz = s.sample_rate ? `${Number((s.sample_rate / 1000).toFixed(1))} kHz` : "";
  if (s.lossless) return [s.fmt.toUpperCase(), [s.bit_depth && `${s.bit_depth}-bit`, khz].filter(Boolean).join(" / ")].filter(Boolean).join(" ");
  return [s.fmt === "m4a" ? "AAC" : s.fmt.toUpperCase(), s.bitrate ? `${Math.round(s.bitrate / 1000)} kbps` : ""].filter(Boolean).join(" ");
}

export function shuffled<T>(list: T[]): T[] {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

// -- the player ----------------------------------------------------------------

interface Play { track_id: number; played_at: string; seconds: number }
export type Repeat = "off" | "all" | "one";
/** One place in the queue. The same song can be in it twice. */
export interface Queued { key: number; song: Song }

export interface MusicState {
  queue: Queued[];
  index: number;
  playing: boolean;
  shuffle: boolean;
  repeat: Repeat;
  volume: number;
  error: string | null;
}

const MIME: Record<string, string> = {
  mp3: "audio/mpeg", m4a: "audio/mp4", alac: 'audio/mp4; codecs="alac"', flac: "audio/flac", ogg: 'audio/ogg; codecs="vorbis"',
  oga: 'audio/ogg; codecs="vorbis"', opus: 'audio/ogg; codecs="opus"', aac: "audio/aac", wav: "audio/wav",
};
const STORE = "trove.music.queue";
const PLAYS = "trove.music.plays";
const READY_BEFORE = 25; // seconds before the end to fetch the next song
const LEAD = 0.02; // how long before the end to start it: about what browsers take to get going

/**
 * Plays songs one after another without a break. Two audio elements take turns: the next
 * song is loaded in the idle one before this one ends, and started as it does.
 */
class MusicPlayer {
  private els: HTMLAudioElement[] = [];
  private on = 0;
  private state: MusicState;
  private listeners = new Set<() => void>();
  private nextKey = 1;
  /** The queue as it was before shuffling. */
  private order: number[] = [];
  private ready: number | null = null; // key of the song loaded in the idle element
  private timer: ReturnType<typeof setTimeout> | null = null;
  private heard = 0;
  private lastTime = 0;
  private startedAt = 0;
  private told = 0;
  private tried: { key: number; step: number } = { key: -1, step: 0 };
  private failures = 0;
  private resumeAt = 0;

  constructor() {
    this.state = { queue: [], index: 0, playing: false, shuffle: false, repeat: "off", volume: 1, error: null };
    try {
      const s = JSON.parse(localStorage.getItem(STORE) || "null");
      if (s && Array.isArray(s.songs)) {
        const queue = s.songs.map((song: Song) => ({ key: this.nextKey++, song }));
        this.state = { ...this.state, queue, index: Math.min(s.index || 0, Math.max(0, queue.length - 1)), shuffle: Boolean(s.shuffle),
          repeat: s.repeat || "off", volume: s.volume ?? 1 };
        this.order = Array.isArray(s.order) ? s.order.map((i: number) => queue[i]?.key).filter(Boolean) : queue.map((q: Queued) => q.key);
        this.resumeAt = s.position || 0;
      }
    } catch {
      /* nothing kept */
    }
    if (typeof window !== "undefined") {
      window.addEventListener("pagehide", () => this.keep());
    }
  }

  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; };
  snapshot = () => this.state;
  get current(): Queued | null { return this.state.queue[this.state.index] ?? null; }
  get position(): number { return this.el?.src ? this.el.currentTime || 0 : this.resumeAt; }
  get duration(): number {
    const d = this.el?.duration;
    return d && Number.isFinite(d) ? d : this.current?.song.duration ?? 0;
  }
  private get el(): HTMLAudioElement | undefined { return this.els[this.on]; }

  private set(change: Partial<MusicState>) {
    this.state = { ...this.state, ...change };
    this.listeners.forEach((f) => f());
  }

  private keep() {
    const { queue, index, shuffle, repeat, volume } = this.state;
    // A very long queue isn't worth keeping whole: what's around now is.
    const from = queue.length > 1000 ? Math.max(0, index - 50) : 0;
    const part = queue.slice(from, from + 1000);
    const at = new Map(part.map((q, i) => [q.key, i]));
    try {
      localStorage.setItem(STORE, JSON.stringify({ songs: part.map((q) => q.song), index: index - from, shuffle, repeat, volume,
        order: this.order.map((k) => at.get(k)).filter((i) => i !== undefined), position: this.position }));
    } catch {
      /* storage full or off */
    }
  }

  private setup() {
    if (this.els.length) return;
    this.els = [0, 1].map((n) => {
      const el = new Audio();
      el.preload = "auto";
      el.volume = this.state.volume;
      const mine = (fn: () => void) => () => { if (this.on === n) fn(); };
      el.addEventListener("timeupdate", mine(() => this.tick()));
      el.addEventListener("ended", mine(() => void this.ended()));
      el.addEventListener("play", mine(() => { this.set({ playing: true, error: null }); this.announce(); }));
      el.addEventListener("pause", mine(() => { if (!el.ended) { this.cancel(); this.set({ playing: false }); this.keep(); } }));
      el.addEventListener("playing", mine(() => { this.failures = 0; if (this.told !== this.startedAt) { this.told = this.startedAt; this.tell(); } }));
      el.addEventListener("error", mine(() => { if (el.getAttribute("src")) void this.failed(); }));
      return el;
    });
  }

  private url(song: Song, step = 0): string {
    // Converted when the browser says it can't play this kind of file, or turned out not to.
    const mime = MIME[song.fmt];
    const plays = mime && this.els[0].canPlayType(mime) !== "";
    const as = step >= 2 ? "mp3" : plays ? "" : song.lossless && this.els[0].canPlayType("audio/flac") ? "flac" : "mp3";
    return `/api/v1/music/tracks/${song.id}/stream?access_token=${auth.access ?? ""}${as ? `&as=${as}` : ""}`;
  }

  /** The place in the queue after this one, or null at the end. */
  private after(): number | null {
    const { queue, index, repeat } = this.state;
    if (repeat === "one") return index;
    if (index + 1 < queue.length) return index + 1;
    return repeat === "all" && queue.length ? 0 : null;
  }

  private cancel() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }

  /** The queue or the place in it changed: what's ready to follow may not be right any more. */
  private forget() {
    this.cancel();
    this.ready = null;
    const idle = this.els[1 - this.on];
    if (idle && !idle.paused) idle.pause();
  }

  private tick() {
    const el = this.el!;
    const step = el.currentTime - this.lastTime;
    if (step > 0 && step < 2) this.heard += step;
    this.lastTime = el.currentTime;
    const left = this.duration - el.currentTime;
    const next = this.after();
    if (next === null || el.paused || !Number.isFinite(left)) return;
    const following = this.state.queue[next];
    if (left < READY_BEFORE && this.ready === null) {
      this.ready = following.key;
      const idle = this.els[1 - this.on];
      idle.src = this.url(following.song);
      idle.load();
    }
    if (left < 1.2 && !this.timer && this.ready === following.key) {
      this.timer = setTimeout(() => {
        this.timer = null;
        const idle = this.els[1 - this.on];
        if (this.ready !== following.key || el.paused || idle.readyState < 3) return; // "ended" sees to it
        this.finish();
        this.ready = null;
        this.on = 1 - this.on;
        this.begin(next);
        void idle.play().catch(() => this.set({ playing: false }));
      }, Math.max(0, (left - LEAD) * 1000));
    }
  }

  private async ended() {
    this.finish();
    const next = this.after();
    if (next === null) {
      this.set({ playing: false, index: 0 });
      this.resumeAt = 0;
      this.load(0, 0, false);
      this.keep();
      return;
    }
    this.load(next, 0, true);
  }

  /** Note a song that was heard. Kept here until the server has it, so being offline loses nothing. */
  private finish() {
    const song = this.current?.song;
    const enough = song && (this.heard >= 240 || this.heard >= (song.duration || this.duration) / 2 - 1);
    if (song && enough && this.heard > 1) {
      const waiting = this.waiting();
      waiting.push({ track_id: song.id, played_at: new Date(this.startedAt || Date.now()).toISOString(), seconds: Math.round(this.heard) });
      try { localStorage.setItem(PLAYS, JSON.stringify(waiting.slice(-500))); } catch { /* storage off */ }
      void this.report();
    }
    this.heard = 0;
    this.lastTime = 0;
  }

  private waiting(): Play[] {
    try { return JSON.parse(localStorage.getItem(PLAYS) || "[]"); } catch { return []; }
  }

  private async report() {
    const plays = this.waiting();
    if (!plays.length) return;
    try {
      await music.plays(plays);
      // Ones finished meanwhile stay for next time.
      localStorage.setItem(PLAYS, JSON.stringify(this.waiting().slice(plays.length)));
    } catch {
      /* next time */
    }
  }

  private begin(index: number) {
    this.heard = 0;
    this.lastTime = 0;
    this.startedAt = Date.now();
    this.resumeAt = 0;
    this.set({ index, error: null });
    this.announce();
    this.keep();
  }

  /** Say what's on, for people who've connected Last.fm. */
  private tell() {
    const id = this.current?.song.id;
    if (id) void music.now(id).catch(() => undefined);
  }

  private load(index: number, at: number, play: boolean, step = 0) {
    this.setup();
    this.forget();
    const entry = this.state.queue[index];
    if (!entry) return;
    const el = this.el!;
    if (step === 0) this.begin(index);
    this.lastTime = at;
    el.src = this.url(entry.song, step);
    if (at > 0) el.currentTime = at; // kept by the browser until it knows the length
    if (play) {
      this.set({ playing: true });
      void el.play().catch((e: DOMException) => { if (e.name === "NotAllowedError") this.set({ playing: false }); });
    }
  }

  private async failed() {
    const entry = this.current;
    if (!entry) return;
    const at = this.lastTime;
    if (this.tried.key !== entry.key) this.tried = { key: entry.key, step: 0 };
    this.tried.step++;
    if (this.tried.step <= 2) {
      // First with a fresh sign-in, since the one in the address may have run out; then converted.
      try { await api.me(); } catch { /* the next try shows it */ }
      if (this.current?.key === entry.key) this.load(this.state.index, at, true, this.tried.step);
      return;
    }
    this.failures++;
    const next = this.after();
    const message = `Couldn't play “${entry.song.title}”.`;
    if (this.failures < 3 && next !== null && next !== this.state.index) {
      this.load(next, 0, true);
    } else {
      this.set({ playing: false });
    }
    this.set({ error: message });
  }

  private announce() {
    const song = this.current?.song;
    if (!song || !("mediaSession" in navigator)) return;
    const art = albumCover(song.album_id, song.cover, 512);
    const ms = navigator.mediaSession;
    ms.metadata = new MediaMetadata({ title: song.title, artist: song.artist, album: song.album,
      artwork: art ? [{ src: art, sizes: "512x512", type: "image/jpeg" }] : [] });
    const act = (name: MediaSessionAction, fn: ((d: MediaSessionActionDetails) => void) | null) => {
      try { ms.setActionHandler(name, fn); } catch { /* not in this browser */ }
    };
    act("play", () => this.resume());
    act("pause", () => this.pause());
    act("previoustrack", () => this.previous());
    act("nexttrack", () => this.next());
    act("seekto", (d) => { if (d.seekTime != null) this.seek(d.seekTime); });
    act("seekbackward", null);
    act("seekforward", null);
  }

  // -- what the pages call --

  play(songs: Song[], index = 0, shuffle = false) {
    if (!songs.length) return;
    this.finish();
    let queue = songs.map((song) => ({ key: this.nextKey++, song }));
    this.order = queue.map((q) => q.key);
    if (shuffle) {
      queue = shuffled(queue);
      index = 0;
    }
    this.set({ queue, shuffle });
    this.failures = 0;
    this.load(index, 0, true);
  }

  jump(index: number) {
    if (!this.state.queue[index]) return;
    this.finish();
    this.load(index, 0, true);
  }

  pause = () => { this.el?.pause(); };
  resume = () => {
    if (!this.current) return;
    if (!this.el?.getAttribute("src")) this.load(this.state.index, this.resumeAt, true);
    else void this.el.play().catch(() => this.set({ playing: false }));
  };
  toggle = () => { if (this.state.playing) this.pause(); else this.resume(); };

  next = () => {
    const { queue, index, repeat } = this.state;
    const to = index + 1 < queue.length ? index + 1 : repeat === "all" ? 0 : null;
    if (to !== null) this.jump(to);
  };

  previous = () => {
    if (this.position > 4 || this.state.index === 0) this.seek(0);
    else this.jump(this.state.index - 1);
  };

  seek = (seconds: number) => {
    this.cancel();
    const at = Math.max(0, Math.min(seconds, this.duration - 0.2));
    if (this.el?.getAttribute("src")) {
      this.el.currentTime = at;
      this.lastTime = at;
    } else this.resumeAt = at;
    this.listeners.forEach((f) => f());
  };

  setVolume = (volume: number) => { this.els.forEach((e) => { e.volume = volume; }); this.set({ volume }); };
  setRepeat = (repeat: Repeat) => { this.forget(); this.set({ repeat }); this.keep(); };

  setShuffle = (on: boolean) => {
    const { queue, index } = this.state;
    const now = queue[index];
    this.forget();
    if (on) {
      const rest = shuffled(queue.filter((_, i) => i !== index));
      this.set({ shuffle: true, queue: now ? [now, ...rest] : rest, index: 0 });
    } else {
      const by = new Map(queue.map((q) => [q.key, q]));
      const back = this.order.map((k) => by.get(k)).filter((q): q is Queued => Boolean(q));
      this.set({ shuffle: false, queue: back, index: Math.max(0, back.findIndex((q) => q.key === now?.key)) });
    }
    this.keep();
  };

  /** Add songs right after this one, or at the end. */
  add(songs: Song[], next: boolean) {
    const more = songs.map((song) => ({ key: this.nextKey++, song }));
    const { queue, index } = this.state;
    if (!queue.length) return this.play(songs);
    this.forget();
    const now = queue[index];
    const at = next ? index + 1 : queue.length;
    this.set({ queue: [...queue.slice(0, at), ...more, ...queue.slice(at)] });
    const place = next ? this.order.indexOf(now.key) + 1 : this.order.length;
    this.order.splice(place, 0, ...more.map((q) => q.key));
    this.keep();
  }

  remove(key: number) {
    const { queue, index } = this.state;
    const at = queue.findIndex((q) => q.key === key);
    if (at < 0 || at === index) return;
    this.forget();
    this.order = this.order.filter((k) => k !== key);
    this.set({ queue: queue.filter((q) => q.key !== key), index: at < index ? index - 1 : index });
    this.keep();
  }

  loved(id: number, loved: boolean) {
    this.set({ queue: this.state.queue.map((q) => (q.song.id === id ? { ...q, song: { ...q.song, loved } } : q)) });
  }

  /** Stop and put the player away. */
  close = () => {
    this.finish();
    this.forget();
    this.els.forEach((e) => { e.pause(); e.removeAttribute("src"); });
    this.order = [];
    this.resumeAt = 0;
    this.set({ queue: [], index: 0, playing: false, error: null });
    try { localStorage.removeItem(STORE); } catch { /* storage off */ }
  };
}

export const musicPlayer = new MusicPlayer();
export const useMusic = () => useSyncExternalStore(musicPlayer.subscribe, musicPlayer.snapshot);

const LOVED_EVENT = "trove:loved";
/** Mark a song as a favourite everywhere it's on screen. */
export async function setLoved(song: Song, on: boolean) {
  const tell = (loved: boolean) => {
    musicPlayer.loved(song.id, loved);
    window.dispatchEvent(new CustomEvent(LOVED_EVENT, { detail: { id: song.id, loved } }));
  };
  tell(on);
  try {
    await music.love(song.id, on);
  } catch {
    tell(!on);
  }
}
export function onLoved(fn: (id: number, loved: boolean) => void) {
  const h = (e: Event) => { const d = (e as CustomEvent).detail; fn(d.id, d.loved); };
  window.addEventListener(LOVED_EVENT, h);
  return () => window.removeEventListener(LOVED_EVENT, h);
}
