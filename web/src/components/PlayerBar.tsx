import { Bookmark, ChevronDown, ListMusic, ListOrdered, Moon, Pause, Play, RotateCcw, RotateCw, SkipBack, SkipForward, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api, type BookmarkRow, coverUrl, formatDuration } from "../lib/api";
import { usePlayer } from "../lib/player";

const RATES = [0.8, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5];

/** True on phone-sized screens (the player turns into a mini bar + full-screen sheet). */
function usePhone(): boolean {
  const query = "(max-width: 760px)";
  const [phone, setPhone] = useState(() => typeof window !== "undefined" && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setPhone(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return phone;
}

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

/** Up-next queue popover. */
function QueueMenu() {
  const p = usePlayer();
  const [open, setOpen] = useState(false);
  return (
    <div className="sleep-menu">
      <button className="icon" title="Up next" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <ListMusic size={18} />
      </button>
      {p.queue.length > 0 && <span className="sleep-badge">{p.queue.length}</span>}
      {open && (
        <div className="pop" style={{ minWidth: 260 }}>
          <div className="muted small" style={{ padding: "4px 8px" }}>Up next</div>
          {p.queue.length === 0 && <div className="muted small" style={{ padding: "4px 8px 8px" }}>Nothing queued. Use “Add to queue” on an audiobook or episode.</div>}
          {p.queue.map((e) => (
            <div key={e.id} className="row" style={{ gap: 4 }}>
              <button style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }} onClick={() => { p.dequeue(e.id); void p.play(e.id); setOpen(false); }}>
                {e.title}
              </button>
              <button className="icon" title="Remove" onClick={() => p.dequeue(e.id)}><X size={14} /></button>
            </div>
          ))}
          {p.queue.length > 0 && <button onClick={p.clearQueue}>Clear queue</button>}
        </div>
      )}
    </div>
  );
}

/** Bookmarks at audio positions. */
/** Chapters: always there, so a book without any says so (and where to get them). */
function ChaptersMenu() {
  const p = usePlayer();
  const [open, setOpen] = useState(false);
  if (!p.item) return null;
  const chapters = p.info?.chapters ?? [];
  const current = p.chapter ? chapters.indexOf(p.chapter) : -1;
  return (
    <div className="sleep-menu">
      <button className="icon" title="Chapters" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <ListOrdered size={18} />
      </button>
      {open && (
        <div className="pop chapters-pop">
          {chapters.length > 1 ? (
            chapters.map((c, i) => (
              <button key={i} className={i === current ? "on" : ""} onClick={() => { p.seek(c.start); setOpen(false); }}>
                <span className="ch-title">{c.title}</span>
                <span className="muted small">{formatDuration(c.start)}</span>
              </button>
            ))
          ) : (
            <div className="muted small" style={{ padding: "8px 10px", maxWidth: 260 }}>
              This audiobook's file has no chapters.{" "}
              <Link to={`/item/${p.item.id}`} onClick={() => setOpen(false)}>Find them from Audible</Link> on its page
              (Audiobook tools → Chapters).
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function BookmarkMenu() {
  const p = usePlayer();
  const [open, setOpen] = useState(false);
  const [marks, setMarks] = useState<BookmarkRow[]>([]);
  const itemId = p.item?.id;
  const load = async (): Promise<void> => {
    if (!itemId) return;
    try {
      const b = await api.bookmarks(itemId);
      setMarks(b.filter((m) => m.locator.startsWith("audio:")));
    } catch {
      /* ignore */
    }
  };
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [itemId]);
  if (!itemId) return null;

  async function add() {
    const at = Math.floor(p.position);
    await api.addBookmark(itemId!, {
      locator: `audio:${at}`,
      title: `${p.chapter?.title ? `${p.chapter.title} · ` : ""}${formatDuration(at)}`,
      percent: p.duration ? Math.min(100, (at / p.duration) * 100) : undefined,
    });
    void load();
    setOpen(true);
  }
  return (
    <div className="sleep-menu">
      <button className="icon" title="Bookmarks" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <Bookmark size={18} fill={marks.length ? "currentColor" : "none"} />
      </button>
      {open && (
        <div className="pop" style={{ minWidth: 260 }}>
          <button onClick={() => void add()}><Bookmark size={14} /> Bookmark {formatDuration(p.position)}</button>
          {marks.map((m) => (
            <div key={m.id} className="row" style={{ gap: 4 }}>
              <button style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }} onClick={() => p.seek(Number(m.locator.slice(6)))}>
                {m.title ?? m.locator}
              </button>
              <button className="icon" title="Delete" onClick={() => api.deleteBookmark(m.id).then(load)}><Trash2 size={14} /></button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** "Elizabeth Stephens", not "Elizabeth Stephens, Elizabeth Stephens, Vitruvian Sound NYC - producer":
 * each name once, credits like "- producer" or "(narrator)" left off, at most two names. */
function byline(authors: string[]): string {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const raw of authors) {
    if (/\s[-–]\s*(producer|publisher|editor|translator)\b|\((producer|publisher)\)/i.test(raw)) continue;
    const name = raw.replace(/\s*[-–(].*$/, "").trim();
    if (name && !seen.has(name.toLowerCase())) { seen.add(name.toLowerCase()); names.push(name); }
  }
  return names.length > 2 ? `${names.slice(0, 2).join(", ")} +${names.length - 2}` : names.join(", ");
}

export default function PlayerBar() {
  const p = usePlayer();
  const phone = usePhone();
  const [sheet, setSheet] = useState(false);
  useEffect(() => {
    if (!p.item) setSheet(false);
  }, [p.item]);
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

  const seek = (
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
  );

  if (phone) {
    // Phones: a slim bar above the tab bar; tap it for the full player.
    return (
      <>
        <div className="playerbar mini" onClick={() => setSheet(true)} role="button" aria-label="Open player">
          <div className="mini-progress"><div style={{ width: `${pct}%` }} /></div>
          {cover ? <img src={cover} alt="" /> : <div className="pb-nocover" />}
          <div className="mini-text">
            <div className="pb-title">{p.item.title}</div>
            <div className="pb-sub">{p.chapter?.title ?? (byline(p.item.authors) || p.item.series_name)}</div>
          </div>
          <button className="icon" title="Back 15s" onClick={(e) => { e.stopPropagation(); p.skip(-15); }}><RotateCcw size={20} /></button>
          <button className="icon play" title={p.playing ? "Pause" : "Play"} onClick={(e) => { e.stopPropagation(); p.toggle(); }}>
            {p.playing ? <Pause size={20} fill="currentColor" /> : <Play size={20} fill="currentColor" />}
          </button>
        </div>
        {sheet && (
          <div className="now-playing" role="dialog" aria-label="Now playing">
            <div className="np-backdrop" style={cover ? { backgroundImage: `url("${cover}")` } : undefined} />
            <header>
              <button className="icon" title="Close" onClick={() => setSheet(false)}><ChevronDown size={26} /></button>
              <span>Now playing</span>
              <button className="icon" title="Stop and close the player" onClick={() => { setSheet(false); p.close(); }}><X size={22} /></button>
            </header>
            <div className="np-cover">{cover ? <img src={cover} alt="" /> : <div className="pb-nocover" />}</div>
            <Link to={`/item/${p.item.id}`} className="np-title" onClick={() => setSheet(false)}>{p.item.title}</Link>
            <div className="np-sub">{p.chapter?.title ?? (byline(p.item.authors) || p.item.series_name)}</div>
            {seek}
            <div className="np-controls">
              <button className="icon" title="Previous chapter" disabled={chapters.length < 2} onClick={prevChapter}><SkipBack size={26} /></button>
              <button className="icon" title="Back 15s" onClick={() => p.skip(-15)}><RotateCcw size={28} /></button>
              <button className="icon play" title={p.playing ? "Pause" : "Play"} onClick={p.toggle}>
                {p.playing ? <Pause size={34} fill="currentColor" /> : <Play size={34} fill="currentColor" />}
              </button>
              <button className="icon" title="Forward 30s" onClick={() => p.skip(30)}><RotateCw size={28} /></button>
              <button className="icon" title="Next chapter" disabled={chapters.length < 2} onClick={nextChapter}><SkipForward size={26} /></button>
            </div>
            <div className="np-tools">
              <select value={p.rate} onChange={(e) => p.setRate(Number(e.target.value))} title="Speed">
                {RATES.map((r) => (
                  <option key={r} value={r}>{r}×</option>
                ))}
              </select>
              <BookmarkMenu />
              <QueueMenu />
              <SleepTimer />
            </div>
            {chapters.length > 1 && (
              <div className="np-chapters">
                {chapters.map((c, i) => (
                  <button key={i} className={p.chapter === c ? "on" : ""} onClick={() => p.seek(c.start)}>
                    <span>{c.title}</span>
                    <span className="muted">{formatDuration(c.start)}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </>
    );
  }

  return (
    <div className="playerbar">
      <Link to={`/item/${p.item.id}`} className="pb-meta">
        {cover ? <img src={cover} alt="" /> : <div className="pb-nocover" />}
        <div>
          <div className="pb-title">{p.item.title}</div>
          <div className="pb-sub">{p.chapter?.title ?? (byline(p.item.authors) || p.item.series_name)}</div>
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
        {seek}
      </div>
      <div className="pb-right">
        <select value={p.rate} onChange={(e) => p.setRate(Number(e.target.value))} title="Speed">
          {RATES.map((r) => (
            <option key={r} value={r}>{r}×</option>
          ))}
        </select>
        <ChaptersMenu />
        <BookmarkMenu />
        <QueueMenu />
        <SleepTimer />
        <button className="icon" title="Close player" onClick={p.close}><X size={18} /></button>
      </div>
    </div>
  );
}
