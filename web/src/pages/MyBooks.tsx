/** My books: everything you're reading, read and want to read, whether Trove has it or not. */
import { ArrowDown, ArrowUp, BarChart3, BookOpen, Download, Link2, Pencil, Plus, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import GenCover, { tone } from "../components/GenCover";
import { GoalRings } from "../components/LogCharts";
import { AddBookDialog, ByHand, FORMAT_LABEL, ImportDialog } from "../components/LogDialogs";
import { JournalPanel, NextButton, OpinionPanel, ReadsPanel, useLog } from "../components/ReadingLog";
import { isDone, StarRating, statusLabel, StatusMenu } from "../components/Shelves";
import Dialog from "../components/Dialog";
import StatsPanel from "./Stats";
import { formatDuration, type MediaType } from "../lib/api";
import { logApi, logCover, logPage, saveExport, showDay, type LogBook, type LogList, type LogShelf } from "../lib/log";

/** The tab that isn't a list of books. */
const STATS = "stats";
const SHELVES: { key: LogShelf; label: string; empty: string }[] = [
  { key: "reading", label: "Reading", empty: "You're not in the middle of anything. Open a book in Trove, or add one you're reading on paper." },
  { key: "next", label: "Up next", empty: "Nothing lined up. Press Up next on a book's page to put it here." },
  { key: "want", label: "Want to read", empty: "Nothing on your list yet." },
  { key: "finished", label: "Finished", empty: "Nothing finished yet. You can bring in your history from Goodreads, StoryGraph or Hardcover." },
  { key: "stopped", label: "Stopped", empty: "Nothing on hold or abandoned." },
  { key: "all", label: "All", empty: "Your reading log is empty. Add a book, or bring in your history from another site." },
];
const SORTS = [["recent", "Last changed"], ["finished", "Date finished"], ["title", "Title"], ["rating", "Your rating"], ["added", "Date added"]];
const PAGE = 60;

export const mediaOf = (b: LogBook): MediaType => (b.format === "audiobook" ? "audiobook" : "book");

export function MyBooksPage() {
  const [params, setParams] = useSearchParams();
  const stats = params.get("shelf") === STATS;
  const shelf = SHELVES.find((s) => s.key === params.get("shelf")) ?? SHELVES[0];
  const year = Number(params.get("year")) || undefined;
  const sort = params.get("sort") ?? (shelf.key === "finished" ? "finished" : "recent");
  const [q, setQ] = useState("");
  const [list, setList] = useState<LogList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<null | "add" | "import">(null);
  const asked = useRef(0);

  const load = useCallback(async (offset = 0) => {
    const mine = ++asked.current;
    try {
      const r = await logApi.list({ shelf: shelf.key, q: q.trim() || undefined, year, sort, offset, limit: PAGE });
      if (mine !== asked.current) return;
      setError(null);
      setList((old) => (offset && old ? { ...r, items: [...old.items, ...r.items] } : r));
    } catch {
      if (mine === asked.current) setError("Couldn't load your books.");
    }
  }, [shelf.key, q, year, sort]);
  useEffect(() => {
    const t = setTimeout(() => void load(), q ? 250 : 0);
    return () => clearTimeout(t);
  }, [load, q]);

  const set = (change: Record<string, string>) => setParams((p) => {
    for (const [k, v] of Object.entries(change)) {
      if (v) p.set(k, v);
      else p.delete(k);
    }
    return p;
  }, { replace: true });

  async function move(i: number, by: number) {
    if (!list) return;
    const items = [...list.items];
    [items[i], items[i + by]] = [items[i + by], items[i]];
    setList({ ...list, items });
    await logApi.order(items.map((b) => b.id!)).catch(() => load());
  }

  return (
    <>
      <div className="page-head">
        <div style={{ flex: "1 1 260px" }}>
          <h2>My books</h2>
          <div className="sub">Everything you read, in Trove or not.</div>
        </div>
        <button className="soft" onClick={() => setOpen("import")}><Upload size={15} /> Import</button>
        <button className="soft" onClick={() => void saveExport().catch(() => setError("Couldn't make the file."))}><Download size={15} /> Export</button>
        <button className="primary" onClick={() => setOpen("add")}><Plus size={15} /> Add a book</button>
      </div>

      {!stats && <GoalRings />}

      <div className="tabs shelves" role="tablist">
        {SHELVES.map((s) => (
          <button key={s.key} role="tab" aria-selected={!stats && s.key === shelf.key} className={`tab${!stats && s.key === shelf.key ? " active" : ""}`}
            onClick={() => { setList(null); set({ shelf: s.key, year: "", sort: "" }); }}>
            {s.label}{list && list.counts[s.key] > 0 && <span className="muted"> {list.counts[s.key].toLocaleString()}</span>}
          </button>
        ))}
        <button role="tab" aria-selected={stats} className={`tab${stats ? " active" : ""}`} onClick={() => set({ shelf: STATS, year: "", sort: "" })}><BarChart3 size={14} /> Stats</button>
      </div>
      {stats ? <StatsPanel /> : <>
      <div className="row filters">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find in this list" aria-label="Find in this list" style={{ flex: "1 1 200px", maxWidth: 320 }} />
        {["finished", "all"].includes(shelf.key) && list && list.years.length > 0 && (
          <select value={year ?? ""} onChange={(e) => set({ year: e.target.value })} aria-label="Year finished">
            <option value="">Any year</option>
            {list.years.map((y) => <option key={y} value={y}>Finished in {y}</option>)}
          </select>
        )}
        {shelf.key !== "next" && (
          <select value={sort} onChange={(e) => set({ sort: e.target.value })} aria-label="Sort by">
            {SORTS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        )}
        {shelf.key === "want" && <Link to="/want-to-read" className="small">Comics you want to read</Link>}
      </div>

      {error && <div className="error" role="alert">{error}</div>}
      {!list && !error && <p className="muted">Loading…</p>}
      {list?.items.length === 0 && (
        <div className="log-none"><BookOpen size={30} /><p>{q || year ? "Nothing matches." : shelf.empty}</p>
          {!q && !year && <button className="primary" onClick={() => setOpen("add")}><Plus size={15} /> Add a book</button>}
        </div>
      )}
      {list && list.items.length > 0 && shelf.key === "reading" && (
        <div className="now-cards">{list.items.map((b) => <NowCard key={b.id} book={b} />)}</div>
      )}
      {list && list.items.length > 0 && shelf.key === "next" && (
        <ol className="next-list">
          {list.items.map((b, i) => (
            <li key={b.id}>
              <span className="place" aria-hidden="true">{i + 1}</span>
              <Link to={logPage(b)} tabIndex={-1} aria-hidden="true"><LogCover book={b} width={160} /></Link>
              <div style={{ minWidth: 0, flex: 1 }}>
                <Link className="log-title" to={logPage(b)}>{b.title}</Link>
                <div className="muted small">{facts(b)}</div>
              </div>
              {!q && (
                <>
                  <button className="icon ghost" aria-label={`Move ${b.title} up`} disabled={i === 0} onClick={() => void move(i, -1)}><ArrowUp size={16} /></button>
                  <button className="icon ghost" aria-label={`Move ${b.title} down`} disabled={i === list.items.length - 1} onClick={() => void move(i, 1)}><ArrowDown size={16} /></button>
                </>
              )}
            </li>
          ))}
        </ol>
      )}
      {list && !["reading", "next"].includes(shelf.key) && years(list.items, shelf.key === "finished" && sort === "finished").map(([name, books]) => (
        <section key={name}>
          {name && <h3 className="log-year">{name}</h3>}
          <div className="log-grid">{books.map((b) => <Tile key={b.id} book={b} status={shelf.key === "all"} />)}</div>
        </section>
      ))}
      {list && list.items.length < list.total && (
        <button style={{ marginTop: 14 }} onClick={() => void load(list.items.length)}>Show more ({(list.total - list.items.length).toLocaleString()} left)</button>
      )}
      </>}
      {open === "add" && <AddBookDialog onClose={() => setOpen(null)} />}
      {open === "import" && <ImportDialog onClose={() => setOpen(null)} onDone={() => void load()} />}
    </>
  );
}

export function LogCover({ book, width }: { book: LogBook; width?: number }) {
  const src = logCover(book.cover, width);
  return src ? <img className="cover" src={src} alt="" loading="lazy" /> : <GenCover title={book.title} author={book.authors[0]} />;
}

const facts = (b: LogBook) => [
  b.authors.join(", "),
  b.series_name && `${b.series_name}${b.series_index != null ? ` #${b.series_index}` : ""}`,
  b.item_id == null && FORMAT_LABEL[b.format],
].filter(Boolean).join(" · ");
const going = (b: LogBook) => ["reading", "rereading", "on_hold"].includes(b.status);

/** Finished books under the year each was finished; anything else in one piece. */
function years(books: LogBook[], split: boolean): [string, LogBook[]][] {
  if (!split) return books.length ? [["", books]] : [];
  const by = new Map<string, LogBook[]>();
  for (const b of books) {
    const name = b.finished_on?.slice(0, 4) ?? "No date";
    by.set(name, [...(by.get(name) ?? []), b]);
  }
  return [...by];
}

/** The cover's colours, blurred, behind a card or a page. */
function Glow({ book: b, width }: { book: LogBook; width: number }) {
  const src = logCover(b.cover, width);
  return <div className="hero-clip"><div className="hero-backdrop" style={src ? { backgroundImage: `url("${src}")` } : { background: tone(b.title) }} /></div>;
}

function NowCard({ book: b }: { book: LogBook }) {
  const part = Math.min(100, Math.round(b.percent));
  return (
    <Link className="now-card" to={logPage(b)}>
      <Glow book={b} width={160} />
      <LogCover book={b} width={300} />
      <div className="now-text">
        <span className="now-kind">{statusLabel(b.status, mediaOf(b))}</span>
        <b className="log-title">{b.title}</b>
        <span className="muted small">{facts(b)}</span>
        <span style={{ flex: 1 }} />
        <span className="now-part"><b>{part}%</b>{b.page != null && <span className="muted small">Page {b.page}{b.page_count ? ` of ${b.page_count}` : ""}</span>}</span>
        <span className="progress-bar" style={{ display: "block" }}><div style={{ width: `${part}%` }} /></span>
      </div>
    </Link>
  );
}

function Tile({ book: b, status }: { book: LogBook; status: boolean }) {
  const under = isDone(b.status) && b.finished_on && !status ? showDay(b.finished_on) : status || !isDone(b.status) ? statusLabel(b.status, mediaOf(b)) : "";
  return (
    <Link className="log-tile" to={logPage(b)}>
      <div className="log-art">
        <LogCover book={b} width={320} />
        {going(b) && b.percent > 0 && <div className="cover-progress"><div style={{ width: `${Math.min(100, b.percent)}%` }} /></div>}
      </div>
      <b className="log-title">{b.title}</b>
      <span className="muted small one">{b.authors.join(", ")}</span>
      {b.rating != null && <StarRating value={b.rating} size={14} />}
      {under && <span className="muted small one">{under}</span>}
    </Link>
  );
}

/** A book Trove doesn't have. */
export function LogBookPage() {
  const { logId } = useParams();
  const navigate = useNavigate();
  const log = useLog({ logId: Number(logId) });
  const { book: b, error, change } = log;
  const [editing, setEditing] = useState(false);
  // It's in the library (now): that page has everything this one does, and the book too.
  useEffect(() => {
    if (b?.item_id) navigate(`/item/${b.item_id}`, { replace: true });
  }, [b?.item_id, navigate]);
  if (!b) return error ? <div className="error">{error}</div> : <p className="muted">Loading…</p>;
  const cover = logCover(b.cover, 600);

  async function remove() {
    if (!b || !confirm(`Remove “${b.title}” from your reading log? Its dates, rating, review and journal go too. This can't be undone.`)) return;
    await logApi.remove(b.id!);
    navigate("/my-books", { replace: true });
  }
  return (
    <>
      <div className="detail-hero">
        <Glow book={b} width={600} />
        {cover ? <img className="detail-cover" src={cover} alt="" /> : <div className="detail-cover"><GenCover title={b.title} author={b.authors[0]} /></div>}
        <div className="detail-info">
          {b.series_name && (
            <div className="small" style={{ fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em" }}>
              {b.series_name}{b.series_index != null && <span className="muted"> · #{b.series_index}</span>}
            </div>
          )}
          <h2>{b.title}</h2>
          <div className="people">{b.authors.length ? <>by <strong>{b.authors.join(", ")}</strong></> : <span className="muted">Unknown author</span>}</div>
          <div className="meta-chips">
            <span className="badge">{FORMAT_LABEL[b.format]}</span>
            {b.published_year && <span className="badge">{b.published_year}</span>}
            {b.page_count && <span className="badge">{b.page_count} pages</span>}
            {b.duration_seconds && <span className="badge">{formatDuration(b.duration_seconds)}</span>}
            <span className="badge">Not in your library</span>
          </div>
          {b.percent > 0 && !isDone(b.status) && (
            <div style={{ maxWidth: 420 }}>
              <div className="progress-bar"><div style={{ width: `${Math.min(100, b.percent)}%` }} /></div>
              <div className="muted small">{b.page ? `Page ${b.page}${b.page_count ? ` of ${b.page_count}` : ""} · ` : ""}{Math.round(b.percent)}% complete</div>
            </div>
          )}
          <div className="actions">
            <StatusMenu status={b.status} media={mediaOf(b)} onPick={(status) => void change({ status })} />
            <NextButton log={log} />
            <button onClick={() => setEditing(true)}><Pencil size={16} /> Edit</button>
            <button className="danger" onClick={() => void remove()}><Trash2 size={16} /> Remove</button>
          </div>
          {b.genres.length > 0 && <div className="row small" style={{ gap: 6 }}>{b.genres.slice(0, 8).map((g) => <span key={g} className="chip">{g}</span>)}</div>}
        </div>
      </div>
      {b.in_library.length > 0 && (
        <div className="notice">
          <BookOpen size={15} /> This book is in your library now. Use the library's copy and keep everything you wrote here:{" "}
          {b.in_library.map((i) => (
            <button key={i.item_id} style={{ marginLeft: 6 }} onClick={() => void log.withId((id) => logApi.link(id, i.item_id))}>
              <Link2 size={14} /> {i.title} ({i.media_type === "audiobook" ? "audiobook" : "ebook"})
            </button>
          ))}
        </div>
      )}
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(260px, 340px)", gap: 22, alignItems: "start" }} className="detail-body">
        <div>
          <OpinionPanel log={log} />
          <JournalPanel log={log} />
        </div>
        <ReadsPanel log={log} />
      </div>
      {editing && (
        <Dialog title="Edit this book" onClose={() => setEditing(false)}>
          <ByHand book={b} busy={false} onBack={() => setEditing(false)}
            onSave={async (d) => { if (await change(d)) setEditing(false); }} />
        </Dialog>
      )}
    </>
  );
}
