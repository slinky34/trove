/**
 * Home: a dashboard of shelves the user arranges themselves.
 *
 * The layout is per user and lives on the server (/me/preferences), so it
 * follows them between browsers. A widget is a small config object; each kind
 * knows how to fetch its own rows.
 */
import { ArrowDown, ArrowUp, Check, GripVertical, ChevronLeft, ChevronRight, Columns2, Flame, LayoutDashboard, Library as LibraryIcon, Highlighter, Rows3, Shuffle, SlidersHorizontal, Target, X } from "lucide-react";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import ItemCard, { chapterPath } from "../components/ItemCard";
import QuickEdit from "../components/QuickEdit";
import HomeShelf from "./HomeShelf";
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
  type ReadingStats,
  type User,
  coverUrl,
} from "../lib/api";
import GenCover from "../components/GenCover";

type WidgetType = "stats" | "continue" | "new_chapters" | "recent" | "library" | "requests" | "series" | "shelf"
  | "discover" | "neglected" | "streak" | "reading_now" | "goal" | "highlight" | "rhythm" | "monthly"
  | "dna" | "diversity";

/** Small widgets drawn as cards side by side (BookOrbit-style), not full-width shelves. */
const CARD_TYPES: WidgetType[] = ["streak", "reading_now", "goal", "highlight", "rhythm", "monthly", "dna", "diversity"];
const ROWS = createContext(1);

interface Widget {
  id: string;
  type: WidgetType;
  title?: string;
  media_type?: MediaType;
  library_id?: number;
  shelf_id?: number;
  shelf_name?: string;
  rows?: number;
  hidden?: boolean;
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
  discover: "Discover something new (random picks)",
  neglected: "Waiting on your shelf (added long ago, unread)",
  streak: "Card: reading streak",
  reading_now: "Card: currently reading",
  goal: "Card: reading goal",
  highlight: "Card: highlight of the day",
  rhythm: "Card: reading rhythm (by weekday)",
  monthly: "Card: this month's challenge",
  dna: "Card: reading DNA",
  diversity: "Card: diversity score",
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
  const out: Widget[] = [
    { id: uid(), type: "streak" }, { id: uid(), type: "reading_now" }, { id: uid(), type: "goal" },
    { id: uid(), type: "highlight" }, { id: uid(), type: "dna" }, { id: uid(), type: "diversity" },
    { id: uid(), type: "rhythm" }, { id: uid(), type: "monthly" },
  ];
  (["book", "audiobook", "comic", "podcast"] as MediaType[])
    .filter((t) => types.has(t))
    .forEach((t) => out.push({ id: uid(), type: "continue", media_type: t }));
  if (types.has("comic")) out.push({ id: uid(), type: "new_chapters" });
  libraries.forEach((l) =>
    out.push({ id: uid(), type: l.media_type === "comic" ? "series" : "recent", library_id: l.id }),
  );
  out.push({ id: uid(), type: "discover" });
  out.push({ id: uid(), type: "neglected" });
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
    case "discover":
      return "Discover something new";
    case "neglected":
      return "Waiting on your shelf";
    case "streak":
      return "Reading streak";
    case "reading_now":
      return "Currently reading";
    case "goal":
      return `Reading goal ${new Date().getFullYear()}`;
    case "highlight":
      return "Highlight of the day";
    case "rhythm":
      return "Reading rhythm";
    case "monthly":
      return "This month";
    case "dna":
      return "Reading DNA";
    case "diversity":
      return "Diversity score";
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
  const rows = useContext(ROWS);
  const ref = useRef<HTMLDivElement | null>(null);
  const scroll = (dir: number) => ref.current?.scrollBy({ left: dir * (ref.current.clientWidth * 0.85), behavior: "smooth" });
  return (
    <div className="shelf-wrap">
      <button className="shelf-arrow left" onClick={() => scroll(-1)} aria-label="Scroll left"><ChevronLeft size={20} /></button>
      <div className={`shelf${rows > 1 ? ` rows-${rows}` : ""}`} ref={ref}>{children}</div>
      <button className="shelf-arrow right" onClick={() => scroll(1)} aria-label="Scroll right"><ChevronRight size={20} /></button>
    </div>
  );
}

/** Turn whole libraries off for your own Home. They stay in the sidebar, search and everywhere else. */
function HomeLibraries({ libraries, onChanged }: { libraries: Library[]; onChanged: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const chosen = libraries.filter((l) => l.home_choice != null);

  async function save(choice: Record<number, boolean | null>) {
    setBusy(true);
    setError("");
    try {
      await api.chooseHomeLibraries(choice);
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save that");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel small home-libraries">
      <div className="row">
        <strong>Libraries on your home screen</strong>
        <span className="muted">Only changes your Home. Everything stays in the sidebar and in search.</span>
        {chosen.length > 0 && (
          <button type="button" disabled={busy} style={{ marginLeft: "auto" }}
            onClick={() => void save(Object.fromEntries(chosen.map((l) => [l.id, null])))}>Use the server's setting</button>
        )}
      </div>
      <div className="row home-library-list">
        {libraries.map((l) => (
          <label key={l.id} className="home-library">
            <span className="switch">
              <input type="checkbox" disabled={busy} checked={l.on_home !== false}
                onChange={(e) => void save({ [l.id]: e.target.checked })} />
              <span />
            </span>
            {l.icon ? `${l.icon} ` : ""}{l.name}
          </label>
        ))}
      </div>
      {error && <div className="error" role="alert">{error}</div>}
    </div>
  );
}

export default function Dashboard({ libraries, user, onLibrariesChanged }: { libraries: Library[]; user: User; onLibrariesChanged: () => Promise<void> }) {
  // Shelves load again when this changes.
  const offHome = libraries.filter((l) => l.on_home === false).map((l) => l.id).join();
  const [layout, setLayout] = useState<Widget[] | null>(null);
  const [editing, setEditing] = useState(false);
  const [columns, setColumns] = useState<"wide" | "two">("wide");
  // Home style: this dashboard, or a bookshelf like the Kobo start page.
  const [homeStyle, setHomeStyle] = useState<"dashboard" | "bookshelf">(
    () => (localStorage.getItem("trove.home.style") === "bookshelf" ? "bookshelf" : "dashboard"));
  const [dragging, setDragging] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState<string | null>(null);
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
        if (prefs.dashboard_columns === "two") setColumns("two");
        if (prefs.home_style === "bookshelf" || prefs.home_style === "dashboard") {
          setHomeStyle(prefs.home_style);
          localStorage.setItem("trove.home.style", prefs.home_style);
        }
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
        // 0.23.1 added the card widgets and Discover: put them in once, at the top.
        if (!prefs.dashboard_cards) {
          const next = [
            { id: uid(), type: "streak" as WidgetType }, { id: uid(), type: "reading_now" as WidgetType },
            { id: uid(), type: "goal" as WidgetType }, { id: uid(), type: "highlight" as WidgetType },
            ...saved,
          ];
          if (!saved.some((w) => w.type === "discover")) next.push({ id: uid(), type: "discover" });
          setLayout(next);
          void api.savePreferences({ ...prefs, dashboard: next, dashboard_cards: true }).catch(() => undefined);
          return;
        }
        // 0.23.4: Reading DNA and Diversity score join the cards (once).
        if (!prefs.dashboard_cards2) {
          const at = Math.max(0, ...saved.map((w, idx) => (CARD_TYPES.includes(w.type) ? idx + 1 : 0)));
          const next = [...saved];
          const add = (["dna", "diversity", "rhythm", "monthly"] as WidgetType[])
            .filter((t) => !saved.some((w) => w.type === t)).map((t) => ({ id: uid(), type: t }));
          next.splice(at, 0, ...add);
          if (!next.some((w) => w.type === "neglected")) next.push({ id: uid(), type: "neglected" });
          setLayout(next);
          void api.savePreferences({ ...prefs, dashboard: next, dashboard_cards: true, dashboard_cards2: true }).catch(() => undefined);
          return;
        }
        setLayout(saved);
      })
      .catch(() => setLayout(defaultLayout(libraries)));
    // Only on mount: the default is a starting point, not kept in sync.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function setLayoutColumns(next: "wide" | "two") {
    setColumns(next);
    const prefs = await api.preferences().catch(() => ({}));
    await api.savePreferences({ ...prefs, dashboard_columns: next }).catch(() => undefined);
  }

  async function pickHomeStyle(next: "dashboard" | "bookshelf") {
    setHomeStyle(next);
    localStorage.setItem("trove.home.style", next);
    const prefs = await api.preferences().catch(() => ({}));
    await api.savePreferences({ ...prefs, home_style: next }).catch(() => undefined);
  }

  async function persist(next: Widget[]) {
    setLayout(next);
    const prefs = await api.preferences().catch(() => ({}));
    await api.savePreferences({ ...prefs, dashboard: next }).catch(() => undefined);
  }

  const head = (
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
        <div className="panel row small">
          <strong>Home style</strong>
          <div className="seg-toggle">
            <button className={homeStyle === "dashboard" ? "on" : ""} onClick={() => void pickHomeStyle("dashboard")}><LayoutDashboard size={15} /> Dashboard</button>
            <button className={homeStyle === "bookshelf" ? "on" : ""} onClick={() => void pickHomeStyle("bookshelf")}><LibraryIcon size={15} /> Bookshelf</button>
          </div>
          <span className="muted">{homeStyle === "bookshelf" ? "The book you're reading, then tabs of covers." : "Shelves and cards you arrange yourself."}</span>
        </div>
      )}
      {editing && libraries.length > 0 && <HomeLibraries libraries={libraries} onChanged={onLibrariesChanged} />}
    </>
  );

  if (homeStyle === "bookshelf") return <HomeShelf key={offHome} head={head} />;
  if (!layout) return <p className="muted">Loading…</p>;

  function move(index: number, delta: number) {
    const next = [...layout!];
    const [w] = next.splice(index, 1);
    next.splice(Math.max(0, Math.min(next.length, index + delta)), 0, w);
    void persist(next);
  }

  return (
    <>
      {head}

      {editing && (
        <>
          <AddWidget
            libraries={libraries}
            onAdd={(w) => void persist([...layout, w])}
            onReset={() => void persist(defaultLayout(libraries))}
          />
          <div className="panel row small">
            <strong>Shelf layout</strong>
            <div className="seg-toggle">
              <button className={columns === "wide" ? "on" : ""} onClick={() => void setLayoutColumns("wide")}><Rows3 size={15} /> Wide rows</button>
              <button className={columns === "two" ? "on" : ""} onClick={() => void setLayoutColumns("two")}><Columns2 size={15} /> Two columns</button>
            </div>
            <span className="muted">Cards sit side by side; set how many rows of covers each shelf shows with 1 / 2 / 3.</span>
          </div>
        </>
      )}

      {layout.length === 0 && <div className="notice">Your dashboard is empty. Customize it to add shelves.</div>}

      <div className={`dash dash-${columns}`}>
      {segments(layout).map((seg) =>
        seg.cards ? (
          <CardStrip key={seg.items[0].w.id} editing={editing}>
            {seg.items.map(({ w, i }) => renderSlot(w, i, layout))}
          </CardStrip>
        ) : (
          renderSlot(seg.items[0].w, seg.items[0].i, layout)
        ),
      )}
      </div>
    </>
  );

  function renderSlot(w: Widget, i: number, layout: Widget[]) {
        // Its library is off Home: gone, like a hidden shelf, until the library is back.
        const off = libraries.some((l) => l.id === w.library_id && l.on_home === false);
        if ((w.hidden || off) && !editing) return null;
        const folded = !editing && w.type === "continue" && emptyIds.has(w.id);
        const continueIds = layout.filter((x) => x.type === "continue").map((x) => x.id);
        const firstContinue = continueIds[0] === w.id;
        const allEmpty = continueIds.length > 0 && continueIds.every((id) => emptyIds.has(id));
        return (
        <div key={w.id}
          className={`widget-slot${CARD_TYPES.includes(w.type) ? " card-slot" : ""}${folded ? " is-folded" : ""}${w.hidden || off ? " is-hidden" : ""}${dragOver === w.id ? " drag-over" : ""}`}
          draggable={editing}
          onDragStart={(e) => { setDragging(w.id); e.dataTransfer.effectAllowed = "move"; }}
          onDragOver={(e) => { if (dragging && dragging !== w.id) { e.preventDefault(); setDragOver(w.id); } }}
          onDragLeave={() => setDragOver((d) => (d === w.id ? null : d))}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(null);
            if (!dragging || dragging === w.id) return;
            const next = layout.filter((x) => x.id !== dragging);
            const moved = layout.find((x) => x.id === dragging)!;
            next.splice(next.findIndex((x) => x.id === w.id), 0, moved);
            setDragging(null);
            void persist(next);
          }}
          onDragEnd={() => { setDragging(null); setDragOver(null); }}>
        {folded && firstContinue && allEmpty && (
          <div className="continue-empty">
            <span className="continue-empty-dot" />
            <span>Nothing in progress right now.</span>
            <Link to="/all">Find something to start ›</Link>
          </div>
        )}
        <section className={`widget${folded ? " folded" : ""}${CARD_TYPES.includes(w.type) ? " card-widget" : ""}`} aria-hidden={folded || undefined}>
          <div className="widget-head">
            <h3>{titleOf(w, libraries)}</h3>
            {off && <span className="muted small">This library is off your home screen</span>}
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
                {!CARD_TYPES.includes(w.type) && w.type !== "stats" && w.type !== "requests" && (
                  <div className="seg-toggle" title="Rows of covers">
                    {[1, 2, 3].map((n) => (
                      <button key={n} className={(w.rows ?? 1) === n ? "on" : ""} onClick={() => {
                        const next = [...layout];
                        next[i] = { ...w, rows: n };
                        void persist(next);
                      }}>{n}</button>
                    ))}
                  </div>
                )}
                <label className="switch" title={w.hidden ? "Hidden: show it" : "Showing: hide it"}>
                  <input type="checkbox" checked={!w.hidden} onChange={(e) => {
                    const next = [...layout];
                    next[i] = { ...w, hidden: !e.target.checked };
                    void persist(next);
                  }} />
                  <span />
                </label>
                <span className="drag-handle" title="Drag to move"><GripVertical size={16} /></span>
                <button className="icon" disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp size={16} /></button>
                <button className="icon" disabled={i === layout.length - 1} onClick={() => move(i, 1)}><ArrowDown size={16} /></button>
                <button className="icon danger" onClick={() => void persist(layout.filter((x) => x.id !== w.id))}><X size={16} /></button>
              </div>
            )}
          </div>
          <ROWS.Provider value={w.rows ?? 1}>
            <WidgetBody key={offHome} widget={w} libraries={libraries} onEmpty={(e) => markEmpty(w.id, e)} />
          </ROWS.Provider>
        </section>
        </div>
        );
  }
}

/** Card widgets that sit next to each other in the layout share one sliding row. */
function segments(layout: Widget[]): { cards: boolean; items: { w: Widget; i: number }[] }[] {
  const out: { cards: boolean; items: { w: Widget; i: number }[] }[] = [];
  layout.forEach((w, i) => {
    const card = CARD_TYPES.includes(w.type);
    const last = out[out.length - 1];
    if (card && last?.cards) last.items.push({ w, i });
    else out.push({ cards: card, items: [{ w, i }] });
  });
  return out;
}

function CardStrip({ children, editing }: { children: ReactNode; editing: boolean }) {
  const ref = useRef<HTMLDivElement | null>(null);
  const scroll = (dir: number) => ref.current?.scrollBy({ left: dir * (ref.current.clientWidth * 0.8), behavior: "smooth" });
  return (
    <div className={`card-strip-wrap${editing ? " editing" : ""}`}>
      <button className="shelf-arrow left" onClick={() => scroll(-1)} aria-label="Scroll left"><ChevronLeft size={20} /></button>
      <div className="card-strip" ref={ref}>{children}</div>
      <button className="shelf-arrow right" onClick={() => scroll(1)} aria-label="Scroll right"><ChevronRight size={20} /></button>
    </div>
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
  const allowsLibrary = type === "recent" || type === "library" || type === "continue" || type === "series" || type === "new_chapters"
    || type === "discover" || type === "neglected";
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
  if (widget.type === "discover") return <DiscoverShelf libraryId={widget.library_id} />;
  if (widget.type === "neglected") return <NeglectedShelf libraryId={widget.library_id} />;
  if (widget.type === "streak") return <StreakCard />;
  if (widget.type === "reading_now") return <ReadingNowCard />;
  if (widget.type === "goal") return <GoalCard />;
  if (widget.type === "highlight") return <HighlightCard />;
  if (widget.type === "rhythm") return <RhythmCard />;
  if (widget.type === "monthly") return <MonthlyCard />;
  if (widget.type === "dna") return <DnaCard />;
  if (widget.type === "diversity") return <DiversityCard />;
  return <Shelf widget={widget} onEmpty={onEmpty} />;
}

function UserShelf({ shelfId }: { shelfId?: number }) {
  const [items, setItems] = useState<Item[] | null>(null);
  useEffect(() => {
    if (!shelfId) return setItems([]);
    api.shelfItems(shelfId, 0, 30, true).then((p) => setItems(p.items)).catch(() => setItems([]));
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
        home: "true",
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
      .seriesList({ library_id: libraryId, sort: "added", home: true, limit: 24 })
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
            {s.has_cover ? <img className="cover" src={seriesCoverUrl(s.id)} alt="" loading="lazy" /> : <GenCover title={s.name} />}
            <QuickEdit seriesId={s.id} />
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
          <Link key={it.id} to={it.media_type === "comic" ? chapterPath(it) : `/item/${it.id}`} className="card new-chapter-card">
            <div className="cover-wrap">
              {it.series_id ? (
                <img className="cover" src={seriesCoverUrl(it.series_id)} alt="" loading="lazy" />
              ) : (
                <GenCover title={it.title} />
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


// -- discovery shelves --------------------------------------------------------------------

function DiscoverShelf({ libraryId }: { libraryId?: number }) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [spin, setSpin] = useState(0);
  useEffect(() => {
    api.items({ library_id: libraryId, sort: "random", collapse_series: "true", home: "true", limit: 20 })
      .then((p) => setItems(p.items)).catch(() => setItems([]));
  }, [libraryId, spin]);
  if (!items) return <div className="shelf muted">Loading…</div>;
  return (
    <>
      <button className="shuffle-btn" onClick={() => setSpin((n) => n + 1)} title="Shuffle"><Shuffle size={15} /> Shuffle <span className="count-pill">{items.length}</span></button>
      <ShelfRow>{items.map((item) => <ItemCard key={item.id} item={item} />)}</ShelfRow>
    </>
  );
}

function NeglectedShelf({ libraryId }: { libraryId?: number }) {
  const [items, setItems] = useState<Item[] | null>(null);
  useEffect(() => {
    api.items({ library_id: libraryId, statuses: "unread", sort: "added", order: "asc", collapse_series: "true", home: "true", limit: 20 })
      .then((p) => setItems(p.items)).catch(() => setItems([]));
  }, [libraryId]);
  if (!items) return <div className="shelf muted">Loading…</div>;
  if (items.length === 0) return <div className="shelf-empty muted">You've started everything. Impressive.</div>;
  return <ShelfRow>{items.map((item) => <ItemCard key={item.id} item={item} />)}</ShelfRow>;
}

// -- cards ----------------------------------------------------------------------------------

let statsPromise: Promise<ReadingStats> | null = null;
function useReadingStats(): ReadingStats | null {
  const [s, setS] = useState<ReadingStats | null>(null);
  useEffect(() => {
    statsPromise = statsPromise ?? api.readingStats(365);
    statsPromise.then(setS).catch(() => { statsPromise = null; });
    // A fresh fetch next time Home opens.
    return () => { statsPromise = null; };
  }, []);
  return s;
}

function StreakCard() {
  const s = useReadingStats();
  if (!s) return <div className="muted small">Loading…</div>;
  const read = new Set(s.days.filter((d) => d.seconds > 0).map((d) => d.day));
  const last7 = [...Array(7)].map((_, i) => {
    const d = new Date();
    d.setDate(d.getDate() - (6 - i));
    return read.has(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`);
  });
  return (
    <div className="card-body center">
      <div className="big-num"><Flame size={22} className="flame" /> {s.streak.current}</div>
      <div className="muted small">day streak · best {s.streak.longest}</div>
      <div className="dots">{last7.map((on, i) => <span key={i} className={on ? "on" : ""} />)}</div>
      <div className="muted small">Last 7 days</div>
    </div>
  );
}

function ReadingNowCard() {
  const [items, setItems] = useState<Item[] | null>(null);
  useEffect(() => {
    api.continueItems({ limit: 40 }).then((rows) => {
      const seen = new Set<number>();
      setItems(rows.filter((i) => {
        if (i.media_type !== "comic" || !i.series_id) return true;
        if (seen.has(i.series_id)) return false;
        seen.add(i.series_id);
        return true;
      }).slice(0, 10));
    }).catch(() => setItems([]));
  }, []);
  if (!items) return <div className="muted small">Loading…</div>;
  if (items.length === 0) return <div className="muted small">Nothing in progress. <Link to="/all">Find something</Link></div>;
  return (
    <div className="now-list">
      {items.map((i) => {
        const cover = i.media_type === "comic" && i.series_id ? seriesCoverUrl(i.series_id) : hitCover(coverUrlFor(i));
        const pct = Math.round(i.progress?.percent ?? 0);
        return (
          <Link key={i.id} to={i.media_type === "book" ? `/read/${i.id}` : `/item/${i.id}`} className="now-row">
            {cover ? <img src={cover} alt="" loading="lazy" /> : <span className="now-ph" />}
            <div>
              <b>{i.media_type === "comic" && i.series_name ? i.series_name : i.title}</b>
              <span className="muted small">{i.authors.slice(0, 2).join(", ")}</span>
              <div className="progress-bar"><div style={{ width: `${pct}%` }} /></div>
            </div>
            <span className="muted small">{pct}%</span>
          </Link>
        );
      })}
    </div>
  );
}

function GoalCard() {
  const s = useReadingStats();
  if (!s) return <div className="muted small">Loading…</div>;
  const { target, done } = s.goal;
  const pct = target ? Math.min(1, done / target) : 0;
  const r = 46;
  const c = 2 * Math.PI * r;
  return (
    <div className="card-body center">
      <svg viewBox="0 0 120 120" className="ring" aria-label={`${done} of ${target || "?"}`}>
        <circle cx="60" cy="60" r={r} className="ring-bg" />
        {pct > 0 && <circle cx="60" cy="60" r={r} className="ring-fg" strokeDasharray={`${c * pct} ${c}`} transform="rotate(-90 60 60)" />}
        <text x="60" y="58" textAnchor="middle" className="ring-num">{done}</text>
        <text x="60" y="78" textAnchor="middle" className="ring-sub">{target ? `of ${target}` : "finished"}</text>
      </svg>
      <Link to="/my-books?shelf=stats" className="small">{target ? "See your year" : <><Target size={13} /> Set a goal</>}</Link>
    </div>
  );
}

function HighlightCard() {
  const [h, setH] = useState<{ text: string; book: string; item_id: number } | null | undefined>(undefined);
  useEffect(() => {
    api.homeHighlights().then((rows) => {
      const usable = rows.filter((r) => r.text && r.text.length > 20);
      if (!usable.length) return setH(null);
      const day = Math.floor(Date.now() / 86_400_000);
      const pick = usable[day % usable.length];
      setH({ text: pick.text ?? "", book: pick.book, item_id: pick.item_id });
    }).catch(() => setH(null));
  }, []);
  if (h === undefined) return <div className="muted small">Loading…</div>;
  if (h === null) return <div className="muted small"><Highlighter size={14} /> Highlights you make in the reader or KOReader show up here.</div>;
  return (
    <div className="card-body">
      <blockquote className="hl-day">“{h.text.length > 220 ? `${h.text.slice(0, 220)}…` : h.text}”</blockquote>
      <Link to={`/item/${h.item_id}`} className="small">{h.book}</Link>
    </div>
  );
}

function RhythmCard() {
  const s = useReadingStats();
  if (!s) return <div className="muted small">Loading…</div>;
  const by = [0, 0, 0, 0, 0, 0, 0];
  s.days.forEach((d) => { by[new Date(`${d.day}T12:00:00`).getDay()] += d.seconds; });
  const max = Math.max(1, ...by);
  const names = ["S", "M", "T", "W", "T", "F", "S"];
  const best = by.indexOf(Math.max(...by));
  return (
    <div className="card-body">
      <div className="rhythm">
        {by.map((v, i) => (
          <div key={i} className={i === best && v > 0 ? "top" : ""} title={`${fmtTime(v)}`}>
            <span style={{ height: `${(v / max) * 100}%` }} />
            <small>{names[i]}</small>
          </div>
        ))}
      </div>
      {by[best] > 0 && <div className="muted small">You read most on {["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"][best]}.</div>}
    </div>
  );
}

function MonthlyCard() {
  const s = useReadingStats();
  if (!s) return <div className="muted small">Loading…</div>;
  const now = new Date();
  const key = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const done = (s.goal_by_month ?? s.finished_by_month).find((m) => m.month === key)?.count ?? 0;
  const target = Math.max(1, Math.ceil((s.goal.target || 12) / 12));
  const pct = Math.min(100, (done / target) * 100);
  const monthName = now.toLocaleString(undefined, { month: "long" });
  return (
    <div className="card-body">
      <div className="big-num">{done} <span className="muted small">of {target}</span></div>
      <div className="progress-bar"><div style={{ width: `${pct}%` }} /></div>
      <div className="muted small">{done >= target ? `${monthName} done. Anything more is a bonus.` : `Finish ${target - done} more in ${monthName} to stay on pace.`}</div>
    </div>
  );
}

function fmtTime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? `${h}h ${m}m` : `${m}m`;
}

function coverUrlFor(i: Item): string | null {
  return coverUrl(i);
}


function DnaCard() {
  const s = useReadingStats();
  if (!s) return <div className="muted small">Loading…</div>;
  const active90 = s.days.filter((d) => d.seconds > 0 && Date.now() - new Date(`${d.day}T12:00:00`).getTime() < 90 * 86_400_000).length;
  const activeDays = s.days.filter((d) => d.seconds > 0);
  const perDay = activeDays.length ? s.total_seconds / activeDays.length : 0;
  const bars = [
    { name: "Length", v: Math.min(1, (s.avg_pages ?? 0) / 500), color: "#5ab0ff", hint: s.avg_pages ? `${s.avg_pages} pages on average` : "Finish a few books to see this" },
    { name: "Variety", v: Math.min(1, (s.distinct_genres ?? 0) / 12), color: "#5ad17a", hint: `${s.distinct_genres ?? 0} genres finished` },
    { name: "Rhythm", v: Math.min(1, active90 / 60), color: "#ffb02e", hint: `${active90} of the last 90 days` },
    { name: "Time", v: Math.min(1, perDay / 5400), color: "#b18cff", hint: `${Math.round(perDay / 60)} min on a reading day` },
    { name: "Streak", v: Math.min(1, s.streak.longest / 30), color: "#ff5c7a", hint: `best ${s.streak.longest} days` },
  ];
  const top = [...bars].sort((a, b) => b.v - a.v)[0];
  const persona: Record<string, string> = {
    Length: "The Tome Taker", Variety: "The Genre Hopper", Rhythm: "The Daily Reader", Time: "The Deep Diver", Streak: "The Unbroken",
  };
  return (
    <div className="card-body">
      <div className="dna-name">“{top.v > 0 ? persona[top.name] : "Just getting started"}”</div>
      {bars.map((b) => (
        <div key={b.name} className="dna-row" title={b.hint}>
          <span className="muted small">{b.name}</span>
          <div className="dna-bar"><div style={{ width: `${Math.max(3, b.v * 100)}%`, background: b.color }} /></div>
        </div>
      ))}
    </div>
  );
}

function DiversityCard() {
  const s = useReadingStats();
  if (!s) return <div className="muted small">Loading…</div>;
  const authors = s.distinct_authors ?? 0;
  const genres = s.distinct_genres ?? 0;
  const finished = Math.max(1, s.finished_total);
  // Different authors per book finished, plus genre spread: 0–100.
  // A couple of books can't be "diverse" yet: the score grows with how much you've read.
  const breadth = Math.min(1, s.finished_total / 20);
  const score = s.finished_total
    ? Math.round(Math.min(100, ((authors / finished) * 50 + Math.min(genres, 12) * 4) * (0.4 + 0.6 * breadth))) : 0;
  const types = Object.keys(s.finished_by_type).length;
  return (
    <div className="card-body center">
      <div className="big-num">{score}</div>
      <div className="muted small">out of 100</div>
      <div className="div-facts small">
        <span><b>{authors}</b> authors</span>
        <span><b>{genres}</b> genres</span>
        <span><b>{types}</b> formats</span>
      </div>
    </div>
  );
}
