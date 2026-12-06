/** Upload files and manage the Bookdrop queue (Grimmory / CWA style). */
import { CheckCircle2, FileUp, Inbox, Loader2, Trash2, UploadCloud, XCircle } from "lucide-react";
import { type DragEvent, useEffect, useRef, useState } from "react";

import { ApiError, api } from "../lib/api";

type Upload = { name: string; size: number; done: number; state: "uploading" | "done" | "error"; error?: string };

const fmtSize = (n: number) => (n > 1 << 30 ? `${(n / (1 << 30)).toFixed(1)} GB` : n > 1 << 20 ? `${(n / (1 << 20)).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`);

export default function UploadPage() {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [drop, setDrop] = useState<Awaited<ReturnType<typeof api.bookdrop>> | null>(null);
  const [into, setInto] = useState<number | null>(null);
  const [review, setReview] = useState<boolean>(false);
  const [edits, setEdits] = useState<Record<string, { title?: string; author?: string }>>({});
  const [over, setOver] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const input = useRef<HTMLInputElement | null>(null);

  const load = () => api.bookdrop().then(setDrop).catch(() => undefined);
  useEffect(() => {
    void load();
    api.sourceSettings().then((c) => setReview(Boolean(c.bookdrop_review))).catch(() => undefined);
    const t = setInterval(() => void load(), 5000);
    return () => clearInterval(t);
  }, []);

  async function send(files: FileList | File[]) {
    for (const file of Array.from(files)) {
      setUploads((u) => [...u, { name: file.name, size: file.size, done: 0, state: "uploading" }]);
      try {
        await api.uploadToBookdrop(file, (done) =>
          setUploads((u) => u.map((x) => (x.name === file.name ? { ...x, done } : x))),
        into);
        setUploads((u) => u.map((x) => (x.name === file.name ? { ...x, done: file.size, state: "done" } : x)));
      } catch (err) {
        setUploads((u) =>
          u.map((x) => (x.name === file.name ? { ...x, state: "error", error: err instanceof ApiError ? err.message : String(err) } : x)),
        );
      }
    }
    void load();
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    if (e.dataTransfer.files.length) void send(e.dataTransfer.files);
  }

  async function importNow(names?: string[]) {
    const r = await api.importBookdrop(names, edits);
    const ok = r.results.filter((x) => !x.error).length;
    const bad = r.results.filter((x) => x.error);
    setNote(`Imported ${ok} item(s).${bad.length ? ` ${bad.length} failed: ${bad.map((b) => b.error).join("; ")}` : ""}`);
    void load();
  }

  return (
    <>
      <div className="page-head">
        <div style={{ flex: 1 }}>
          <h2>Upload</h2>
          <div className="sub">Add ebooks, audiobooks and comics. Trove sorts them into the right library by author and title.</div>
        </div>
        <label className="row small">
          <input
            type="checkbox"
            checked={review}
            onChange={async (e) => {
              setReview(e.target.checked);
              await api.saveSourceSettings({ bookdrop_review: e.target.checked });
            }}
          />
          Review before importing
        </label>
      </div>

      {drop && drop.folders.length > 0 && (
        <label className="row small" style={{ marginBottom: 10 }}>
          Upload into
          <select value={into ?? ""} onChange={(e) => setInto(e.target.value ? Number(e.target.value) : null)}>
            <option value="">Sort by file type</option>
            {drop.folders.map((f) => <option key={f.library_id} value={f.library_id}>{f.name}</option>)}
          </select>
        </label>
      )}
      <div
        className={`dropzone${over ? " over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        onClick={() => input.current?.click()}
      >
        <UploadCloud size={44} />
        <div style={{ fontSize: 17, fontWeight: 650 }}>Drop files here, or click to choose</div>
        <div className="muted small">EPUB, PDF, MOBI, AZW3, FB2 · M4B, MP3, FLAC · CBZ, CBR, CB7 · up to 2 GB each</div>
        <input ref={input} type="file" multiple hidden onChange={(e) => e.target.files && void send(e.target.files)} />
      </div>

      {uploads.length > 0 && (
        <div className="panel" style={{ marginTop: 16 }}>
          {uploads.map((u) => (
            <div key={u.name} className="upload-row">
              {u.state === "uploading" ? <Loader2 size={18} className="spin" /> : u.state === "done" ? <CheckCircle2 size={18} color="var(--success)" /> : <XCircle size={18} color="var(--danger)" />}
              <span style={{ flex: 1, minWidth: 0 }} className="small">{u.name}</span>
              <span className="muted small">{u.error ?? `${fmtSize(u.done)} / ${fmtSize(u.size)}`}</span>
              <div className="progress-bar" style={{ width: 120, margin: 0 }}>
                <div style={{ width: `${u.size ? (u.done / u.size) * 100 : 0}%` }} />
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="widget-head" style={{ marginTop: 28 }}>
        <h3><Inbox size={18} style={{ verticalAlign: -3 }} /> Bookdrop</h3>
        {drop && drop.items.length > 0 && (
          <button className="primary" onClick={() => void importNow()}>
            <FileUp size={16} /> Import all ({drop.items.length})
          </button>
        )}
      </div>
      <p className="muted small" style={{ marginTop: -6 }}>
        Files copied into <code>{drop?.path ?? "/library/bookdrop"}</code> on the server (e.g. from a downloader) also land here.
        {drop && drop.folders.length > 0 && (
          <> Library folders: {drop.folders.map((f, n) => <span key={f.library_id}>{n ? ", " : ""}<code>{f.path}</code> → {f.name}</span>)}.</>
        )}
        {!review && " They import automatically within a minute."}
      </p>
      {note && <div className="notice">{note}</div>}
      {drop && drop.items.length === 0 && <div className="shelf-empty muted">Nothing waiting.</div>}
      <div className="request-list">
        {drop?.items.map((i) => (
          <div key={i.key} className="request-row">
            <div className="req-nocover" style={{ display: "grid", placeItems: "center", textTransform: "uppercase", fontSize: 11, fontWeight: 700 }}>
              {i.kind ?? "?"}
            </div>
            <div style={{ flex: 1, minWidth: 0 }} className="stack">
              <div className="muted small">{i.name} · {fmtSize(i.size)}{i.library_name ? ` · into ${i.library_name}` : ""}</div>
              <div className="row" style={{ gap: 6 }}>
                <input
                  defaultValue={i.title ?? ""}
                  placeholder="Title"
                  onChange={(e) => setEdits((x) => ({ ...x, [i.key]: { ...x[i.key], title: e.target.value } }))}
                  style={{ flex: 2, minWidth: 160 }}
                />
                <input
                  defaultValue={i.author ?? ""}
                  placeholder="Author"
                  onChange={(e) => setEdits((x) => ({ ...x, [i.key]: { ...x[i.key], author: e.target.value } }))}
                  style={{ flex: 1, minWidth: 120 }}
                />
              </div>
              {!i.kind && <div className="error small">Not a recognised book, audiobook or comic file.</div>}
            </div>
            <button className="primary" disabled={!i.kind} onClick={() => void importNow([i.key])}>Import</button>
            <button className="icon danger" title="Delete" onClick={() => confirm(`Delete ${i.name}?`) && api.deleteBookdrop(i.key).then(load)}>
              <Trash2 size={16} />
            </button>
          </div>
        ))}
      </div>
    </>
  );
}
