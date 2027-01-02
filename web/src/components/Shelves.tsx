import {
  Bookmark, BookmarkCheck, BookOpen, Check, ChevronDown, CircleCheck, CircleDashed, CirclePause, CircleX, FastForward, Plus, RotateCcw,
  Sparkles, Star, X, type LucideIcon,
} from "lucide-react";
import { type FormEvent, type PointerEvent, useEffect, useRef, useState } from "react";

import { ApiError, api, asDate, type Facets, type Library, type MediaType, type Progress, type Shelf, type ShelfRules } from "../lib/api";

export const STATUS_LABEL: Record<string, string> = {
  unread: "Unread",
  want_to_read: "Want to read",
  reading: "Currently reading",
  rereading: "Rereading",
  on_hold: "On hold",
  finished: "Finished",
  skimmed: "Skimmed",
  abandoned: "Abandoned",
};

/** Finished, or as good as. */
export const isDone = (status?: string | null) => status === "finished" || status === "skimmed";

const STATUS_GROUPS: [string, string[]][] = [
  ["Not started", ["unread", "want_to_read"]],
  ["In progress", ["reading", "rereading", "on_hold"]],
  ["Done", ["finished", "skimmed", "abandoned"]],
];
const STATUS_ICON: Record<string, LucideIcon> = {
  unread: CircleDashed, want_to_read: Bookmark, reading: BookOpen, rereading: RotateCcw,
  on_hold: CirclePause, finished: CircleCheck, skimmed: FastForward, abandoned: CircleX,
};
/** Only books and audiobooks have these: a chapter or an episode is just read or not. */
const BOOKS_ONLY = ["rereading", "on_hold", "skimmed"];

export function statusLabel(status: string, media?: MediaType) {
  const label = STATUS_LABEL[status] ?? status;
  if (media !== "audiobook" && media !== "podcast") return label;
  return { unread: "Not started", want_to_read: "Want to listen", reading: "Currently listening", rereading: "Listening again" }[status] ?? label;
}

/** Your status for one title: what it is now, and the others to pick from. */
export function StatusMenu({ status, media, onPick }: { status: string; media: MediaType; onPick: (status: string) => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const key = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  // Kept on the screen: on a phone the button can be at the right edge, or low down.
  const place = (menu: HTMLDivElement | null) => {
    if (!menu) return;
    const box = menu.getBoundingClientRect();
    if (box.right > document.documentElement.clientWidth - 8) menu.style.left = `${document.documentElement.clientWidth - 8 - box.right}px`;
    menu.scrollIntoView({ block: "nearest" });
  };
  const Now = STATUS_ICON[status] ?? CircleDashed;
  const books = media === "book" || media === "audiobook";
  return (
    <div className="popover-anchor" ref={ref}>
      <button onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open} title="Your status">
        <Now size={16} /> {statusLabel(status, media)} <ChevronDown size={14} />
      </button>
      {open && (
        <div className="popover status-menu" role="menu" ref={place}>
          {STATUS_GROUPS.map(([name, all]) => (
            <div key={name} role="group" aria-label={name}>
              <div className="muted small status-group">{name}</div>
              {all.filter((s) => books || !BOOKS_ONLY.includes(s)).map((s) => {
                const Icon = STATUS_ICON[s];
                return (
                  <button key={s} className="popover-item" role="menuitemradio" aria-checked={s === status}
                    onClick={() => { setOpen(false); onPick(s); }}>
                    <Icon size={16} />
                    <span style={{ flex: 1, textAlign: "left" }}>{statusLabel(s, media)}</span>
                    {s === status && <Check size={16} color="var(--accent)" />}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** "Finished Sep 7, 2026 · started Aug 30, 2026", or as much of it as there is. */
export function ReadingDates({ progress }: { progress?: Progress | null }) {
  if (!progress) return null;
  const { status } = progress;
  const day = (d: string) => asDate(d).toLocaleDateString(undefined, { dateStyle: "medium" });
  const parts: string[] = [];
  if (isDone(status)) parts.push(`${STATUS_LABEL[status]}${progress.finished_at ? ` ${day(progress.finished_at)}` : ""}`);
  if (progress.started_at && status !== "unread" && status !== "want_to_read")
    parts.push(`${parts.length ? "started" : "Started"} ${day(progress.started_at)}`);
  if (status === "rereading" && progress.finished_at) parts.push(`last finished ${day(progress.finished_at)}`);
  return parts.length ? <div className="muted small">{parts.join(" · ")}</div> : null;
}

/** Quarter-star rating: click, drag along it, or use the arrow keys. Click the same value again to clear it. */
export function StarRating({
  value,
  onChange,
  size = 20,
}: {
  value: number | null;
  onChange?: (v: number | null) => void;
  size?: number;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const before = useRef<number | null>(null);
  const shown = hover ?? value ?? 0;
  const at = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    return Math.min(5, Math.max(0.25, Math.ceil(((e.clientX - box.left) / box.width) * 20) / 4));
  };
  const stars = [1, 2, 3, 4, 5].map((n) => (
    <span key={n} className="star" style={{ width: size, height: size }}>
      <Star size={size} className="star-bg" />
      <span className="star-fill" style={{ width: `${Math.min(1, Math.max(0, shown - n + 1)) * 100}%` }}>
        <Star size={size} fill="currentColor" />
      </span>
    </span>
  ));
  if (!onChange) return <div className="stars" role="img" aria-label={`${value ?? 0} of 5 stars`}>{stars}</div>;
  return (
    <div
      className="stars settable"
      role="slider"
      tabIndex={0}
      aria-label="Your rating"
      aria-valuemin={0}
      aria-valuemax={5}
      aria-valuenow={value ?? 0}
      aria-valuetext={value ? `${value} of 5 stars` : "Not rated"}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        before.current = value;
        setHover(at(e));
      }}
      onPointerMove={(e) => setHover(at(e))}
      onPointerLeave={() => setHover(null)}
      onPointerCancel={() => setHover(null)}
      onPointerUp={(e) => {
        const v = at(e);
        setHover(null);
        onChange(v === before.current ? null : v);
      }}
      onKeyDown={(e) => {
        const step = { ArrowRight: 0.25, ArrowUp: 0.25, ArrowLeft: -0.25, ArrowDown: -0.25 }[e.key];
        if (step === undefined) return;
        e.preventDefault();
        onChange(Math.min(5, Math.max(0, (value ?? 0) + step)) || null);
      }}
    >
      {stars}
    </div>
  );
}

/** "Add to shelf" popover listing the user's manual shelves with check marks. */
export function ShelfMenu({ itemIds, onDone }: { itemIds: number[]; onDone?: (msg: string) => void }) {
  const [open, setOpen] = useState(false);
  const [shelves, setShelves] = useState<Shelf[]>([]);
  const [member, setMember] = useState<Set<number>>(new Set());
  const [creating, setCreating] = useState("");
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    api.shelves().then((s) => setShelves(s.filter((x) => x.mine && !x.smart))).catch(() => undefined);
    if (itemIds.length === 1) api.itemShelves(itemIds[0]).then((ids) => setMember(new Set(ids))).catch(() => undefined);
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open, itemIds]);

  async function toggle(s: Shelf) {
    if (member.has(s.id)) {
      await api.removeFromShelf(s.id, itemIds);
      setMember((m) => new Set([...m].filter((x) => x !== s.id)));
      onDone?.(`Removed from ${s.name}`);
    } else {
      await api.addToShelf(s.id, itemIds);
      setMember((m) => new Set([...m, s.id]));
      onDone?.(`Added to ${s.name}`);
    }
    window.dispatchEvent(new Event("trove:shelves-changed"));
  }

  async function create(e: FormEvent) {
    e.preventDefault();
    if (!creating.trim()) return;
    const s = await api.createShelf({ name: creating.trim() });
    await api.addToShelf(s.id, itemIds);
    setCreating("");
    setShelves((x) => [...x, s]);
    setMember((m) => new Set([...m, s.id]));
    onDone?.(`Added to ${s.name}`);
    window.dispatchEvent(new Event("trove:shelves-changed"));
  }

  return (
    <div className="popover-anchor" ref={ref}>
      <button onClick={() => setOpen((o) => !o)}>
        <Bookmark size={16} /> Shelves
      </button>
      {open && (
        <div className="popover">
          {shelves.length === 0 && <div className="muted small" style={{ padding: "6px 10px" }}>No shelves yet.</div>}
          {shelves.map((s) => (
            <button key={s.id} className="popover-item" onClick={() => void toggle(s)}>
              {member.has(s.id) ? <BookmarkCheck size={16} color="var(--accent)" /> : <Bookmark size={16} />}
              <span style={{ flex: 1, textAlign: "left" }}>{s.name}</span>
              <span className="muted small">{s.count}</span>
            </button>
          ))}
          <form onSubmit={create} className="row" style={{ padding: 6, gap: 6, flexWrap: "nowrap" }}>
            <input value={creating} onChange={(e) => setCreating(e.target.value)} placeholder="New shelf…" style={{ flex: 1, minWidth: 0 }} />
            <button className="icon" disabled={!creating.trim()}><Plus size={16} /></button>
          </form>
        </div>
      )}
    </div>
  );
}

/** Create or edit a shelf. A smart shelf is a saved filter. */
export function ShelfDialog({
  shelf,
  isAdmin,
  onClose,
  onSaved,
}: {
  shelf?: Shelf;
  isAdmin: boolean;
  onClose: () => void;
  onSaved: (s: Shelf) => void;
}) {
  const [name, setName] = useState(shelf?.name ?? "");
  const [description, setDescription] = useState(shelf?.description ?? "");
  const [smart, setSmart] = useState(shelf?.smart ?? false);
  const [shared, setShared] = useState(shelf?.shared ?? false);
  const [rules, setRules] = useState<ShelfRules>(shelf?.rules ?? { sort: "added" });
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cbl, setCbl] = useState<Awaited<ReturnType<typeof api.importCbl>> | null>(null);

  async function importCbl(file: File | undefined) {
    if (!file) return;
    setError(null);
    try {
      const r = await api.importCbl(file);
      window.dispatchEvent(new Event("trove:shelves-changed"));
      setCbl(r);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't import that reading list");
    }
  }

  useEffect(() => {
    api.libraries().then(setLibraries).catch(() => undefined);
    api.facets().then(setFacets).catch(() => undefined);
  }, []);

  const toggleIn = <K extends keyof ShelfRules>(key: K, value: string | number) =>
    setRules((r) => {
      const cur = ((r[key] as unknown as (string | number)[]) ?? []).slice();
      const i = cur.indexOf(value);
      if (i >= 0) cur.splice(i, 1);
      else cur.push(value);
      return { ...r, [key]: cur.length ? cur : undefined };
    });
  const has = (key: keyof ShelfRules, value: string | number) =>
    ((rules[key] as unknown as (string | number)[]) ?? []).includes(value);

  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      const body = { name, description: description || null, rules: smart ? rules : null, shared };
      const s = shelf ? await api.updateShelf(shelf.id, body) : await api.createShelf(body);
      window.dispatchEvent(new Event("trove:shelves-changed"));
      onSaved(s);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save");
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal" style={{ width: "min(720px, 100%)" }} onClick={(e) => e.stopPropagation()} onSubmit={save}>
        <h3>{shelf ? "Edit shelf" : "New shelf"}</h3>
        <div className="edit-grid" style={{ gridTemplateColumns: "1fr" }}>
          <label>Name<input value={name} onChange={(e) => setName(e.target.value)} required autoFocus /></label>
          <label>Description<input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Optional" /></label>
        </div>
        {!shelf && (
          <div className="segmented">
            <button type="button" className={!smart ? "active" : ""} onClick={() => setSmart(false)}>
              <Bookmark size={15} /> Manual: add books yourself
            </button>
            <button type="button" className={smart ? "active" : ""} onClick={() => setSmart(true)}>
              <Sparkles size={15} /> Smart: fills itself from rules
            </button>
          </div>
        )}
        {!shelf && !smart && (
          <div className="small muted" style={{ margin: "8px 0" }}>
            Or import a comic reading list:{" "}
            <label className="button" style={{ display: "inline-flex" }}>
              Choose .cbl file
              <input type="file" accept=".cbl,.xml" hidden onChange={(e) => void importCbl(e.target.files?.[0])} />
            </label>
          </div>
        )}
        {cbl && (
          <div className="notice">
            <strong>{cbl.name}</strong>: found {cbl.matched} of {cbl.total} issues in your libraries.
            {cbl.missing.length > 0 && (
              <details style={{ marginTop: 6 }}>
                <summary>{cbl.missing.length} missing</summary>
                <ul className="small">
                  {cbl.missing.slice(0, 100).map((m, i) => <li key={i}>{m.series} #{m.number}{m.year ? ` (${m.year})` : ""}</li>)}
                </ul>
              </details>
            )}
            <div style={{ marginTop: 8 }}>
              <button type="button" className="primary" onClick={() => void api.shelves().then((all) => {
                const made = all.find((x) => x.id === cbl.shelf_id);
                if (made) onSaved(made);
                else onClose();
              })}>Open the reading list</button>
            </div>
          </div>
        )}
        {smart && (
          <div className="rules">
            <RuleRow label="Type">
              {(["book", "audiobook", "comic", "podcast"] as const).map((t) => (
                <Chip key={t} on={has("media_types", t)} onClick={() => toggleIn("media_types", t)}>{t}</Chip>
              ))}
            </RuleRow>
            {libraries.length > 1 && (
              <RuleRow label="Libraries">
                {libraries.map((l) => (
                  <Chip key={l.id} on={has("library_ids", l.id)} onClick={() => toggleIn("library_ids", l.id)}>{l.name}</Chip>
                ))}
              </RuleRow>
            )}
            <RuleRow label="My status">
              {Object.entries(STATUS_LABEL).map(([k, v]) => (
                <Chip key={k} on={has("statuses", k)} onClick={() => toggleIn("statuses", k)}>{v}</Chip>
              ))}
            </RuleRow>
            {facets && facets.tags.length > 0 && (
              <RuleRow label="Genres">
                {facets.tags.slice(0, 40).map((t) => (
                  <Chip key={t} on={has("tags", t)} onClick={() => toggleIn("tags", t)}>{t}</Chip>
                ))}
              </RuleRow>
            )}
            {facets && facets.formats.length > 1 && (
              <RuleRow label="Formats">
                {facets.formats.map((f) => (
                  <Chip key={f} on={has("formats", f)} onClick={() => toggleIn("formats", f)}>{f.toUpperCase()}</Chip>
                ))}
              </RuleRow>
            )}
            <div className="edit-grid">
              <label>Author contains<input value={(rules.authors ?? []).join(", ")} onChange={(e) => setRules((r) => ({ ...r, authors: e.target.value ? e.target.value.split(",").map((x) => x.trim()).filter(Boolean) : undefined }))} /></label>
              <label>Title/author/series contains<input value={rules.q ?? ""} onChange={(e) => setRules((r) => ({ ...r, q: e.target.value || undefined }))} /></label>
              <label>
                Added within
                <select value={rules.added_within_days ?? ""} onChange={(e) => setRules((r) => ({ ...r, added_within_days: e.target.value ? Number(e.target.value) : undefined }))}>
                  <option value="">Any time</option>
                  <option value="7">Last 7 days</option>
                  <option value="30">Last 30 days</option>
                  <option value="90">Last 3 months</option>
                  <option value="365">Last year</option>
                </select>
              </label>
              <label>
                My rating at least
                <select value={rules.min_rating ?? ""} onChange={(e) => setRules((r) => ({ ...r, min_rating: e.target.value ? Number(e.target.value) : undefined }))}>
                  <option value="">Any</option>
                  {[1, 2, 3, 3.5, 4, 4.5, 5].map((n) => <option key={n} value={n}>{n} ★</option>)}
                </select>
              </label>
              <label>Published from<input inputMode="numeric" value={rules.year_from ?? ""} onChange={(e) => setRules((r) => ({ ...r, year_from: e.target.value ? Number(e.target.value) : undefined }))} placeholder="year" /></label>
              <label>Published to<input inputMode="numeric" value={rules.year_to ?? ""} onChange={(e) => setRules((r) => ({ ...r, year_to: e.target.value ? Number(e.target.value) : undefined }))} placeholder="year" /></label>
              <label>
                Sort by
                <select value={rules.sort ?? "added"} onChange={(e) => setRules((r) => ({ ...r, sort: e.target.value as ShelfRules["sort"] }))}>
                  <option value="added">Recently added</option>
                  <option value="title">Title</option>
                  <option value="published">Publication date</option>
                </select>
              </label>
            </div>
          </div>
        )}
        {isAdmin && (
          <label className="row small">
            <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} />
            Share with everyone on this server (read-only for them)
          </label>
        )}
        {error && <div className="error">{error}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary">{shelf ? "Save" : "Create shelf"}</button>
        </div>
      </form>
    </div>
  );
}

function RuleRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="rule-row">
      <div className="rule-label">{label}</div>
      <div className="row" style={{ gap: 6 }}>{children}</div>
    </div>
  );
}

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button type="button" className={`chip toggle${on ? " on" : ""}`} onClick={onClick}>
      {on && <Check size={12} />} {children}
    </button>
  );
}

export function CloseX({ onClick }: { onClick: () => void }) {
  return <button className="icon ghost" onClick={onClick}><X size={18} /></button>;
}
