/** Music → Playlists → Bring in playlists: Plex, Spotify, Apple Music and Deezer, and Last.fm. */
import { Check, ExternalLink, FileUp, Link2, Unplug } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { PanelFold } from "../components/Fold";
import { ApiError, api, type SourceSettings } from "../lib/api";
import { type Brought, type Connection, type Connections, music, type There } from "../lib/music";

const say = (e: unknown, other: string) => (e instanceof ApiError || e instanceof Error ? e.message : other);

function Result({ r }: { r: Brought }) {
  const p = r.playlist;
  return (
    <li>
      <Link to={`/music/playlist/${p.id}`}>{p.name}</Link>{" "}
      <span className="muted small">
        {r.added || r.removed ? [r.added && `${r.added} added`, r.removed && `${r.removed} taken out`].filter(Boolean).join(", ") : "already up to date"}
        {p.waiting > 0 && `. ${p.waiting} not in your library yet`}{r.note && `. ${r.note}`}
      </span>
    </li>
  );
}

function Pick({ rows, onBring, follow }: { rows: There[]; follow?: boolean; onBring: (picked: There[], follow: boolean) => Promise<void> }) {
  const [on, setOn] = useState<Set<string>>(new Set());
  const [keep, setKeep] = useState(true);
  const [busy, setBusy] = useState(false);
  if (!rows.length) return <p className="muted">There are no playlists there.</p>;
  const toggle = (ref: string) => setOn((s) => { const n = new Set(s); if (!n.delete(ref)) n.add(ref); return n; });
  return (
    <div className="stack">
      <div className="pick-list tick">
        <label><input type="checkbox" checked={on.size === rows.length} onChange={() => setOn(on.size === rows.length ? new Set() : new Set(rows.map((r) => r.ref)))} /><strong>All of them</strong></label>
        {rows.map((r) => (
          <label key={r.ref}>
            <input type="checkbox" checked={on.has(r.ref)} onChange={() => toggle(r.ref)} />
            <span>{r.name}{r.note && <span className="muted small"> · {r.note}</span>}</span>
            {r.songs != null && <span className="muted small">{r.songs}</span>}
          </label>
        ))}
      </div>
      {follow && <label className="row small"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} /> Keep them up to date: look for changes every day</label>}
      <div className="row"><button className="primary" disabled={busy || !on.size} onClick={async () => {
        setBusy(true);
        await onBring(rows.filter((r) => on.has(r.ref)), keep);
        setBusy(false);
        setOn(new Set());
      }}>{busy ? "Bringing them in…" : `Bring in ${on.size || ""}`}</button></div>
    </div>
  );
}

function Service({ title, about, state, children, onConnect, onDisconnect, missing }: {
  title: string; about: string; state: Connection; children?: ReactNode; missing: string; onConnect: () => void; onDisconnect: () => void;
}) {
  return (
    <section className="panel">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>{title}</h3>
        {state.connected ? (
          <span className="row"><span className="chip"><Check size={13} /> {state.account || "Connected"}</span>
            <button className="icon" title={`Disconnect ${title}`} onClick={onDisconnect}><Unplug size={15} /></button></span>
        ) : state.available && <button className="primary" onClick={onConnect}><ExternalLink size={15} /> Connect</button>}
      </div>
      <p className="muted small">{state.available ? about : missing}</p>
      {state.error && <p className="error">{state.error} {state.connected && <button onClick={onConnect}>Sign in again</button>}</p>}
      {children}
    </section>
  );
}

export default function MusicConnect() {
  const [params, setParams] = useSearchParams();
  const [state, setState] = useState<Connections | null>(null);
  const [error, setError] = useState<string | null>(params.get("error"));
  const [note, setNote] = useState<string | null>(null);
  const [done, setDone] = useState<Brought[]>([]);
  const [there, setThere] = useState<Partial<Record<"plex" | "spotify", There[]>>>({});
  const [link, setLink] = useState("");
  const [follow, setFollow] = useState(true);
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<{ file: File; rows: There[] } | null>(null);
  const [plexUrl, setPlexUrl] = useState<string | null>(null);
  const alive = useRef(true);

  const load = async () => {
    const c = await music.connections();
    setState(c);
    for (const s of ["plex", "spotify"] as const) {
      if (c[s].connected) music.there(s).then((rows) => setThere((t) => ({ ...t, [s]: rows }))).catch((e) => setError(say(e, "Couldn't read your playlists")));
    }
  };
  useEffect(() => {
    alive.current = true;
    if (params.has("connected") || params.has("error")) setParams({}, { replace: true });
    void load().catch((e) => setError(say(e, "Couldn't load this")));
    return () => { alive.current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const attempt = async (what: () => Promise<void>) => {
    setError(null);
    setNote(null);
    try { await what(); } catch (e) { setError(say(e, "That didn't work")); }
  };
  const bring = async (one: () => Promise<Brought>) => { const r = await one(); setDone((d) => [r, ...d.filter((x) => x.playlist.id !== r.playlist.id)]); };
  const bringAll = (source: "plex" | "spotify") => (rows: There[], keep: boolean) => attempt(async () => {
    const failed: string[] = [];
    for (const r of rows) {
      try { await bring(() => music.bring({ source, ref: r.ref, follow: keep })); } catch (e) { failed.push(`${r.name}: ${say(e, "didn't work")}`); }
    }
    if (failed.length) throw new Error(failed.join(" "));
  });
  const goTo = (s: "spotify" | "lastfm") => attempt(async () => { window.location.href = (await music.connect(s)).url; });
  const plex = () => attempt(async () => {
    // Opened at once: a browser blocks a window that comes later than the click.
    const tab = window.open("about:blank", "_blank");
    const { url } = await music.plexConnect().catch((e) => { tab?.close(); throw e; });
    if (tab) { tab.opener = null; tab.location.href = url; }
    setPlexUrl(url);
    for (let i = 0; i < 150 && alive.current; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      if ((await music.plexFinish()).connected) { setPlexUrl(null); await load(); return; }
    }
    setPlexUrl(null);
  });
  const drop = (s: "plex" | "spotify" | "lastfm", name: string) => {
    if (!confirm(`Disconnect ${name}? Playlists you've brought in stay.`)) return;
    void attempt(async () => { await music.disconnect(s); setThere((t) => ({ ...t, [s]: undefined })); await load(); });
  };

  return (
    <div className="music-connect">
      <h2 style={{ marginTop: 0 }}>Bring in playlists</h2>
      <p className="muted">Songs you already have play straight away. The rest keep their place and join in when their files are added.</p>
      {error && <p className="error">{error}</p>}
      {note && <p className="notice">{note}</p>}
      {done.length > 0 && <section className="panel"><h3 style={{ margin: 0 }}>Brought in</h3><ul>{done.map((r) => <Result key={r.playlist.id} r={r} />)}</ul></section>}

      <section className="panel">
        <h3 style={{ margin: 0 }}>With a link</h3>
        <p className="muted small">Any public playlist on Spotify, Apple Music or Deezer. Spotify and Apple Music show only the first 100 songs this way.</p>
        <form className="stack" onSubmit={(e) => {
          e.preventDefault();
          setBusy(true);
          void attempt(async () => { await bring(() => music.bring({ link, follow })); setLink(""); }).then(() => setBusy(false));
        }}>
          <div className="row"><input value={link} onChange={(e) => setLink(e.target.value)} placeholder="Paste the playlist's link" aria-label="Playlist link" style={{ flex: 1, minWidth: 0 }} />
            <button className="primary" disabled={busy || !link.trim()}><Link2 size={15} /> {busy ? "Reading…" : "Bring in"}</button></div>
          <label className="row small"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Keep it up to date: look for changes every day</label>
        </form>
      </section>

      {state && <>
        <Service title="Plex" about="The playlists on your own Plex server, or one shared with you." missing="" state={state.plex} onConnect={() => void plex()} onDisconnect={() => drop("plex", "Plex")}>
          {plexUrl && <p>Say yes in the Plex window. If it didn't open, <a href={plexUrl} target="_blank" rel="noreferrer">open it here</a>. This page goes on by itself.</p>}
          {there.plex && <Pick rows={there.plex} follow onBring={bringAll("plex")} />}
        </Service>
        <Service title="Spotify" about="Your own playlists with all their songs, private ones too, and your liked songs." state={state.spotify}
          missing="To reach your private playlists, the server's admin first has to set up Spotify in Settings, under Music services. Public ones work with a link."
          onConnect={() => void goTo("spotify")} onDisconnect={() => drop("spotify", "Spotify")}>
          {there.spotify && <Pick rows={there.spotify} follow onBring={bringAll("spotify")} />}
        </Service>
      </>}

      <section className="panel">
        <h3 style={{ margin: 0 }}>Apple Music, from a file</h3>
        <p className="muted small">
          All the songs, private playlists too. In the Music app on a Mac choose File, then Library, then Export Library, or Export Playlist
          with the format XML. Bring in a newer file any time to update the same playlists.
        </p>
        <label className="button-like"><FileUp size={15} /> Choose the file
          <input type="file" accept=".xml,text/xml,application/xml" hidden onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void attempt(async () => setFile({ file: f, rows: (await music.bringFile(f)).playlists ?? [] }));
          }} /></label>
        {file && <Pick rows={file.rows} onBring={(rows) => attempt(async () => {
          const r = await music.bringFile(file.file, rows.map((x) => x.ref));
          setDone((d) => [...(r.done ?? []), ...d.filter((x) => !r.done?.some((y) => y.playlist.id === x.playlist.id))]);
          setFile(null);
        })} />}
      </section>

      {state && (
        <Service title="Last.fm" about="Every song you play goes to your Last.fm profile, from the moment you connect it." state={state.lastfm}
          missing="The server's admin first has to set up Last.fm in Settings, under Music services. After that everyone here can connect their own account."
          onConnect={() => void goTo("lastfm")} onDisconnect={() => drop("lastfm", "Last.fm")}>
          <p className="muted small" style={{ marginBottom: 0 }}><a href="https://www.last.fm" target="_blank" rel="noreferrer">Powered by AudioScrobbler</a></p>
        </Service>
      )}
    </div>
  );
}

/** Settings → Libraries, for admins. */
export function MusicServicesPanel() {
  const [cfg, setCfg] = useState<SourceSettings | null>(null);
  const [about, setAbout] = useState<Connections | null>(null);
  const [secrets, setSecrets] = useState({ spotify_client_secret: "", lastfm_api_secret: "" });
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => Promise.all([api.sourceSettings().then(setCfg), music.connections().then(setAbout)]).catch((e) => setError(say(e, "Couldn't load this")));
  useEffect(() => void load(), []);
  const field = (k: string) => ({
    value: String(cfg?.[k] ?? ""), autoComplete: "off",
    onChange: (e: { target: { value: string } }) => setCfg((c) => ({ ...c, [k]: e.target.value }) as SourceSettings),
  });
  const secret = (k: keyof typeof secrets) => ({
    type: "password", value: secrets[k], autoComplete: "off", placeholder: cfg?.[k] ? "•••••• (stored)" : "",
    onChange: (e: { target: { value: string } }) => setSecrets((s) => ({ ...s, [k]: e.target.value })),
  });
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!cfg) return;
    setError(null);
    setNote(null);
    try {
      const body: Record<string, string> = {};
      for (const k of ["spotify_client_id", "lastfm_api_key"]) body[k] = String(cfg[k] ?? "").trim();
      for (const [k, v] of Object.entries(secrets)) if (v.trim()) body[k] = v.trim();
      await api.saveSourceSettings(body as SourceSettings);
      setSecrets({ spotify_client_secret: "", lastfm_api_secret: "" });
      await load();
      setNote("Saved. Everyone can now connect their own account under Music, Playlists, Bring in playlists.");
    } catch (err) { setError(say(err, "Couldn't save")); }
  }
  return (
    <PanelFold id="music-accounts" title="Last.fm & Spotify" as="form" onSubmit={save}>
      <h4>Last.fm</h4>
      <p className="muted small">
        One free key serves everyone on this server, and each person connects their own Last.fm. Make it on{" "}
        <a href="https://www.last.fm/api/account/create" target="_blank" rel="noreferrer">Last.fm's API page</a>. The callback address can stay empty.
      </p>
      <div className="edit-grid"><label>API key<input {...field("lastfm_api_key")} /></label><label>Shared secret<input {...secret("lastfm_api_secret")} /></label></div>
      <h4>Spotify</h4>
      <p className="muted small">
        Needed only for people's private Spotify playlists, and ones of more than 100 songs. Make an app on{" "}
        <a href="https://developer.spotify.com/dashboard" target="_blank" rel="noreferrer">Spotify's developer page</a> with the address below. Spotify
        asks that its owner has Premium, lets in five more people you add there by name, and has everyone sign in again every six months.
      </p>
      <p><code style={{ overflowWrap: "anywhere" }}>{about?.spotify.redirect_uri}</code></p>
      {about?.spotify.problem && <div className="error">{about.spotify.problem}</div>}
      <div className="edit-grid"><label>Client ID<input {...field("spotify_client_id")} /></label><label>Client secret<input {...secret("spotify_client_secret")} /></label></div>
      <div className="row"><button className="primary">Save</button></div>
      {note && <div className="notice">{note}</div>}
      {error && <div className="error">{error}</div>}
    </PanelFold>
  );
}
