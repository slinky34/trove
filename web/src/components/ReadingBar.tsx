/**
 * "Now reading": a small floating bar on every page (except Home, which has
 * its own) with the book you're in the middle of and a Resume button.
 * Hidden while audio plays (the player bar takes that spot) and for the rest
 * of the session once closed.
 */
import { Play, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import { api, coverUrl, hitCover, type Item, seriesCoverUrl } from "../lib/api";
import { useMusic } from "../lib/music";
import { usePlayer } from "../lib/player";
import { openPath } from "./ItemCard";

const HIDDEN = "trove.readingbar.hidden";

export default function ReadingBar() {
  const { pathname } = useLocation();
  const player = usePlayer();
  const songs = useMusic();
  const [item, setItem] = useState<Item | null>(null);
  const [hidden, setHidden] = useState(() => sessionStorage.getItem(HIDDEN) === "1");

  useEffect(() => {
    if (hidden) return;
    let cancelled = false;
    api.continueItems({ limit: 6 })
      .then((rows) => {
        if (cancelled) return;
        setItem(rows.find((i) => i.media_type !== "audiobook" && i.media_type !== "podcast") ?? null);
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [pathname, hidden]);

  if (hidden || !item || player.item || songs.queue.length || pathname === "/" || pathname.startsWith("/music")) return null;
  const open = openPath(item) ?? `/item/${item.id}`;
  if (pathname === open) return null;
  const comicSeries = item.media_type === "comic" && item.series_id;
  const cover = comicSeries ? seriesCoverUrl(item.series_id!) : hitCover(coverUrl(item));
  const title = comicSeries && item.series_name ? item.series_name : item.title;
  const pct = Math.round(item.progress?.percent ?? 0);
  return (
    <div className="readbar" role="region" aria-label="Now reading">
      <Link to={`/item/${item.id}`} className="readbar-meta">
        {cover ? <img src={cover} alt="" /> : <span className="readbar-ph" />}
        <span className="readbar-text">
          <b>{title}</b>
          <span className="muted small">{comicSeries ? item.title : `${pct}% read`}</span>
          <span className="readbar-progress"><span style={{ width: `${pct}%` }} /></span>
        </span>
      </Link>
      <Link to={open} className="button primary-link readbar-go"><Play size={15} /> Resume</Link>
      <button className="icon ghost" title="Hide until next visit" onClick={() => { sessionStorage.setItem(HIDDEN, "1"); setHidden(true); }}>
        <X size={16} />
      </button>
    </div>
  );
}
