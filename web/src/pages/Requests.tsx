import { Download, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import PodcastsPage from "./Podcasts";
import {
  ApiError,
  api,
  hitCover,
  type Library,
  type MediaRequest,
  type RequestKind,
  type SearchHit,
  type SourceFollow,
  type User,
} from "../lib/api";

const KINDS: { kind: RequestKind; label: string; hint: string }[] = [
  { kind: "book", label: "Books", hint: "Title, author or ISBN" },
  { kind: "audiobook", label: "Audiobooks", hint: "Title or author" },
  { kind: "music", label: "Music", hint: "Album, artist or song" },
  { kind: "manga", label: "Manga & comics", hint: "Series title" },
];

type Tab = RequestKind | "podcasts";

const STATUS_TEXT: Record<MediaRequest["status"], string> = {
  pending: "Waiting for approval",
  approved: "Approved",
  processing: "Downloading",
  available: "Available",
  failed: "Failed",
  declined: "Declined",
};

type Caps = Awaited<ReturnType<typeof api.requestCapabilities>>;

export default function RequestsPage({ user, libraries, onLibrariesChanged }: {
  user: User;
  libraries: Library[];
  onLibrariesChanged: () => Promise<void> | void;
}) {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab | null) ?? "book";
  const kind: RequestKind = tab === "podcasts" ? "book" : tab;
  const setTab = (t: Tab) => setParams(t === "book" ? {} : { tab: t }, { replace: true });
  const [caps, setCaps] = useState<Caps | null>(null);
  const [requests, setRequests] = useState<MediaRequest[]>([]);
  const [filter, setFilter] = useState<string>(user.is_admin ? "pending" : "");

  const load = () => api.requests({ status: filter || undefined }).then(setRequests).catch(() => undefined);
  useEffect(() => {
    api.requestCapabilities().then(setCaps).catch(() => undefined);
  }, []);
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filter]);

  return (
    <>
      <div className="toolbar">
        <h2>Requests</h2>
      </div>

      <div className="tabs">
        {KINDS.map((k) => (
          <button key={k.kind} className={tab === k.kind ? "tab active" : "tab"} onClick={() => setTab(k.kind)}>
            {k.label}
          </button>
        ))}
        <button className={tab === "podcasts" ? "tab active" : "tab"} onClick={() => setTab("podcasts")}>
          Podcasts
        </button>
      </div>

      {tab === "podcasts" ? (
        <PodcastsPage user={user} libraries={libraries} onLibrariesChanged={() => void onLibrariesChanged()} embedded />
      ) : (
        <Search key={kind} kind={kind} caps={caps} onRequested={load} />
      )}

      <div className="toolbar" style={{ marginTop: 28 }}>
        <h3 style={{ margin: 0, flex: 1 }}>{user.is_admin ? "All requests" : "Your requests"}</h3>
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="">Any status</option>
          {Object.entries(STATUS_TEXT).map(([k, v]) => (
            <option key={k} value={k}>{v}</option>
          ))}
        </select>
      </div>
      <RequestList rows={requests} user={user} onChanged={load} />
      <Following user={user} />
    </>
  );
}

function Search({ kind, caps, onRequested }: { kind: RequestKind; caps: Caps | null; onRequested: () => void }) {
  const [q, setQ] = useState("");
  const [musicType, setMusicType] = useState("album");
  const [results, setResults] = useState<SearchHit[] | null>(null);
  const [source, setSource] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, string>>({});
  const meta = KINDS.find((k) => k.kind === kind)!;
  const cap = caps?.[kind];

  async function search(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.requestSearch(kind, q, kind === "music" ? musicType : undefined);
      setResults(r.results);
      setSource(r.source);
      setError(r.errors?.length ? r.errors.join(" ") : null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Search failed");
      setResults(null);
    } finally {
      setBusy(false);
    }
  }

  async function request(hit: SearchHit, mode?: "none" | "all") {
    try {
      const r = await api.createRequest({
        kind,
        title: hit.title,
        creator: hit.creator || null,
        cover_url: hit.cover,
        year: hit.year,
        source,
        payload: mode ? { ...hit.payload, mode } : hit.payload,
      });
      setDone((d) => ({ ...d, [hit.id]: STATUS_TEXT[r.status] }));
      onRequested();
    } catch (err) {
      setDone((d) => ({ ...d, [hit.id]: err instanceof ApiError ? err.message : "Failed" }));
    }
  }

  return (
    <div className="panel">
      {cap && !cap.fulfil && (
        <div className="notice">
          {kind === "music"
            ? "Music requests are recorded, but nothing can fetch them until an admin connects Lidarr or deemix (Settings → Services)."
            : kind === "manga"
              ? "Manga requests download once an admin picks a manga library in Settings → Sources."
              : "You can search and request now. Downloads start once an admin sets up a download source and library in Settings → Sources."}
        </div>
      )}
      <form className="row" onSubmit={search}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={meta.hint}
          required
          style={{ flex: 1, minWidth: 240 }}
          disabled={cap?.search == null && kind !== "music"}
        />
        {kind === "music" && (
          <select value={musicType} onChange={(e) => setMusicType(e.target.value)}>
            <option value="album">Albums</option>
            <option value="artist">Artists</option>
            <option value="track">Songs</option>
          </select>
        )}
        <button className="primary" disabled={busy || (cap?.search == null && kind !== "music")}>
          {busy ? "Searching…" : "Search"}
        </button>
      </form>
      {error && <div className="error">{error}</div>}
      {results && results.length === 0 && <p className="muted">No results.</p>}
      {results && results.length > 0 && (
        <>
          <p className="muted small">Results from {source}</p>
          <div className="hits">
            {results.map((hit) => (
              <div key={hit.id} className="hit">
                {hit.cover ? <img src={hitCover(hit.cover) ?? ""} alt="" loading="lazy" /> : <div className="req-nocover" />}
                <div className="hit-body">
                  {kind === "music" && hit.payload.type === "artist" ? (
                    <Link className="title" to={`/music/artist/${String(hit.payload.id)}`}>{hit.title}</Link>
                  ) : (
                    <div className="title">{hit.title}</div>
                  )}
                  <div className="muted small">
                    {kind === "music" && hit.payload.artist_id ? (
                      <>
                        <Link to={`/music/artist/${String(hit.payload.artist_id)}`}>{hit.creator}</Link>
                        {[hit.year, hit.subtitle].filter(Boolean).map((x) => ` · ${x}`).join("")}
                      </>
                    ) : (
                      [hit.creator, hit.year, hit.subtitle].filter(Boolean).join(" · ")
                    )}
                  </div>
                </div>
                {done[hit.id] ? (
                  <span className="muted small">{done[hit.id]}</span>
                ) : kind === "manga" && String(hit.payload.source ?? "").startsWith("suwayomi:") ? (
                  <div className="stack" style={{ gap: 4 }}>
                    <button onClick={() => void request(hit, "none")} title="Add to the library and read online; download later if you want">
                      <Plus size={15} /> Library
                    </button>
                    <button onClick={() => void request(hit, "all")} title="Add and download every chapter">
                      <Download size={15} /> Download
                    </button>
                  </div>
                ) : (
                  <button onClick={() => void request(hit)}>{kind === "manga" ? <><Download size={15} /> Download</> : <><Plus size={15} /> Request</>}</button>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function RequestList({ rows, user, onChanged }: { rows: MediaRequest[]; user: User; onChanged: () => void }) {
  if (rows.length === 0) return <p className="muted">Nothing here.</p>;
  const act = (fn: () => Promise<unknown>) => fn().then(onChanged).catch((e) => alert(e.message));
  return (
    <div className="request-list">
      {rows.map((r) => (
        <div key={r.id} className="request-row">
          {r.cover_url ? <img src={hitCover(r.cover_url) ?? ""} alt="" /> : <div className="req-nocover" />}
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="title">{r.title}</div>
            <div className="muted small">
              {[r.creator, r.kind, user.is_admin ? `by ${r.requested_by}` : null, new Date(r.created_at).toLocaleDateString()]
                .filter(Boolean)
                .join(" · ")}
            </div>
            {r.note && <div className="small">{r.note}</div>}
            {r.in_library && <div className="small ok">Looks like it's already in the library</div>}
          </div>
          <span className={`badge ${r.status}`}>{STATUS_TEXT[r.status]}</span>
          <div className="row" style={{ gap: 4 }}>
            {user.is_admin && r.status === "pending" && (
              <>
                <button className={r.in_library ? "" : "primary"} title="Find it and download it" onClick={() => act(() => api.approveRequest(r.id))}>Approve</button>
                <button className={r.in_library ? "primary" : ""} title="It's in the library already: nothing is downloaded"
                  onClick={() => act(() => api.setRequestStatus(r.id, "available"))}>Mark available</button>
                <button
                  onClick={() => {
                    const note = prompt("Reason (optional)") ?? undefined;
                    void act(() => api.declineRequest(r.id, note));
                  }}
                >
                  Decline
                </button>
              </>
            )}
            {user.is_admin && (r.status === "failed" || r.status === "approved") && (
              <button onClick={() => act(() => api.approveRequest(r.id))}>Retry</button>
            )}
            {user.is_admin && ["processing", "approved", "failed", "declined"].includes(r.status) && (
              <button onClick={() => act(() => api.setRequestStatus(r.id, "available"))}>Mark available</button>
            )}
            {(user.is_admin || (r.user_id === user.id && r.status === "pending")) && (
              <button className="icon danger" title="Delete" onClick={() => act(() => api.deleteRequest(r.id))}><Trash2 size={16} /></button>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

/** Series being downloaded from MangaDex, Suwayomi-style. */
function Following({ user }: { user: User }) {
  const [rows, setRows] = useState<SourceFollow[]>([]);
  const load = () => api.follows().then(setRows).catch(() => undefined);
  useEffect(() => {
    void load();
    const t = setInterval(() => void load(), 10000);
    return () => clearInterval(t);
  }, []);
  if (rows.length === 0) return null;
  return (
    <>
      <h3 style={{ marginTop: 28 }}>Following (manga)</h3>
      <div className="request-list">
        {rows.map((f) => (
          <div key={f.id} className="request-row">
            {f.cover_url ? <img src={hitCover(f.cover_url) ?? ""} alt="" /> : <div className="req-nocover" />}
            <div style={{ flex: 1, minWidth: 0 }}>
              <div className="title">
                {f.series_id ? <Link to={`/series/${f.series_id}`}>{f.title}</Link> : f.title}
              </div>
              <div className="muted small">
                {f.download_mode === "none" ? `${f.total || "?"} chapters online · ${f.downloaded} downloaded` : `${f.downloaded}/${f.total || "?"} chapters downloaded`} · {f.language} ·{" "}
                {f.last_checked_at ? `checked ${new Date(f.last_checked_at).toLocaleString()}` : "not checked yet"}
              </div>
              {f.total > 0 && (
                <div className="progress-bar">
                  <div style={{ width: `${Math.min(100, (f.downloaded / f.total) * 100)}%` }} />
                </div>
              )}
              {f.last_error && <div className="error small">{f.last_error}</div>}
            </div>
            <span className={`badge ${f.state === "error" ? "failed" : f.state === "idle" ? "available" : "processing"}`}>
              {f.state}
            </span>
            {user.is_admin && (
              <div className="row" style={{ gap: 4 }}>
                {f.source !== "mangadex" && (
                  <select
                    value={f.download_mode}
                    onChange={(e) => api.updateFollow(f.id, { download_mode: e.target.value as "all" | "new" | "none" }).then(load)}
                    title="What to download"
                  >
                    <option value="none">Library only (read online)</option>
                    <option value="new">Download new chapters</option>
                    <option value="all">Download everything</option>
                  </select>
                )}
                <label className="row small" title="Check the source for new chapters every few hours">
                  <input
                    type="checkbox"
                    checked={f.auto_update}
                    onChange={(e) => api.updateFollow(f.id, { auto_update: e.target.checked }).then(load)}
                  />
                  Track new chapters
                </label>
                <button onClick={() => api.checkFollow(f.id).then(load)}>Check now</button>
                <button
                  className="icon danger"
                  title="Stop following (keeps downloaded chapters)"
                  onClick={() => api.unfollow(f.id).then(load)}
                >
                  <Trash2 size={16} />
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </>
  );
}
