/** Pieces the music pages share: covers, album cards, song rows and "Add to playlist". */
import { ArrowDown, ArrowUp, Disc3, Download, Heart, ListEnd, ListPlus, ListStart, MicVocal, MoreHorizontal, Pause, Pencil, Play, Plus, Trash2, Volume2 } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";

import { auth } from "../lib/api";
import { type Album, albumCover, type Artist, artistPicture, clock, type CoverRef, music, musicPlayer, onLoved, type Playlist, setLoved, type Song, useMusic } from "../lib/music";
import GenCover from "./GenCover";
import { EditSong } from "./MusicEdit";

export function Art({ album, w = 400 }: { album: { id: number; title: string; artist?: string; cover: string | null }; w?: number }) {
  const [broken, setBroken] = useState(false);
  const src = albumCover(album.id, album.cover, w);
  if (!src || broken) return <GenCover title={album.title} author={album.artist} square />;
  return <img className="cover square" src={src} alt="" loading="lazy" onError={() => setBroken(true)} />;
}

/** A playlist's picture: up to four covers from it. */
export function Mosaic({ covers, title }: { covers: CoverRef[]; title: string }) {
  if (!covers.length) return <GenCover title={title} square />;
  const four = covers.length >= 4 ? covers.slice(0, 4) : covers.slice(0, 1);
  return (
    <div className={`cover square mosaic n${four.length}`}>
      {four.map((c) => <img key={c.album_id} src={albumCover(c.album_id, c.cover, four.length > 1 ? 200 : 400) ?? ""} alt="" loading="lazy" />)}
    </div>
  );
}

export function AlbumCard({ album, sub }: { album: Album; sub?: string }) {
  const playAll = async () => { const a = await music.album(album.id); musicPlayer.play(a.tracks); };
  return (
    <div className="card album-card">
      <Link to={`/music/album/${album.id}`} aria-label={`${album.title}, ${album.artist}`}><Art album={album} /></Link>
      <button className="card-play" title={`Play ${album.title}`} onClick={() => void playAll().catch(() => undefined)}><Play size={18} fill="currentColor" /></button>
      <Link to={`/music/album/${album.id}`} className="title">{album.title}</Link>
      {sub !== undefined ? <div className="byline">{sub}</div>
        : <Link to={`/music/by/${album.artist_id}`} className="byline">{album.artist}</Link>}
    </div>
  );
}

export function ArtistCard({ artist }: { artist: Artist }) {
  const src = artistPicture(artist);
  return (
    <Link to={`/music/by/${artist.id}`} className="card artist-card">
      {src ? <img className="cover square round" src={src} alt="" loading="lazy" />
        : <div className="cover square round artist-blank"><MicVocal size={34} /></div>}
      <div className="title">{artist.name}</div>
      <div className="byline">
        {artist.plays ? `${artist.plays} ${artist.plays === 1 ? "play" : "plays"}` : artist.albums ? `${artist.albums} ${artist.albums === 1 ? "album" : "albums"}` : ""}
      </div>
    </Link>
  );
}

export function LoveButton({ song, size = 16 }: { song: Song; size?: number }) {
  const [on, setOn] = useState(song.loved);
  useEffect(() => setOn(song.loved), [song.id, song.loved]);
  useEffect(() => onLoved((id, loved) => { if (id === song.id) setOn(loved); }), [song.id]);
  return (
    <button className={`icon ghost love${on ? " on" : ""}`} aria-pressed={on} title={on ? "Remove from favourites" : "Add to favourites"}
      onClick={(e) => { e.stopPropagation(); void setLoved(song, !on); }}>
      <Heart size={size} fill={on ? "currentColor" : "none"} />
    </button>
  );
}

/** A menu that stays on the screen wherever its button is. */
export function MenuButton({ title, children, className = "", icon }: { title: string; className?: string; icon?: ReactNode; children: (close: () => void) => ReactNode }) {
  const [at, setAt] = useState<{ x: number; y: number; up: boolean } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const close = () => setAt(null);
  useEffect(() => {
    if (!at) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { close(); button.current?.focus(); } };
    window.addEventListener("keydown", key);
    window.addEventListener("scroll", close, { passive: true });
    window.addEventListener("resize", close);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("scroll", close); window.removeEventListener("resize", close); };
  }, [at]);
  return (
    <>
      <button ref={button} className={`icon ghost ${className}`} title={title} aria-label={title} aria-haspopup="menu" aria-expanded={Boolean(at)}
        onClick={(e) => {
          e.stopPropagation();
          const r = e.currentTarget.getBoundingClientRect();
          const up = r.bottom + 320 > window.innerHeight && r.top > window.innerHeight / 2;
          setAt(at ? null : { x: Math.max(8, Math.min(r.right - 230, window.innerWidth - 238)), y: up ? window.innerHeight - r.top + 4 : r.bottom + 4, up });
        }}>
        {icon ?? <MoreHorizontal size={17} />}
      </button>
      {at && createPortal(
        <div className="menu-layer" onClick={(e) => { e.stopPropagation(); close(); }}>
          <div className="float-menu" role="menu" onClick={(e) => e.stopPropagation()} style={{ left: at.x, [at.up ? "bottom" : "top"]: at.y }}>{children(close)}</div>
        </div>, document.body)}
    </>
  );
}

export function AddToPlaylist({ songs, onClose }: { songs: Song[]; onClose: () => void }) {
  const [lists, setLists] = useState<Playlist[] | null>(null);
  const [name, setName] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { music.playlists().then((l) => setLists(l.filter((p) => p.mine))).catch(() => setLists([])); }, []);
  const ids = songs.map((s) => s.id);
  async function run(what: () => Promise<unknown>) {
    setBusy(true);
    setNote(null);
    try { await what(); onClose(); } catch { setNote("That didn't work. Try again."); setBusy(false); }
  }
  return createPortal(
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-label="Add to playlist" onClick={(e) => e.stopPropagation()}>
        <h3>Add to playlist</h3>
        <p className="muted small" style={{ margin: 0 }}>{songs.length === 1 ? songs[0].title : `${songs.length} songs`}</p>
        <form className="row" onSubmit={(e) => { e.preventDefault(); if (name.trim()) void run(() => music.createPlaylist(name.trim(), ids)); }}>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="New playlist" maxLength={255} style={{ flex: 1, minWidth: 0 }} />
          <button className="primary" disabled={busy || !name.trim()}><Plus size={15} /> Create</button>
        </form>
        <div className="pick-list">
          {lists?.map((p) => (
            <button key={p.id} disabled={busy} onClick={() => void run(() => music.addToPlaylist(p.id, ids))}>
              <span>{p.name}</span><span className="muted small">{p.songs} {p.songs === 1 ? "song" : "songs"}</span>
            </button>
          ))}
          {lists?.length === 0 && <p className="muted small">You have no playlists yet.</p>}
        </div>
        {note && <p className="error">{note}</p>}
        <div className="row" style={{ justifyContent: "flex-end" }}><button onClick={onClose}>Cancel</button></div>
      </div>
    </div>, document.body);
}

export interface RowExtra { onRemove?: () => void; onUp?: () => void; onDown?: () => void }

export function SongMenu({ song, extra = {} }: { song: Song; extra?: RowExtra }) {
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState(false);
  return (
    <>
      <MenuButton title={`More for ${song.title}`} className="row-more">
        {(close) => {
          const act = (fn: () => void) => () => { close(); fn(); };
          return (
            <>
              <button role="menuitem" onClick={act(() => musicPlayer.add([song], true))}><ListStart size={15} /> Play next</button>
              <button role="menuitem" onClick={act(() => musicPlayer.add([song], false))}><ListEnd size={15} /> Add to queue</button>
              <button role="menuitem" onClick={act(() => setAdding(true))}><ListPlus size={15} /> Add to playlist…</button>
              <Link role="menuitem" to={`/music/album/${song.album_id}`} onClick={close}><Disc3 size={15} /> Go to album</Link>
              <Link role="menuitem" to={`/music/by/${song.artist_id}`} onClick={close}><MicVocal size={15} /> Go to artist</Link>
              <a role="menuitem" href={`/api/v1/music/tracks/${song.id}/stream?download=true&access_token=${auth.access ?? ""}`} onClick={close}><Download size={15} /> Download the file</a>
              {song.can_edit && <button role="menuitem" onClick={act(() => setEditing(true))}><Pencil size={15} /> Edit details…</button>}
              {extra.onUp && <button role="menuitem" onClick={act(extra.onUp)}><ArrowUp size={15} /> Move up</button>}
              {extra.onDown && <button role="menuitem" onClick={act(extra.onDown)}><ArrowDown size={15} /> Move down</button>}
              {extra.onRemove && <button role="menuitem" className="danger" onClick={act(extra.onRemove)}><Trash2 size={15} /> Remove from playlist</button>}
            </>
          );
        }}
      </MenuButton>
      {adding && <AddToPlaylist songs={[song]} onClose={() => setAdding(false)} />}
      {editing && <EditSong song={song} onClose={() => setEditing(false)} onDone={() => setEditing(false)} />}
    </>
  );
}

/** One song in a list. With `cover` it shows the album's picture, else the song's number on it. */
export function SongRow({ song, onPlay, cover = true, album = true, whose, extra }: {
  song: Song; onPlay: () => void; cover?: boolean; album?: boolean; whose?: string; extra?: RowExtra;
}) {
  const state = useMusic();
  const now = state.queue[state.index]?.song.id === song.id;
  const act = () => (now ? musicPlayer.toggle() : onPlay());
  return (
    <div className={`song${now ? " now" : ""}${cover ? "" : " numbered"}${album ? "" : " no-album"}`} onDoubleClick={() => { if (!now) onPlay(); }}>
      <button className="song-play" onClick={act} title={now && state.playing ? "Pause" : `Play ${song.title}`}>
        {cover ? <Art album={{ id: song.album_id, title: song.album, cover: song.cover }} w={96} /> : <span className="num">{song.number ?? "·"}</span>}
        <span className="over">{now ? (state.playing ? <><Volume2 className="is-on" size={16} /><Pause className="is-hover" size={15} fill="currentColor" /></> : <Play size={15} fill="currentColor" />)
          : <Play className="is-hover" size={15} fill="currentColor" />}</span>
      </button>
      <button className="song-text" onClick={act} tabIndex={-1}>
        <span className="song-title">{song.title}</span>
        {song.artist !== whose && <span className="song-artist">{song.artist}</span>}
      </button>
      {album && <Link className="song-album" to={`/music/album/${song.album_id}`}>{song.album}</Link>}
      <LoveButton song={song} />
      <span className="song-time">{clock(song.duration)}</span>
      <SongMenu song={song} extra={extra} />
    </div>
  );
}

export function SongList({ songs, onPlay, ...rest }: { songs: Song[]; onPlay?: (i: number) => void; cover?: boolean; album?: boolean; whose?: string }) {
  return (
    <div className="songs">
      {songs.map((s, i) => <SongRow key={`${s.id}-${i}`} song={s} onPlay={() => (onPlay ? onPlay(i) : musicPlayer.play(songs, i))} {...rest} />)}
    </div>
  );
}

