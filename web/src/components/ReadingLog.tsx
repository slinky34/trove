/** What you made of a book: rating, review, private notes, moods and the rest, each time through it, and a journal. */
import { Check, ListOrdered, Lock, NotebookPen, Pencil, Plus, Quote, Trash2, TriangleAlert, X } from "lucide-react";
import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { ApiError, asDate } from "../lib/api";
import { capital, logApi, MOODS, moodTint, showDay, today, type LogChange, type LogFull, type LogOptions, type LogRead } from "../lib/log";
import Dialog from "./Dialog";
import { StarRating } from "./Shelves";

const when = (iso: string) => asDate(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const says = (e: unknown, otherwise: string) => (e instanceof ApiError ? e.message : otherwise);

/** A book's page in the log, by the library's id or the log's own; with neither, nothing.
 *  `version` going up loads it again, and `onSaved` hears of every change made here. */
export function useLog(at: { itemId?: number; logId?: number; version?: number; onSaved?: () => void }) {
  const { itemId, logId, version, onSaved } = at;
  const saved = useRef(onSaved);
  saved.current = onSaved;
  // One at a time, in the order they were made. Only the last answer is shown, so an earlier one can't undo what was tapped since.
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const waiting = useRef(0);
  const [book, setBook] = useState<LogFull | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setBook(null);
    setError(null);
  }, [itemId, logId]);
  useEffect(() => {
    if (!itemId && !logId) return;
    let gone = false;
    (itemId ? logApi.ofItem(itemId) : logApi.book(logId!)).then((b) => !gone && !waiting.current && setBook(b))
      .catch((e) => !gone && setError(says(e, "Couldn't load your reading log")));
    return () => { gone = true; };
  }, [itemId, logId, version]);

  const run = useCallback((work: () => Promise<LogFull>) => {
    waiting.current += 1;
    const done = queue.current.then(async () => {
      try {
        const fresh = await work();
        setError(null);
        if (waiting.current === 1) setBook(fresh);
        return true;
      } catch (e) {
        setError(says(e, "Couldn't save that"));
        // Back to what the server has.
        if (waiting.current === 1) await (itemId ? logApi.ofItem(itemId) : logApi.book(logId!)).then(setBook).catch(() => undefined);
        return false;
      } finally {
        waiting.current -= 1;
        if (!waiting.current) saved.current?.();
      }
    });
    queue.current = done;
    return done;
  }, [itemId, logId]);
  const change = useCallback((body: LogChange) => {
    // Shown at once: the next tap builds on it. (A new status changes more than itself, so that waits.)
    if (!body.status) setBook((b) => b && { ...b, ...body });
    return run(() => (itemId ? logApi.changeItem(itemId, body) : logApi.change(logId!, body)));
  }, [run, itemId, logId]);
  /** For what hangs off the log's own id: a library book gets one the first time. */
  const withId = useCallback((work: (id: number) => Promise<LogFull>) => run(async () => {
    const id = book?.id ?? (await logApi.changeItem(itemId!, {})).id!;
    return work(id);
  }), [run, book?.id, itemId]);
  return { book, error, change, withId };
}
export type Log = ReturnType<typeof useLog>;

/** Reads like a page until you press it. Saved when you leave it, like the other boxes on a book's page. */
function Writing({ label, hint, value, placeholder, icon, onSave }: {
  label: string; hint: string; value: string | null; placeholder: string; icon: ReactNode; onSave: (v: string) => void;
}) {
  const [text, setText] = useState(value ?? "");
  const [open, setOpen] = useState(false);
  useEffect(() => setText(value ?? ""), [value]);
  return (
    <div className="log-writing">
      <div className="log-writing-head">{icon}<b>{label}</b><small className="muted">{hint}</small></div>
      {open ? (
        <textarea autoFocus aria-label={label} rows={Math.min(14, Math.max(4, text.split("\n").length + 1))} value={text} placeholder={placeholder} maxLength={20000}
          onFocus={(e) => e.target.setSelectionRange(text.length, text.length)}
          onChange={(e) => setText(e.target.value)} onBlur={() => { setOpen(false); if (text.trim() !== (value ?? "")) onSave(text); }} />
      ) : (
        <button type="button" className={`log-prose${text.trim() ? "" : " empty"}`} aria-label={`${text.trim() ? "Edit" : "Write"} ${label.toLowerCase()}`} onClick={() => setOpen(true)}>
          <span>{text.trim() || placeholder}</span><Pencil size={14} />
        </button>
      )}
    </div>
  );
}

function Pick({ label, values, value, onPick, names }: {
  label: string; values: string[]; value: string | null; onPick: (v: string | null) => void; names?: Record<string, string>;
}) {
  return (
    <div className="log-pick" role="group" aria-label={label}>
      <span className="log-label">{label}</span>
      <div className="log-seg">
        {values.map((v) => (
          <button key={v} type="button" className={v === value ? "on" : ""} aria-pressed={v === value}
            onClick={() => onPick(v === value ? null : v)}>{names?.[v] ?? capital(v)}</button>
        ))}
      </div>
    </div>
  );
}

const DRIVEN_NAMES = { plot: "The plot", mix: "A mix", character: "The characters" };

export function OpinionPanel({ log, average, others }: { log: Log; average?: ReactNode; others?: ReactNode }) {
  const { book, error, change } = log;
  const [options, setOptions] = useState<LogOptions | null>(null);
  const [warning, setWarning] = useState(false);
  useEffect(() => {
    logApi.options().then(setOptions).catch(() => undefined);
  }, []);
  if (!book) return error ? <div className="error">{error}</div> : null;
  const without = (from: Record<string, string>, key: string) => Object.fromEntries(Object.entries(from).filter(([k]) => k !== key));
  return (
    <>
      <div className="panel log-card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h3>Your rating</h3>
          {average}
        </div>
        {error && <div className="error" role="alert">{error}</div>}
        <div className="log-rating">
          <b className={book.rating == null ? "none" : ""}>{book.rating ?? "–"}</b>
          <div>
            <StarRating value={book.rating} size={34} onChange={(rating) => void change({ rating })} />
            {book.rating != null
              ? <button className="linklike small" onClick={() => void change({ rating: null })}>Clear rating</button>
              : <span className="muted small">Slide along the stars. Quarters count too.</span>}
          </div>
        </div>
        <div className="log-writings">
          <Writing label="Review" hint="Others here can read it" icon={<Quote size={15} />} value={book.review} placeholder="What did you think?" onSave={(review) => void change({ review })} />
          <Writing label="Private notes" hint="Only you" icon={<Lock size={15} />} value={book.notes} placeholder="Anything you want to remember" onSave={(notes) => void change({ notes })} />
        </div>
        {others}
      </div>
      {options && (
        <div className="panel log-card">
          <h3>How it felt</h3>
          <div className="log-pick" role="group" aria-label="Mood">
            <span className="log-label">Mood</span>
            <div className="log-moods">
              {options.moods.map((m) => {
                const on = book.moods.includes(m);
                return (
                  <button key={m} type="button" className={`mood${on ? " on" : ""}`} style={moodTint(m)} aria-pressed={on}
                    onClick={() => void change({ moods: on ? book.moods.filter((x) => x !== m) : [...book.moods, m] })}>
                    <span aria-hidden="true">{MOODS[m]?.face}</span>{capital(m)}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="log-picks">
            <Pick label="Pace" values={options.paces} value={book.pace} onPick={(pace) => void change({ pace })} />
            <Pick label="Driven by" values={options.driven} names={DRIVEN_NAMES} value={book.driven} onPick={(driven) => void change({ driven })} />
            {options.traits.map((t) => (
              <Pick key={t.key} label={t.label} values={options.answers} names={{ complicated: "It's mixed" }} value={book.traits[t.key] ?? null}
                onPick={(a) => void change({ traits: a ? { ...book.traits, [t.key]: a } : without(book.traits, t.key) })} />
            ))}
          </div>
          <div className="log-pick" role="group" aria-label="Content warnings">
            <span className="log-label">Content warnings</span>
            <div className="log-moods">
              {Object.entries(book.warnings).map(([name, level]) => (
                <span key={name} className={`warn ${level}`}>
                  <TriangleAlert size={13} /> {name} <small>{level}</small>
                  <button className="linklike" aria-label={`Remove ${name}`} onClick={() => void change({ warnings: without(book.warnings, name) })}><X size={13} /></button>
                </span>
              ))}
              <button type="button" className="mood add" onClick={() => setWarning(true)}><Plus size={13} /> Add a warning</button>
            </div>
          </div>
        </div>
      )}
      {warning && options && (
        <WarningDialog options={options} onClose={() => setWarning(false)}
          onAdd={(name, level) => { setWarning(false); void change({ warnings: { ...book.warnings, [name]: level } }); }} />
      )}
    </>
  );
}

function WarningDialog({ options, onAdd, onClose }: { options: LogOptions; onAdd: (name: string, level: string) => void; onClose: () => void }) {
  const [name, setName] = useState("");
  const [level, setLevel] = useState("moderate");
  return (
    <Dialog title="Add a content warning" onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); if (name.trim()) onAdd(name.trim(), level); }} className="stack" style={{ gap: 14 }}>
        <div className="edit-grid">
          <label className="wide">What's in the book
            <input list="log-warnings" value={name} onChange={(e) => setName(e.target.value)} maxLength={80} autoFocus placeholder="Pick one or type your own" />
            <datalist id="log-warnings">{options.warnings.map((w) => <option key={w} value={w} />)}</datalist>
          </label>
        </div>
        <Pick label="How much of it" values={options.warning_levels} value={level} onPick={(l) => l && setLevel(l)} />
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!name.trim()}>Add</button>
        </div>
      </form>
    </Dialog>
  );
}

const OUTCOME = { reading: "Reading now", finished: "Finished", abandoned: "Stopped" };

function readLine(r: LogRead): string {
  const start = r.started_on ? showDay(r.started_on) : null;
  const end = r.ended_on ? showDay(r.ended_on) : null;
  if (r.outcome === "reading") return start ? `since ${start}` : "";
  if (start && end) return start === end ? end : `${start} to ${end}`;
  return end ?? (start ? `started ${start}` : "no dates");
}

export function ReadsPanel({ log }: { log: Log }) {
  const { book, withId } = log;
  const [editing, setEditing] = useState<LogRead | "new" | null>(null);
  if (!book) return null;
  const times = book.reads.filter((r) => r.outcome === "finished").length;
  return (
    <div className="panel log-card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3>{book.format === "audiobook" ? "Times listened" : "Times read"}{times > 0 && <span className="count">{times}</span>}</h3>
        <button className="soft" onClick={() => setEditing("new")}><Plus size={14} /> Add</button>
      </div>
      {book.reads.length === 0 && <p className="muted small" style={{ margin: "10px 0 0" }}>Read it before? Add when, and it counts in that year.</p>}
      {book.reads.length > 0 && (
        <ol className="log-time">
          {book.reads.map((r) => (
            <li key={r.id} className={r.outcome}>
              <div><b>{OUTCOME[r.outcome]}</b><div className="muted small">{readLine(r)}</div></div>
              <button className="icon ghost" aria-label="Change the dates" onClick={() => setEditing(r)}><Pencil size={14} /></button>
            </li>
          ))}
        </ol>
      )}
      {editing && (
        <ReadDialog read={editing === "new" ? null : editing} onClose={() => setEditing(null)}
          onRemove={async () => {
            if (editing === "new") return;
            if (await withId((id) => logApi.removeRead(id, editing.id))) setEditing(null);
          }}
          onSave={async (body) => {
            const ok = await withId((id) => editing === "new" ? logApi.addRead(id, body)
              : logApi.changeRead(id, editing.id, editing.outcome === "reading" ? { started_on: body.started_on } : body));
            setEditing(null);
            return ok;
          }} />
      )}
    </div>
  );
}

function ReadDialog({ read, onSave, onRemove, onClose }: {
  read: LogRead | null; onClose: () => void; onRemove: () => void;
  onSave: (body: { started_on: string | null; ended_on: string | null; outcome: "finished" | "abandoned" }) => void;
}) {
  const [started, setStarted] = useState(read?.started_on ?? "");
  const [ended, setEnded] = useState(read?.ended_on ?? "");
  const [outcome, setOutcome] = useState<"finished" | "abandoned">(read?.outcome === "abandoned" ? "abandoned" : "finished");
  const going = read?.outcome === "reading";
  const wrong = Boolean(started && ended && started > ended);
  return (
    <Dialog title={read ? "Change the dates" : "Add a time you read it"} onClose={onClose}>
      <form className="stack" style={{ gap: 14 }} onSubmit={(e) => { e.preventDefault(); if (!wrong) onSave({ started_on: started || null, ended_on: ended || null, outcome }); }}>
        <div className="edit-grid">
          <label>Started<input type="date" max={today()} value={started} onChange={(e) => setStarted(e.target.value)} /></label>
          {!going && <label>{outcome === "finished" ? "Finished" : "Stopped"}<input type="date" max={today()} value={ended} onChange={(e) => setEnded(e.target.value)} /></label>}
          {!going && (
            <label className="wide">How it ended
              <select value={outcome} onChange={(e) => setOutcome(e.target.value as "finished")}>
                <option value="finished">Finished it</option>
                <option value="abandoned">Stopped partway</option>
              </select>
            </label>
          )}
        </div>
        {wrong && <div className="error">It can't be finished before it was started.</div>}
        {!going && !wrong && <div className="muted small">Leave a date empty if you don't remember it.</div>}
        <div className="row">
          {read && <button type="button" className="danger" onClick={onRemove}><Trash2 size={14} /> Remove</button>}
          <span style={{ flex: 1 }} />
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={wrong}>Save</button>
        </div>
      </form>
    </Dialog>
  );
}

export function JournalPanel({ log }: { log: Log }) {
  const { book, withId } = log;
  const [note, setNote] = useState("");
  const [place, setPlace] = useState("");
  const [unit, setUnit] = useState<"page" | "percent">("page");
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null);
  if (!book) return null;
  // Trove keeps your place itself in a book it has.
  const outside = book.item_id == null;
  const by = outside && !book.page_count && book.format === "audiobook" ? "percent" : unit;

  async function add(e: FormEvent) {
    e.preventDefault();
    const at = place.trim() === "" ? {} : by === "page" ? { page: Number(place) } : { percent: Number(place) };
    if (await withId((id) => logApi.write(id, { note: note.trim() || undefined, ...at }))) {
      setNote("");
      setPlace("");
    }
  }
  return (
    <div className="panel log-card">
      <h3><NotebookPen size={17} /> Journal</h3>
      <form onSubmit={add} className="log-compose">
        <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} maxLength={20000} aria-label="Journal note"
          placeholder="A thought, a quote, a guess at the ending. Only you see this." />
        <div className="row">
          {outside && (
            <>
              <input type="number" min={0} max={by === "percent" ? 100 : book.page_count ?? undefined} step="any" value={place} style={{ width: 100 }}
                onChange={(e) => setPlace(e.target.value)} placeholder={by === "page" ? "Page" : "%"} aria-label="How far you are" />
              <select value={by} onChange={(e) => setUnit(e.target.value as "page")} aria-label="Page or percent">
                <option value="page">{book.page_count ? `of ${book.page_count} pages` : "page"}</option>
                <option value="percent">percent</option>
              </select>
            </>
          )}
          <span style={{ flex: 1 }} />
          <button className="primary" disabled={!note.trim() && place.trim() === ""}>Add</button>
        </div>
      </form>
      {book.journal.length > 0 && <ol className="log-time journal">{book.journal.map((e) => (
        <li key={e.id}>
          <div className="log-entry">
            <div className="row small muted">
              <span>{when(e.at)}</span>
              {e.page != null && <span className="at">Page {e.page}</span>}
              {e.percent != null && <span className="at">{Math.round(e.percent)}%</span>}
              <span style={{ flex: 1 }} />
              <button className="icon ghost" aria-label="Edit this note" onClick={() => setEditing({ id: e.id, text: e.note ?? "" })}><Pencil size={13} /></button>
              <button className="icon ghost" aria-label="Delete this note" onClick={() => confirm("Delete this journal entry?") && void withId((id) => logApi.tearOut(id, e.id))}><Trash2 size={13} /></button>
            </div>
          {editing?.id === e.id ? (
            <form className="stack" style={{ gap: 8 }} onSubmit={async (ev) => {
              ev.preventDefault();
              if (await withId((id) => logApi.rewrite(id, e.id, { note: editing.text.trim() || null }))) setEditing(null);
            }}>
              <textarea rows={3} autoFocus value={editing.text} aria-label="Journal note" onChange={(ev) => setEditing({ id: e.id, text: ev.target.value })} />
              <div className="row"><button className="primary">Save</button><button type="button" onClick={() => setEditing(null)}>Cancel</button></div>
            </form>
          ) : e.note && <div style={{ whiteSpace: "pre-wrap" }}>{e.note}</div>}
          </div>
        </li>
      ))}</ol>}
    </div>
  );
}

/** In or out of your Up next list. */
export function NextButton({ log }: { log: Log }) {
  if (!log.book || ["reading", "rereading"].includes(log.book.status)) return null;
  const on = log.book.next;
  return (
    <button aria-pressed={on} title={on ? "Take it off your Up next list" : "Put it on your Up next list"} onClick={() => void log.change({ next: !on })}>
      {on ? <Check size={16} /> : <ListOrdered size={16} />} Up next
    </button>
  );
}
