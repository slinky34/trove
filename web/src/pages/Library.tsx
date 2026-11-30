import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import ItemCard from "../components/ItemCard";
import SeriesLibrary from "../components/SeriesLibrary";
import { ApiError, api, coverUrl, type Item, type Library, request } from "../lib/api";

const PAGE_SIZE = 60;

export default function LibraryPage({
  readingOnly = false,
  libraries = [],
}: {
  readingOnly?: boolean;
  libraries?: Library[];
}) {
  const { libraryId } = useParams();
  const library = libraries.find((l) => String(l.id) === libraryId);
  const [itemView, setView] = useState<"items" | "series" | null>(null);
  // Comic libraries open on series (Kavita-style); everything else on items.
  const view = itemView ?? (library?.media_type === "comic" ? "series" : "items");
  const [items, setItems] = useState<Item[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("title");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  // Reset paging when the library or filters change, otherwise page 3 of one
  // library carries over into a library that only has one page.
  useEffect(() => setOffset(0), [libraryId, query, sort, readingOnly]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);

    // Debounced so typing in the search box does not fire a request per keystroke.
    const timer = setTimeout(async () => {
      try {
        const page = await api.items({
          library_id: libraryId,
          q: query || undefined,
          sort,
          // Newest first is what "recently added" means; titles read A–Z.
          order: sort === "added" || sort === "published" ? "desc" : "asc",
          // Comics show once per series, not once per chapter.
          collapse_series: library?.media_type === "comic" ? undefined : "true",
          limit: PAGE_SIZE,
          offset,
        });
        if (cancelled) return;
        const visible = readingOnly
          ? page.items.filter((i) => i.progress && i.progress.percent > 0 && i.progress.percent < 97)
          : page.items;
        setItems(visible);
        setTotal(readingOnly ? visible.length : page.total);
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
  }, [libraryId, query, sort, offset, readingOnly]);

  return (
    <>
      <div className="toolbar">
        <h2>{readingOnly ? "Continue reading" : (library?.name ?? (libraryId ? "Library" : "Browse all"))}</h2>
        {!readingOnly && (
          <>
            <input
              placeholder="Search title or author…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ minWidth: 240 }}
            />
            {library && (library.media_type === "comic" || library.media_type === "podcast") && (
              <select value={view} onChange={(e) => setView(e.target.value as "items" | "series")}>
                <option value="series">{library.media_type === "podcast" ? "Shows" : "Series"}</option>
                <option value="items">{library.media_type === "podcast" ? "Episodes" : "All volumes / chapters"}</option>
              </select>
            )}
            {view !== "series" && <select value={sort} onChange={(e) => setSort(e.target.value)}>
              <option value="title">Title</option>
              <option value="added">Recently added</option>
              <option value="published">Publication date</option>
              <option value="series">Series order</option>
            </select>}
          </>
        )}
      </div>

      {error && <div className="error">{error}</div>}
      {loading && <p className="muted">Loading…</p>}

      {view !== "series" && !loading && items.length === 0 && (
        <div className="notice">
          {readingOnly
            ? "Nothing in progress. Open a book and it will appear here."
            : query
              ? `No results for “${query}”.`
              : "This library is empty. Add a library in Settings, then run a scan."}
        </div>
      )}

      {view === "series" && library && library.media_type === "comic" ? (
        <SeriesLibrary libraryId={library.id} query={query} />
      ) : view === "series" && library ? (
        <SeriesGrid libraryId={library.id} query={query} />
      ) : (
        <div className="grid">
          {items.map((item) => (
            <ItemCard key={item.id} item={item} />
          ))}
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

function SeriesGrid({ libraryId, query }: { libraryId: number; query: string }) {
  const [rows, setRows] = useState<SeriesRow[]>([]);
  const [selected, setSelected] = useState<SeriesRow | null>(null);
  const [items, setItems] = useState<Item[]>([]);

  useEffect(() => {
    const params = new URLSearchParams({ library_id: String(libraryId), limit: "200" });
    if (query) params.set("q", query);
    request<{ items: SeriesRow[] }>(`/series?${params}`)
      .then((r) => setRows(r.items))
      .catch(() => setRows([]));
  }, [libraryId, query]);

  useEffect(() => {
    if (!selected) return;
    api
      .items({ series_id: selected.id, sort: "series", limit: 200 })
      .then((p) => setItems(p.items))
      .catch(() => setItems([]));
  }, [selected]);

  if (selected) {
    return (
      <>
        <div className="row" style={{ marginBottom: 12 }}>
          <button onClick={() => setSelected(null)}>← All series</button>
          <strong>{selected.name}</strong>
          <span className="muted">{items.length} items</span>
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
          {s.item_count != null && <div className="byline">{s.item_count} items</div>}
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
  return url ? <img className="cover" src={url} alt="" loading="lazy" /> : <div className="cover">{series.name}</div>;
}
