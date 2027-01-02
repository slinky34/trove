/** My books: everything you're reading, read and want to read, whether Trove has it or not. */
import { ArrowDown, ArrowUp, BookOpen, Download, Link2, Pencil, Plus, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import GenCover from "../components/GenCover";
import { AddBookDialog, ByHand, FORMAT_LABEL, ImportDialog } from "../components/LogDialogs";
import { JournalPanel, NextButton, OpinionPanel, ReadsPanel, useLog } from "../components/ReadingLog";
import { isDone, StarRating, statusLabel, StatusMenu } from "../components/Shelves";
import Dialog from "../components/Dialog";
import { formatDuration, type MediaType } from "../lib/api";
import { logApi, logCover, logPage, saveExport, showDay, type LogBook, type LogList, type LogShelf } from "../lib/log";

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
        <button onClick={() => setOpen("import")}><Upload size={15} /> Import</button>
        <button onClick={() => void saveExport().catch(() => setError("Couldn't make the file."))}><Download size={15} /> Export</button>
        <button className="primary" onClick={() => setOpen("add")}><Plus size={15} /> Add a book</button>
      </div>

      <div className="tabs" role="tablist">
        {SHELVES.map((s) => (
          <button key={s.key} role="tab" aria-selected={s.key === shelf.key} className={`tab${s.key === shelf.key ? " active" : ""}`}
            onClick={() => { setList(null); set({ shelf: s.key, year: "", sort: "" }); }}>
            {s.label}{list && list.counts[s.key] > 0 && <span className="muted"> {list.counts[s.key].toLocaleString()}</span>}
          </button>
        ))}
      </div>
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
      {list?.items.length === 0 && <div className="shelf-empty">{q || year ? "Nothing matches." : shelf.empty}</div>}
      {list && list.items.length > 0 && (
        <div className="panel log-rows">
          {list.items.map((b, i) => (
            <Row key={b.id} book={b}>
              {shelf.key === "next" && !q && (
                <>
                  <button className="icon ghost" aria-label={`Move ${b.title} up`} disabled={i === 0} onClick={() => void move(i, -1)}><ArrowUp size={15} /></button>
                  <button className="icon ghost" aria-label={`Move ${b.title} down`} disabled={i === list.items.length - 1} onClick={() => void move(i, 1)}><ArrowDown size={15} /></button>
                </>
              )}
            </Row>
          ))}
        </div>
      )}
      {list && list.items.length < list.total && (
        <button style={{ marginTop: 14 }} onClick={() => void load(list.items.length)}>Show more ({(list.total - list.items.length).toLocaleString()} left)</button>
      )}
      {open === "add" && <AddBookDialog onClose={() => setOpen(null)} />}
      {open === "import" && <ImportDialog onClose={() => setOpen(null)} onDone={() => void load()} />}
    </>
  );
}

export function LogCover({ book, width }: { book: LogBook; width?: number }) {
  const src = logCover(book.cover, width);
  return src ? <img className="cover" src={src} alt="" loading="lazy" /> : <GenCover title={book.title} author={book.authors[0]} />;
}

function Row({ book: b, children }: { book: LogBook; children?: React.ReactNode }) {
  const going = ["reading", "rereading", "on_hold"].includes(b.status);
  const facts = [
    b.authors.join(", "),
    b.series_name && `${b.series_name}${b.series_index != null ? ` #${b.series_index}` : ""}`,
    b.item_id == null && FORMAT_LABEL[b.format],
  ].filter(Boolean);
  return (
    <div className="log-row">
      <Link to={logPage(b)} tabIndex={-1} aria-hidden="true"><LogCover book={b} width={128} /></Link>
      <div style={{ minWidth: 0 }}>
        <Link className="log-title" to={logPage(b)}>{b.title}</Link>
        <div className="muted small">{facts.join(" · ")}</div>
        <div className="muted small">
          {statusLabel(b.status, mediaOf(b))}
          {isDone(b.status) && b.finished_on ? ` ${showDay(b.finished_on)}` : ""}
          {going && b.percent > 0 ? ` · ${Math.round(b.percent)}%` : ""}
        </div>
        {going && b.percent > 0 && <div className="progress-bar"><div style={{ width: `${Math.min(100, b.percent)}%` }} /></div>}
      </div>
      <div className="row">
        {b.rating != null && <StarRating value={b.rating} size={15} />}
        {children}
      </div>
    </div>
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
        {cover && <div className="hero-clip"><div className="hero-backdrop" style={{ backgroundImage: `url("${cover}")` }} /></div>}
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
