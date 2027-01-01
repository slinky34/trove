import { Check, CheckSquare, Filter, LayoutGrid, RefreshCw, Table2, Tablet, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import ItemCard from "../components/ItemCard";
import SeriesLibrary from "../components/SeriesLibrary";
import { ShelfMenu, STATUS_LABEL } from "../components/Shelves";
import { ApiError, api, coverUrl, type Facets, type Item, type Library, request } from "../lib/api";
import GenCover from "../components/GenCover";
import { keepView, savedView } from "../lib/libraryView";

const PAGE_SIZE = 60;

export default function LibraryPage({
  readingOnly = false,
  libraries = [],
  isAdmin = false,
}: {
  readingOnly?: boolean;
  libraries?: Library[];
  isAdmin?: boolean;
}) {
  const { libraryId } = useParams();
  // A tag chip on a book page links here as ?tag=Romance.
  const [params] = useSearchParams();
  const tagParam = params.get("tag") || undefined;
  const library = libraries.find((l) => String(l.id) === libraryId);
  const [saved] = useState(() => savedView(library));
  const [itemView, setView] = useState<"items" | "series" | null>(saved.view ?? null);
  // Comic libraries open on series (Kavita-style); everything else on items.
  const view = itemView ?? (library?.media_type === "comic" ? "series" : "items");
  const [items, setItems] = useState<Item[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState("");
  const [pickedSort, setSort] = useState<string | null>(saved.sort ?? null);
  // Podcasts read newest first until you pick another order.
  const sort = pickedSort ?? (library?.media_type === "podcast" ? "published" : "title");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [filters, setFilters] = useState<{ statuses?: string; tags?: string; formats?: string; min_rating?: string; authors?: string; publishers?: string; languages?: string }>(() => (tagParam ? { tags: tagParam } : {}));
  const [layout, setLayout] = useState<"grid" | "table">(() => {
    if (saved.layout) return saved.layout;
    // From before each library had its own: the starting point until you pick one.
    try {
      return (localStorage.getItem("trove.librarylayout") as "grid" | "table") || "grid";
    } catch {
      return "grid";
    }
  });
  const switchLayout = (next: "grid" | "table") => {
    setLayout(next);
    keepView(library, { layout: next });
  };
  const [showFilters, setShowFilters] = useState(Boolean(tagParam));
  const [facets, setFacets] = useState<Facets | null>(null);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [note, setNote] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const activeFilters = Object.values(filters).filter(Boolean).length;
  const [scanning, setScanning] = useState(false);
  useEffect(() => setScanning(Boolean(library?.scanning)), [library?.id, library?.scanning]);
  // While a scan runs, check every few seconds; when it ends, reload the page's items.
  useEffect(() => {
    if (!scanning || !library) return;
    const timer = setInterval(async () => {
      try {
        const now = (await api.libraries()).find((l) => l.id === library.id);
        if (now && !now.scanning) {
          setScanning(false);
          setNote(`Finished scanning ${library.name}.`);
          setReloadKey((k) => k + 1);
        }
      } catch { /* try again next tick */ }
    }, 4000);
    return () => clearInterval(timer);
  }, [scanning, library]);

  async function startScan() {
    if (!library) return;
    try {
      if (scanning) {
        await api.cancelScan(library.id);
        setNote("Stopping the scan after the current file.");
      } else {
        await api.scanLibrary(library.id);
        setScanning(true);
        setNote(`Scanning ${library.name}… progress is in Activity (top right).`);
      }
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "The scan didn't start");
    }
  }

  useEffect(() => {
    if (showFilters && !facets) api.facets(library?.id).then(setFacets).catch(() => undefined);
  }, [showFilters, facets, library?.id]);
  useEffect(() => {
    setFacets(null);
    setFilters(tagParam ? { tags: tagParam } : {});
    setSelected(new Set());
    setSelecting(false);
  }, [libraryId, tagParam]);

  // Reset paging when the library or filters change, otherwise page 3 of one
  // library carries over into a library that only has one page.
  useEffect(() => setOffset(0), [libraryId, query, sort, readingOnly, filters]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);

    // Debounced so typing in the search box does not fire a request per keystroke.
    const timer = setTimeout(async () => {
      try {
        if (readingOnly) {
          // Everything you're partway through, most recent first, one card per comic series.
          const rows = await api.continueItems({ limit: 200, everywhere: true });
          if (cancelled) return;
          const seen = new Set<number>();
          const needle = query.trim().toLowerCase();
          const visible = rows.filter((i) => {
            if (needle && !`${i.title} ${(i.authors ?? []).join(" ")} ${i.series_name ?? ""}`.toLowerCase().includes(needle)) return false;
            if (i.media_type !== "comic" || !i.series_id) return true;
            if (seen.has(i.series_id)) return false;
            seen.add(i.series_id);
            return true;
          });
          setItems(visible);
          setTotal(visible.length);
          setError(null);
          return;
        }
        const page = await api.items({
          library_id: libraryId,
          q: query || undefined,
          sort,
          // Newest first is what "recently added" means; titles read A–Z.
          order: sort === "added" || sort === "updated" || sort === "published" ? "desc" : "asc",
          // Comics show once per series, not once per chapter.
          collapse_series: library?.media_type === "comic" ? undefined : "true",
          limit: PAGE_SIZE,
          offset,
          ...filters,
        });
        if (cancelled) return;
        setItems(page.items);
        setTotal(page.total);
        setError(null);
      } catch (err) {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "Failed to load");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, query ? 250 : 0);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [libraryId, query, sort, offset, readingOnly, filters, reloadKey]);

  async function bulk(fn: () => Promise<unknown>, done: string) {
    try {
      await fn();
      setNote(done);
      setSelected(new Set());
      setReloadKey((k) => k + 1);
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "That didn't work");
    }
  }
  const ids = [...selected];

  return (
    <>
      <div className="toolbar">
        <h2>{readingOnly ? "In progress" : (library?.name ?? (libraryId ? "Library" : "Browse all"))}</h2>
        {library?.mine && <Link to="/my-libraries" className="chip chip-link">{library.shared ? "Yours, shared with everyone" : "Only you"}</Link>}
        {library?.owner && !library.mine && <span className="chip">Shared by {library.owner}</span>}
        {!readingOnly && (
          <>
            <input
              placeholder="Search title or author…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ minWidth: 240 }}
            />
            {library && (library.media_type === "comic" || library.media_type === "podcast") && (
              <select value={view} onChange={(e) => {
                const next = e.target.value as "items" | "series";
                setView(next);
                keepView(library, { view: next });
              }}>
                <option value="series">{library.media_type === "podcast" ? "Shows" : "Series"}</option>
                <option value="items">{library.media_type === "podcast" ? "Episodes" : "All volumes / chapters"}</option>
              </select>
            )}
            {view !== "series" && <select value={sort} onChange={(e) => { setSort(e.target.value); keepView(library, { sort: e.target.value }); }}>
              <option value="title">Title</option>
              <option value="updated">Recently updated</option>
              <option value="added">Recently added</option>
              <option value="published">{library?.media_type === "podcast" ? "Release date" : "Publication date"}</option>
              <option value="series">Series order</option>
            </select>}
            {view !== "series" && (
              <>
                <button className={activeFilters ? "primary" : ""} onClick={() => setShowFilters((f) => !f)}>
                  <Filter size={16} /> Filters{activeFilters ? ` · ${activeFilters}` : ""}
                </button>
                <button className={selecting ? "primary" : ""} onClick={() => { setSelecting((v) => !v); setSelected(new Set()); }}>
                  <CheckSquare size={16} /> Select
                </button>
                <div className="seg-toggle" role="group" aria-label="Layout">
                  <button className={layout === "grid" ? "on" : ""} title="Covers" onClick={() => switchLayout("grid")}><LayoutGrid size={16} /></button>
                  <button className={layout === "table" ? "on" : ""} title="Table" onClick={() => switchLayout("table")}><Table2 size={16} /></button>
                </div>
              </>
            )}
            {isAdmin && library && (
              <button className={scanning ? "danger" : ""} title={scanning ? "Stop the running scan" : "Look for new, changed and removed files in this library"} onClick={startScan}>
                <RefreshCw size={16} className={scanning ? "spin" : ""} /> {scanning ? "Cancel scan" : "Scan"}
              </button>
            )}
          </>
        )}
      </div>

      {showFilters && view !== "series" && (
        <div className="panel filter-panel">
          <label>
            My status
            <select value={filters.statuses ?? ""} onChange={(e) => setFilters((f) => ({ ...f, statuses: e.target.value || undefined }))}>
              <option value="">Any</option>
              {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label>
            Genre
            <select value={filters.tags ?? ""} onChange={(e) => setFilters((f) => ({ ...f, tags: e.target.value || undefined }))}>
              <option value="">Any</option>
              {facets?.tags.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
          <label>
            Format
            <select value={filters.formats ?? ""} onChange={(e) => setFilters((f) => ({ ...f, formats: e.target.value || undefined }))}>
              <option value="">Any</option>
              {facets?.formats.map((t) => <option key={t} value={t}>{t.toUpperCase()}</option>)}
            </select>
          </label>
          <label>
            My rating
            <select value={filters.min_rating ?? ""} onChange={(e) => setFilters((f) => ({ ...f, min_rating: e.target.value || undefined }))}>
              <option value="">Any</option>
              {[3, 4, 4.5, 5].map((n) => <option key={n} value={n}>{n}★ and up</option>)}
            </select>
          </label>
          {facets?.publishers && facets.publishers.length > 0 && (
            <label>
              Publisher
              <select value={filters.publishers ?? ""} onChange={(e) => setFilters((f) => ({ ...f, publishers: e.target.value || undefined }))}>
                <option value="">Any</option>
                {facets.publishers.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </label>
          )}
          {facets?.languages && facets.languages.length > 1 && (
            <label>
              Language
              <select value={filters.languages ?? ""} onChange={(e) => setFilters((f) => ({ ...f, languages: e.target.value || undefined }))}>
                <option value="">Any</option>
                {facets.languages.map((t) => <option key={t} value={t}>{languageName(t)}</option>)}
              </select>
            </label>
          )}
          <label>
            Author
            <input value={filters.authors ?? ""} onChange={(e) => setFilters((f) => ({ ...f, authors: e.target.value || undefined }))} placeholder="Name contains…" />
          </label>
          {activeFilters > 0 && <button onClick={() => setFilters({})}><X size={15} /> Clear</button>}
        </div>
      )}

      {selecting && (
        <div className="bulk-bar">
          <strong>{selected.size} selected</strong>
          <button onClick={() => setSelected(new Set(items.map((i) => i.id)))}>Select page</button>
          <button onClick={() => setSelected(new Set())} disabled={!selected.size}>Clear</button>
          <span className="spacer" />
          {selected.size > 0 && (
            <>
              <ShelfMenu itemIds={ids} onDone={(m) => setNote(`${m} (${ids.length} items)`)} />
              <select
                value=""
                onChange={(e) => e.target.value && bulk(() => api.setStatus(ids, { status: e.target.value }), `Marked ${ids.length} as “${STATUS_LABEL[e.target.value]}”.`)}
              >
                <option value="">Set status…</option>
                {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
              <button onClick={() => bulk(() => api.sendToKobo(ids), `Queued ${ids.length} for your Kobo: they download at its next sync.`)}>
                <Tablet size={15} /> Send to Kobo
              </button>
              <button onClick={() => bulk(() => api.refreshMetadata(ids), `Refreshing metadata for ${ids.length} in the background (see Activity, where you can cancel it).`)}>
                <RefreshCw size={15} /> Refresh metadata
              </button>
            </>
          )}
        </div>
      )}
      {note && <div className="notice">{note}</div>}

      {error && <div className="error">{error}</div>}
      {loading && <p className="muted">Loading…</p>}

      {view !== "series" && !loading && items.length === 0 && (
        <div className="notice">
          {readingOnly
            ? "Nothing in progress. Open a book and it will appear here."
            : query
              ? `No results for “${query}”.`
              : libraryId
                ? "Nothing here yet. Run a scan from Settings → Libraries (progress shows in Activity, top right)."
                : "Nothing here yet. Add a library in Settings → Libraries, then scan it."}
        </div>
      )}

      {view === "series" && library && library.media_type === "comic" ? (
        <SeriesLibrary library={library} query={query} />
      ) : view === "series" && library ? (
        <SeriesGrid libraryId={library.id} query={query} />
      ) : layout === "table" ? (
        <ItemTable items={items} selecting={selecting} selected={selected}
          onToggle={(id) => setSelected((set) => {
            const n = new Set(set);
            if (n.has(id)) n.delete(id);
            else n.add(id);
            return n;
          })} />
      ) : (
        <div className="grid">
          {items.map((item) =>
            selecting ? (
              <div
                key={item.id}
                className={`selectable${selected.has(item.id) ? " selected" : ""}`}
                onClickCapture={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  setSelected((set) => {
                    const n = new Set(set);
                    if (n.has(item.id)) n.delete(item.id);
                    else n.add(item.id);
                    return n;
                  });
                }}
              >
                <span className="select-tick">{selected.has(item.id) && <Check size={14} />}</span>
                <ItemCard item={item} />
              </div>
            ) : (
              <ItemCard key={item.id} item={item} />
            ),
          )}
        </div>
      )}

      {!readingOnly && view !== "series" && total > PAGE_SIZE && (
        <div className="row" style={{ marginTop: 24, justifyContent: "center" }}>
          <button disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}>
            Previous
          </button>
          <span className="muted">
            {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
          <button
            disabled={offset + PAGE_SIZE >= total}
            onClick={() => setOffset((o) => o + PAGE_SIZE)}
          >
            Next
          </button>
        </div>
      )}
    </>
  );
}

interface SeriesRow {
  id: number;
  name: string;
  item_count?: number;
  cover_item_id?: number | null;
}

/** A podcast library's shows, and one show's episodes: newest first. */
function SeriesGrid({ libraryId, query }: { libraryId: number; query: string }) {
  const [rows, setRows] = useState<SeriesRow[]>([]);
  const [selected, setSelected] = useState<SeriesRow | null>(null);
  const [items, setItems] = useState<Item[]>([]);

  useEffect(() => {
    const params = new URLSearchParams({ library_id: String(libraryId), limit: "200", sort: "released" });
    if (query) params.set("q", query);
    request<{ items: SeriesRow[] }>(`/series?${params}`)
      .then((r) => setRows(r.items))
      .catch(() => setRows([]));
  }, [libraryId, query]);

  useEffect(() => {
    if (!selected) return;
    api
      .items({ series_id: selected.id, sort: "published", order: "desc", limit: 200 })
      .then((p) => setItems(p.items))
      .catch(() => setItems([]));
  }, [selected]);

  if (selected) {
    return (
      <>
        <div className="row" style={{ marginBottom: 12 }}>
          <button onClick={() => setSelected(null)}>← All shows</button>
          <strong>{selected.name}</strong>
          <span className="muted">{items.length} {items.length === 1 ? "episode" : "episodes"}</span>
        </div>
        <div className="grid">
          {items.map((item) => (
            <ItemCard key={item.id} item={item} />
          ))}
        </div>
      </>
    );
  }
  return (
    <div className="grid">
      {rows.map((s) => (
        <button key={s.id} className="card series-card" onClick={() => setSelected(s)}>
          <SeriesCover series={s} />
          <div className="title">{s.name}</div>
          {s.item_count != null && <div className="byline">{s.item_count} {s.item_count === 1 ? "episode" : "episodes"}</div>}
        </button>
      ))}
    </div>
  );
}

function SeriesCover({ series }: { series: SeriesRow }) {
  const [item, setItem] = useState<Item | null>(null);
  useEffect(() => {
    api
      .items({ series_id: series.id, sort: "series", limit: 1 })
      .then((p) => setItem(p.items[0] ?? null))
      .catch(() => undefined);
  }, [series.id]);
  const url = item ? coverUrl(item) : null;
  return url ? <img className="cover" src={url} alt="" loading="lazy" /> : <GenCover title={series.name} />;
}


function languageName(code: string): string {
  try {
    return new Intl.DisplayNames(undefined, { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}

/** Calibre-Web style list: one row per book, sortable by the server's sort. */
function ItemTable({ items, selecting, selected, onToggle }: {
  items: Item[]; selecting: boolean; selected: Set<number>; onToggle: (id: number) => void;
}) {
  return (
    <div className="table-wrap">
      <table className="item-table">
        <thead>
          <tr>
            {selecting && <th />}
            <th>Title</th>
            <th>Author</th>
            <th>Series</th>
            <th>Year</th>
            <th>Publisher</th>
            <th>Language</th>
            <th>Format</th>
            <th>Progress</th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => {
            const pct = i.progress?.percent ?? 0;
            return (
              <tr key={i.id} className={selected.has(i.id) ? "selected" : ""} onClick={selecting ? () => onToggle(i.id) : undefined}>
                {selecting && <td><input type="checkbox" readOnly checked={selected.has(i.id)} /></td>}
                <td className="t-title">
                  {(() => {
                    const asSeries = i.media_type === "comic" && i.series_id && i.series_item_count;
                    const label = asSeries ? (i.series_name ?? i.title) : i.title;
                    return selecting ? label : <Link to={asSeries ? `/series/${i.series_id}` : `/item/${i.id}`}>{label}</Link>;
                  })()}
                  {i.series_item_count && i.series_item_count > 1 ? <span className="muted small"> · {i.series_item_count} items</span> : null}
                </td>
                <td>{i.authors.join(", ")}</td>
                <td>{i.series_name && !(i.media_type === "comic" && i.series_item_count) ? `${i.series_name}${i.series_index != null ? ` #${i.series_index}` : ""}` : ""}</td>
                <td>{i.year ?? ""}</td>
                <td>{i.publisher ?? ""}</td>
                <td>{i.language ? languageName(i.language) : ""}</td>
                <td className="t-fmt">{i.formats.map((f) => f.toUpperCase()).join(" ")}</td>
                <td>{pct > 0 ? (pct >= 99 ? "Finished" : `${Math.round(pct)}%`) : ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
