import { Moon, Pause, Play, RotateCcw, RotateCw, SkipBack, SkipForward, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { coverUrl, formatDuration } from "../lib/api";
import { usePlayer } from "../lib/player";

const RATES = [0.8, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5];

type Sleep = { until: number } | { chapterEnd: number } | null;

/** Sleep timer (Audiobookshelf style): pause after N minutes or at the end of the chapter. */
function SleepTimer() {
  const p = usePlayer();
  const [sleep, setSleep] = useState<Sleep>(null);
  const [open, setOpen] = useState(false);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    if (!sleep) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [sleep]);

  useEffect(() => {
    if (!sleep || !p.playing) return;
    const hit = "until" in sleep ? now >= sleep.until : p.position >= sleep.chapterEnd - 0.5;
    if (hit) {
      p.toggle();
      setSleep(null);
    }
  }, [now, p.position, sleep, p]);

  const chapters = p.info?.chapters ?? [];
  const nextStart = chapters.find((c) => c.start > p.position + 1)?.start ?? p.duration;
  const left = sleep && "until" in sleep ? Math.max(0, Math.round((sleep.until - now) / 1000)) : null;

  const pick = (s: Sleep) => {
    setSleep(s);
    setOpen(false);
  };
  return (
    <div className="sleep-menu">
      <button className="icon" title="Sleep timer" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Moon size={18} fill={sleep ? "currentColor" : "none"} />
      </button>
      {sleep && (
        <span className="sleep-badge">{left !== null ? formatDuration(left) : "ch. end"}</span>
      )}
      {open && (
        <div className="pop">
          {[5, 10, 15, 30, 45, 60, 90].map((m) => (
            <button key={m} onClick={() => pick({ until: Date.now() + m * 60_000 })}>{m} minutes</button>
          ))}
          <button onClick={() => pick({ chapterEnd: nextStart })}>End of chapter</button>
          {sleep && <button onClick={() => pick(null)}>Turn off</button>}
        </div>
      )}
    </div>
  );
}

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
        <SleepTimer />
        <button className="icon" title="Close player" onClick={p.close}><X size={18} /></button>
      </div>
    </div>
  );
}
