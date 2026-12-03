/**
 * Home: a dashboard of shelves the user arranges themselves.
 *
 * The layout is per user and lives on the server (/me/preferences), so it
 * follows them between browsers. A widget is a small config object; each kind
 * knows how to fetch its own rows.
 */
import { ArrowDown, ArrowUp, Check, ChevronLeft, ChevronRight, SlidersHorizontal, X } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import ItemCard from "../components/ItemCard";
import {
  api,
  formatDuration,
  hitCover,
  type Item,
  type Library,
  type MediaRequest,
  type MediaType,
  seriesCoverUrl,
  type SeriesCard,
  type Shelf as ShelfInfo,
  type Stats,
  type User,
} from "../lib/api";

type WidgetType = "stats" | "continue" | "new_chapters" | "recent" | "library" | "requests" | "series" | "shelf";

interface Widget {
  id: string;
  type: WidgetType;
  title?: string;
  media_type?: MediaType;
  library_id?: number;
  shelf_id?: number;
  shelf_name?: string;
}

const TYPE_LABEL: Record<WidgetType, string> = {
  stats: "Stats",
  continue: "Continue",
  new_chapters: "New chapters (comics)",
  recent: "Recently added",
  library: "Library shelf (A–Z)",
  requests: "My requests",
  series: "Recently updated series (comics)",
  shelf: "A shelf or smart shelf",
};

const MEDIA_LABEL: Record<MediaType, string> = {
  book: "reading",
  audiobook: "listening",
  comic: "comics",
  podcast: "podcasts",
};

function uid() {
  return Math.random().toString(36).slice(2, 10);
}

function defaultLayout(libraries: Library[]): Widget[] {
  const types = new Set(libraries.map((l) => l.media_type));
  const out: Widget[] = [{ id: uid(), type: "stats" }];
  (["book", "audiobook", "comic", "podcast"] as MediaType[])
    .filter((t) => types.has(t))
    .forEach((t) => out.push({ id: uid(), type: "continue", media_type: t }));
  if (types.has("comic")) out.push({ id: uid(), type: "new_chapters" });
  libraries.forEach((l) =>
    out.push({ id: uid(), type: l.media_type === "comic" ? "series" : "recent", library_id: l.id }),
  );
  out.push({ id: uid(), type: "requests" });
  return out;
}

function titleOf(w: Widget, libraries: Library[]): string {
  if (w.title) return w.title;
  const lib = libraries.find((l) => l.id === w.library_id);
  switch (w.type) {
    case "continue":
      return w.media_type ? `Continue ${MEDIA_LABEL[w.media_type]}` : "Continue";
    case "recent":
      return lib ? `Recently added · ${lib.name}` : "Recently added";
    case "library":
      return lib?.name ?? "Library";
    case "series":
      return lib ? `Recently updated · ${lib.name}` : "Recently updated series";
    case "new_chapters":
      return lib ? `New chapters · ${lib.name}` : "New chapters";
    case "shelf":
      return w.shelf_name ?? "Shelf";
    default:
      return TYPE_LABEL[w.type];
  }
}

function greeting(): string {
  const h = new Date().getHours();
  return h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

/** A horizontally scrolling row with arrow buttons (BookOrbit-style). */
function ShelfRow({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const scroll = (dir: number) => ref.current?.scrollBy({ left: dir * (ref.current.clientWidth * 0.85), behavior: "smooth" });
  return (
    <div className="shelf-wrap">
      <button className="shelf-arrow left" onClick={() => scroll(-1)} aria-label="Scroll left"><ChevronLeft size={20} /></button>
      <div className="shelf" ref={ref}>{children}</div>
      <button className="shelf-arrow right" onClick={() => scroll(1)} aria-label="Scroll right"><ChevronRight size={20} /></button>
    </div>
  );
}

export default function Dashboard({ libraries, user }: { libraries: Library[]; user: User }) {
  const [layout, setLayout] = useState<Widget[] | null>(null);
  const [editing, setEditing] = useState(false);
  // Continue shelves that came back empty. Outside of Customize they fold away,
  // and if every one is empty a single slim line stands in for them.
  const [emptyIds, setEmptyIds] = useState<Set<string>>(new Set());
  const markEmpty = (id: string, empty: boolean) =>
    setEmptyIds((prev) => {
      if (prev.has(id) === empty) return prev;
      const next = new Set(prev);
      if (empty) next.add(id);
      else next.delete(id);
      return next;
    });

  useEffect(() => {
    api
      .preferences()
      .then((prefs) => {
        const saved = prefs.dashboard as Widget[] | undefined;
        if (!(Array.isArray(saved) && saved.length)) {
          setLayout(defaultLayout(libraries));
          return;
        }
        // 0.14.0 added "New chapters": put it in existing layouts once (after
        // the Continue shelves); removing it in Customize keeps it removed.
        if (!prefs.dashboard_new_chapters && libraries.some((l) => l.media_type === "comic")
            && !saved.some((w) => w.type === "new_chapters")) {
          const next = [...saved];
          const lastContinue = next.map((w) => w.type).lastIndexOf("continue");
          next.splice(lastContinue + 1, 0, { id: uid(), type: "new_chapters" });
          setLayout(next);
          void api.savePreferences({ ...prefs, dashboard: next, dashboard_new_chapters: true }).catch(() => undefined);
          return;
        }
        setLayout(saved);
      })
      .catch(() => setLayout(defaultLayout(libraries)));
    // Only on mount: the default is a starting point, not kept in sync.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function persist(next: Widget[]) {
    setLayout(next);
    const prefs = await api.preferences().catch(() => ({}));
    await api.savePreferences({ ...prefs, dashboard: next }).catch(() => undefined);
  }

  if (!layout) return <p className="muted">Loading…</p>;

  function move(index: number, delta: number) {
    const next = [...layout!];
    const [w] = next.splice(index, 1);
    next.splice(Math.max(0, Math.min(next.length, index + delta)), 0, w);
    void persist(next);
  }

  return (
    <>
      <div className="page-head hero-greeting">
        <div style={{ flex: 1 }}>
          <h2>{greeting()}, {user.display_name ?? user.username}</h2>
          <p>Pick up where you left off, or find something new.</p>
        </div>
        <button onClick={() => setEditing((e) => !e)}>
          {editing ? <Check size={16} /> : <SlidersHorizontal size={16} />} {editing ? "Done" : "Customize"}
        </button>
      </div>

      {editing && (
        <AddWidget
          libraries={libraries}
          onAdd={(w) => void persist([...layout, w])}
          onReset={() => void persist(defaultLayout(libraries))}
        />
      )}

      {layout.length === 0 && <div className="notice">Your dashboard is empty. Customize it to add shelves.</div>}

      {layout.map((w, i) => {
        const folded = !editing && w.type === "continue" && emptyIds.has(w.id);
        const continueIds = layout.filter((x) => x.type === "continue").map((x) => x.id);
        const firstContinue = continueIds[0] === w.id;
        const allEmpty = continueIds.length > 0 && continueIds.every((id) => emptyIds.has(id));
        return (
        <div key={w.id} className="widget-slot">
        {folded && firstContinue && allEmpty && (
          <div className="continue-empty">
            <span className="continue-empty-dot" />
            <span>Nothing in progress right now.</span>
            <Link to="/all">Find something to start ›</Link>
          </div>
        )}
        <section className={`widget${folded ? " folded" : ""}`} aria-hidden={folded || undefined}>
          <div className="widget-head">
            <h3>{titleOf(w, libraries)}</h3>
            {!editing && w.type === "new_chapters" && <span className="muted small">Released in the last 30 days</span>}
            {!editing && w.library_id && (w.type === "recent" || w.type === "library" || w.type === "series") && (
              <Link to={`/library/${w.library_id}`} className="small">See All ›</Link>
            )}
            {editing && (
              <div className="row" style={{ gap: 4 }}>
                <input
                  placeholder="Rename…"
                  defaultValue={w.title ?? ""}
                  onBlur={(e) => {
                    const next = [...layout];
                    next[i] = { ...w, title: e.target.value || undefined };
                    void persist(next);
                  }}
                  style={{ width: 160 }}
                />
                <button className="icon" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp size={16} /></button>
                <button className="icon" disabled={i === layout.length - 1} onClick={() => move(i, 1)}><ArrowDown size={16} /></button>
                <button className="icon danger" onClick={() => void persist(layout.filter((x) => x.id !== w.id))}><X size={16} /></button>
              </div>
            )}
          </div>
          <WidgetBody widget={w} libraries={libraries} onEmpty={(e) => markEmpty(w.id, e)} />
        </section>
        </div>
        );
      })}
    </>
  );
}

function AddWidget({
  libraries,
  onAdd,
  onReset,
}: {
  libraries: Library[];
  onAdd: (w: Widget) => void;
  onReset: () => void;
}) {
  const [type, setType] = useState<WidgetType>("continue");
  const [mediaType, setMediaType] = useState<string>("");
  const [libraryId, setLibraryId] = useState<string>(libraries[0] ? String(libraries[0].id) : "");
  const [shelves, setShelves] = useState<ShelfInfo[]>([]);
  const [shelfId, setShelfId] = useState<string>("");
  useEffect(() => {
    api.shelves().then((rows) => {
      setShelves(rows);
      if (rows[0]) setShelfId(String(rows[0].id));
    }).catch(() => undefined);
  }, []);
  const needsLibrary = type === "library";
  const allowsLibrary = type === "recent" || type === "library" || type === "continue" || type === "series" || type === "new_chapters";
  const allowsMedia = type === "continue" || type === "recent";

  return (
    <div className="panel row">
      <strong>Add a shelf</strong>
      <select value={type} onChange={(e) => setType(e.target.value as WidgetType)}>
        {(Object.keys(TYPE_LABEL) as WidgetType[]).map((t) => (
          <option key={t} value={t}>{TYPE_LABEL[t]}</option>
        ))}
      </select>
      {allowsMedia && (
        <select value={mediaType} onChange={(e) => setMediaType(e.target.value)}>
          <option value="">Any media</option>
          <option value="book">Books</option>
          <option value="audiobook">Audiobooks</option>
          <option value="comic">Comics / manga</option>
          <option value="podcast">Podcasts</option>
        </select>
      )}
      {type === "shelf" && (
        <select value={shelfId} onChange={(e) => setShelfId(e.target.value)}>
          {shelves.length === 0 && <option value="">No shelves yet</option>}
          {shelves.map((sh) => (
            <option key={sh.id} value={sh.id}>{sh.name}{sh.smart ? " (smart)" : ""}</option>
          ))}
        </select>
      )}
      {allowsLibrary && (
        <select value={libraryId} onChange={(e) => setLibraryId(e.target.value)}>
          {!needsLibrary && <option value="">All libraries</option>}
          {libraries.map((l) => (
            <option key={l.id} value={l.id}>{l.name}</option>
          ))}
        </select>
      )}
      <button
        className="primary"
        disabled={(needsLibrary && !libraryId) || (type === "shelf" && !shelfId)}
        onClick={() =>
          onAdd({
            id: uid(),
            type,
            media_type: allowsMedia && mediaType ? (mediaType as MediaType) : undefined,
            library_id: allowsLibrary && libraryId ? Number(libraryId) : undefined,
            ...(type === "shelf" ? { shelf_id: Number(shelfId), shelf_name: shelves.find((sh) => String(sh.id) === shelfId)?.name } : {}),
          })
        }
      >
        Add
      </button>
      <span style={{ flex: 1 }} />
      <button onClick={onReset}>Reset to default</button>
    </div>
  );
}

function WidgetBody({ widget, onEmpty }: { widget: Widget; libraries?: Library[]; onEmpty?: (empty: boolean) => void }) {
  if (widget.type === "stats") return <StatsWidget />;
  if (widget.type === "requests") return <RequestsWidget />;
  if (widget.type === "series") return <SeriesShelf libraryId={widget.library_id} />;
  if (widget.type === "new_chapters") return <NewChaptersShelf libraryId={widget.library_id} />;
  if (widget.type === "shelf") return <UserShelf shelfId={widget.shelf_id} />;
  return <Shelf widget={widget} onEmpty={onEmpty} />;
}

function UserShelf({ shelfId }: { shelfId?: number }) {
  const [items, setItems] = useState<Item[] | null>(null);
  useEffect(() => {
    if (!shelfId) return setItems([]);
    api.shelfItems(shelfId, 0, 30).then((p) => setItems(p.items)).catch(() => setItems([]));
  }, [shelfId]);
  if (!items) return <div className="shelf muted">Loading…</div>;
  if (items.length === 0) return <div className="shelf-empty muted">This shelf is empty (or was deleted).</div>;
  return (
    <ShelfRow>
      {items.map((item) => <ItemCard key={item.id} item={item} />)}
    </ShelfRow>
  );
}

function Shelf({ widget, onEmpty }: { widget: Widget; onEmpty?: (empty: boolean) => void }) {
  const [items, setItems] = useState<Item[] | null>(null);
  const key = JSON.stringify([widget.type, widget.media_type, widget.library_id]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      if (widget.type === "continue") {
        const rows = await api.continueItems({ media_type: widget.media_type, library_id: widget.library_id, limit: 40 });
        // One card per comic series: the most recently read chapter stands for it.
        const seen = new Set<number>();
        return rows.filter((i) => {
          if (i.media_type !== "comic" || !i.series_id) return true;
          if (seen.has(i.series_id)) return false;
          seen.add(i.series_id);
          return true;
        }).slice(0, 24);
      }
      const page = await api.items({
        library_id: widget.library_id,
        media_type: widget.media_type,
        sort: widget.type === "recent" ? "added" : "title",
        order: widget.type === "recent" ? "desc" : undefined,
        collapse_series: "true",
        limit: 24,
      });
      return page.items;
    };
    load()
      .then((rows) => !cancelled && setItems(rows))
      .catch(() => !cancelled && setItems([]));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  useEffect(() => {
    if (items) onEmpty?.(items.length === 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items]);

  if (!items) return <div className="shelf muted">Loading…</div>;
  if (items.length === 0) {
    return (
      <div className="shelf-empty muted">
        {widget.type === "continue" ? "Nothing in progress." : "Nothing here yet."}
      </div>
    );
  }
  return (
    <ShelfRow>
      {items.map((item) => (
        <ItemCard key={item.id} item={item} />
      ))}
    </ShelfRow>
  );
}

function StatsWidget() {
  const [stats, setStats] = useState<Stats | null>(null);
  useEffect(() => {
    api.stats().then(setStats).catch(() => undefined);
  }, []);
  const tiles = useMemo(() => {
    if (!stats) return [];
    return [
      { label: "Books", value: stats.items.book ?? 0 },
      { label: "Audiobooks", value: stats.items.audiobook ?? 0 },
      { label: "Comics & manga", value: stats.items.comic ?? 0 },
      { label: "Podcast episodes", value: stats.items.podcast ?? 0 },
      { label: "In progress", value: stats.in_progress },
      { label: "Finished", value: stats.finished },
      { label: "Listened", value: formatDuration(stats.listened_seconds) },
      { label: "Open requests", value: (stats.requests.pending ?? 0) + (stats.requests.approved ?? 0) + (stats.requests.processing ?? 0) },
    ];
  }, [stats]);
  if (!stats) return <div className="muted">Loading…</div>;
  return (
    <div className="stats">
      {tiles.map((t) => (
        <div key={t.label} className="stat">
          <div className="stat-value">{t.value}</div>
          <div className="stat-label">{t.label}</div>
        </div>
      ))}
    </div>
  );
}

function RequestsWidget() {
  const [rows, setRows] = useState<MediaRequest[] | null>(null);
  useEffect(() => {
    api.requests({ mine: true }).then((r) => setRows(r.slice(0, 8))).catch(() => setRows([]));
  }, []);
  if (!rows) return <div className="muted">Loading…</div>;
  if (rows.length === 0)
    return (
      <div className="shelf-empty muted">
        No requests yet. <Link to="/requests">Request something</Link>.
      </div>
    );
  return (
    <div className="request-list compact">
      {rows.map((r) => (
        <div key={r.id} className="request-row">
          {r.cover_url ? <img src={hitCover(r.cover_url) ?? ""} alt="" /> : <div className="req-nocover" />}
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="title">{r.title}</div>
            <div className="muted small">{r.creator} · {r.kind}</div>
          </div>
          <span className={`badge ${r.status}`}>{r.status}</span>
        </div>
      ))}
      <Link to="/requests" className="small">All requests →</Link>
    </div>
  );
}

function SeriesShelf({ libraryId }: { libraryId?: number }) {
  const [rows, setRows] = useState<SeriesCard[] | null>(null);
  useEffect(() => {
    api
      .seriesList({ library_id: libraryId, sort: "added", limit: 24 })
      .then((p) => setRows(p.items))
      .catch(() => setRows([]));
  }, [libraryId]);
  if (!rows) return <div className="shelf muted">Loading…</div>;
  if (rows.length === 0) return <div className="shelf-empty muted">No series yet.</div>;
  return (
    <ShelfRow>
      {rows.map((s) => (
        <Link key={s.id} to={`/series/${s.id}`} className="card series-card">
          <div className="cover-wrap">
            {s.has_cover ? <img className="cover" src={seriesCoverUrl(s.id)} alt="" loading="lazy" /> : <div className="cover">{s.name}</div>}
            {s.unread_count > 0 && <span className="unread-badge">{s.unread_count}</span>}
          </div>
          <div className="title">{s.name}</div>
          <div className="byline">{s.item_count} items</div>
        </Link>
      ))}
    </ShelfRow>
  );
}

/** "Released 3 days ago"-style, from a release date. */
function releasedAgo(iso: string | null): string {
  if (!iso) return "";
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return `${days} days ago`;
  if (days < 14) return "Last week";
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function chapterLabel(item: Item): string {
  if (item.series_index != null) return `Ch. ${item.series_index % 1 ? item.series_index : item.series_index.toFixed(0)}`;
  return item.title;
}

/** Comic chapters by release date (MangaDex / MangaUpdates / the source), one card per series. */
function NewChaptersShelf({ libraryId }: { libraryId?: number }) {
  const [rows, setRows] = useState<Item[] | null>(null);
  useEffect(() => {
    api
      .newChapters({ library_id: libraryId, days: 30, limit: 24 })
      .then(setRows)
      .catch(() => setRows([]));
  }, [libraryId]);
  if (!rows) return <div className="shelf muted">Loading…</div>;
  if (rows.length === 0)
    return <div className="shelf-empty muted">No new chapters in the last 30 days.</div>;
  return (
    <ShelfRow>
      {rows.map((it) => {
        const extra = (it.series_item_count ?? 1) - 1;
        const unread = it.progress?.status !== "finished" && !(it.progress?.percent);
        return (
          <Link key={it.id} to={it.media_type === "comic" ? `/comic/${it.id}` : `/item/${it.id}`} className="card new-chapter-card">
            <div className="cover-wrap">
              {it.series_id ? (
                <img className="cover" src={seriesCoverUrl(it.series_id)} alt="" loading="lazy" />
              ) : (
                <div className="cover">{it.title}</div>
              )}
              <span className="release-chip">{releasedAgo(it.released_at ?? null)}</span>
              {unread && <span className="new-dot" title="Not read yet" />}
              {extra > 0 && <span className="unread-badge" title={`${extra + 1} new chapters`}>+{extra}</span>}
            </div>
            <div className="title">{it.series_name ?? it.title}</div>
            <div className="byline">{chapterLabel(it)}{it.series_name && it.title && !/^chapter\b/i.test(it.title) && it.title !== chapterLabel(it) ? ` · ${it.title}` : ""}</div>
          </Link>
        );
      })}
    </ShelfRow>
  );
}
