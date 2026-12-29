/**
 * A series page in the style of Kavita: cover and details up top, a big
 * Continue button, then the series' Volumes / Chapters / Specials with read
 * state. Library-only (streamed) chapters can be downloaded from here.
 */
import {
  ArrowDownNarrowWide,
  ArrowUpNarrowWide,
  BookOpen,
  CheckCheck,
  ChevronsDown,
  CheckCircle2,
  Circle,
  Download,
  LayoutGrid,
  List,
  ListOrdered,
  MoreHorizontal,
  Pencil,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { chapterPath } from "../components/ItemCard";
import {
  ApiError,
  api,
  bustCovers,
  coverUrl,
  type MetadataMatch,
  seriesCoverUrl,
  type SeriesDetail,
  type SeriesEntry,
  type User,
} from "../lib/api";
import SeriesLinks from "../components/SeriesLinks";
import TrackingToggle from "../components/TrackingToggle";
import GenCover from "../components/GenCover";

type Tab = "volumes" | "chapters" | "specials";
const MODE_LABEL = { none: "Library only (read online)", new: "Download new chapters", all: "Download everything" };

const msg = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);

function entryLabel(e: SeriesEntry, books = false): string {
  const n = e.number != null ? `${e.number}` : "";
  if (books) return e.number != null && e.kind !== "special" ? `Book ${n}` : e.title;
  if (e.kind === "volume") return `Volume ${n}`;
  if (e.kind === "chapter") return e.volume != null ? `Vol. ${e.volume} Ch. ${n}` : `Chapter ${n}`;
  if (e.side && e.number != null) return `Side story ${n}`;
  return e.title;
}

export default function SeriesPage({ user }: { user: User }) {
  const { seriesId } = useParams();
  const id = Number(seriesId);
  const navigate = useNavigate();
  const [s, setS] = useState<SeriesDetail | null>(null);
  const [tab, setTab] = useState<Tab>("chapters");
  const [view, setView] = useState<"list" | "grid">(() => (localStorage.getItem("trove.seriesview") as "list" | "grid") || "list");
  const [desc, setDesc] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<null | "find" | "edit" | "upload">(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [reverse, setReverse] = useState(false);
  const [editing, setEditing] = useState(false);
  const [allGenres, setAllGenres] = useState(false);
  // Chapter downloads for this series running on the server (from Activity).
  const [fetching, setFetching] = useState<{ done: number; total: number; title: string } | null>(null);
  const wasFetching = useRef(false);

  async function load(keepTab = false) {
    try {
      const d = await api.seriesDetail(id);
      setS(d);
      if (!keepTab) setTab(d.volumes.length && !d.chapters.length ? "volumes" : d.chapters.length ? "chapters" : d.volumes.length ? "volumes" : "specials");
    } catch (err) {
      setError(msg(err, "Couldn't load the series"));
    }
  }
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  // Watch Activity for downloads of this series; refresh the list when they end.
  const seriesName = s?.name;
  useEffect(() => {
    if (!seriesName) return;
    let stop = false;
    const tick = async () => {
      try {
        const a = await api.activity();
        const mine = a.items.find((t) => t.link === `/series/${id}` || (t.kind.includes("download") && t.title.includes(seriesName)));
        if (stop) return;
        if (mine) {
          wasFetching.current = true;
          setFetching({ done: mine.progress?.[0] ?? 0, total: mine.progress?.[1] ?? 0, title: mine.detail ?? mine.title });
        } else {
          setFetching(null);
          if (wasFetching.current) { wasFetching.current = false; void load(true); }
        }
      } catch { /* activity is optional */ }
    };
    void tick();
    const t = setInterval(() => void tick(), 4000);
    return () => { stop = true; clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, seriesName]);

  if (error) return <div className="error">{error}</div>;
  if (!s) return <p className="muted">Loading…</p>;

  const books = !!s.media_type && s.media_type !== "comic";
  const podcast = s.media_type === "podcast"; // episodes come newest first
  const label = (e: SeriesEntry) => entryLabel(e, books);
  // A book goes by its title, with its number under it. A comic's chapter goes by its number.
  const heading = (e: SeriesEntry) => (books && (e.official_title || e.title)) || label(e);
  const second = (e: SeriesEntry) => {
    const other = books ? label(e) : e.official_title || e.title;
    return other && other !== heading(e) ? other : null;
  };
  const lists: Record<Tab, SeriesEntry[]> = { volumes: s.volumes, chapters: s.chapters, specials: s.specials };
  const entries = reverse ? [...lists[tab]].reverse() : lists[tab];
  const allRead = s.item_count > 0 && s.read_count >= s.item_count;
  const streamedCount = [...s.volumes, ...s.chapters, ...s.specials].filter((e) => e.streamed).length;

  async function act(fn: () => Promise<unknown>, done?: string) {
    try {
      await fn();
      if (done) setNote(done);
      setSelected(new Set());
      await load(true);
    } catch (err) {
      setNote(msg(err, "That didn't work"));
    }
  }

  async function removeMine() {
    if (!s || !confirm(`Delete “${s.name}” from your library, with everything in it? The files are deleted from the server too.`)) return;
    try {
      await api.deleteMySeries(s.id);
      navigate(`/library/${s.library_id}`, { replace: true });
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Couldn't delete it");
    }
  }

  return (
    <>
      <div className="series-hero">
        <div className="hero-clip"><div className="hero-backdrop" style={{ backgroundImage: `url("${seriesCoverUrl(s.id)}")` }} /></div>
        <img className="series-cover" src={seriesCoverUrl(s.id)} alt="" onError={(e) => ((e.target as HTMLImageElement).style.visibility = "hidden")} />
        <div className="series-info">
          <h2>{s.name}</h2>
          <div className="muted small">
            {[
              s.writers.length ? s.writers.join(", ") : null,
              s.artists.length ? `art by ${s.artists.join(", ")}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </div>
          <div className="row small" style={{ margin: "8px 0", gap: 6 }}>
            {s.status && <span className="badge">{s.status}</span>}
            {s.year_start && <span className="badge">{s.year_start}{s.year_end && s.year_end !== s.year_start ? `–${s.year_end}` : ""}</span>}
            {s.publisher && <span className="badge">{s.publisher}</span>}
            {s.language && <span className="badge">{s.language}</span>}
            <span className="badge">{s.item_count} {s.item_count === 1 ? "item" : "items"}</span>
            {s.follow && <span className="badge processing">{MODE_LABEL[s.follow.download_mode]}</span>}
          </div>
          <div className="progress-bar" style={{ maxWidth: 420 }}>
            <div style={{ width: `${s.percent}%` }} />
          </div>
          <div className="muted small">{s.read_count} of {s.item_count} read</div>

          <div className="actions">
            {s.continue_item_id && (
              <button className="primary big" onClick={() => {
                const c = [...s.volumes, ...s.chapters, ...s.specials].find((e) => e.id === s.continue_item_id);
                navigate(c ? chapterPath(c) : `/comic/${s.continue_item_id}`);
              }}>
                <BookOpen size={18} style={{ flex: "none" }} />
                <span className="continue-label">{s.read_count || s.in_progress ? "Continue" : "Start"} {s.continue_label}</span>
              </button>
            )}
            <button onClick={() => act(() => api.markSeriesRead(s.id, !allRead), allRead ? "Marked unread." : "Marked read.")}>
              <CheckCheck size={16} /> {allRead ? "Mark all unread" : "Mark all read"}
            </button>
            {s.item_count > streamedCount && (
              <a className="button" href={api.seriesZipUrl(s.id)} download title="Every downloaded volume/chapter in one ZIP">
                <Download size={16} /> Download ZIP
              </a>
            )}
            {(s.can_upload || user.is_admin || s.mine) && (
              <MoreMenu>
                {(close) => (
                  <>
                    {s.can_upload && <button onClick={() => { close(); setDialog("upload"); }}><Upload size={16} /> Upload chapters</button>}
                    {(user.is_admin || s.mine) && <button onClick={() => { close(); setDialog("find"); }}><Search size={16} /> Find metadata</button>}
                    {(user.is_admin || s.mine) && <button onClick={() => { close(); setDialog("edit"); }}><Pencil size={16} /> Edit details</button>}
                    {s.mine && <button className="danger" onClick={() => { close(); void removeMine(); }}><Trash2 size={16} /> Delete from my library</button>}
                    {user.is_admin && <button onClick={() => { close(); setEditing(true); }}><ListOrdered size={16} /> {books ? "Edit order" : "Edit chapters"}</button>}
                  </>
                )}
              </MoreMenu>
            )}
          </div>
          <TrackingToggle seriesId={s.id} media={books ? s.media_type! : "comic"} libraryId={s.library_id} />

          {s.genres.length > 0 && (
            <div className="row small" style={{ gap: 6 }}>
              {(allGenres ? s.genres : s.genres.slice(0, 10)).map((g) => (
                <Link key={g} className="chip" to={`/library/${s.library_id}?genre=${encodeURIComponent(g)}`}>{g}</Link>
              ))}
              {s.genres.length > 10 && (
                <button className="chip" onClick={() => setAllGenres((v) => !v)}>
                  {allGenres ? "Show less" : `+${s.genres.length - 10} more`}
                </button>
              )}
            </div>
          )}
          {s.description && (
            <p className={`series-desc${desc ? "" : " clamp3"}`} onClick={() => setDesc((d) => !d)}>
              {s.description}
            </p>
          )}
          <SeriesLinks seriesId={s.id} admin={user.is_admin} />
          {user.is_admin && !books && <OfficialOrder s={s} onDone={(m) => { setNote(m); void load(true); }} />}
          {user.is_admin && <MergeSeries s={s} onDone={(m) => { setNote(m); void load(true); }} />}
          {s.missing && (s.missing.volumes.length > 0 || s.missing.chapters.length > 0) && (
            <div className="missing-note small">
              <strong>Missing:</strong>{" "}
              {s.missing.volumes.length > 0 && <span>Vol. {s.missing.volumes.slice(0, 12).join(", ")}{s.missing.volumes.length > 12 ? "…" : ""}</span>}
              {s.missing.volumes.length > 0 && s.missing.chapters.length > 0 && " · "}
              {s.missing.chapters.length > 0 && <span>Ch. {s.missing.chapters.slice(0, 12).join(", ")}{s.missing.chapters.length > 12 ? "…" : ""}</span>}
            </div>
          )}
        </div>
      </div>

      {user.is_admin && (streamedCount > 0 || (s.follow && s.follow.source !== "mangadex")) && (
        <div className="panel row small" style={{ flexWrap: "wrap" }}>
          <strong>{s.follow ? "From an extension source." : "Online chapters."}</strong>
          {s.follow && s.follow.source !== "mangadex" && (
          <label className="row">
            Downloads:
            <select
              value={s.follow.download_mode}
              onChange={(e) =>
                act(
                  () => api.updateFollow(s.follow!.id, { download_mode: e.target.value as "all" | "new" | "none" }),
                  "Saved.",
                )
              }
            >
              {Object.entries(MODE_LABEL).map(([k, v]) => (
                <option key={k} value={k}>{v}</option>
              ))}
            </select>
          </label>
          )}
          {streamedCount > 0 && s.follow && (
            <button onClick={() => act(() => api.downloadChapters(s.id), `Downloading ${streamedCount} chapter(s)…`)}>
              <Download size={16} /> Download all {streamedCount} online chapters
            </button>
          )}
          {selected.size > 0 && s.follow && (
            <button className="primary" onClick={() => act(() => api.downloadChapters(s.id, [...selected]), `Downloading ${selected.size} chapter(s)…`)}>
              <Download size={16} /> Download {selected.size} selected
            </button>
          )}
          {selected.size > 0 && (
            <button
              className="danger"
              onClick={() =>
                confirm(`Remove ${selected.size} online chapter(s)? Downloaded chapters aren't touched.`) &&
                act(() => api.removeOnline(s.id, { item_ids: [...selected] }), `Removed ${selected.size} online chapter(s).`)
              }
            >
              <Trash2 size={16} /> Remove {selected.size} selected
            </button>
          )}
          <button
            className="danger"
            onClick={async () => {
              const downloaded = s.item_count - streamedCount;
              const ask = downloaded > 0
                ? `Remove all ${streamedCount} online chapter(s) and stop following? The ${downloaded} downloaded chapter(s) stay.`
                : `Remove "${s.name}" from the library? It only has online chapters, so nothing on disk is deleted.`;
              if (!confirm(ask)) return;
              try {
                const r = await api.removeOnline(s.id, { stop_following: true });
                if (r.series_deleted) navigate(-1);
                else {
                  setNote(`Removed ${r.removed} online chapter(s). Downloaded chapters stay.`);
                  setSelected(new Set());
                  await load(true);
                }
              } catch (err) {
                setNote(msg(err, "That didn't work"));
              }
            }}
          >
            <Trash2 size={16} /> {s.item_count > streamedCount ? "Remove online chapters & stop following" : "Remove from library"}
          </button>
        </div>
      )}
      {note && <div className="notice">{note}</div>}

      {editing && (
        <ChapterEditor
          s={s}
          onCancel={() => setEditing(false)}
          onSaved={(d) => {
            setS(d);
            setEditing(false);
            setNote("Chapters updated.");
          }}
        />
      )}

      {!editing && <div className="tabs">
        {(["volumes", "chapters", "specials"] as Tab[])
          .filter((t) => lists[t].length > 0)
          .map((t) => (
            <button key={t} className={tab === t ? "tab active" : "tab"} onClick={() => setTab(t)}>
              {podcast ? "Episodes" : books ? (t === "specials" ? "Extras" : "Books") : t === "specials" ? "Side stories & extras" : t[0].toUpperCase() + t.slice(1)} <span className="muted">({lists[t].length})</span>
            </button>
          ))}
        <span style={{ flex: 1 }} />
        <button className="tab" onClick={() => setReverse((r) => !r)} title="Reverse order">{reverse !== podcast ? <><ArrowUpNarrowWide size={15} /> Newest first</> : <><ArrowDownNarrowWide size={15} /> Oldest first</>}</button>
        <button
          className="tab"
          onClick={() => {
            const v = view === "list" ? "grid" : "list";
            setView(v);
            localStorage.setItem("trove.seriesview", v);
          }}
        >
          {view === "list" ? <><LayoutGrid size={15} /> Grid</> : <><List size={15} /> List</>}
        </button>
      </div>}

      {!editing && (s.continue_item_id || fetching) && (
        <div className="series-sticky">
          {s.continue_item_id && (
            <button className="primary" onClick={() => {
              const c = [...s.volumes, ...s.chapters, ...s.specials].find((e) => e.id === s.continue_item_id);
              navigate(c ? chapterPath(c) : `/comic/${s.continue_item_id}`);
            }}>
              <BookOpen size={16} /> {s.read_count || s.in_progress ? "Next:" : "Start:"} {s.continue_label}
            </button>
          )}
          {entries.some((e) => !e.read) && (
            <button onClick={() => {
              const first = entries.find((e) => !e.read);
              const el = first && document.getElementById(`entry-${first.id}`);
              if (el) {
                el.scrollIntoView({ behavior: "smooth", block: "center" });
                el.classList.add("flash");
                setTimeout(() => el.classList.remove("flash"), 1600);
              }
            }}>
              <ChevronsDown size={16} /> First unread
            </button>
          )}
          {fetching && (
            <div className="series-fetch" title={fetching.title}>
              <span className="small">Downloading{fetching.total ? ` ${fetching.done} of ${fetching.total}` : "…"}</span>
              <div className="progress-bar"><div style={{ width: `${fetching.total ? (fetching.done / fetching.total) * 100 : 8}%` }} /></div>
            </div>
          )}
        </div>
      )}

      {editing ? null : view === "grid" ? (
        <div className="grid">
          {entries.map((e) => (
            <div key={e.id} id={`entry-${e.id}`} className={`card${e.read ? " is-read" : ""}`}>
              <Link to={chapterPath(e)} className="card-link">
                {coverUrl(e) ? <img className="cover" src={coverUrl(e)!} alt="" loading="lazy" /> : <GenCover title={heading(e)} />}
                <div className="title">{heading(e)}</div>
                {books && second(e) && <div className="byline">{second(e)}</div>}
                <div className="byline">{e.read ? "Read" : e.streamed ? "Online" : e.page_count ? `${e.page_count} pages` : ""}</div>
              </Link>
              {(e.progress?.percent ?? 0) > 0 && !e.read && (
                <div className="progress-bar"><div style={{ width: `${e.progress!.percent}%` }} /></div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="chapter-list">
          {entries.map((e) => (
            <div key={e.id} id={`entry-${e.id}`} className={`chapter-row${e.read ? " is-read" : ""}`}>
              {user.is_admin && e.streamed && (
                <input
                  type="checkbox"
                  checked={selected.has(e.id)}
                  onChange={(ev) =>
                    setSelected((set) => {
                      const n = new Set(set);
                      if (ev.target.checked) n.add(e.id);
                      else n.delete(e.id);
                      return n;
                    })
                  }
                  title="Select to download"
                />
              )}
              <Link to={chapterPath(e)} className="chapter-main">
                <span className="chapter-title">{heading(e)}</span>
                {e.side && <span className="badge side-badge">Side story</span>}
                {second(e) && <span className={`muted small${books ? " chapter-under" : ""}`}> {second(e)}</span>}
              </Link>
              {e.streamed && <span className="badge" title="Read from the source; not downloaded">online</span>}
              {!e.read && (e.progress?.percent ?? 0) > 0 && (
                <span className="muted small">{Math.round(e.progress!.percent)}%</span>
              )}
              <span className="muted small">{new Date((podcast && e.published_at) || e.added_at).toLocaleDateString()}</span>
              <button
                className="icon"
                title={e.read ? "Mark unread" : "Mark read"}
                onClick={() => act(() => api.markSeriesRead(s.id, !e.read, [e.id]))}
              >
                {e.read ? <CheckCircle2 size={18} color="var(--success)" /> : <Circle size={18} />}
              </button>
            </div>
          ))}
        </div>
      )}

      {dialog === "find" && (
        <SeriesFindDialog
          s={s}
          onClose={() => setDialog(null)}
          onApplied={() => {
            setDialog(null);
            bustCovers();
            setNote("Metadata applied.");
            void load(true);
          }}
        />
      )}
      {dialog === "upload" && (
        <UploadChaptersDialog
          s={s}
          onClose={() => setDialog(null)}
          onDone={(n) => {
            setDialog(null);
            setNote(`Added ${n} ${n === 1 ? "chapter" : "chapters"}. They'll appear here once the library scan finishes.`);
            setTimeout(() => void load(true), 4000);
          }}
        />
      )}
      {dialog === "edit" && (
        <SeriesEditDialog
          s={s}
          onClose={() => setDialog(null)}
          onSaved={() => {
            setDialog(null);
            bustCovers();
            void load(true);
          }}
        />
      )}
    </>
  );
}

type Row = { id: number; file: string; title: string; kind: "volume" | "chapter" | "special"; volume: string; number: string };

/** Rename / renumber / re-type files without touching them on disk. */
function ChapterEditor({ s, onCancel, onSaved }: { s: SeriesDetail; onCancel: () => void; onSaved: (d: SeriesDetail) => void }) {
  const [rows, setRows] = useState<Row[]>(() =>
    [...s.volumes, ...s.chapters, ...s.specials].map((e) => ({
      id: e.id,
      file: e.title,
      title: e.title,
      kind: e.kind,
      volume: e.volume != null ? String(e.volume) : "",
      number: e.number != null ? String(e.number) : "",
    })),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (i: number, patch: Partial<Row>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const move = (i: number, d: number) =>
    setRows((r) => {
      const n = [...r];
      const j = Math.max(0, Math.min(n.length - 1, i + d));
      [n[i], n[j]] = [n[j], n[i]];
      return n;
    });

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const d = await api.editChapters(
        s.id,
        rows.map((r) => ({
          id: r.id,
          title: r.title,
          kind: r.kind,
          volume: r.volume.trim() === "" ? null : Number(r.volume),
          number: r.number.trim() === "" ? null : Number(r.number),
        })),
      );
      onSaved(d);
    } catch (err) {
      setError(msg(err, "Couldn't save"));
      setBusy(false);
    }
  }

  return (
    <div className="panel">
      <div className="row">
        <strong>Edit chapters</strong>
        <span className="muted small">
          Names and numbers here only change how Trove shows and orders them; files on disk keep their names.
          Order is: volumes, then chapters, then specials, each by number.
        </span>
      </div>
      <div className="row" style={{ margin: "10px 0" }}>
        <button
          onClick={() => setRows((r) => r.map((x, i) => ({ ...x, kind: "chapter", number: String(i + 1) })))}
          title="Make every row a chapter numbered 1, 2, 3… in the order shown"
        >
          Renumber in this order
        </button>
        <button
          onClick={() => setRows((r) => r.map((x) => ({ ...x, title: x.kind === "volume" ? `Volume ${x.number}` : x.kind === "chapter" ? `Chapter ${x.number}` : x.title })))}
          title="Set each title to 'Chapter N' / 'Volume N' from its number"
        >
          Titles from numbers
        </button>
        <span style={{ flex: 1 }} />
        <button onClick={onCancel}>Cancel</button>
        <button className="primary" disabled={busy} onClick={() => void save()}>{busy ? "Saving…" : "Save"}</button>
      </div>
      {error && <div className="error">{error}</div>}
      <table className="table chapter-edit">
        <thead>
          <tr>
            <th />
            <th>Title shown</th>
            <th>Type</th>
            <th>Vol.</th>
            <th>Number</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id}>
              <td className="row" style={{ gap: 2, flexWrap: "nowrap" }}>
                <button className="icon" disabled={i === 0} onClick={() => move(i, -1)} title="Move up">↑</button>
                <button className="icon" disabled={i === rows.length - 1} onClick={() => move(i, 1)} title="Move down">↓</button>
              </td>
              <td>
                <input value={r.title} onChange={(e) => set(i, { title: e.target.value })} style={{ width: "100%" }} />
                {r.file !== r.title && <div className="muted small">was: {r.file}</div>}
              </td>
              <td>
                <select value={r.kind} onChange={(e) => set(i, { kind: e.target.value as Row["kind"] })}>
                  <option value="chapter">Chapter</option>
                  <option value="volume">Volume</option>
                  <option value="special">Special</option>
                </select>
              </td>
              <td><input value={r.volume} onChange={(e) => set(i, { volume: e.target.value })} inputMode="decimal" style={{ width: 60 }} /></td>
              <td><input value={r.number} onChange={(e) => set(i, { number: e.target.value })} inputMode="decimal" style={{ width: 80 }} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function SeriesFindDialog({ s, onClose, onApplied }: { s: SeriesDetail; onClose: () => void; onApplied: () => void }) {
  const [q, setQ] = useState(s.name);
  const [results, setResults] = useState<MetadataMatch[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function search(e?: FormEvent) {
    e?.preventDefault();
    setBusy("search");
    setError(null);
    try {
      const r = await api.seriesMatches(s.id, q);
      setResults(r.matches);
      setError(r.errors.length ? r.errors.join(" ") : null);
    } catch (err) {
      setError(msg(err, "Search failed"));
    } finally {
      setBusy(null);
    }
  }
  useEffect(() => {
    void search();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ width: "min(820px, 100%)" }} onClick={(e) => e.stopPropagation()}>
        <h3>Find series metadata</h3>
        <form className="row" onSubmit={search}>
          <input value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} />
          <button className="primary" disabled={busy !== null}>{busy === "search" ? "Searching…" : "Search"}</button>
        </form>
        {error && <div className="error">{error}</div>}
        <div className="folder-list" style={{ maxHeight: "60vh" }}>
          {results?.length === 0 && <p className="muted">No matches.</p>}
          {results?.map((m) => (
            <div key={m.provider + m.remote_id} className="match">
              {m.cover_url ? <img src={m.cover_url} alt="" loading="lazy" /> : <div className="req-nocover" />}
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="title">{m.title}</div>
                <div className="small">{[...m.authors, ...m.artists].join(", ")}</div>
                <div className="muted small">{[m.published_at && new Date(m.published_at).getFullYear(), m.tags.slice(0, 5).join(", ")].filter(Boolean).join(" · ")}</div>
                {m.description && <div className="muted small clamp3">{m.description}</div>}
              </div>
              <div className="stack" style={{ alignItems: "flex-end", gap: 6 }}>
                <span className="badge">{m.provider_label ?? m.provider}</span>
                <button
                  className="primary"
                  disabled={busy !== null}
                  onClick={async () => {
                    setBusy(m.remote_id);
                    try {
                      await api.seriesApply(s.id, m.provider, m.remote_id);
                      onApplied();
                    } catch (err) {
                      setError(msg(err, "Couldn't apply"));
                      setBusy(null);
                    }
                  }}
                >
                  {busy === m.remote_id ? "Applying…" : "Use this"}
                </button>
              </div>
            </div>
          ))}
        </div>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}

export function SeriesEditDialog({ s, onClose, onSaved }: { s: SeriesDetail; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(s.name);
  const [status, setStatus] = useState(s.status ?? "");
  const [description, setDescription] = useState(s.description ?? "");
  const [cover, setCover] = useState("");
  const [coverFile, setCoverFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      await api.updateSeries(s.id, { name, status: status || null, description: description || null });
      if (coverFile) await api.uploadSeriesCover(s.id, coverFile);
      else if (cover) await api.setSeriesCover(s.id, cover);
      onSaved();
    } catch (err) {
      setError(msg(err, "Couldn't save"));
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={save}>
        <h3>Edit series</h3>
        <div className="edit-grid">
          <label className="wide">Name<input value={name} onChange={(e) => setName(e.target.value)} required /></label>
          <label>
            Status
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Unknown</option>
              <option value="ongoing">Ongoing</option>
              <option value="completed">Completed</option>
              <option value="hiatus">Hiatus</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </label>
          <label>Cover image URL<input value={cover} onChange={(e) => setCover(e.target.value)} placeholder="https://…" disabled={Boolean(coverFile)} /></label>
          <label className="cover-upload">
            …or upload a cover
            <span className="cover-upload-box">
              {coverFile ? <img src={URL.createObjectURL(coverFile)} alt="" /> : <Upload size={16} />}
              <span>{coverFile ? coverFile.name : "Choose an image"}</span>
            </span>
            <input type="file" accept="image/*" onChange={(e) => setCoverFile(e.target.files?.[0] ?? null)} />
          </label>
          <label className="wide">Summary<textarea rows={6} value={description} onChange={(e) => setDescription(e.target.value)} /></label>
        </div>
        {error && <div className="error">{error}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary">Save</button>
        </div>
      </form>
    </div>
  );
}

function UploadChaptersDialog({ s, onClose, onDone }: { s: SeriesDetail; onClose: () => void; onDone: (n: number) => void }) {
  const [mode, setMode] = useState<"chapters" | "images">("chapters");
  const [files, setFiles] = useState<File[]>([]);
  const [chapter, setChapter] = useState("");
  const [title, setTitle] = useState("");
  const [sent, setSent] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const one = mode === "images" || files.length === 1;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!files.length) return;
    setError(null);
    setSent(0);
    try {
      const r = await api.uploadChapters(s.id, files, { mode, chapter: one ? chapter : undefined, title: one ? title : undefined },
        (done, total) => setSent(total ? Math.round((done / total) * 100) : 0));
      onDone(r.saved.length);
    } catch (err) {
      setError(msg(err, "Upload failed"));
      setSent(null);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal" style={{ width: "min(560px, 100%)" }} onClick={(e) => e.stopPropagation()} onSubmit={submit}>
        <h3>Upload chapters</h3>
        <p className="muted small" style={{ marginTop: 0 }}>Added to {s.name}, named like “{s.name} Ch. 0012.cbz”.</p>
        <div className="tabs" style={{ marginBottom: 14 }}>
          <button type="button" className={`tab${mode === "chapters" ? " active" : ""}`} onClick={() => { setMode("chapters"); setFiles([]); }}>Chapter files</button>
          <button type="button" className={`tab${mode === "images" ? " active" : ""}`} onClick={() => { setMode("images"); setFiles([]); }}>Pages as images</button>
        </div>
        <label className="upload-drop">
          <input
            type="file"
            multiple
            accept={mode === "images" ? "image/*" : ".cbz,.cbr,.cb7,.zip,.pdf,.epub"}
            onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
          />
          <strong>{files.length ? `${files.length} ${files.length === 1 ? "file" : "files"} chosen` : "Choose files"}</strong>
          <span className="muted small">
            {mode === "images"
              ? "All the pages of one chapter (JPG, PNG, WebP…). They're put in file-name order."
              : "CBZ, CBR, CB7, ZIP, PDF or EPUB. One file per chapter; numbers are read from the file names."}
          </span>
        </label>
        {one && (
          <div className="edit-grid" style={{ marginTop: 12 }}>
            <label>Chapter number<input value={chapter} onChange={(e) => setChapter(e.target.value)} placeholder={mode === "images" ? "e.g. 12" : "From the file name"} inputMode="decimal" /></label>
            <label>Title (optional)<input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
          </div>
        )}
        {sent !== null && <div className="progress-bar" style={{ margin: "12px 0" }}><div style={{ width: `${sent}%` }} /></div>}
        {error && <div className="error">{error}</div>}
        <div className="row" style={{ justifyContent: "flex-end", marginTop: 12 }}>
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!files.length || sent !== null}>{sent !== null ? `Uploading… ${sent}%` : "Upload"}</button>
        </div>
      </form>
    </div>
  );
}


/** Put chapters in the publisher's own order (WEBTOON, Tapas): side stories land where they belong. */
function OfficialOrder({ s, onDone }: { s: SeriesDetail; onDone: (msg: string) => void }) {
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState(s.official_url ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    setBusy(true);
    setErr(null);
    try {
      const r = await api.setOfficialOrder(s.id, url.trim());
      setOpen(false);
      onDone(`Chapters follow ${r.site}'s order: ${r.matched} of your chapters matched its ${r.official} episodes`
        + (r.side_stories ? ` (${r.side_stories} side stories and extras).` : ".")
        + (r.partial_of ? ` ${r.site} only shows its first ${r.official} of ${r.partial_of} chapters, so later chapters keep Trove's order.` : "")
        + (r.unmatched.length ? ` Not on ${r.site}: ${r.unmatched.slice(0, 5).join(", ")}${r.unmatched.length > 5 ? "…" : ""}.` : ""));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Couldn't read that chapter list");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="official-order small">
      {s.official_url && !open ? (
        <span className="muted">
          Chapter order from <a href={s.official_url} target="_blank" rel="noreferrer">{new URL(s.official_url).hostname.replace(/^www\./, "")}</a>
          {" · "}<button className="linklike" onClick={() => setOpen(true)}>Change</button>
          {" · "}<button className="linklike" onClick={() => void api.clearOfficialOrder(s.id).then(() => onDone("Back to Trove's own order."))}>Clear</button>
        </span>
      ) : !open ? (
        <button className="chip" onClick={() => setOpen(true)}>Use the official chapter order…</button>
      ) : (
        <div className="row" style={{ gap: 6 }}>
          <input autoFocus value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Series link from WEBTOON, Tapas, Lezhin, Tappytoon, Manta or Mr.Blue" style={{ flex: 1, minWidth: 260 }} />
          <button className="primary" disabled={busy || !url.trim()} onClick={() => void go()}>{busy ? "Reading…" : "Use this order"}</button>
          <button onClick={() => setOpen(false)}>Cancel</button>
          {err && <div className="error" style={{ flexBasis: "100%" }}>{err}</div>}
        </div>
      )}
    </div>
  );
}


/** Two series that are really one (online-only + downloaded): fold the other into this one. */
function MergeSeries({ s, onDone }: { s: SeriesDetail; onDone: (msg: string) => void }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState(s.name);
  const [hits, setHits] = useState<{ id: number; name: string; item_count: number }[]>([]);
  useEffect(() => {
    if (!open || q.trim().length < 2) return setHits([]);
    const t = window.setTimeout(() => {
      api.seriesList({ q: q.trim(), limit: 10 }).then((p) => setHits(p.items.filter((x) => x.id !== s.id))).catch(() => setHits([]));
    }, 250);
    return () => window.clearTimeout(t);
  }, [q, open, s.id]);
  if (!open) return <button className="chip" style={{ marginTop: 8 }} onClick={() => setOpen(true)}>Merge another series into this one…</button>;
  return (
    <div className="panel small" style={{ marginTop: 8 }}>
      <div className="row" style={{ gap: 6 }}>
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find the other series" style={{ flex: 1 }} />
        <button onClick={() => setOpen(false)}>Cancel</button>
      </div>
      <div className="stack" style={{ gap: 4, marginTop: 6 }}>
        {hits.length === 0 && <span className="muted">No other series with that name.</span>}
        {hits.map((h) => (
          <button key={h.id} className="chip" onClick={() => {
            if (!confirm(`Merge “${h.name}” (${h.item_count} items) into “${s.name}”? Its chapters move here and the other series goes away.`)) return;
            void api.mergeSeries(s.id, h.id).then((r) => {
              setOpen(false);
              onDone(`Merged: ${r.moved} chapters moved here${r.replaced_online ? `, ${r.replaced_online} online-only chapters replaced by your downloaded files` : ""}.`);
            });
          }}>{h.name} <span className="muted">· {h.item_count} items</span></button>
        ))}
      </div>
    </div>
  );
}

/** A "More" button that opens a small menu of less-used actions. */
function MoreMenu({ children }: { children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    // Fixed to the screen so the hero's overflow can't cut the menu off.
    const place = () => {
      const r = ref.current?.getBoundingClientRect();
      if (r) setPos({ top: r.bottom + 6, left: Math.max(8, Math.min(r.left, window.innerWidth - 226)) });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    const away = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", esc);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open]);
  return (
    <div className="more-menu" ref={ref}>
      <button aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <MoreHorizontal size={16} /> More
      </button>
      {open && pos && (
        <div className="more-menu-list" role="menu" style={{ top: pos.top, left: pos.left }}>{children(() => setOpen(false))}</div>
      )}
    </div>
  );
}
