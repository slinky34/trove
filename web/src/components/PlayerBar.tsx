import { Pause, Play, RotateCcw, RotateCw, SkipBack, SkipForward, X } from "lucide-react";
import { Link } from "react-router-dom";

import { coverUrl, formatDuration } from "../lib/api";
import { usePlayer } from "../lib/player";

const RATES = [0.8, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5];

export default function PlayerBar() {
  const p = usePlayer();
  if (!p.item) return null;
  const cover = coverUrl(p.item);
  const pct = p.duration ? (p.position / p.duration) * 100 : 0;
  const chapters = p.info?.chapters ?? [];

  function prevChapter() {
    const before = chapters.filter((c) => c.start < p.position - 3);
    p.seek(before.length ? before[before.length - 1].start : 0);
  }
  function nextChapter() {
    const next = chapters.find((c) => c.start > p.position + 1);
    if (next) p.seek(next.start);
  }

  return (
    <div className="playerbar">
      <Link to={`/item/${p.item.id}`} className="pb-meta">
        {cover ? <img src={cover} alt="" /> : <div className="pb-nocover" />}
        <div>
          <div className="pb-title">{p.item.title}</div>
          <div className="pb-sub">{p.chapter?.title ?? (p.item.authors.join(", ") || p.item.series_name)}</div>
        </div>
      </Link>
      <div className="pb-controls">
        <div className="row" style={{ justifyContent: "center", gap: 6 }}>
          {chapters.length > 1 && <button className="icon" title="Previous chapter" onClick={prevChapter}><SkipBack size={18} /></button>}
          <button className="icon" title="Back 15s" onClick={() => p.skip(-15)}><RotateCcw size={18} /></button>
          <button className="icon play" title={p.playing ? "Pause" : "Play"} onClick={p.toggle}>
            {p.playing ? <Pause size={20} fill="currentColor" /> : <Play size={20} fill="currentColor" />}
          </button>
          <button className="icon" title="Forward 30s" onClick={() => p.skip(30)}><RotateCw size={18} /></button>
          {chapters.length > 1 && <button className="icon" title="Next chapter" onClick={nextChapter}><SkipForward size={18} /></button>}
        </div>
        <div className="pb-seek">
          <span>{formatDuration(p.position)}</span>
          <input
            type="range"
            min={0}
            max={p.duration || 1}
            step={1}
            value={Math.min(p.position, p.duration || 0)}
            onChange={(e) => p.seek(Number(e.target.value))}
            style={{ ["--pct" as string]: `${pct}%` }}
          />
          <span>-{formatDuration(Math.max(0, p.duration - p.position))}</span>
        </div>
      </div>
      <div className="pb-right">
        <select value={p.rate} onChange={(e) => p.setRate(Number(e.target.value))} title="Speed">
          {RATES.map((r) => (
            <option key={r} value={r}>{r}×</option>
          ))}
        </select>
        {chapters.length > 1 && (
          <select
            value={p.chapter ? chapters.indexOf(p.chapter) : 0}
            onChange={(e) => p.seek(chapters[Number(e.target.value)].start)}
            title="Chapters"
            style={{ maxWidth: 160 }}
          >
            {chapters.map((c, i) => (
              <option key={i} value={i}>{c.title}</option>
            ))}
          </select>
        )}
        <button className="icon" title="Close player" onClick={p.close}><X size={18} /></button>
      </div>
    </div>
  );
}
