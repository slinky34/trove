import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError, api, coverUrl, type Item } from "../lib/api";

const PAGE_SIZE = 60;

export default function LibraryPage({ readingOnly = false }: { readingOnly?: boolean }) {
  const { libraryId } = useParams();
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
        <h2>{readingOnly ? "Continue reading" : "Library"}</h2>
        {!readingOnly && (
          <>
            <input
              placeholder="Search title or author…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ minWidth: 240 }}
            />
            <select value={sort} onChange={(e) => setSort(e.target.value)}>
              <option value="title">Title</option>
              <option value="added">Recently added</option>
              <option value="published">Publication date</option>
              <option value="series">Series order</option>
            </select>
          </>
        )}
      </div>

      {error && <div className="error">{error}</div>}
      {loading && <p className="muted">Loading…</p>}

      {!loading && items.length === 0 && (
        <div className="notice">
          {readingOnly
            ? "Nothing in progress. Open a book and it will appear here."
            : query
              ? `No results for “${query}”.`
              : "This library is empty. Add a library in Settings, then run a scan."}
        </div>
      )}

      <div className="grid">
        {items.map((item) => (
          <ItemCard key={item.id} item={item} />
        ))}
      </div>

      {!readingOnly && total > PAGE_SIZE && (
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

function ItemCard({ item }: { item: Item }) {
  const cover = coverUrl(item);
  const percent = item.progress?.percent ?? 0;
  return (
    <Link className="card" to={`/item/${item.id}`}>
      {cover ? (
        <img className="cover" src={cover} alt="" loading="lazy" />
      ) : (
        <div className="cover">{item.title}</div>
      )}
      <div className="title">{item.title}</div>
      <div className="byline">{item.authors.join(", ") || "Unknown author"}</div>
      {percent > 0 && (
        <div className="progress-bar">
          <div style={{ width: `${Math.min(100, percent)}%` }} />
        </div>
      )}
    </Link>
  );
}
