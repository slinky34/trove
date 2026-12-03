/** Audiobook tools on an item page (Audiobookshelf-style): chapter editor with
 *  Audible lookup, write tags to the files, merge into one M4B; and sessions. */
import { useEffect, useState } from "react";

import { ApiError, api, type Chapter, formatDuration, type ItemDetail } from "../lib/api";

const msg = (e: unknown, f: string) => (e instanceof ApiError ? e.message : f);

function toClock(s: number): string {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = Math.floor(s % 60);
  return `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}
function fromClock(v: string): number | null {
  const parts = v.trim().split(":").map(Number);
  if (parts.some((p) => Number.isNaN(p))) return null;
  return parts.reduce((acc, p) => acc * 60 + p, 0);
}

export function AudioTools({ item, onChanged, isAdmin }: { item: ItemDetail; onChanged: () => void; isAdmin: boolean }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const parts = item.files.filter((f) => !f.missing).length;
  if (!isAdmin) return null;
  return (
    <>
      <div className="row audio-tools">
        <button onClick={() => setOpen(true)}>Chapters ({item.chapters.length})</button>
        <button
          title="Write title, author, narrator, year, description and cover into the audio files"
          onClick={async () => {
            if (!confirm("Write Trove's details and cover into the audio files themselves? This changes the files on disk.")) return;
            try {
              const r = await api.writeAudioTags(item.id);
              setNote(`Tags written to ${r.written} ${r.written === 1 ? "file" : "files"}.`);
            } catch (e) {
              setNote(msg(e, "Couldn't write tags"));
            }
          }}
        >
          Write tags to files
        </button>
        {parts > 1 && (
          <button
            title="One M4B with chapters and cover; the parts move into a hidden .originals folder"
            onClick={async () => {
              if (!confirm(`Merge the ${parts} files into one M4B? The originals are kept in a hidden .originals folder. Progress is kept.`)) return;
              try {
                await api.mergeAudiobook(item.id);
                setNote("Merging in the background (see Activity). The book switches to the M4B when it's done.");
              } catch (e) {
                setNote(msg(e, "Couldn't start the merge"));
              }
            }}
          >
            Merge into M4B
          </button>
        )}
      </div>
      {note && <div className="notice">{note}</div>}
      {open && <ChapterEditor item={item} onClose={() => setOpen(false)} onSaved={() => { setOpen(false); onChanged(); }} />}
    </>
  );
}

function ChapterEditor({ item, onClose, onSaved }: { item: ItemDetail; onClose: () => void; onSaved: () => void }) {
  const [rows, setRows] = useState<{ title: string; start: string }[]>(
    item.chapters.map((c) => ({ title: c.title, start: toClock(c.start) })),
  );
  const [asin, setAsin] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function lookup() {
    setBusy(true);
    setNote(null);
    try {
      const r = await api.lookupChapters(item.id, asin || undefined);
      setRows(r.chapters.map((c) => ({ title: c.title, start: toClock(c.start) })));
      setNote(`${r.chapters.length} chapters from Audible (${r.asin}).` +
        (r.mismatch ? ` Careful: Audible's runtime (${formatDuration(r.runtime)}) differs from your files (${formatDuration(r.duration ?? 0)}), so this may be a different edition.` : ""));
    } catch (e) {
      setNote(msg(e, "Lookup failed"));
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    const chapters: Chapter[] = [];
    for (const r of rows) {
      const start = fromClock(r.start);
      if (start === null) {
        setNote(`"${r.start}" isn't a time like 1:02:03`);
        return;
      }
      chapters.push({ title: r.title, start });
    }
    try {
      await api.saveChapters(item.id, chapters);
      onSaved();
    } catch (e) {
      setNote(msg(e, "Couldn't save"));
    }
  }
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ width: "min(720px, 100%)" }} onClick={(e) => e.stopPropagation()}>
        <h3 style={{ marginTop: 0 }}>Chapters · {item.title}</h3>
        <div className="row">
          <input placeholder="ASIN (blank = this book's)" value={asin} onChange={(e) => setAsin(e.target.value)} style={{ width: 220 }} />
          <button disabled={busy} onClick={() => void lookup()}>{busy ? "Looking up…" : "Look up on Audible"}</button>
        </div>
        {note && <div className="notice" style={{ marginTop: 10 }}>{note}</div>}
        <div className="chapter-edit">
          {rows.map((r, i) => (
            <div key={i} className="row" style={{ flexWrap: "nowrap" }}>
              <input value={r.start} onChange={(e) => setRows((x) => x.map((y, j) => (j === i ? { ...y, start: e.target.value } : y)))} style={{ width: 100 }} />
              <input value={r.title} onChange={(e) => setRows((x) => x.map((y, j) => (j === i ? { ...y, title: e.target.value } : y)))} style={{ flex: 1 }} />
              <button className="icon danger" aria-label="Remove" onClick={() => setRows((x) => x.filter((_, j) => j !== i))}>×</button>
            </div>
          ))}
        </div>
        <div className="row" style={{ justifyContent: "space-between", marginTop: 12 }}>
          <button onClick={() => setRows((x) => [...x, { title: `Chapter ${x.length + 1}`, start: x.length ? x[x.length - 1].start : "0:00:00" }])}>Add chapter</button>
          <div className="row">
            <button onClick={onClose}>Cancel</button>
            <button className="primary" onClick={() => void save()}>Save chapters</button>
          </div>
        </div>
      </div>
    </div>
  );
}

type SessionRow = { id: number; device: string | null; started_at: string; seconds: number; start_position: number | null; end_position: number | null };

/** "Listening sessions" (or reading) on an item page. */
export function Sessions({ itemId, audio }: { itemId: number; audio: boolean }) {
  const [rows, setRows] = useState<SessionRow[]>([]);
  useEffect(() => {
    api.sessions(itemId).then(setRows).catch(() => undefined);
  }, [itemId]);
  if (rows.length === 0) return null;
  const pos = (v: number | null) => (v == null ? "" : audio ? formatDuration(v) : `${Math.round(v)}%`);
  return (
    <section className="widget">
      <div className="widget-head"><h3>{audio ? "Listening sessions" : "Reading sessions"}</h3><span className="muted small">{rows.length}</span></div>
      <table className="table small">
        <thead><tr><th>When</th><th>Device</th><th>Time</th><th>From → to</th></tr></thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.id}>
              <td>{new Date(s.started_at).toLocaleString()}</td>
              <td>{s.device ?? "—"}</td>
              <td>{formatDuration(s.seconds)}</td>
              <td>{pos(s.start_position)} → {pos(s.end_position)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
