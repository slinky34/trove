import { Check } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, type Library, seriesCoverUrl, type SeriesCard } from "../lib/api";
import { keepView, savedView } from "../lib/libraryView";
import QuickEdit from "./QuickEdit";
import GenCover from "./GenCover";

const PAGE = 60;

/** Kavita-style library: series cards with unread badges, filters and sorting. */
export default function SeriesLibrary({ library, query }: { library: Library; query: string }) {
  const libraryId = library.id;
  const [params, setParams] = useSearchParams();
  const [rows, setRows] = useState<SeriesCard[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [genres, setGenres] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const sort = params.get("sort") ?? savedView(library).series_sort ?? "name";
  const read = params.get("read") ?? "";
  const genre = params.get("genre") ?? "";
  const status = params.get("status") ?? "";

  function setParam(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  useEffect(() => {
    api.seriesGenres(libraryId).then(setGenres).catch(() => setGenres([]));
  }, [libraryId]);
  useEffect(() => setOffset(0), [libraryId, query, sort, read, genre, status]);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const t = setTimeout(() => {
      api
        .seriesList({ library_id: libraryId, q: query || undefined, sort, read: read || undefined,
          genre: genre || undefined, status: status || undefined, limit: PAGE, offset })
        .then((p) => {
          if (cancelled) return;
          setRows(p.items);
          setTotal(p.total);
        })
        .catch(() => !cancelled && setRows([]))
        .finally(() => !cancelled && setLoading(false));
    }, query ? 250 : 0);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [libraryId, query, sort, read, genre, status, offset]);

  return (
    <>
      <div className="row filters">
        <select value={sort} onChange={(e) => { keepView(library, { series_sort: e.target.value }); setParam("sort", e.target.value); }}>
          <option value="name">Sort: A–Z</option>
          <option value="added">Sort: recently added</option>
          <option value="updated">Sort: recently updated</option>
        </select>
        <select value={read} onChange={(e) => setParam("read", e.target.value)}>
          <option value="">Any read status</option>
          <option value="unread">Unread</option>
          <option value="reading">In progress</option>
          <option value="read">Read</option>
        </select>
        <select value={status} onChange={(e) => setParam("status", e.target.value)}>
          <option value="">Any status</option>
          <option value="ongoing">Ongoing</option>
          <option value="completed">Completed</option>
          <option value="hiatus">Hiatus</option>
          <option value="cancelled">Cancelled</option>
        </select>
        {genres.length > 0 && (
          <select value={genre} onChange={(e) => setParam("genre", e.target.value)}>
            <option value="">Any genre</option>
            {genres.map((g) => (
              <option key={g} value={g}>{g}</option>
            ))}
          </select>
        )}
        <span className="muted small">{total} series</span>
      </div>
      {loading && <p className="muted">Loading…</p>}
      {!loading && rows.length === 0 && <div className="notice">No series match.</div>}
      <div className="grid">
        {rows.map((s) => (
          <Link key={s.id} to={`/series/${s.id}`} className="card series-card">
            <div className="cover-wrap">
              {s.has_cover ? (
                <img className="cover" src={seriesCoverUrl(s.id)} alt="" loading="lazy" />
              ) : (
                <GenCover title={s.name} />
              )}
              <QuickEdit seriesId={s.id} />
              {s.unread_count > 0 && <span className="unread-badge" title="Unread">{s.unread_count}</span>}
              {s.unread_count === 0 && s.item_count > 0 && <span className="read-badge" title="All read"><Check size={14} /></span>}
              {s.percent > 0 && s.percent < 100 && (
                <div className="cover-progress"><div style={{ width: `${s.percent}%` }} /></div>
              )}
            </div>
            <div className="title">{s.name}</div>
            <div className="byline">
              {s.item_count} {s.item_count === 1 ? "item" : "items"}
              {s.status ? ` · ${s.status}` : ""}
            </div>
          </Link>
        ))}
      </div>
      {total > PAGE && (
        <div className="row" style={{ marginTop: 24, justifyContent: "center" }}>
          <button disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - PAGE))}>Previous</button>
          <span className="muted">{offset + 1}–{Math.min(offset + PAGE, total)} of {total}</span>
          <button disabled={offset + PAGE >= total} onClick={() => setOffset((o) => o + PAGE)}>Next</button>
        </div>
      )}
    </>
  );
}
