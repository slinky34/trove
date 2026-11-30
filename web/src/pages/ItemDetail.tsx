import { BookOpen, Clock, Download, Lock, Pencil, Play, RefreshCw, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { isAudio } from "../components/ItemCard";
import { EditMetadataDialog, FindMetadataDialog } from "../components/MetadataDialogs";
import {
  ApiError,
  api,
  bustCovers,
  coverUrl,
  fileUrl,
  formatDuration,
  type Highlight,
  type ItemDetail,
  type User,
} from "../lib/api";
import { usePlayer } from "../lib/player";

const COMIC_FORMATS = ["cbz", "cbr", "cb7", "zip", "rar", "7z"];

export default function ItemDetailPage({ user }: { user: User }) {
  const player = usePlayer();
  const [highlights, setHighlights] = useState<Highlight[]>([]);
  const { itemId } = useParams();
  const [item, setItem] = useState<ItemDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<null | "edit" | "find">(null);
  const [note, setNote] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const reload = () => setVersion((v) => v + 1);

  useEffect(() => {
    let cancelled = false;
    api
      .item(Number(itemId))
      .then((data) => !cancelled && setItem(data))
      .then(() => api.highlights(Number(itemId)))
      .then((rows) => !cancelled && rows && setHighlights(rows))
      .catch((err) => !cancelled && setError(err instanceof ApiError ? err.message : "Failed"));
    return () => {
      cancelled = true;
    };
  }, [itemId, version]);

  if (error) return <div className="error">{error}</div>;
  if (!item) return <p className="muted">Loading…</p>;

  const cover = coverUrl(item);
  const readable = item.formats.includes("epub") || item.formats.includes("kepub");
  const comic = item.formats.some((f) => COMIC_FORMATS.includes(f));
  const audio = isAudio(item);
  const percent = item.progress?.percent ?? 0;
  const description = item.media_type === "podcast"
    ? (item.description ?? "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim()
    : item.description;

  const refresh = async () => {
    setNote("Refreshing…");
    try {
      const m = await api.refreshItem(item.id);
      bustCovers();
      setNote(`Updated from ${m.provider_label ?? m.provider}.`);
      reload();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Refresh failed");
    }
  };
  const year = item.published_at ? new Date(item.published_at).getFullYear() : null;

  return (
    <>
      <div className="detail-hero">
        {cover && <div className="hero-backdrop" style={{ backgroundImage: `url("${cover}")` }} />}
        {cover ? (
          <img className={`detail-cover${audio ? " square" : ""}`} src={cover} alt="" />
        ) : (
          <div className={`detail-cover${audio ? " square" : ""}`} />
        )}
        <div className="detail-info">
          {item.series_name && (
            <div className="small" style={{ fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em" }}>
              {item.series_id ? <Link to={`/series/${item.series_id}`}>{item.series_name}</Link> : item.series_name}
              {item.series_index != null && <span className="muted"> · #{item.series_index}</span>}
            </div>
          )}
          <h2>{item.title}</h2>
          {item.subtitle && <div className="detail-sub">{item.subtitle}</div>}
          <div className="people">
            {item.authors.length ? <>by <strong>{item.authors.join(", ")}</strong></> : <span className="muted">Unknown author</span>}
            {item.narrators.length > 0 && <> · narrated by <strong>{item.narrators.join(", ")}</strong></>}
          </div>
          <div className="meta-chips">
            {year && <span className="badge">{year}</span>}
            {item.page_count != null && <span className="badge">{item.page_count} {item.media_type === "comic" ? "pages" : "sections"}</span>}
            {item.duration_seconds != null && <span className="badge"><Clock size={12} /> {formatDuration(item.duration_seconds)}</span>}
            {item.language && <span className="badge">{item.language}</span>}
            {item.formats.map((f) => <span key={f} className="badge" style={{ textTransform: "uppercase" }}>{f}</span>)}
            {item.metadata_locked && <span className="badge" title="Locked against automatic changes"><Lock size={12} /> Locked</span>}
          </div>
          {percent > 0 && (
            <div style={{ maxWidth: 420 }}>
              <div className="progress-bar"><div style={{ width: `${Math.min(100, percent)}%` }} /></div>
              <div className="muted small">{item.progress?.status === "finished" ? "Finished" : `${Math.round(percent)}% complete`}</div>
            </div>
          )}

          <div className="actions">
            {readable && (
              <Link to={`/read/${item.id}`}>
                <button className="primary big"><BookOpen size={18} /> {percent > 0 && percent < 97 ? `Continue · ${Math.round(percent)}%` : "Read"}</button>
              </Link>
            )}
            {comic && !readable && (
              <Link to={`/comic/${item.id}`}>
                <button className="primary big">
                  <BookOpen size={18} /> {percent > 0 && percent < 100 ? `Continue · page ${(item.progress?.page ?? 0) + 1}` : "Read"}
                </button>
              </Link>
            )}
            {audio && (item.formats.length > 0 || item.enclosure_url) && (
              <button className="primary big" onClick={() => void player.play(item.id)}>
                <Play size={18} fill="currentColor" /> {percent > 0 && percent < 99 ? `Resume · ${formatDuration(item.progress?.audio_position_seconds)}` : "Play"}
              </button>
            )}
            {item.media_type === "podcast" && item.formats.length === 0 && user.is_admin && (
              <button onClick={() => api.downloadEpisode(item.id).then(() => setNote("Downloading in the background."))}>
                <Download size={16} /> Download episode
              </button>
            )}
            {item.formats.map((fmt) => (
              <a key={fmt} href={fileUrl(item.id, fmt)} download>
                <button><Download size={16} /> {fmt.toUpperCase()}</button>
              </a>
            ))}
            <button onClick={() => setDialog("edit")}><Pencil size={16} /> Edit</button>
            <button onClick={() => setDialog("find")}><Search size={16} /> Find metadata</button>
            <button className="icon" title="Refresh metadata from its source" onClick={() => void refresh()}><RefreshCw size={16} /></button>
          </div>

          {item.tags.length > 0 && (
            <div className="row small" style={{ gap: 6 }}>
              {item.tags.map((t) => <span key={t} className="chip">{t}</span>)}
            </div>
          )}
        </div>
      </div>

      {note && <div className="notice">{note}</div>}
      {dialog === "find" && (
        <FindMetadataDialog
          item={item}
          onClose={() => setDialog(null)}
          onApplied={() => {
            setDialog(null);
            setNote("Metadata applied.");
            reload();
          }}
        />
      )}
      {dialog === "edit" && (
        <EditMetadataDialog
          item={item}
          onClose={() => setDialog(null)}
          onSaved={() => {
            setDialog(null);
            setNote("Saved. This item is locked against automatic changes.");
            reload();
          }}
        />
      )}

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(260px, 340px)", gap: 22, alignItems: "start" }} className="detail-body">
        <div>
          {description && (
            <div className="panel">
              <h3>About</h3>
              <p className="detail-desc" style={{ margin: 0 }}>{description}</p>
            </div>
          )}

          {item.chapters.length > 1 && (
            <details className="panel" open={item.chapters.length <= 30}>
              <summary>{item.chapters.length} chapters</summary>
              <ol className="chapters">
                {item.chapters.map((c, i) => (
                  <li key={i}>
                    <button className="linklike" onClick={() => void player.play(item.id, c.start)}>{c.title}</button>
                    <span className="muted small"> {formatDuration(c.start)}</span>
                  </li>
                ))}
              </ol>
            </details>
          )}

          {highlights.length > 0 && (
            <details className="panel">
              <summary>{highlights.length} highlights</summary>
              {highlights.map((h) => (
                <blockquote key={h.id} className="highlight">
                  {h.text}
                  {h.note && <div className="muted small">Note: {h.note}</div>}
                  <div className="muted small">{[h.chapter, h.source].filter(Boolean).join(" · ")}</div>
                </blockquote>
              ))}
            </details>
          )}
        </div>

        <div className="panel">
          <h3>Details</h3>
          <dl className="meta-table">
            {item.authors.length > 0 && <><dt>{item.media_type === "comic" ? "Writers" : "Authors"}</dt><dd>{item.authors.join(", ")}</dd></>}
            {item.narrators.length > 0 && <><dt>Narrators</dt><dd>{item.narrators.join(", ")}</dd></>}
            {item.series_name && <><dt>Series</dt><dd>{item.series_name}{item.series_index != null ? ` #${item.series_index}` : ""}</dd></>}
            {item.publisher && <><dt>Publisher</dt><dd>{item.publisher}</dd></>}
            {year && <><dt>Published</dt><dd>{year}</dd></>}
            {item.language && <><dt>Language</dt><dd>{item.language}</dd></>}
            {item.isbn13 && <><dt>ISBN</dt><dd>{item.isbn13}</dd></>}
            {item.duration_seconds != null && <><dt>Length</dt><dd>{formatDuration(item.duration_seconds)}</dd></>}
            {item.page_count != null && <><dt>Pages</dt><dd>{item.page_count}</dd></>}
            <dt>Added</dt><dd>{new Date(item.added_at).toLocaleDateString()}</dd>
          </dl>
          {item.files.length > 0 && (
            <>
              <h4>Files</h4>
              {item.files.map((f) => (
                <div key={f.id} className="small" style={{ padding: "6px 0", borderTop: "1px solid var(--border)" }}>
                  <span className="badge" style={{ textTransform: "uppercase" }}>{f.fmt}</span>{" "}
                  <span className="muted">{(f.size_bytes / 1048576).toFixed(1)} MB{f.missing ? " · missing" : ""}</span>
                </div>
              ))}
            </>
          )}
        </div>
      </div>
    </>
  );
}
