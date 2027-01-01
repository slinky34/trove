/**
 * Home as a bookshelf (the web twin of the Kobo plugin's start page): the
 * book you're reading up top, then tabs of covers. Picked in Home →
 * Customize → Home style; the other choice is the dashboard of shelves.
 */
import { BookOpen, ChevronDown, Layers, Clock, Bookmark, Sparkles } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import ItemCard, { openPath } from "../components/ItemCard";
import { api, coverUrl, hitCover, type Item, seriesCoverUrl, type SeriesCard } from "../lib/api";
import GenCover from "../components/GenCover";

type Tab = "reading" | "recent" | "series" | "want";
const TABS: { id: Tab; label: string; icon: ReactNode }[] = [
  { id: "reading", label: "Reading", icon: <BookOpen size={15} /> },
  { id: "recent", label: "Recently added", icon: <Sparkles size={15} /> },
  { id: "series", label: "Series", icon: <Layers size={15} /> },
  { id: "want", label: "Want to read", icon: <Bookmark size={15} /> },
];
const PAGE = 24;

/** One card per comic series: its most recently read chapter stands for it. */
function onePerSeries(rows: Item[]): Item[] {
  const seen = new Set<number>();
  return rows.filter((i) => {
    if (i.media_type !== "comic" || !i.series_id) return true;
    if (seen.has(i.series_id)) return false;
    seen.add(i.series_id);
    return true;
  });
}

function heroCover(i: Item): string | null {
  if (i.media_type === "comic" && i.series_id) return seriesCoverUrl(i.series_id);
  return hitCover(coverUrl(i));
}

function NowReading({ item }: { item: Item }) {
  const pct = Math.round(item.progress?.percent ?? 0);
  const cover = heroCover(item);
  const title = item.media_type === "comic" && item.series_name ? item.series_name : item.title;
  const open = openPath(item) ?? `/item/${item.id}`;
  return (
    <section className="bs-hero">
      <Link to={`/item/${item.id}`} className="bs-hero-cover">
        {cover ? <img src={cover} alt="" /> : <GenCover title={title} />}
      </Link>
      <div className="bs-hero-body">
        <span className="bs-kicker">Now reading</span>
        <h2>{title}</h2>
        {item.media_type === "comic" && item.series_name && <div className="muted">{item.title}</div>}
        {item.authors.length > 0 && <div className="bs-author">{item.authors.slice(0, 2).join(", ")}</div>}
        {item.series_name && item.media_type !== "comic" && (
          <Link to={`/series/${item.series_id}`} className="bs-pill">
            {item.series_name}{item.series_index != null ? ` · #${item.series_index}` : ""}
          </Link>
        )}
        <div className="bs-progress"><div style={{ width: `${pct}%` }} /></div>
        <div className="bs-hero-foot">
          <b>{pct}%</b>
          <Link to={open} className="button primary-link">Continue</Link>
        </div>
      </div>
    </section>
  );
}

function Grid({ children, total, shown, onMore }: { children: ReactNode; total: number; shown: number; onMore: () => void }) {
  return (
    <>
      <div className="bs-grid">{children}</div>
      {total > shown && (
        <button type="button" className="ghost shelf-showmore" onClick={onMore}>Show more <ChevronDown size={16} /></button>
      )}
    </>
  );
}

export default function HomeShelf({ head }: { head: ReactNode }) {
  const [reading, setReading] = useState<Item[] | null>(null);
  const [tab, setTab] = useState<Tab>(() => (localStorage.getItem("trove.home.tab") as Tab) || "reading");
  const [items, setItems] = useState<Item[] | null>(null);
  const [series, setSeries] = useState<SeriesCard[] | null>(null);
  const [shown, setShown] = useState(PAGE);

  useEffect(() => {
    api.continueItems({ limit: 60 }).then((rows) => setReading(onePerSeries(rows))).catch(() => setReading([]));
  }, []);

  useEffect(() => {
    localStorage.setItem("trove.home.tab", tab);
    setShown(PAGE);
    setItems(null);
    setSeries(null);
    let cancelled = false;
    const done = (rows: Item[]) => { if (!cancelled) setItems(rows); };
    if (tab === "reading") {
      if (reading) done(reading.slice(1));
    } else if (tab === "recent") {
      api.items({ sort: "added", order: "desc", collapse_series: "true", home: "true", limit: 96 }).then((p) => done(p.items)).catch(() => done([]));
    } else if (tab === "want") {
      api.wantToRead(true).then(done).catch(() => done([]));
    } else {
      api.seriesList({ sort: "added", home: true, limit: 96 }).then((p) => { if (!cancelled) setSeries(p.items); }).catch(() => { if (!cancelled) setSeries([]); });
    }
    return () => { cancelled = true; };
  }, [tab, reading]);

  const hero = reading?.[0];
  const count = tab === "series" ? series?.length : items?.length;
  const empty: Record<Tab, string> = {
    reading: hero ? "Nothing else in progress." : "Nothing in progress yet.",
    recent: "Nothing added yet.",
    series: "No series yet.",
    want: "Nothing on your want-to-read list.",
  };

  return (
    <div className="bookshelf">
      {head}
      {hero && <NowReading item={hero} />}
      <nav className="bs-tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "on" : ""} onClick={() => setTab(t.id)}>
            {t.icon} {t.label}
          </button>
        ))}
      </nav>
      <div className="bs-count muted">
        {count == null ? "Loading…" : count === 0 ? empty[tab] : `${count} ${tab === "series" ? (count === 1 ? "series" : "series") : count === 1 ? "title" : "titles"}`}
        {tab === "reading" && <Link to="/reading" className="bs-all"><Clock size={14} /> All in progress</Link>}
      </div>
      {tab === "series" && series && series.length > 0 && (
        <Grid total={series.length} shown={shown} onMore={() => setShown((n) => n + PAGE)}>
          {series.slice(0, shown).map((s) => (
            <Link key={s.id} to={`/series/${s.id}`} className="card series-card">
              <div className="cover-wrap">
                {s.has_cover ? <img className="cover" src={seriesCoverUrl(s.id)} alt="" loading="lazy" /> : <GenCover title={s.name} />}
                {s.unread_count > 0 && <span className="unread-badge">{s.unread_count}</span>}
              </div>
              <div className="title">{s.name}</div>
              <div className="byline">{s.item_count} items</div>
            </Link>
          ))}
        </Grid>
      )}
      {tab !== "series" && items && items.length > 0 && (
        <Grid total={items.length} shown={shown} onMore={() => setShown((n) => n + PAGE)}>
          {items.slice(0, shown).map((i) => <ItemCard key={i.id} item={i} />)}
        </Grid>
      )}
    </div>
  );
}
