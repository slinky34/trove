import { Bookmark, BookmarkCheck, Check, Plus, Sparkles, Star, X } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { ApiError, api, type Facets, type Library, type Shelf, type ShelfRules } from "../lib/api";

export const STATUS_LABEL: Record<string, string> = {
  unread: "Not started",
  want_to_read: "Want to read",
  reading: "Reading",
  finished: "Finished",
  abandoned: "Abandoned",
};

/** 0.5-step star rating. Click the current value again to clear it. */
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
  const shown = hover ?? value ?? 0;
  return (
    <div className="stars" onMouseLeave={() => setHover(null)} role={onChange ? "slider" : undefined} aria-valuenow={value ?? 0}>
      {[1, 2, 3, 4, 5].map((n) => {
        const fill = shown >= n ? 1 : shown >= n - 0.5 ? 0.5 : 0;
        return (
          <span key={n} className="star" style={{ width: size, height: size }}>
            <Star size={size} className="star-bg" />
            <span className="star-fill" style={{ width: `${fill * 100}%` }}>
              <Star size={size} fill="currentColor" />
            </span>
            {onChange && (
              <>
                <button
                  className="star-hit left"
                  onMouseEnter={() => setHover(n - 0.5)}
                  onClick={() => onChange(value === n - 0.5 ? null : n - 0.5)}
                  aria-label={`${n - 0.5} stars`}
                />
                <button
                  className="star-hit right"
                  onMouseEnter={() => setHover(n)}
                  onClick={() => onChange(value === n ? null : n)}
                  aria-label={`${n} stars`}
                />
              </>
            )}
          </span>
        );
      })}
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
