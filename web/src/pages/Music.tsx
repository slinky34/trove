/** Music: home, artists, albums, songs, favourites and playlists. */
import { GripVertical, Heart, Import, ListEnd, ListPlus, ListStart, Pencil, Play, Plus, RefreshCw, Search, Shuffle, Trash2, Users } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { Link, NavLink, Route, Routes, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { AddToPlaylist, AlbumCard, Art, ArtistCard, MenuButton, Mosaic, SongList, SongRow } from "../components/MusicParts";
import {
  type Album, type AlbumDetail, type Artist, type ArtistDetail, artistPicture, clock, length, music, MUSIC_EVENT, type MusicHome, musicPlayer,
  onLoved, type Playlist, type PlaylistDetail, PLAYLISTS_EVENT, quality, type Song,
} from "../lib/music";
import { EditAlbum, EditArtist, FindAlbum } from "../components/MusicEdit";
import MusicConnect from "./MusicConnect";

const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

/** Loads something, and says so when it can't. */
function useLoad<T>(load: () => Promise<T>, deps: unknown[]): [T | null, string | null, (v: T) => void, () => void] {
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const turn = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(() => {
    const mine = ++turn.current;
    load().then((v) => { if (mine === turn.current) { setValue(v); setError(null); } },
      (e) => { if (mine === turn.current) setError(e instanceof Error ? e.message : "Couldn't load this"); });
  }, deps);
  useEffect(() => { setValue(null); run(); }, [run]);
  useEffect(() => { window.addEventListener(MUSIC_EVENT, run); return () => window.removeEventListener(MUSIC_EVENT, run); }, [run]);
  return [value, error, setValue, run];
}

const Wait = ({ error }: { error: string | null }) => <p className={error ? "error" : "muted"}>{error ?? "Loading…"}</p>;

function Section({ title, to, children }: { title: string; to?: string; children: ReactNode }) {
  return (
    <section className="music-section">
      <div className="music-section-head"><h3>{title}</h3>{to && <Link to={to}>See all</Link>}</div>
      {children}
    </section>
  );
}
const Strip = ({ children }: { children: ReactNode }) => <div className="music-strip">{children}</div>;

const TABS = [["", "Home"], ["artists", "Artists"], ["albums", "Albums"], ["songs", "Songs"], ["playlists", "Playlists"], ["favourites", "Favourites"]];

function Frame({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  return (
    <>
      <div className="music-top">
        <h2>Music</h2>
        <form className="music-find" onSubmit={(e) => { e.preventDefault(); if (q.trim()) navigate(`/music/search?q=${encodeURIComponent(q.trim())}`); }}>
          <Search size={15} />
          <input type="search" value={q} placeholder="Find a song, album or artist" aria-label="Search your music" onChange={(e) => setQ(e.target.value)} />
        </form>
      </div>
      <nav className="tabs music-tabs">
        {TABS.map(([to, label]) => <NavLink key={to} to={`/music${to && `/${to}`}`} end className={({ isActive }) => (isActive ? "active" : "")}>{label}</NavLink>)}
      </nav>
      {children}
    </>
  );
}

async function shuffleAll(q: Record<string, string | number | boolean | undefined> = {}) {
  const { tracks } = await music.songs({ ...q, sort: "random", limit: 1000 });
  musicPlayer.play(tracks);
}

function HomePage({ isAdmin }: { isAdmin: boolean }) {
  const [home, error] = useLoad<MusicHome>(() => music.home(), []);
  const [lists] = useLoad<Playlist[]>(() => music.playlists(), []);
  if (!home) return <Wait error={error} />;
  if (!home.count.songs) {
    return <p className="muted">No songs yet. {isAdmin ? "The first scan may still be running: Activity, at the top right, shows how far it is." : "Ask your server's admin to scan the music folder."}</p>;
  }
  return (
    <>
      <div className="row music-actions">
        <button className="primary" onClick={() => void shuffleAll()}><Shuffle size={16} /> Shuffle everything</button>
        <span className="muted">{plural(home.count.songs, "song")}, {plural(home.count.albums, "album")}, {plural(home.count.artists, "artist")}</span>
      </div>
      {home.recent.length > 0 && <Section title="Recently played"><Strip>{home.recent.map((a) => <AlbumCard key={a.id} album={a} />)}</Strip></Section>}
      {lists && lists.length > 0 && <Section title="Playlists" to="/music/playlists"><Strip>{lists.slice(0, 20).map((p) => <PlaylistCard key={p.id} p={p} />)}</Strip></Section>}
      {home.artists.length > 0 && <Section title="Your most played artists"><Strip>{home.artists.map((a) => <ArtistCard key={a.id} artist={a} />)}</Strip></Section>}
      <Section title="Recently added" to="/music/albums?sort=added"><Strip>{home.added.map((a) => <AlbumCard key={a.id} album={a} />)}</Strip></Section>
    </>
  );
}

/** A long list, fetched a page at a time as the end comes near. */
function usePages<T>(fetch: (offset: number) => Promise<{ total: number; rows: T[] }>, deps: unknown[]) {
  const [rows, setRows] = useState<T[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const turn = useRef(0);
  const busy = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  const more = async (offset: number) => {
    const mine = turn.current;
    busy.current = true;
    try {
      const page = await fetch(offset);
      if (mine !== turn.current) return;
      setRows((r) => (offset === 0 ? page.rows : [...r, ...page.rows]));
      setTotal(page.total);
      setError(null);
    } catch (e) {
      if (mine === turn.current) setError(e instanceof Error ? e.message : "Couldn't load this");
    } finally {
      if (mine === turn.current) busy.current = false;
    }
  };
  useEffect(() => {
    turn.current++;
    setRows([]);
    setTotal(null);
    void more(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    const el = end.current;
    if (!el || total === null || rows.length >= total) return;
    const io = new IntersectionObserver((seen) => { if (seen[0].isIntersecting && !busy.current) void more(rows.length); }, { rootMargin: "800px" });
    io.observe(el);
    return () => io.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, total]);
  return { rows, total, error, setRows, end: <div ref={end} /> };
}

function ArtistsPage() {
  const [q, setQ] = useState("");
  const { rows, total, error, end } = usePages<Artist>(async (offset) => { const r = await music.artists({ q, offset, limit: 120 }); return { total: r.total, rows: r.artists }; }, [q]);
  return (
    <>
      <div className="row music-actions"><input type="search" placeholder="Filter artists" aria-label="Filter artists" value={q} onChange={(e) => setQ(e.target.value)} />{total !== null && <span className="muted">{plural(total, "artist")}</span>}</div>
      {error || total === null ? <Wait error={error} /> : <div className="grid">{rows.map((a) => <ArtistCard key={a.id} artist={a} />)}</div>}
      {end}
    </>
  );
}

function AlbumsPage() {
  const [params, setParams] = useSearchParams();
  const sort = params.get("sort") ?? "title", genre = params.get("genre") ?? "";
  const [genres] = useLoad(() => music.genres(), []);
  const { rows, total, error, end } = usePages<Album>(async (offset) => { const r = await music.albums({ sort, genre, offset, limit: 120 }); return { total: r.total, rows: r.albums }; }, [sort, genre]);
  const set = (k: string, v: string) => { const p = new URLSearchParams(params); if (v) p.set(k, v); else p.delete(k); setParams(p, { replace: true }); };
  return (
    <>
      <div className="row music-actions">
        <select value={sort} aria-label="Order" onChange={(e) => set("sort", e.target.value)}>
          <option value="title">Title</option><option value="artist">Artist</option><option value="added">Recently added</option><option value="year">Release year</option>
        </select>
        {genres && genres.length > 1 && (
          <select value={genre} aria-label="Genre" onChange={(e) => set("genre", e.target.value)}>
            <option value="">All genres</option>{genres.map((g) => <option key={g.name} value={g.name}>{g.name}</option>)}
          </select>
        )}
        {total !== null && <span className="muted">{plural(total, "album")}</span>}
      </div>
      {error || total === null ? <Wait error={error} /> : <div className="grid">{rows.map((a) => <AlbumCard key={a.id} album={a} />)}</div>}
      {end}
    </>
  );
}

function SongsPage({ loved = false }: { loved?: boolean }) {
  const [sort, setSort] = useState(loved ? "loved" : "title");
  const [q, setQ] = useState("");
  const ask = { sort, q, loved: loved || undefined };
  const { rows, total, error, setRows, end } = usePages<Song>(async (offset) => { const r = await music.songs({ ...ask, offset, limit: 150 }); return { total: r.total, rows: r.tracks }; }, [sort, q, loved]);
  useEffect(() => onLoved((id, on) => { if (loved && !on) setRows((r) => r.filter((s) => s.id !== id)); }), [loved, setRows]);
  // Play from here on: the rest of the list too, not only what's been scrolled to.
  const play = async (i: number) => {
    musicPlayer.play(rows, i);
    if (total !== null && rows.length < total) {
      const r = await music.songs({ ...ask, offset: rows.length, limit: 1000 });
      if (musicPlayer.snapshot().queue.length === rows.length && !musicPlayer.snapshot().shuffle) musicPlayer.add(r.tracks, false);
    }
  };
  if (loved && total === 0 && !q) return <p className="muted">Songs you mark with <Heart size={14} style={{ verticalAlign: "-2px" }} /> are kept here.</p>;
  return (
    <>
      <div className="row music-actions">
        <button className="primary" disabled={!rows.length} onClick={() => void play(0)}><Play size={15} fill="currentColor" /> Play</button>
        <button disabled={!rows.length} onClick={() => void shuffleAll({ q, loved: loved || undefined })}><Shuffle size={15} /> Shuffle</button>
        <input type="search" placeholder="Filter songs" aria-label="Filter songs" value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={sort} aria-label="Order" onChange={(e) => setSort(e.target.value)}>
          {loved && <option value="loved">Recently marked</option>}
          <option value="title">Title</option><option value="artist">Artist and album</option><option value="added">Recently added</option>
        </select>
        {total !== null && <span className="muted">{plural(total, "song")}</span>}
      </div>
      {error || total === null ? <Wait error={error} /> : <SongList songs={rows} onPlay={(i) => void play(i)} />}
      {end}
    </>
  );
}

function PlayButtons({ songs, children }: { songs: Song[]; children?: ReactNode }) {
  const [adding, setAdding] = useState(false);
  return (
    <div className="row music-actions">
      <button className="primary" disabled={!songs.length} onClick={() => musicPlayer.play(songs)}><Play size={15} fill="currentColor" /> Play</button>
      <button disabled={!songs.length} onClick={() => musicPlayer.play(songs, 0, true)}><Shuffle size={15} /> Shuffle</button>
      <MenuButton title="More">
        {(close) => (
          <>
            <button role="menuitem" onClick={() => { close(); musicPlayer.add(songs, true); }}><ListStart size={15} /> Play next</button>
            <button role="menuitem" onClick={() => { close(); musicPlayer.add(songs, false); }}><ListEnd size={15} /> Add to queue</button>
            <button role="menuitem" onClick={() => { close(); setAdding(true); }}><ListPlus size={15} /> Add to playlist…</button>
          </>
        )}
      </MenuButton>
      {children}
      {adding && <AddToPlaylist songs={songs} onClose={() => setAdding(false)} />}
    </div>
  );
}

function AlbumPage() {
  const { id } = useParams();
  const [album, error, setAlbum] = useLoad<AlbumDetail>(() => music.album(Number(id)), [id]);
  const [open, setOpen] = useState<"find" | "edit" | null>(null);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => setNote(null), [id]);
  if (!album) return <Wait error={error} />;
  const discs = [...new Set(album.tracks.map((t) => t.disc))];
  const kinds = [...new Set(album.tracks.map(quality))];
  return (
    <>
      <div className="album-head">
        <Art album={album} w={800} />
        <div>
          <h2>{album.title}</h2>
          <Link className="album-by" to={`/music/by/${album.artist_id}`}>{album.artist}</Link>
          <p className="muted">{[album.genre, album.year, plural(album.tracks.length, "song"), length(album.duration), kinds.length === 1 ? kinds[0] : null].filter(Boolean).join(" · ")}</p>
          <PlayButtons songs={album.tracks} />
          {album.can_edit && (
            <div className="row music-actions music-fix">
              <button onClick={() => setOpen("find")}><Search size={15} /> Find metadata</button>
              <button onClick={() => setOpen("edit")}><Pencil size={15} /> Edit</button>
            </div>
          )}
          {note && <p className="muted small" role="status">{note}</p>}
        </div>
      </div>
      {open === "find" && <FindAlbum album={album} onClose={() => setOpen(null)} onDone={(a, n) => { setAlbum(a); setNote(n); setOpen(null); }} />}
      {open === "edit" && <EditAlbum album={album} onClose={() => setOpen(null)} onDone={(a, n) => { setAlbum(a); setNote(n); setOpen(null); }} />}
      {discs.map((d) => (
        <div key={d}>
          {discs.length > 1 && <h4 className="disc">Disc {d}</h4>}
          <div className="songs">
            {album.tracks.map((t, i) => t.disc === d && <SongRow key={t.id} song={t} cover={false} album={false} whose={album.artist} onPlay={() => musicPlayer.play(album.tracks, i)} />)}
          </div>
        </div>
      ))}
    </>
  );
}

function ArtistPage() {
  const { id } = useParams();
  const [a, error, setArtist] = useLoad<ArtistDetail>(() => music.artist(Number(id)), [id]);
  const [editing, setEditing] = useState(false);
  const navigate = useNavigate();
  if (!a) return <Wait error={error} />;
  const all = (sort: string) => music.songs({ artist_id: a.id, sort, limit: 1000 }).then((r) => musicPlayer.play(r.tracks));
  return (
    <>
      <div className="page-head artist-head">{a.picture && <img src={artistPicture(a) ?? ""} alt="" />}<h2>{a.name}</h2></div>
      {editing && <EditArtist artist={a} onClose={() => setEditing(false)} onDone={(now) => {
        setEditing(false);
        if (now.id === a.id) setArtist(now); else navigate(`/music/by/${now.id}`, { replace: true });
      }} />}
      <div className="row music-actions">
        <button className="primary" onClick={() => void all("artist")}><Play size={15} fill="currentColor" /> Play</button>
        <button onClick={() => void all("random")}><Shuffle size={15} /> Shuffle</button>
        {a.can_edit && <button onClick={() => setEditing(true)}><Pencil size={15} /> Edit</button>}
      </div>
      {a.top.length > 0 && <Section title="You play these most"><SongList songs={a.top} whose={a.name} /></Section>}
      {a.albums.length > 0 && <Section title="Albums"><div className="grid">{a.albums.map((x) => <AlbumCard key={x.id} album={x} sub={x.year ? String(x.year) : ""} />)}</div></Section>}
      {a.appears_on.length > 0 && <Section title="Also on"><div className="grid">{a.appears_on.map((x) => <AlbumCard key={x.id} album={x} />)}</div></Section>}
    </>
  );
}

function SearchPage() {
  const [params] = useSearchParams();
  const q = params.get("q") ?? "";
  const [found, error] = useLoad(() => music.search(q || " "), [q]);
  if (!found) return <Wait error={error} />;
  if (!found.artists.length && !found.albums.length && !found.tracks.length) return <p className="muted">Nothing here for “{q}”. You can ask for it on the <Link to="/requests">Requests</Link> page.</p>;
  return (
    <>
      {found.artists.length > 0 && <Section title="Artists"><Strip>{found.artists.map((a) => <ArtistCard key={a.id} artist={a} />)}</Strip></Section>}
      {found.albums.length > 0 && <Section title="Albums"><Strip>{found.albums.map((a) => <AlbumCard key={a.id} album={a} />)}</Strip></Section>}
      {found.tracks.length > 0 && <Section title="Songs"><SongList songs={found.tracks} /></Section>}
    </>
  );
}

function PlaylistCard({ p }: { p: Playlist }) {
  return (
    <Link to={`/music/playlist/${p.id}`} className="card">
      <Mosaic covers={p.covers} title={p.name} />
      <div className="title">{p.name}</div>
      <div className="byline">{p.mine ? plural(p.songs, "song") : `From ${p.owner}`}</div>
    </Link>
  );
}

function PlaylistsPage() {
  const [lists, error, , again] = useLoad<Playlist[]>(() => music.playlists(), []);
  const [name, setName] = useState<string | null>(null);
  const navigate = useNavigate();
  useEffect(() => { window.addEventListener(PLAYLISTS_EVENT, again); return () => window.removeEventListener(PLAYLISTS_EVENT, again); }, [again]);
  if (!lists) return <Wait error={error} />;
  const mine = lists.filter((p) => p.mine), others = lists.filter((p) => !p.mine);
  return (
    <>
      <div className="row music-actions">
        {name === null ? <button className="primary" onClick={() => setName("")}><Plus size={15} /> New playlist</button> : (
          <form className="row" onSubmit={(e) => { e.preventDefault(); if (name.trim()) void music.createPlaylist(name.trim()).then((p) => navigate(`/music/playlist/${p.id}`)); }}>
            <input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Playlist name" maxLength={255} />
            <button className="primary" disabled={!name.trim()}>Create</button>
            <button type="button" onClick={() => setName(null)}>Cancel</button>
          </form>
        )}
        <Link className="button-like" to="/music/connections"><Import size={15} /> Bring in playlists</Link>
      </div>
      {!lists.length && <p className="muted">Make a playlist here, or add songs to one from the menu beside any song.</p>}
      {mine.length > 0 && <div className="grid">{mine.map((p) => <PlaylistCard key={p.id} p={p} />)}</div>}
      {others.length > 0 && <Section title="Shared with you"><div className="grid">{others.map((p) => <PlaylistCard key={p.id} p={p} />)}</div></Section>}
    </>
  );
}

const SOURCE: Record<string, string> = { plex: "Plex", spotify: "Spotify", apple: "Apple Music", deezer: "Deezer" };

function PlaylistPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [p, error, setP, again] = useLoad<PlaylistDetail>(() => music.playlist(Number(id)), [id]);
  const [editing, setEditing] = useState(false);
  const [checking, setChecking] = useState(false);
  const [drag, setDrag] = useState<number | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  if (!p) return <Wait error={error} />;
  const songs = p.entries.flatMap((e) => (e.track ? [e.track] : []));
  const attempt = (what: Promise<unknown>) => what.catch((e) => { setNote(e instanceof Error ? e.message : "That didn't work"); again(); });
  const move = (from: number, to: number) => {
    if (to < 0 || to >= p.entries.length || from === to) return;
    const entries = [...p.entries];
    const [one] = entries.splice(from, 1);
    entries.splice(to, 0, one);
    setP({ ...p, entries });
    void attempt(music.reorder(p.id, entries.map((e) => e.id)));
  };
  const remove = (entry: number) => {
    setP({ ...p, songs: p.songs - 1, entries: p.entries.filter((e) => e.id !== entry) });
    void attempt(music.removeEntry(p.id, entry));
  };
  return (
    <>
      <div className="album-head">
        <Mosaic covers={p.covers} title={p.name} />
        <div>
          {editing ? (
            <form className="stack" onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              const name = String(f.get("name")).trim();
              if (!name) return;
              void attempt(music.updatePlaylist(p.id, { name, description: String(f.get("description")).trim() || null, shared: f.get("shared") === "on" })
                .then((n) => { setP({ ...p, ...n }); setEditing(false); }));
            }}>
              <input name="name" defaultValue={p.name} maxLength={255} required aria-label="Name" />
              <textarea name="description" defaultValue={p.description ?? ""} maxLength={2000} rows={2} placeholder="What's it for?" aria-label="Description" />
              <label className="row small"><input type="checkbox" name="shared" defaultChecked={p.shared} /> Everyone on this server can play it</label>
              <div className="row"><button className="primary">Save</button><button type="button" onClick={() => setEditing(false)}>Cancel</button></div>
            </form>
          ) : (
            <>
              <h2>{p.name}</h2>
              {p.description && <p>{p.description}</p>}
              <p className="muted">
                {[p.mine ? null : `By ${p.owner}`, plural(p.songs, "song"), p.songs ? length(p.duration) : null].filter(Boolean).join(" · ")}
                {p.mine && p.shared && <> · <Users size={13} style={{ verticalAlign: "-2px" }} /> shared</>}
              </p>
              {p.mine && p.can_follow && (
                <div className="row small muted" style={{ marginBottom: 12, flexWrap: "wrap" }}>
                  <label className="row"><input type="checkbox" style={{ width: "auto" }} checked={p.follow}
                    onChange={(e) => void attempt(music.updatePlaylist(p.id, { follow: e.target.checked }).then((n) => setP({ ...p, ...n })))} />
                    Follow it on {SOURCE[p.source ?? ""] ?? p.source}</label>
                  <button className="icon ghost" title="Look for changes now" disabled={checking} onClick={() => {
                    setChecking(true);
                    setNote(null);
                    void attempt(music.checkPlaylist(p.id).then(() => again())).then(() => setChecking(false));
                  }}><RefreshCw size={14} /></button>
                  {p.checked_at && <span>Checked {new Date(p.checked_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}</span>}
                </div>
              )}
              {p.last_error && <p className="error">{p.last_error}</p>}
              {p.waiting > 0 && <p className="muted small">{p.waiting === 1 ? "1 song isn't in the library yet. It joins" : `${p.waiting} songs aren't in the library yet. They join`} in by {p.waiting === 1 ? "itself" : "themselves"} when added.</p>}
              <PlayButtons songs={songs}>
                {p.mine && <button className="icon ghost" title="Edit" onClick={() => setEditing(true)}><Pencil size={16} /></button>}
                {p.mine && <button className="icon ghost" title="Delete" onClick={() => {
                  if (confirm(`Delete the playlist “${p.name}”? The songs stay in your library.`)) void attempt(music.deletePlaylist(p.id).then(() => navigate("/music/playlists", { replace: true })));
                }}><Trash2 size={16} /></button>}
              </PlayButtons>
            </>
          )}
        </div>
      </div>
      {note && <p className="error">{note}</p>}
      {!p.entries.length && <p className="muted">Nothing in it yet. Use the menu beside a song or album and choose “Add to playlist”.</p>}
      <div className="songs">
        {p.entries.map((e, i) => {
          const at = p.entries.slice(0, i).filter((x) => x.track).length;
          return (
            <div key={e.id} className={`entry${over === i && drag !== null && drag !== i ? (drag < i ? " drop-after" : " drop-before") : ""}`}
              onDragOver={(ev) => { if (drag !== null) { ev.preventDefault(); setOver(i); } }}
              onDrop={(ev) => { ev.preventDefault(); if (drag !== null) move(drag, i); setDrag(null); setOver(null); }}>
              {p.mine && <span className="grip" draggable title="Drag to move" onDragStart={(ev) => { ev.dataTransfer.effectAllowed = "move"; ev.dataTransfer.setData("text/plain", String(i)); setDrag(i); }}
                onDragEnd={() => { setDrag(null); setOver(null); }}><GripVertical size={15} /></span>}
              {e.track ? (
                <SongRow song={e.track} onPlay={() => musicPlayer.play(songs, at)}
                  extra={p.mine ? { onRemove: () => remove(e.id), onUp: i > 0 ? () => move(i, i - 1) : undefined, onDown: i < p.entries.length - 1 ? () => move(i, i + 1) : undefined } : undefined} />
              ) : (
                <div className="song absent">
                  <span className="song-play"><span className="cover square" /></span>
                  <span className="song-text"><span className="song-title">{e.title}</span><span className="song-artist">{e.artist}</span></span>
                  <span className="song-album">{e.waiting ? "Not in the library yet" : "Not available"}</span>
                  <span />
                  <span className="song-time">{e.duration ? clock(e.duration) : ""}</span>
                  {p.mine ? <button className="icon ghost" title={`Remove ${e.title}`} onClick={() => remove(e.id)}><Trash2 size={15} /></button> : <span />}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </>
  );
}

export default function MusicPages({ isAdmin }: { isAdmin: boolean }) {
  return (
    <div className="music">
      <Frame>
        <Routes>
          <Route index element={<HomePage isAdmin={isAdmin} />} />
          <Route path="artists" element={<ArtistsPage />} />
          <Route path="albums" element={<AlbumsPage />} />
          <Route path="songs" element={<SongsPage key="all" />} />
          <Route path="favourites" element={<SongsPage key="loved" loved />} />
          <Route path="playlists" element={<PlaylistsPage />} />
          <Route path="album/:id" element={<AlbumPage />} />
          <Route path="by/:id" element={<ArtistPage />} />
          <Route path="playlist/:id" element={<PlaylistPage />} />
          <Route path="connections" element={<MusicConnect />} />
          <Route path="search" element={<SearchPage />} />
          <Route path="*" element={<HomePage isAdmin={isAdmin} />} />
        </Routes>
      </Frame>
    </div>
  );
}
