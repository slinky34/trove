/** Finding an album or artist online, and fixing the details of music by hand. */
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { ApiError } from "../lib/api";
import { type AlbumDetail, type AlbumMatch, type ArtistDetail, type ArtistMatch, music, type Song } from "../lib/music";

const msg = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);
const FILES = "Your music files are never changed.";

export function Dialog({ title, wide, onClose, children }: { title: string; wide?: boolean; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return createPortal(
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-label={title} style={{ width: `min(${wide ? 860 : 620}px, 100%)` }} onClick={(e) => e.stopPropagation()}>
        <h3>{title}</h3>
        {children}
      </div>
    </div>, document.body);
}

const Close = ({ onClose, children }: { onClose: () => void; children?: ReactNode }) => (
  <div className="row" style={{ justifyContent: "flex-end" }}><button type="button" onClick={onClose}>{children ? "Cancel" : "Close"}</button>{children}</div>
);

/** Deezer, Apple Music and MusicBrainz, with the likeliest album first. */
export function FindAlbum({ album, onClose, onDone }: { album: AlbumDetail; onClose: () => void; onDone: (a: AlbumDetail, note: string) => void }) {
  const [title, setTitle] = useState(album.title);
  const [artist, setArtist] = useState(album.artist);
  const [found, setFound] = useState<{ matches: AlbumMatch[]; problems: string[]; songs: number } | null>(null);
  const [songs, setSongs] = useState(false);
  const [cover, setCover] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function search(e?: FormEvent) {
    e?.preventDefault();
    setBusy("search");
    setError(null);
    try { setFound(await music.albumMatches(album.id, title, artist)); } catch (err) { setError(msg(err, "Couldn't search")); } finally { setBusy(null); }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void search(); }, []);

  async function use(m: AlbumMatch, replace: boolean) {
    setBusy(m.source + m.ref);
    setError(null);
    try {
      const r = await music.useMatch(album.id, { source: m.source, ref: m.ref, replace, cover, songs: replace && songs });
      const parts = [replace ? `Now as ${m.label} has it.` : `Filled in from ${m.label}.`];
      if (r.songs_changed) parts.push(`${r.songs_changed} song ${r.songs_changed === 1 ? "name" : "names"} changed.`);
      if (r.no_cover) parts.push("Its cover couldn't be fetched.");
      onDone(r.album, parts.join(" "));
    } catch (err) { setError(msg(err, "Couldn't use that one")); setBusy(null); }
  }

  return (
    <Dialog title="Find metadata" wide onClose={onClose}>
      <form className="row" onSubmit={search}>
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Album" aria-label="Album" style={{ flex: 2, minWidth: 180 }} />
        <input value={artist} onChange={(e) => setArtist(e.target.value)} placeholder="Artist (optional)" aria-label="Artist" style={{ flex: 1, minWidth: 140 }} />
        <button className="primary" disabled={busy !== null || !title.trim()}>{busy === "search" ? "Searching…" : "Search"}</button>
      </form>
      <div className="row small" style={{ gap: 18, flexWrap: "wrap" }}>
        <label className="row"><input type="checkbox" checked={cover} onChange={(e) => setCover(e.target.checked)} /> Use its cover</label>
        <label className="row"><input type="checkbox" checked={songs} onChange={(e) => setSongs(e.target.checked)} /> Fix song names and numbers too</label>
        <span className="muted">{FILES}</span>
      </div>
      {error && <div className="error">{error}</div>}
      {found?.problems.map((p) => <div key={p} className="notice small">{p}</div>)}
      <div className="folder-list" style={{ maxHeight: "58vh" }}>
        {!found && busy && <p className="muted">Asking Deezer, Apple Music and MusicBrainz…</p>}
        {found?.matches.length === 0 && <p className="muted">Nothing found. Try a shorter title, or leave out the artist.</p>}
        {found?.matches.map((m) => (
          <div key={m.source + m.ref} className="match album-match">
            {m.thumb ? <img src={m.thumb} alt="" loading="lazy" referrerPolicy="no-referrer" onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} /> : <div className="req-nocover" />}
            <div style={{ flex: 1, minWidth: 0 }}>
              <div className="title">{m.title}</div>
              <div className="small">{m.artist}</div>
              <div className="muted small">{[m.kind, m.year, m.genre, m.songs && `${m.songs} ${m.songs === 1 ? "song" : "songs"}${m.songs === found.songs ? "" : ` (you have ${found.songs})`}`].filter(Boolean).join(" · ")}</div>
              {m.link && <a className="small" href={m.link} target="_blank" rel="noreferrer noopener">See it on {m.label}</a>}
            </div>
            <div className="stack" style={{ alignItems: "flex-end", gap: 6 }}>
              <span className="badge">{m.label}</span>
              <button className="primary" disabled={busy !== null} onClick={() => void use(m, true)}>{busy === m.source + m.ref ? "Applying…" : "Use this"}</button>
              <button className="linklike small" disabled={busy !== null} onClick={() => void use(m, false)} title="Only what this album doesn't have yet">Fill gaps only</button>
            </div>
          </div>
        ))}
      </div>
      <Close onClose={onClose} />
    </Dialog>
  );
}

export function EditAlbum({ album, onClose, onDone }: { album: AlbumDetail; onClose: () => void; onDone: (a: AlbumDetail, note: string) => void }) {
  const [f, setF] = useState({ title: album.title, artist: album.artist, year: album.year ? String(album.year) : "", genre: album.genre ?? "", url: "", locked: true });
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((v) => ({ ...v, [k]: e.target.value }));

  async function run(what: () => Promise<AlbumDetail>, note: string) {
    setBusy(true);
    setError(null);
    try { onDone(await what(), note); } catch (err) { setError(msg(err, "Couldn't save")); setBusy(false); }
  }
  const save = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      // The picture first: it is what can be refused, and saving after it keeps the lock as chosen.
      if (file) await music.albumPicture(album.id, file);
      else if (f.url.trim()) await music.albumPicture(album.id, f.url.trim());
      return music.changeAlbum(album.id, { title: f.title, artist: f.artist, year: f.year ? Number(f.year) : null, genre: f.genre || null, locked: f.locked });
    }, "Saved.");
  };
  return (
    <Dialog title="Edit album" onClose={onClose}>
      <form className="stack" style={{ gap: 14 }} onSubmit={save}>
        <div className="edit-grid">
          <label className="wide">Title<input value={f.title} onChange={set("title")} required maxLength={1024} /></label>
          <label className="wide">Artist<input value={f.artist} onChange={set("artist")} required maxLength={512} /></label>
          <label>Year<input value={f.year} onChange={set("year")} inputMode="numeric" pattern="[12][0-9]{3}" title="Four digits, like 1994" /></label>
          <label>Genre<input value={f.genre} onChange={set("genre")} maxLength={128} /></label>
          <label>Cover from a web address<input value={f.url} onChange={set("url")} type="url" placeholder="https://…" /></label>
          <label>…or from this device<input type="file" accept="image/*" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
        </div>
        <label className="row small"><input type="checkbox" checked={f.locked} onChange={(e) => setF((v) => ({ ...v, locked: e.target.checked }))} /> Lock: scans won't change this album</label>
        <p className="muted small" style={{ margin: 0 }}>{FILES}</p>
        {error && <div className="error">{error}</div>}
        <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
          <button type="button" className="linklike small" disabled={busy}
            onClick={() => { if (confirm("Go back to the details and cover in the files? What was changed here for this album and its songs is lost.")) void run(() => music.resetAlbum(album.id), "Back to what the files say."); }}>
            Go back to what the files say
          </button>
          <Close onClose={onClose}><button className="primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button></Close>
        </div>
      </form>
    </Dialog>
  );
}

export function EditArtist({ artist, onClose, onDone }: { artist: ArtistDetail; onClose: () => void; onDone: (a: ArtistDetail) => void }) {
  const [name, setName] = useState(artist.name);
  const [query, setQuery] = useState(artist.name);
  const [found, setFound] = useState<ArtistMatch[] | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState<"search" | "save" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function search() {
    setBusy("search");
    setError(null);
    try { setFound((await music.artistMatches(artist.id, query)).matches); } catch (err) { setError(msg(err, "Couldn't search")); } finally { setBusy(null); }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void search(); }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy("save");
    setError(null);
    try {
      let now = artist;
      if (file || picked) now = await music.artistPicture(artist.id, file ?? picked!);
      if (name.trim() !== artist.name) now = await music.renameArtist(artist.id, name.trim());
      onDone(now);
    } catch (err) { setError(msg(err, "Couldn't save")); setBusy(null); }
  }
  return (
    <Dialog title="Edit artist" onClose={onClose}>
      <form className="stack" style={{ gap: 14 }} onSubmit={save}>
        <div className="edit-grid">
          <label className="wide">Name<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={512} /></label>
        </div>
        <p className="muted small" style={{ margin: 0 }}>Give it the name of another artist here to put the two together. {FILES}</p>
        <div className="row">
          <input value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Find a picture of" style={{ flex: 1, minWidth: 0 }}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void search(); } }} />
          <button type="button" disabled={busy !== null || !query.trim()} onClick={() => void search()}>{busy === "search" ? "Searching…" : "Find pictures"}</button>
        </div>
        <div className="artist-picks">
          {found?.length === 0 && <p className="muted small">No pictures found.</p>}
          {found?.map((a) => (
            <button key={a.ref} type="button" aria-pressed={picked === a.picture} onClick={() => { setPicked(picked === a.picture ? null : a.picture); setFile(null); }}>
              <img src={a.thumb ?? ""} alt="" loading="lazy" referrerPolicy="no-referrer" />
              <span>{a.name}</span>
              <span className="muted small">{a.note ?? a.label}</span>
            </button>
          ))}
        </div>
        <label className="small muted">…or a picture from this device <input type="file" accept="image/*" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPicked(null); }} /></label>
        {error && <div className="error">{error}</div>}
        <Close onClose={onClose}><button className="primary" disabled={busy !== null || !name.trim()}>{busy === "save" ? "Saving…" : "Save"}</button></Close>
      </form>
    </Dialog>
  );
}

export function EditSong({ song, onClose, onDone }: { song: Song; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ title: song.title, artist: song.artist, number: song.number != null ? String(song.number) : "", disc: String(song.disc), genre: song.genre ?? "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((v) => ({ ...v, [k]: e.target.value }));
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await music.changeSong(song.id, { title: f.title, artist: f.artist, number: f.number ? Number(f.number) : null, disc: Number(f.disc) || 1, genre: f.genre || null });
      onDone();
    } catch (err) { setError(msg(err, "Couldn't save")); setBusy(false); }
  }
  return (
    <Dialog title="Edit song" onClose={onClose}>
      <form className="stack" style={{ gap: 14 }} onSubmit={save}>
        <div className="edit-grid">
          <label className="wide">Title<input value={f.title} onChange={set("title")} required maxLength={1024} /></label>
          <label className="wide">Artist<input value={f.artist} onChange={set("artist")} required maxLength={1024} /></label>
          <label>Number<input value={f.number} onChange={set("number")} type="number" min={0} max={9999} /></label>
          <label>Disc<input value={f.disc} onChange={set("disc")} type="number" min={1} max={999} /></label>
          <label>Genre<input value={f.genre} onChange={set("genre")} maxLength={128} /></label>
        </div>
        <p className="muted small" style={{ margin: 0 }}>{FILES} Scans keep what you save here.</p>
        {error && <div className="error">{error}</div>}
        <Close onClose={onClose}><button className="primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button></Close>
      </form>
    </Dialog>
  );
}
