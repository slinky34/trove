import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError, api, coverUrl, fileUrl, type ItemDetail } from "../lib/api";

export default function ItemDetailPage() {
  const { itemId } = useParams();
  const [item, setItem] = useState<ItemDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .item(Number(itemId))
      .then((data) => !cancelled && setItem(data))
      .catch((err) => !cancelled && setError(err instanceof ApiError ? err.message : "Failed"));
    return () => {
      cancelled = true;
    };
  }, [itemId]);

  if (error) return <div className="error">{error}</div>;
  if (!item) return <p className="muted">Loading…</p>;

  const cover = coverUrl(item);
  const readable = item.formats.includes("epub") || item.formats.includes("kepub");
  const percent = item.progress?.percent ?? 0;

  return (
    <>
      <div className="toolbar">
        <h2>{item.title}</h2>
      </div>

      <div style={{ display: "flex", gap: 28, flexWrap: "wrap" }}>
        <div style={{ width: 220, flex: "0 0 220px" }}>
          {cover ? (
            <img className="cover" src={cover} alt="" style={{ width: "100%" }} />
          ) : (
            <div className="cover">No cover</div>
          )}
        </div>

        <div style={{ flex: 1, minWidth: 280 }}>
          {item.subtitle && <p className="muted" style={{ marginTop: 0 }}>{item.subtitle}</p>}
          <p>
            <strong>{item.authors.join(", ") || "Unknown author"}</strong>
            {item.narrators.length > 0 && (
              <span className="muted"> · narrated by {item.narrators.join(", ")}</span>
            )}
          </p>

          {item.series_name && (
            <p className="muted">
              {item.series_name}
              {item.series_index != null && ` #${item.series_index}`}
            </p>
          )}

          <div className="row" style={{ margin: "16px 0" }}>
            {readable && (
              <Link to={`/read/${item.id}`}>
                <button className="primary">
                  {percent > 0 ? `Continue (${Math.round(percent)}%)` : "Read"}
                </button>
              </Link>
            )}
            {item.formats.map((fmt) => (
              <a key={fmt} href={fileUrl(item.id, fmt)} download>
                <button>Download .{fmt}</button>
              </a>
            ))}
          </div>

          {item.description && (
            <div className="panel">
              <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>{item.description}</p>
            </div>
          )}

          <dl className="muted" style={{ fontSize: 13, lineHeight: 1.9 }}>
            {item.publisher && <div>Publisher: {item.publisher}</div>}
            {item.published_at && (
              <div>Published: {new Date(item.published_at).getFullYear()}</div>
            )}
            {item.page_count != null && <div>Length: {item.page_count} sections</div>}
            {item.language && <div>Language: {item.language}</div>}
            {item.isbn13 && <div>ISBN: {item.isbn13}</div>}
            {item.tags.length > 0 && <div>Tags: {item.tags.join(", ")}</div>}
          </dl>
        </div>
      </div>
    </>
  );
}
