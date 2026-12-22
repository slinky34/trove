/** Libraries of your own: private until you share them, filled by uploads or from Google Drive. */
import {
  BookOpen, CheckCircle2, ChevronLeft, Cloud, Folder, Headphones, Layers, Loader2, Lock, Pencil, Plus, RefreshCw,
  Trash2, UploadCloud, Users, XCircle,
} from "lucide-react";
import { type DragEvent, type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ApiError, api, localTime, type DriveStatus, type MyLibraries, type MyLibrary, type OwnType } from "../lib/api";
import { accepts, type Holds, places } from "../lib/folderPlan";

const TYPES: { id: OwnType; label: string; one: string; icon: typeof BookOpen; accept: string; formats: string; group: string }[] = [
  { id: "book", label: "Books", one: "book", icon: BookOpen, formats: "EPUB, PDF, MOBI, AZW3, FB2",
    accept: ".epub,.kepub,.pdf,.mobi,.azw3,.azw,.fb2,.djvu,.txt,.rtf,.docx", group: "" },
  { id: "comic", label: "Comics & manga", one: "chapter", icon: Layers, formats: "CBZ, CBR, CB7, ZIP",
    accept: ".cbz,.cbr,.cb7,.zip", group: "Series" },
  { id: "audiobook", label: "Audiobooks", one: "audiobook", icon: Headphones, formats: "M4B, MP3, M4A, FLAC, OGG",
    accept: ".m4b,.m4a,.mp3,.flac,.ogg,.opus,.aac,.wav", group: "Audiobook" },
];
const typeOf = (id: OwnType) => TYPES.find((t) => t.id === id)!;

export const fmtBytes = (n: number) =>
  n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.ceil(n / 1000)} KB`;
const why = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);

export default function MyLibrariesPage({ onChanged }: { onChanged: () => Promise<void> }) {
  const [data, setData] = useState<MyLibraries | null>(null);
  const [drive, setDrive] = useState<DriveStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [params, setParams] = useSearchParams();
  // What Google's page came back with.
  const [note] = useState(() => (params.get("connected") ? "Google Drive is connected. Pick a folder for a library below." : null));
  const [driveError] = useState(() => params.get("error"));
  useEffect(() => {
    if (params.size) setParams({}, { replace: true });
  }, [params, setParams]);

  const load = useCallback(async () => {
    try {
      const [mine, status] = await Promise.all([api.myLibraries(), api.drive()]);
      setData(mine);
      setDrive(status);
      setError(null);
    } catch (err) {
      setError(why(err, "Couldn't load your libraries"));
    }
  }, []);
  useEffect(() => void load(), [load]);

  const busy = Boolean(data?.libraries.some((l) => l.scanning || l.drive?.syncing));
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !busy) void onChanged(); // new counts in the sidebar
    wasBusy.current = busy;
    if (!busy) return;
    const t = setInterval(() => void load(), 3000);
    return () => clearInterval(t);
  }, [busy, load, onChanged]);

  const changed = async () => {
    await load();
    await onChanged();
  };

  if (!data || !drive) return error ? <div className="error">{error}</div> : <p className="muted">Loading…</p>;
  return (
    <>
      <div className="page-head">
        <div style={{ flex: "1 1 260px" }}>
          <h2>My libraries</h2>
          <div className="sub">
            Your own books, comics and audiobooks. Only you see them, unless you share a library.
            {data.used_bytes > 0 && ` Using ${fmtBytes(data.used_bytes)}${data.limit_bytes ? ` of ${fmtBytes(data.limit_bytes)}` : ""}.`}
          </div>
        </div>
        {data.allowed && data.libraries.length > 0 && !adding && (
          <button className="primary" onClick={() => setAdding(true)}><Plus size={16} /> New library</button>
        )}
      </div>
      {error && <div className="error">{error}</div>}
      {note && <div className="notice">{note}</div>}
      {driveError && <div className="error">{driveError}</div>}
      {!data.allowed && <div className="notice">This account can't make or fill libraries of its own. Ask the server's admin.</div>}

      {data.allowed && (adding || data.libraries.length === 0) && (
        <NewLibrary first={data.libraries.length === 0} onCancel={() => setAdding(false)}
          onMade={async () => { setAdding(false); await changed(); }} />
      )}
      {data.libraries.map((l) => (
        <LibraryPanel key={l.id} library={l} drive={drive} allowed={data.allowed} load={load} changed={changed} />
      ))}
      {data.allowed && <DriveAccount drive={drive} load={load} />}
    </>
  );
}

function NewLibrary({ first, onMade, onCancel }: { first: boolean; onMade: () => Promise<void>; onCancel: () => void }) {
  const [type, setType] = useState<OwnType>("book");
  const [name, setName] = useState("");
  const [shared, setShared] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function make(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api.createMyLibrary({ name: name.trim() || `My ${typeOf(type).label.toLowerCase()}`, media_type: type, shared });
      await onMade();
    } catch (err) {
      setError(why(err, "Couldn't make the library"));
      setBusy(false);
    }
  }
  return (
    <form className="panel" onSubmit={make}>
      <h3>{first ? "Make your first library" : "New library"}</h3>
      <div className="row" role="radiogroup" aria-label="What it holds">
        {TYPES.map((t) => (
          <button key={t.id} type="button" role="radio" aria-checked={type === t.id}
            className={`chip toggle${type === t.id ? " on" : ""}`} style={{ textTransform: "none" }} onClick={() => setType(t.id)}>
            <t.icon size={15} /> {t.label}
          </button>
        ))}
      </div>
      <div className="row" style={{ marginTop: 14 }}>
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} aria-label="Name"
          placeholder={`Name, like “My ${typeOf(type).label.toLowerCase()}”`} style={{ flex: 1, minWidth: 220 }} />
        <button className="primary" disabled={busy}>{busy ? "Making…" : "Make library"}</button>
        {!first && <button type="button" onClick={onCancel}>Cancel</button>}
      </div>
      <Share shared={shared} onChange={setShared} />
      {error && <div className="error">{error}</div>}
    </form>
  );
}

function Share({ shared, onChange }: { shared: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="row" style={{ marginTop: 14 }}>
      <span className="switch"><input type="checkbox" checked={shared} onChange={(e) => onChange(e.target.checked)} /><span /></span>
      <span>
        Share with everyone on this server
        <span className="muted small" style={{ display: "block" }}>
          {shared ? "Everyone can read and listen. Only you can change it." : "Off: only you can see what's in it."}
        </span>
      </span>
    </label>
  );
}

function LibraryPanel({ library: l, drive, allowed, load, changed }: {
  library: MyLibrary; drive: DriveStatus; allowed: boolean; load: () => Promise<void>; changed: () => Promise<void>;
}) {
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const type = typeOf(l.media_type);
  async function act(fn: () => Promise<unknown>, fallback: string) {
    setError(null);
    try {
      await fn();
      await changed();
    } catch (err) {
      setError(why(err, fallback));
    }
  }
  function rename() {
    const name = prompt("Library name", l.name)?.trim();
    if (name && name !== l.name) void act(() => api.updateMyLibrary(l.id, { name }), "Couldn't rename it");
  }
  function remove() {
    const what = l.item_count ? ` and the ${l.item_count} ${l.item_count === 1 ? "item" : "items"} in it` : "";
    if (confirm(`Delete “${l.name}”${what}? The files are deleted from the server and can't be brought back.`))
      void act(() => api.deleteMyLibrary(l.id), "Couldn't delete it");
  }
  const { drive: folder } = l;
  return (
    <section className="panel" aria-label={l.name}>
      <div className="row">
        <type.icon size={20} color="var(--accent)" style={{ flex: "none" }} />
        <h3 style={{ margin: 0, flex: 1, minWidth: 140 }}>
          <Link to={`/library/${l.id}`}>{l.name}</Link>
          <span className="muted small" style={{ display: "block", fontWeight: 400 }}>
            {type.label} · {l.item_count} {l.item_count === 1 ? "item" : "items"}
            {l.size_bytes > 0 && ` · ${fmtBytes(l.size_bytes)}`}
          </span>
        </h3>
        {l.scanning && <span className="muted small row"><Loader2 size={15} className="spin" /> Adding…</span>}
        <span className="chip">{l.shared ? <><Users size={13} /> Everyone</> : <><Lock size={13} /> Only you</>}</span>
        <button className="icon ghost" title="Rename" aria-label={`Rename ${l.name}`} onClick={rename}><Pencil size={16} /></button>
        <button className="icon danger" title="Delete library" aria-label={`Delete ${l.name}`} onClick={remove}><Trash2 size={16} /></button>
      </div>
      {error && <div className="error">{error}</div>}
      {allowed && <Uploader library={l} onDone={load} />}
      <Share shared={l.shared} onChange={(shared) => void act(() => api.updateMyLibrary(l.id, { shared }), "Couldn't change sharing")} />

      <div className="row" style={{ marginTop: 14 }}>
        <Cloud size={20} className="muted" />
        {folder ? (
          <>
            <span style={{ flex: "1 1 220px" }}>
              Google Drive: <strong>{folder.folder_name}</strong>
              <span className="muted small" style={{ display: "block" }}>
                {folder.syncing ? "Copying files…" : folder.last_sync_at ? `Checked ${localTime(folder.last_sync_at)}` : "Not checked yet"}
              </span>
              {folder.last_error && !folder.syncing && <span className="error small" style={{ display: "block" }}>{folder.last_error}</span>}
            </span>
            <div className="row">
            <label className="row small">
              <input type="checkbox" checked={folder.watch}
                onChange={(e) => void act(() => api.watchDriveFolder(l.id, e.target.checked), "Couldn't change it")} />
              Watch for new files
            </label>
            <button disabled={folder.syncing || !drive.connected} onClick={() => void act(async () => {
              await api.syncDriveFolder(l.id);
              await new Promise((r) => setTimeout(r, 400));
            }, "Couldn't check it")}><RefreshCw size={15} /> Check now</button>
            <button disabled={!drive.connected} onClick={() => setPicking(true)}>Change</button>
            <button onClick={() => {
              if (confirm("Stop using this folder? What was already copied stays in your library."))
                void act(() => api.removeDriveFolder(l.id), "Couldn't remove it");
            }}>Remove</button>
            </div>
          </>
        ) : drive.connected ? (
          <>
            <span className="muted" style={{ flex: 1 }}>Fill this library from a Google Drive folder.</span>
            <button disabled={!allowed} onClick={() => setPicking(true)}><Folder size={15} /> Choose folder</button>
          </>
        ) : (
          <span className="muted">
            {drive.available ? "Connect Google Drive below to fill this library from a folder." : "Google Drive isn't set up on this server yet."}
          </span>
        )}
      </div>
      {picking && (
        <DrivePicker onClose={() => setPicking(false)} onPick={(id) => {
          setPicking(false);
          void act(async () => {
            await api.setDriveFolder(l.id, id);
            await new Promise((r) => setTimeout(r, 400));
          }, "Couldn't use that folder");
        }} />
      )}
    </section>
  );
}

type Found = { file: File; path: string[] };

/** What was dropped, folders opened up. The browser only lets go of the entries if they're taken at once. */
async function dropped(data: DataTransfer): Promise<Found[]> {
  const entries = Array.from(data.items, (i) => i.webkitGetAsEntry?.()).filter((e): e is FileSystemEntry => !!e);
  if (!entries.length) return Array.from(data.files, (file) => ({ file, path: [file.name] }));
  const out: Found[] = [];
  async function walk(e: FileSystemEntry, above: string[]): Promise<void> {
    const path = [...above, e.name];
    if (e.isFile) {
      out.push({ file: await new Promise<File>((ok, no) => (e as FileSystemFileEntry).file(ok, no)), path });
      return;
    }
    const reader = (e as FileSystemDirectoryEntry).createReader();
    // It hands them over a hundred at a time.
    for (;;) {
      const some = await new Promise<FileSystemEntry[]>((ok, no) => reader.readEntries(ok, no));
      if (!some.length) break;
      for (const child of some) await walk(child, path);
    }
  }
  for (const e of entries) await walk(e, []).catch(() => undefined);
  return out;
}

type Sending = { key: number; name: string; size: number; sent: number; state: "waiting" | "sending" | "done" | "error"; error?: string };
let nextKey = 1;

function Uploader({ library, onDone }: { library: MyLibrary; onDone: () => Promise<void> }) {
  const [files, setFiles] = useState<Sending[]>([]);
  const [group, setGroup] = useState("");
  const [over, setOver] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const input = useRef<HTMLInputElement | null>(null);
  const folder = useRef<HTMLInputElement | null>(null);
  const queue = useRef<Promise<void>>(Promise.resolve());
  const type = typeOf(library.media_type);
  const update = (key: number, change: Partial<Sending>) =>
    setFiles((all) => all.map((f) => (f.key === key ? { ...f, ...change } : f)));

  /** Files chosen by hand, or everything in folders (paths start with the folder's own name). */
  function add(list: Found[]) {
    const typed = type.group ? group.trim() : "";
    const jobs: { file: File; name: string; into: string }[] = [];
    const folders = new Map<string, Found[]>();
    for (const f of list) {
      if (f.path.length < 2) jobs.push({ file: f.file, name: f.file.name, into: typed });
      else folders.set(f.path[0], [...(folders.get(f.path[0]) ?? []), f]);
    }
    const empty: string[] = [];
    for (const [chosen, all] of folders) {
      const fits = all.filter((f) => f.path.every((p) => !p.startsWith(".")) && accepts(f.file.name, library.media_type as Holds))
        .sort((a, b) => a.path.join("/").localeCompare(b.path.join("/"), undefined, { numeric: true }));
      if (!fits.length) empty.push(chosen);
      places(fits.map((f) => f.path.slice(1)), chosen, library.media_type as Holds, typed)
        .forEach((p, i) => jobs.push({ file: fits[i].file, name: p.name, into: p.group }));
    }
    setNote(empty.length ? `There are no ${type.label.toLowerCase()} in ${empty.join(", ")}.` : null);
    for (const { file, name, into } of jobs) {
      const key = nextKey++;
      setFiles((all) => [...all, { key, name, size: file.size, sent: 0, state: "waiting" }]);
      // One after another: they share the connection, and parts keep their order.
      queue.current = queue.current.then(async () => {
        update(key, { state: "sending" });
        try {
          await api.uploadToMyLibrary(library.id, file, name, into, (sent) => update(key, { sent }));
          update(key, { state: "done", sent: file.size });
        } catch (err) {
          update(key, { state: "error", error: why(err, "Upload failed") });
        }
      });
    }
    void queue.current.then(onDone);
  }
  function drop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    void dropped(e.dataTransfer).then(add);
  }
  // In a long list, what's left matters more than what's done.
  const shown = files.length > 8 ? files.filter((f) => f.state !== "done").slice(0, 8) : files;
  return (
    <div style={{ marginTop: 14 }}>
      {type.group && (
        <label className="row small" style={{ marginBottom: 8 }}>
          {type.group}
          <input value={group} onChange={(e) => setGroup(e.target.value)} maxLength={150} style={{ flex: 1, minWidth: 180 }}
            placeholder={library.media_type === "comic" ? "Series these chapters belong to (blank: read it from the file)"
              : "Name, if you're adding one audiobook in parts (blank: read it from the file)"} />
        </label>
      )}
      <button type="button" className={`dropzone${over ? " over" : ""}`} style={{ width: "100%", padding: 22, whiteSpace: "normal" }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}
        onClick={() => input.current?.click()}>
        <UploadCloud size={28} />
        <strong>Drop files or folders here, or click to choose files</strong>
        <span className="muted small">{type.formats} · up to 2 GB each</span>
      </button>
      <input ref={input} type="file" multiple hidden accept={type.accept} aria-label={`Upload to ${library.name}`}
        onChange={(e) => { if (e.target.files) add(Array.from(e.target.files, (file) => ({ file, path: [file.name] }))); e.target.value = ""; }} />
      <div className="row" style={{ marginTop: 8 }}>
        <button type="button" onClick={() => folder.current?.click()}><Folder size={15} /> Choose a folder</button>
        <span className="muted small" style={{ flex: 1, minWidth: 180 }}>
          {library.media_type === "comic" ? "Each folder of chapters becomes a series." : library.media_type === "audiobook"
            ? "Each folder of tracks becomes one audiobook." : "It can have more folders inside."}
        </span>
      </div>
      <input ref={(el) => { folder.current = el; el?.setAttribute("webkitdirectory", ""); }} type="file" multiple hidden aria-label={`Upload a folder to ${library.name}`}
        onChange={(e) => { if (e.target.files) add(Array.from(e.target.files, (file) => ({ file, path: file.webkitRelativePath.split("/") }))); e.target.value = ""; }} />
      {note && <p className="error small">{note}</p>}
      {files.length > shown.length && <p className="muted small">{files.filter((f) => f.state === "done").length} of {files.length} uploaded</p>}
      {shown.map((f) => (
        <div key={f.key} className="upload-row">
          {f.state === "done" ? <CheckCircle2 size={18} color="var(--success)" /> : f.state === "error"
            ? <XCircle size={18} color="var(--danger)" /> : <Loader2 size={18} className={f.state === "sending" ? "spin" : "muted"} />}
          <span className="small" style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>{f.name}</span>
          <span className={f.error ? "error small" : "muted small"}>
            {f.error ?? (f.state === "sending" ? `${fmtBytes(f.sent)} of ${fmtBytes(f.size)}` : fmtBytes(f.size))}
          </span>
        </div>
      ))}
    </div>
  );
}

function DriveAccount({ drive, load }: { drive: DriveStatus; load: () => Promise<void> }) {
  const [error, setError] = useState<string | null>(null);
  async function connect() {
    try {
      window.location.assign((await api.driveConnect()).url);
    } catch (err) {
      setError(why(err, "Couldn't start"));
    }
  }
  return (
    <section className="panel">
      <h3><Cloud size={18} style={{ verticalAlign: -3 }} /> Google Drive</h3>
      {!drive.available ? (
        <p className="muted">
          {drive.redirect_uri
            ? <>Not set up yet. <Link to="/settings?tab=libraries&panel=personal-libraries">Set it up in Settings</Link>, and everyone here can connect their own Drive.</>
            : "The server's admin hasn't set this up yet."}
        </p>
      ) : drive.connected ? (
        <div className="row">
          <span style={{ flex: 1 }}>Connected{drive.account && <> as <strong>{drive.account}</strong></>}</span>
          <button onClick={() => {
            if (confirm("Disconnect Google Drive? What was already copied stays in your libraries."))
              void api.driveDisconnect().then(load).catch((err) => setError(why(err, "Couldn't disconnect")));
          }}>Disconnect</button>
        </div>
      ) : (
        <>
          <p className="muted">
            Pick a folder in your Drive for a library, and Trove copies the files in it
            {drive.check_minutes > 0 && ` and looks for new ones about every ${drive.check_minutes} minutes`}. It can only read
            your Drive, never change it, and deleting a file there doesn't delete it here.
          </p>
          {drive.error && <div className="error">{drive.error}</div>}
          {/* Google's page opens in the ordinary browser there, which couldn't hand the answer back to this window. */}
          {navigator.userAgent.includes("Electron/")
            ? <div className="notice">To connect it, choose Trove → Open in browser in the menu and do it there, signed in as yourself. It then works here too.</div>
            : <button className="primary" onClick={() => void connect()}>Connect Google Drive</button>}
        </>
      )}
      {error && <div className="error">{error}</div>}
    </section>
  );
}

function DrivePicker({ onPick, onClose }: { onPick: (id: string) => void; onClose: () => void }) {
  const [trail, setTrail] = useState<{ id: string; name: string }[]>([]);
  const [folders, setFolders] = useState<{ id: string; name: string }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const here = trail[trail.length - 1];
  useEffect(() => {
    let gone = false;
    setFolders(null);
    setError(null);
    if (!here) {
      setFolders([{ id: "root", name: "My Drive" }, { id: "shared", name: "Shared with me" }]);
      return;
    }
    api.driveFolders(here.id).then((f) => !gone && setFolders(f)).catch((err) => !gone && setError(why(err, "Couldn't open it")));
    return () => { gone = true; };
  }, [here]);
  const usable = here && here.id !== "root" && here.id !== "shared";
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-label="Choose a Google Drive folder" onClick={(e) => e.stopPropagation()}>
        <h3>{here ? here.name : "Choose a folder"}</h3>
        {error && <div className="error">{error}</div>}
        <div className="folder-list">
          {here && <button className="folder" onClick={() => setTrail((t) => t.slice(0, -1))}><ChevronLeft size={16} /> Back</button>}
          {!folders && !error && <p className="muted"><Loader2 size={15} className="spin" /> Loading…</p>}
          {folders?.map((f) => (
            <button key={f.id} className="folder" onClick={() => setTrail((t) => [...t, f])}><Folder size={16} /> {f.name}</button>
          ))}
          {folders?.length === 0 && <p className="muted">No folders in here.</p>}
        </div>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!usable} onClick={() => here && onPick(here.id)}>
            {usable ? `Use “${here.name}”` : "Open a folder to use it"}
          </button>
        </div>
      </div>
    </div>
  );
}
