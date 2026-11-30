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
  type Shelf,
  type User,
} from "../lib/api";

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

export function AuthorsPage() {
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [rows, setRows] = useState<AuthorCard[]>([]);
  const [total, setTotal] = useState(0);
  useEffect(() => {
    const t = setTimeout(() => {
      api.authors({ q: q || undefined, role: role || undefined, limit: 300 }).then((r) => {
        setRows(r.items);
        setTotal(r.total);
      }).catch(() => setRows([]));
    }, q ? 200 : 0);
    return () => clearTimeout(t);
  }, [q, role]);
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
      </div>
      <div className="muted small" style={{ marginBottom: 14 }}>{total} people</div>
      <div className="grid" style={{ ["--card-w" as string]: "140px" }}>
        {rows.map((a) => (
          <Link key={a.id} to={`/author/${a.id}`} className="card author-card">
            <div className="author-avatar">
              {a.has_image ? <img src={authorImageUrl(a.id)} alt="" loading="lazy" /> : <span>{initials(a.name)}</span>}
            </div>
            <div className="title" style={{ textAlign: "center" }}>{a.name}</div>
            <div className="byline" style={{ textAlign: "center" }}>{a.count} {a.count === 1 ? "title" : "titles"}</div>
          </Link>
        ))}
      </div>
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
          {a.has_image ? <img src={authorImageUrl(a.id)} alt="" /> : <span>{initials(a.name)}</span>}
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
                  setNote("Updated from Open Library.");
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
      <div className="grid">{a.items.map((i) => <ItemCard key={i.id} item={i} />)}</div>
    </>
  );
}
