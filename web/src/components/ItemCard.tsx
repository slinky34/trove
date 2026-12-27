import { Check, Play } from "lucide-react";
import { Link } from "react-router-dom";

import { coverUrl, formatDuration, type Item, seriesCoverUrl, byline } from "../lib/api";
import { usePlayer } from "../lib/player";
import { isDone, STATUS_LABEL } from "./Shelves";
import QuickEdit from "./QuickEdit";
import GenCover from "./GenCover";

export const isAudio = (item: { media_type: string }) =>
  item.media_type === "audiobook" || item.media_type === "podcast";

const ARCHIVES = ["cbz", "zip", "cbr", "rar", "cb7", "7z"];

/**
 * Which reader opens a file. A chapter in a comic library can be an EPUB or
 * PDF (web novels, light novels), so go by the files, not the library type.
 */
export function readerPath(item: { id: number; media_type: string; formats?: string[]; streamed?: boolean }): string | null {
  const f = item.formats ?? [];
  if (f.some((x) => ARCHIVES.includes(x))) return `/comic/${item.id}`;
  if (f.includes("epub") || f.includes("kepub")) return `/read/${item.id}`;
  if (f.includes("pdf")) return `/pdf/${item.id}`;
  if (item.media_type === "comic" && (item.streamed || f.length === 0)) return `/comic/${item.id}`;
  return null;
}

/** Where tapping a chapter goes: its reader, or its detail page (audio, other files). */
export const chapterPath = (item: { id: number; media_type: string; formats?: string[]; streamed?: boolean }) =>
  readerPath(item) ?? `/item/${item.id}`;

export function openPath(item: Item): string | null {
  if (item.media_type === "comic") return readerPath(item);
  if (item.media_type === "book" && (item.formats.includes("epub") || item.formats.includes("kepub")))
    return `/read/${item.id}`;
  if (item.media_type === "book" && item.formats.includes("cbz")) return `/comic/${item.id}`;
  if (item.media_type === "book" && item.formats.includes("pdf")) return `/pdf/${item.id}`;
  return null;
}

export default function ItemCard({ item, wide = false }: { item: Item; wide?: boolean }) {
  // A comic chapter's own "cover" is just its first page: show the series cover.
  const cover = item.media_type === "comic" && item.series_id ? seriesCoverUrl(item.series_id) : coverUrl(item);
  const percent = item.progress?.percent ?? 0;
  const player = usePlayer();
  const audio = isAudio(item);
  const square = audio;
  // Comics open their series page, like Kavita's On Deck.
  const href = item.media_type === "comic" && item.series_id ? `/series/${item.series_id}` : `/item/${item.id}`;
  const asSeries = item.series_item_count != null && item.series_id != null;
  if (asSeries) {
    return (
      <div className="card">
        <Link to={`/series/${item.series_id}`} className="card-link">
          <div className="cover-wrap">
            <img className="cover" src={seriesCoverUrl(item.series_id!)} alt="" loading="lazy" />
            <QuickEdit seriesId={item.series_id!} />
          </div>
          <div className="title">{item.series_name ?? item.title}</div>
          <div className="byline">{item.series_item_count} {item.series_item_count === 1 ? "chapter" : "chapters"}</div>
        </Link>
      </div>
    );
  }
  const finished = isDone(item.progress?.status);
  const fmt = item.formats[0];
  return (
    <div className={`card${wide ? " wide" : ""}`}>
      <Link to={href} className="card-link">
        <div className="cover-wrap">
          {cover ? (
            <img className={`cover${square ? " square" : ""}`} src={cover} alt="" loading="lazy" />
          ) : (
            <GenCover title={item.title} author={item.authors[0]} square={square} />
          )}
          {fmt && !audio && <span className="format-badge">{fmt}</span>}
          <QuickEdit itemId={item.id} />
          {finished && <span className="read-badge" title={STATUS_LABEL[item.progress!.status]}><Check size={14} /></span>}
          {percent > 0 && !finished && (
            <div className="cover-progress"><div style={{ width: `${Math.min(100, percent)}%` }} /></div>
          )}
        </div>
      </Link>
      {audio && (
        <button className="card-play" title="Play" onClick={() => void player.play(item.id)}>
          <Play size={18} fill="currentColor" />
        </button>
      )}
      <Link to={href} className="card-link">
        <div className="title">{item.media_type === "comic" && item.series_name ? item.series_name : item.title}</div>
        <div className="byline">
          {item.media_type === "podcast"
            ? [item.published_at && new Date(item.published_at).toLocaleDateString(), formatDuration(item.duration_seconds)].filter(Boolean).join(" · ")
            : item.media_type === "comic" && item.series_name
              ? item.title
              : byline(item.authors) || item.series_name || "Unknown"}
        </div>
      </Link>
    </div>
  );
}
