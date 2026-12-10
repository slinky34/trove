/** Shelves, Want to read, and author pages. */
import { ArrowDownUp, Bookmark, ChevronLeft, ChevronRight, Pencil, RefreshCw, Sparkles, Trash2, UserRound } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import ItemCard from "../components/ItemCard";
import { ShelfDialog } from "../components/Shelves";
import {
  ApiError,
  api,
  type AuthorCard,
  type AuthorDetail,
  authorImageUrl,
  type Item,
  seriesCoverUrl,
  type SeriesCard,
  type Shelf,
  type User,
} from "../lib/api";
import GenCover from "../components/GenCover";

export function ShelfPage({ user }: { user: User }) {
  const { shelfId } = useParams();
  const id = Number(shelfId);
  const navigate = useNavigate();
  const [shelf, setShelf] = useState<Shelf | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reorder, setReorder] = useState(false);
  const [dragFrom, setDragFrom] = useState<number | null>(null);

  function move(from: number, to: number) {
    if (to < 0 || to >= items.length || from === to) return;
    const next = [...items];
    const [x] = next.splice(from, 1);
    next.splice(to, 0, x);
    setItems(next);
    void api.reorderShelf(id, next.map((i) => i.id)).catch(() => void load());
  }

  const load = () =>
    api
      .shelfItems(id, 0, 300)
      .then((r) => {
        setShelf(r.shelf);
        setItems(r.items);
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "Couldn't load the shelf"));
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  if (error) return <div className="error">{error}</div>;
  if (!shelf) return <p className="muted">Loading…</p>;
  return (
    <>
      <div className="page-head">
        <div style={{ flex: 1 }}>
          <div className="small muted row" style={{ gap: 6 }}>
            {shelf.smart ? <Sparkles size={14} /> : <Bookmark size={14} />} {shelf.smart ? "Smart shelf" : "Shelf"}
            {shelf.shared && " · shared"}
          </div>
          <h2>{shelf.name}</h2>
          {shelf.description && <div className="sub">{shelf.description}</div>}
          <div className="sub small">{shelf.count} {shelf.count === 1 ? "item" : "items"}</div>
        </div>
        {shelf.mine && (
          <>
            {!shelf.smart && items.length > 1 && (
              <button className={reorder ? "primary" : ""} onClick={() => setReorder((v) => !v)}>
                <ArrowDownUp size={16} /> {reorder ? "Done" : "Reorder"}
              </button>
            )}
            <button onClick={() => setEditing(true)}><Pencil size={16} /> Edit</button>
            <button
              className="danger"
              onClick={async () => {
                if (!confirm(`Delete the shelf “${shelf.name}”? The books stay in your library.`)) return;
                await api.deleteShelf(shelf.id);
                window.dispatchEvent(new Event("trove:shelves-changed"));
                navigate("/");
              }}
            >
              <Trash2 size={16} /> Delete
            </button>
          </>
        )}
      </div>
      {items.length === 0 && (
        <div className="shelf-empty muted">
          {shelf.smart ? "Nothing matches this shelf's rules yet." : "Empty. Use the Shelves button on any book to add it here."}
        </div>
      )}
      <div className="grid">
        {items.map((i, n) => (
          <div
            key={i.id}
            style={{ position: "relative", opacity: dragFrom === n ? 0.4 : 1 }}
            draggable={reorder}
            onDragStart={() => setDragFrom(n)}
            onDragEnd={() => setDragFrom(null)}
            onDragOver={(e) => reorder && e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (dragFrom !== null) move(dragFrom, n);
              setDragFrom(null);
            }}
          >
            <ItemCard item={i} />
            {reorder && (
              <div className="reorder-bar">
                <button className="icon" title="Move earlier" disabled={n === 0} onClick={() => move(n, n - 1)}><ChevronLeft size={16} /></button>
                <span className="small">{n + 1}</span>
                <button className="icon" title="Move later" disabled={n === items.length - 1} onClick={() => move(n, n + 1)}><ChevronRight size={16} /></button>
              </div>
            )}
            {!shelf.smart && shelf.mine && (
              <button
                className="icon card-remove"
                title="Remove from shelf"
                onClick={async () => {
                  await api.removeFromShelf(shelf.id, [i.id]);
                  window.dispatchEvent(new Event("trove:shelves-changed"));
                  void load();
                }}
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>
        ))}
      </div>
      {editing && (
        <ShelfDialog
          shelf={shelf}
          isAdmin={user.is_admin}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            void load();
          }}
        />
      )}
    </>
  );
}

export function WantToReadPage() {
  const [items, setItems] = useState<Item[] | null>(null);
  useEffect(() => {
    api.wantToRead().then(setItems).catch(() => setItems([]));
  }, []);
  return (
    <>
      <div className="page-head">
        <div>
          <h2>Want to read</h2>
          <div className="sub">Everything you've marked to read next.</div>
        </div>
      </div>
      {items?.length === 0 && <div className="shelf-empty muted">Nothing yet. Set a book's status to “Want to read” to add it.</div>}
      <div className="grid">{items?.map((i) => <ItemCard key={i.id} item={i} />)}</div>
    </>
  );
}

export function AuthorsPage({ user }: { user: User }) {
  const PAGE = 300;
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [rows, setRows] = useState<AuthorCard[]>([]);
  const [total, setTotal] = useState(0);
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => {
      api.authors({ q: q || undefined, role: role || undefined, limit: PAGE }).then((r) => {
        setRows(r.items);
        setTotal(r.total);
      }).catch(() => setRows([]));
    }, q ? 200 : 0);
    return () => clearTimeout(t);
  }, [q, role]);

  const more = () =>
    api.authors({ q: q || undefined, role: role || undefined, limit: PAGE, offset: rows.length })
      .then((r) => setRows((prev) => [...prev, ...r.items])).catch(() => undefined);

  const toggle = (id: number) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  async function lookup(body: { author_ids?: number[]; missing?: boolean }) {
    setNote(null);
    try {
      const r = await api.lookupAuthors(body);
      setNote(`Looking up ${r.queued} ${r.queued === 1 ? "person" : "people"} in the background (see Activity). Photos and bios appear as they're found.`);
      setSelecting(false);
      setPicked(new Set());
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Couldn't start the lookup");
    }
  }

  return (
    <>
      <div className="page-head">
        <h2 style={{ flex: 1 }}>Authors</h2>
        <input placeholder="Search people…" value={q} onChange={(e) => setQ(e.target.value)} style={{ minWidth: 220 }} />
        <select value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="">Everyone</option>
          <option value="author">Authors</option>
          <option value="narrator">Narrators</option>
          <option value="writer">Comic writers</option>
          <option value="artist">Artists</option>
        </select>
        {user.is_admin && (
          <button className={selecting ? "primary" : ""} onClick={() => { setSelecting((v) => !v); setPicked(new Set()); }}>
            {selecting ? "Done" : "Select"}
          </button>
        )}
      </div>
      {selecting && (
        <div className="panel row small select-bar">
          <strong>{picked.size} selected</strong>
          <button onClick={() => setPicked(new Set(rows.map((a) => a.id)))}>Select all shown ({rows.length})</button>
          {picked.size > 0 && <button onClick={() => setPicked(new Set())}>Clear</button>}
          <span style={{ flex: 1 }} />
          <button onClick={() => void lookup({ missing: true })} title="Everyone without a photo or a biography">
            <RefreshCw size={14} /> Look up everyone missing a photo or bio
          </button>
          <button className="primary" disabled={picked.size === 0} onClick={() => void lookup({ author_ids: [...picked] })}>
            <RefreshCw size={14} /> Look up {picked.size || ""} selected
          </button>
        </div>
      )}
      {note && <div className="notice">{note}</div>}
      <div className="muted small" style={{ marginBottom: 14 }}>{total} people</div>
      <div className="grid" style={{ ["--card-w" as string]: "140px" }}>
        {rows.map((a) => {
          const body = (
            <>
              <div className="author-avatar">
                {a.has_image ? <img src={authorImageUrl(a.id, a.image_v)} alt="" loading="lazy" /> : <span>{initials(a.name)}</span>}
                {selecting && <span className={`pick${picked.has(a.id) ? " on" : ""}`} aria-hidden>{picked.has(a.id) ? "✓" : ""}</span>}
              </div>
              <div className="title" style={{ textAlign: "center" }}>{a.name}</div>
              <div className="byline" style={{ textAlign: "center" }}>{a.count} {a.count === 1 ? "title" : "titles"}</div>
            </>
          );
          return selecting ? (
            <button key={a.id} type="button" className={`card author-card selectable${picked.has(a.id) ? " picked" : ""}`}
              aria-pressed={picked.has(a.id)} onClick={() => toggle(a.id)}>{body}</button>
          ) : (
            <Link key={a.id} to={`/author/${a.id}`} className="card author-card">{body}</Link>
          );
        })}
      </div>
      {rows.length < total && (
        <div style={{ textAlign: "center", margin: "20px 0" }}>
          <button onClick={() => void more()}>Show more ({total - rows.length} left)</button>
        </div>
      )}
    </>
  );
}

function initials(name: string): string {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]?.toUpperCase()).join("");
}

export function AuthorPage({ user }: { user: User }) {
  const { authorId } = useParams();
  const id = Number(authorId);
  const [a, setA] = useState<AuthorDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [bio, setBio] = useState(false);
  useEffect(() => {
    api.author(id).then(setA).catch(() => setNote("Author not found"));
  }, [id]);
  if (!a) return <p className="muted">{note ?? "Loading…"}</p>;
  return (
    <>
      <div className="detail-hero">
        <div className="author-avatar big">
          {a.has_image ? <img src={authorImageUrl(a.id, a.image_v)} alt="" /> : <span>{initials(a.name)}</span>}
        </div>
        <div className="detail-info">
          <div className="small muted row" style={{ gap: 6 }}><UserRound size={14} /> {a.roles.join(" · ")}</div>
          <h2>{a.name}</h2>
          <div className="muted">{a.items.length} {a.items.length === 1 ? "title" : "titles"} in your library</div>
          {a.biography && (
            <p className={`detail-desc${bio ? "" : " clamp3"}`} onClick={() => setBio((b) => !b)}>{a.biography}</p>
          )}
          <div className="actions">
            <button
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  setA(await api.fetchAuthor(a.id));
                  setNote("Photo and biography updated.");
                } catch (err) {
                  setNote(err instanceof ApiError ? err.message : "Lookup failed");
                } finally {
                  setBusy(false);
                }
              }}
            >
              <RefreshCw size={16} /> {busy ? "Looking up…" : "Get bio & photo"}
            </button>
            {user.is_admin && (
              <button
                onClick={async () => {
                  const name = prompt("Rename (renaming to an existing person merges them)", a.name);
                  if (name && name !== a.name) setA(await api.updateAuthor(a.id, { name }));
                }}
              >
                <Pencil size={16} /> Rename / merge
              </button>
            )}
          </div>
        </div>
      </div>
      {note && <div className="notice">{note}</div>}
      <AuthorWorks a={a} />
    </>
  );
}

const ROLE_TITLE: Record<string, string> = {
  Author: "Books", Writer: "Written", Artist: "Art", Narrator: "Narrated", Translator: "Translated", Illustrator: "Illustrated",
};

/** An author's titles by what they did (wrote, narrated…), series first as one card each. */
function AuthorWorks({ a }: { a: AuthorDetail }) {
  const byId = new Map(a.items.map((i) => [i.id, i]));
  const groups = Object.entries(a.by_role ?? { Author: a.items.map((i) => i.id) });
  return (
    <>
      {groups.map(([role, ids]) => {
        const items = ids.map((id) => byId.get(id)).filter((i): i is Item => Boolean(i));
        const series = new Map<number, Item[]>();
        const single: Item[] = [];
        for (const it of items) {
          if (it.series_id) series.set(it.series_id, [...(series.get(it.series_id) ?? []), it]);
          else single.push(it);
        }
        return (
          <section key={role} className="widget">
            <div className="widget-head"><h3>{groups.length > 1 ? ROLE_TITLE[role] ?? role : "Titles"}</h3><span className="muted small">{items.length}</span></div>
            {series.size > 0 && (
              <div className="grid series-strip">
                {[...series.entries()].map(([sid, list]) => (
                  <Link key={sid} to={`/series/${sid}`} className="card series-card">
                    <div className="cover-wrap"><img className="cover" src={seriesCoverUrl(sid)} alt="" loading="lazy" /></div>
                    <div className="title">{list[0].series_name}</div>
                    <div className="byline">{list.length} in your library</div>
                  </Link>
                ))}
              </div>
            )}
            {single.length > 0 && <div className="grid">{single.map((i) => <ItemCard key={i.id} item={i} />)}</div>}
          </section>
        );
      })}
    </>
  );
}

/** Every series across your libraries (Audiobookshelf's Series tab). */
export function SeriesBrowsePage() {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<SeriesCard[] | null>(null);
  const [total, setTotal] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => {
      api.seriesList({ q: q || undefined, limit: 300 })
        .then((p) => { setRows(p.items); setTotal(p.total ?? p.items.length); })
        .catch(() => setRows([]));
    }, q ? 200 : 0);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <>
      <div className="page-head">
        <h2 style={{ flex: 1 }}>Series</h2>
        <input placeholder="Search series…" value={q} onChange={(e) => setQ(e.target.value)} style={{ minWidth: 220 }} />
      </div>
      <div className="muted small" style={{ marginBottom: 14 }}>{total} series</div>
      <div className="grid">
        {(rows ?? []).map((s) => (
          <Link key={s.id} to={`/series/${s.id}`} className="card series-card">
            <div className="cover-wrap">
              {s.has_cover ? <img className="cover" src={seriesCoverUrl(s.id)} alt="" loading="lazy" /> : <GenCover title={s.name} />}
              {s.unread_count > 0 && <span className="unread-badge">{s.unread_count}</span>}
            </div>
            <div className="title">{s.name}</div>
            <div className="byline">{s.item_count} {s.item_count === 1 ? "item" : "items"}</div>
          </Link>
        ))}
      </div>
    </>
  );
}
