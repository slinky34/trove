/** Putting books into the reading log: one by one, or a whole history from another site. */
import { Search } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";

import { ApiError } from "../lib/api";
import { logApi, logCover, logPage, type ImportReport, type LogFormat, type LogFull, type LogMatch, type LogSearch } from "../lib/log";
import Dialog from "./Dialog";
import { STATUS_LABEL } from "./Shelves";

const says = (e: unknown, otherwise: string) => (e instanceof ApiError ? e.message : otherwise);
export const FORMAT_LABEL: Record<LogFormat, string> = { paper: "Paper", ebook: "Ebook", audiobook: "Audiobook" };
const ADD_AS = ["want_to_read", "reading", "finished", "abandoned"];

export function AddBookDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [format, setFormat] = useState<LogFormat>("paper");
  const [status, setStatus] = useState("want_to_read");
  const [found, setFound] = useState<LogSearch | null>(null);
  const [busy, setBusy] = useState(false);
  const [byHand, setByHand] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function look(e: FormEvent) {
    e.preventDefault();
    if (q.trim().length < 2) return;
    setBusy(true);
    setError(null);
    try {
      setFound(await logApi.search(q.trim(), format === "audiobook"));
    } catch (err) {
      setError(says(err, "The search didn't work"));
    } finally {
      setBusy(false);
    }
  }
  async function add(work: () => Promise<LogFull>) {
    setBusy(true);
    setError(null);
    try {
      navigate(logPage(await work()));
    } catch (err) {
      setError(says(err, "Couldn't add it"));
      setBusy(false);
    }
  }
  const choices = (
    <div className="edit-grid">
      <label>How you read it
        <select value={format} onChange={(e) => { setFormat(e.target.value as LogFormat); }}>
          {Object.entries(FORMAT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </label>
      <label>Add it as
        <select value={status} onChange={(e) => setStatus(e.target.value)}>
          {ADD_AS.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
        </select>
      </label>
    </div>
  );
  return (
    <Dialog title="Add a book" wide onClose={onClose}>
      {byHand ? (
        <ByHand title={q} busy={busy} choices={choices} onBack={() => setByHand(false)}
          onSave={(book) => void add(() => logApi.add({ ...book, format, status }))} />
      ) : (
        <>
          <form className="row" onSubmit={look}>
            <input style={{ flex: 1, minWidth: 180 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Title, author or ISBN" aria-label="Title, author or ISBN" autoFocus />
            <button className="primary" disabled={busy || q.trim().length < 2}><Search size={15} /> {busy ? "Looking…" : "Search"}</button>
          </form>
          {choices}
          {found && (
            <div>
              {found.library.length > 0 && <h4 style={{ margin: "4px 0" }}>In your libraries</h4>}
              {found.library.map((b) => (
                <Match key={b.item_id} title={b.title} authors={b.authors} cover={logCover(b.cover, 100)} extra={b.media_type === "audiobook" ? "Audiobook" : "Ebook"}
                  busy={busy} onAdd={() => void add(() => logApi.add({ item_id: b.item_id, status }))} />
              ))}
              {found.matches.length > 0 && <h4 style={{ margin: "14px 0 4px" }}>Everywhere else</h4>}
              {found.matches.map((b, i) => (
                <Match key={i} title={b.title} authors={b.authors} cover={b.cover_url ?? null} busy={busy}
                  extra={[b.published_year, b.page_count && format !== "audiobook" ? `${b.page_count} pages` : null].filter(Boolean).join(" · ")}
                  onAdd={() => void add(() => logApi.add({ ...b, format, status }))} />
              ))}
              {found.problem && <div className="muted small" style={{ marginTop: 10 }}>{found.problem}</div>}
              {!found.problem && found.library.length + found.matches.length === 0 && <div className="muted">Nothing found.</div>}
            </div>
          )}
        </>
      )}
      {error && <div className="error" role="alert">{error}</div>}
      {!byHand && (
        <div className="row">
          <button className="linklike" onClick={() => setByHand(true)}>Type it in yourself</button>
          <span style={{ flex: 1 }} />
          <button onClick={onClose}>Close</button>
        </div>
      )}
    </Dialog>
  );
}

function Match({ title, authors, cover, extra, busy, onAdd }: {
  title: string; authors: string[]; cover: string | null; extra?: string; busy: boolean; onAdd: () => void;
}) {
  return (
    <div className="log-match">
      {cover ? <img src={cover} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <div className="no-cover" />}
      <div style={{ minWidth: 0 }}>
        <b>{title}</b>
        <div className="muted small">{[authors.join(", "), extra].filter(Boolean).join(" · ")}</div>
      </div>
      <button disabled={busy} onClick={onAdd}>Add</button>
    </div>
  );
}

/** A book's details, typed in. Also how they're changed later. */
export function ByHand({ title: given, book, busy, choices, onSave, onBack }: {
  title?: string; book?: LogMatch; busy: boolean; choices?: React.ReactNode; onSave: (b: LogMatch) => void; onBack: () => void;
}) {
  const [title, setTitle] = useState(book?.title ?? given ?? "");
  const [authors, setAuthors] = useState((book?.authors ?? []).join(", "));
  const [pages, setPages] = useState(String(book?.page_count ?? ""));
  const [year, setYear] = useState(String(book?.published_year ?? ""));
  const [series, setSeries] = useState(book?.series_name ?? "");
  const [number, setNumber] = useState(String(book?.series_index ?? ""));
  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  return (
    <form className="stack" style={{ gap: 14 }} onSubmit={(e) => {
      e.preventDefault();
      onSave({
        title: title.trim(), authors: authors.split(",").map((a) => a.trim()).filter(Boolean), page_count: num(pages),
        published_year: num(year), series_name: series.trim() || null, series_index: num(number),
      });
    }}>
      <div className="edit-grid">
        <label className="wide">Title<input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={1000} autoFocus /></label>
        <label className="wide">Authors, with commas between them<input value={authors} onChange={(e) => setAuthors(e.target.value)} /></label>
        <label>Pages<input type="number" min={1} max={100000} value={pages} onChange={(e) => setPages(e.target.value)} /></label>
        <label>Year it came out<input type="number" min={-3000} max={2200} value={year} onChange={(e) => setYear(e.target.value)} /></label>
        <label>Series<input value={series} onChange={(e) => setSeries(e.target.value)} /></label>
        <label>Number in the series<input type="number" step="any" value={number} onChange={(e) => setNumber(e.target.value)} /></label>
      </div>
      {choices}
      <div className="row">
        <button type="button" onClick={onBack}>{book ? "Cancel" : "Back"}</button>
        <span style={{ flex: 1 }} />
        <button className="primary" disabled={busy || !title.trim()}>{book ? "Save" : "Add"}</button>
      </div>
    </form>
  );
}

const WHERE = [
  ["Goodreads", "My Books, then Import and export, then Export library."],
  ["StoryGraph", "Manage account, then Export StoryGraph library."],
  ["Hardcover", "Settings, then the CSV export."],
];

export function ImportDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<ImportReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function go(f: File, dry: boolean) {
    setBusy(true);
    setError(null);
    try {
      setReport(await logApi.bringIn(f, dry));
      if (!dry) onDone();
    } catch (err) {
      setReport(null);
      setError(says(err, "Couldn't read that file"));
    } finally {
      setBusy(false);
    }
  }
  const n = (count: number, one: string, many = `${one}s`) => `${count.toLocaleString()} ${count === 1 ? one : many}`;
  return (
    <Dialog title="Bring in your reading history" onClose={onClose}>
      {report && !report.dry_run ? (
        <>
          <p style={{ margin: 0 }}><b>{n(report.books, "book")} brought in.</b> Covers for the ones Trove doesn't have are being looked up now and appear over the next minutes.</p>
          <div className="row" style={{ justifyContent: "flex-end" }}><button className="primary" onClick={onClose}>Done</button></div>
        </>
      ) : (
        <>
          <div className="small">
            {WHERE.map(([site, how]) => <div key={site}><b>{site}:</b> <span className="muted">{how}</span></div>)}
            <div className="muted" style={{ marginTop: 6 }}>Then choose the .csv file here. A file you exported from Trove works too.</div>
          </div>
          <label className="button" style={{ alignSelf: "flex-start" }}>
            {file ? file.name : "Choose the .csv file"}
            <input type="file" accept=".csv,text/csv" hidden disabled={busy} onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              setFile(f);
              void go(f, true);
            }} />
          </label>
          {busy && <div className="muted small">{report ? "Bringing them in…" : "Reading the file…"}</div>}
          {error && <div className="error" role="alert">{error}</div>}
          {report && (
            <div className="notice">
              <b>{n(report.books, "book")}</b> in this file: {report.finished.toLocaleString()} finished, {report.want.toLocaleString()} to read,{" "}
              {n(report.ratings, "rating")} and {n(report.reviews, "review")}.
              <div style={{ marginTop: 6 }}>
                {report.in_library.toLocaleString()} are in your Trove libraries{report.already > 0 && `, ${report.already.toLocaleString()} are in your log already`} and{" "}
                {report.elsewhere.toLocaleString()} will be added as books you read elsewhere
                {report.examples.length > 0 && <span className="muted"> ({report.examples.slice(0, 3).join(", ")}{report.elsewhere > 3 ? "…" : ""})</span>}.
              </div>
              <div className="muted small" style={{ marginTop: 6 }}>Nothing is saved yet. What you've already said in Trove is kept as it is.</div>
            </div>
          )}
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button onClick={onClose}>Cancel</button>
            <button className="primary" disabled={!report || !file || busy || report.books === 0} onClick={() => file && void go(file, false)}>Bring them in</button>
          </div>
        </>
      )}
    </Dialog>
  );
}
