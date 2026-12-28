import { Bookmark, BookmarkCheck, ChevronLeft, Hand, ListOrdered, SkipBack, SkipForward, X } from "lucide-react";
/**
 * Comic / manga / manhwa reader.
 *
 * Pages stream one at a time from /items/:id/pages/:n, so opening a 300 MB
 * archive costs one image, not the whole file. Three modes:
 *   ltr     — western comics, one page at a time
 *   rtl     — manga: tapping/arrowing left goes forward
 *   webtoon — manhwa/manhua: one continuous vertical strip
 * Paged modes can show two-page spreads (cover on its own, wide pages alone).
 * The mode is remembered per series (falling back to the last one used).
 * Controls (Tap + scroll, Tap only, Scroll only): taps on the edges turn pages
 * (paged) or scroll a screen (vertical); the wheel, a trackpad swipe or a finger
 * swipe turn pages. Vertical mode always scrolls freely.
 * Bookmarks ("page:<n>" on the chapter) are listed for the whole series; picking one
 * opens /comic/<chapter>?page=<n>.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import { readerPath } from "../components/ItemCard";
import { api, type BookmarkRow, type ItemDetail, pageUrl } from "../lib/api";
import { LeaveReader, useLeaveReader } from "../lib/leaveReader";

type Mode = "ltr" | "rtl" | "webtoon";
type Fit = "height" | "width" | "original";

function modeKey(item: ItemDetail) {
  return item.series_id ? `trove.comicmode.series.${item.series_id}` : "trove.comicmode";
}

/** Room for two pages side by side. Some folding phones are a little taller than wide when open. */
const openWide = () => window.innerWidth >= 600 && window.innerWidth > window.innerHeight * 0.85;

/** Set by the app around the page, on a phone that folds. */
const folds = () => document.documentElement.classList.contains("foldable");

export default function ComicReader() {
  const { itemId } = useParams();
  const id = Number(itemId);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const startPage = params.get("page");
  const [marks, setMarks] = useState<BookmarkRow[]>([]);
  const [showMarks, setShowMarks] = useState(false);
  const [item, setItem] = useState<ItemDetail | null>(null);
  const home = item?.series_id ? `/series/${item.series_id}` : `/item/${id}`;
  const leave = useLeaveReader(home, !!item);
  // While the pages are on their way: the chapter's name and how long it's been.
  const [waiting, setWaiting] = useState<{ title: string; since: number } | null>(null);
  const [, setTick] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [count, setCount] = useState(0);
  const [page, setPage] = useState(0);
  const [mode, setMode] = useState<Mode>("ltr");
  const [fit, setFit] = useState<Fit>(() => (localStorage.getItem("trove.comicfit") as Fit) || "height");
  const [chrome, setChrome] = useState(true);
  // A folding phone (its app says so) shows one page folded and two when it's open wide,
  // unless you've asked for one. Everywhere else it's one page until you ask for two.
  const [foldable, setFoldable] = useState(folds);
  const [open, setOpen] = useState(openWide);
  const [asked, setAsked] = useState(() => localStorage.getItem("trove.comicdouble"));
  const double = foldable ? open && asked !== "0" : asked === "1";
  useEffect(() => {
    const look = () => { setOpen(openWide()); setFoldable(folds()); };
    window.addEventListener("resize", look);
    return () => window.removeEventListener("resize", look);
  }, []);
  // How you move through a chapter: edge taps turn a page (paged) or scroll a screen
  // (vertical); scrolling means the wheel, trackpad and finger swipes turn pages.
  type Controls = "both" | "tap" | "scroll";
  const [controls, setControls] = useState<Controls>(() => {
    const saved = localStorage.getItem("trove.comiccontrols") as Controls | null;
    if (saved === "both" || saved === "tap" || saved === "scroll") return saved;
    return localStorage.getItem("trove.comictap") === "0" ? "scroll" : "both";
  });
  const tapNav = controls !== "scroll";
  // The tap-zone guide: shown the first time tap controls are on, after switching
  // controls or mode, and from the hand button in the top bar.
  const [guide, setGuide] = useState(() => controls !== "scroll" && !localStorage.getItem("trove.comicguide.seen2"));
  function closeGuide() {
    setGuide(false);
    localStorage.setItem("trove.comicguide.seen2", "1");
  }
  const scrollNav = controls !== "tap";
  const wheelAt = useRef(0);
  const wheelSum = useRef(0);
  const touch = useRef<{ x: number; y: number } | null>(null);
  const [wide, setWide] = useState<Set<number>>(() => new Set());
  const [error, setError] = useState<string | null>(null);
  const strip = useRef<HTMLDivElement | null>(null);
  /** The move a tap started, and when it last moved the page. */
  const glide = useRef<{ to: number; direction: number } | null>(null);
  const glidedAt = useRef(-1000);
  /** When a finger's scroll last moved the page, in the same clock as events. */
  const scrolledAt = useRef(-1000);
  const [siblings, setSiblings] = useState<{ prev: number | null; next: number | null; nextLabel: string | null }>({
    prev: null,
    next: null,
    nextLabel: null,
  });
  const saveTimer = useRef<number | undefined>(undefined);

  // Paint the whole page black while reading, so Safari never shows the light
  // page background below the reader (its toolbar area at the bottom).
  useEffect(() => {
    const root = document.documentElement;
    const meta = document.querySelector('meta[name="theme-color"]');
    const prev = meta?.getAttribute("content");
    root.classList.add("comic-open");
    meta?.setAttribute("content", "#000000");
    return () => {
      root.classList.remove("comic-open");
      if (meta && prev) meta.setAttribute("content", prev);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    setItem(null);
    setWaiting({ title: "", since: Date.now() });
    api
      .item(id)
      .then(async (detail) => {
        // Not a comic archive (an EPUB or PDF chapter, or audio): open it in its own reader.
        const path = readerPath(detail) ?? `/item/${detail.id}`;
        if (!path.startsWith("/comic/")) {
          if (!cancelled) navigate(path, { replace: true });
          return;
        }
        if (!cancelled) setWaiting((w) => ({ title: detail.title, since: w?.since ?? Date.now() }));
        const pages = await api.pageCount(id);
        if (cancelled) return;
        setWaiting(null);
        setItem(detail);
        setCount(pages.count);
        const saved =
          (localStorage.getItem(modeKey(detail)) as Mode) || (localStorage.getItem("trove.comicmode") as Mode);
        if (saved) setMode(saved);
        if (detail.series_id) {
          api
            .seriesDetail(detail.series_id)
            .then((sd) => {
              const order = [...sd.volumes, ...sd.chapters, ...sd.specials];
              const i = order.findIndex((e) => e.id === detail.id);
              const nxt = i >= 0 ? order[i + 1] : undefined;
              if (nxt && !cancelled) {
                // Get the next chapter ready while this one is read: the server
                // fetches its page list (slow for online sources) and the first
                // pages land in the browser cache.
                window.setTimeout(() => {
                  if (cancelled) return;
                  api.pageCount(nxt.id).then((n) => {
                    for (let p = 0; p < Math.min(2, n.count); p++) new Image().src = pageUrl(nxt.id, p);
                  }).catch(() => undefined);
                }, 1500);
              }
              setSiblings({
                prev: i > 0 ? order[i - 1].id : null,
                next: nxt ? nxt.id : null,
                nextLabel: nxt ? (nxt.kind === "volume" ? `Vol. ${nxt.number}` : nxt.kind === "chapter" ? `Ch. ${nxt.number}` : nxt.title) : null,
              });
            })
            .catch(() => undefined);
        } else {
          setSiblings({ prev: null, next: null, nextLabel: null });
        }
        const resume = detail.progress?.page ?? 0;
        const wanted = startPage !== null && /^\d+$/.test(startPage) ? Number(startPage) : null;
        const first = wanted ?? (detail.progress?.status === "finished" ? 0 : resume);
        setPage(Math.min(first, Math.max(0, pages.count - 1)));
        (detail.series_id ? api.seriesBookmarks(detail.series_id) : api.bookmarks(detail.id))
          .then((rows) => !cancelled && setMarks(rows))
          .catch(() => undefined);
      })
      .catch((err) => {
        if (cancelled) return;
        setWaiting(null);
        setError(String(err?.message ?? err));
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, navigate, attempt]);

  // Count the seconds on the waiting screen.
  useEffect(() => {
    if (!waiting) return;
    const t = window.setInterval(() => setTick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, [waiting]);

  // Save progress, debounced, whenever the page changes.
  const saveNow = useRef<() => void>(() => undefined);
  useEffect(() => {
    // Moving to another chapter: finish the old one's save, and don't give its page to the new one.
    if (!item || !count || item.id !== id) { saveNow.current(); return; }
    window.clearTimeout(saveTimer.current);
    saveNow.current = () => {
      window.clearTimeout(saveTimer.current);
      saveNow.current = () => undefined;
      const percent = count > 1 ? (page / (count - 1)) * 100 : 100;
      void api
        .setProgress(id, {
          page,
          percent: Math.round(percent * 10) / 10,
          status: page >= count - 1 ? "finished" : "reading",
          source: "web",
        })
        .catch(() => undefined);
    };
    saveTimer.current = window.setTimeout(() => saveNow.current(), 600);
  }, [page, count, item, id]);
  // Leaving, or putting the device away, within that moment must not lose the page.
  useEffect(() => {
    const onHide = () => { if (document.hidden) saveNow.current(); };
    document.addEventListener("visibilitychange", onHide);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      saveNow.current();
    };
  }, []);

  const isDouble = double && mode !== "webtoon";
  // Pages on screen: the cover and wide (landscape) pages stand alone.
  const canPair = (p: number) => p > 0 && p + 1 < count && !wide.has(p) && !wide.has(p + 1);
  const shown = isDouble && canPair(page) ? 2 : 1;

  const go = useCallback(
    (rawDelta: number) => {
      let delta = rawDelta;
      if (isDouble) {
        if (rawDelta > 0) delta = shown;
        else delta = page - 2 >= 1 && canPair(page - 2) ? -2 : -1;
      }
      const last = page + shown - 1;
      // Kavita-style continuous reading: paging past the end opens the next chapter.
      if (delta > 0 && last >= count - 1 && siblings.next) {
        navigate(`/comic/${siblings.next}`, { replace: true });
        return;
      }
      if (delta < 0 && page === 0 && siblings.prev) {
        navigate(`/comic/${siblings.prev}`, { replace: true });
        return;
      }
      setPage((p) => Math.max(0, Math.min(count - 1, p + delta)));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [count, page, siblings, navigate, isDouble, shown, wide],
  );
  const forward = useCallback(() => go(1), [go]);
  const back = useCallback(() => go(-1), [go]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      if (e.key === "b" && !e.metaKey && !e.ctrlKey) {
        toggleMark();
        return;
      }
      if (mode === "webtoon") {
        // Space / Page keys move a screen at a time; the arrows scroll natively.
        if (e.key === " " || e.key === "PageDown") { e.preventDefault(); scrollScreen(e.shiftKey && e.key === " " ? -1 : 1); }
        else if (e.key === "PageUp") { e.preventDefault(); scrollScreen(-1); }
        else if (e.key === "Escape") leave();
        return;
      }
      if (e.key === "ArrowRight" || e.key === "d") (mode === "rtl" ? back : forward)();
      else if (e.key === "ArrowLeft" || e.key === "a") (mode === "rtl" ? forward : back)();
      else if (e.key === " " || e.key === "PageDown") forward();
      else if (e.key === "PageUp") back();
      else if (e.key === "Escape") leave();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, forward, back, leave, siblings, page, marks, item]);

  // Webtoon: work out the current page from scroll position.
  useEffect(() => {
    if (mode !== "webtoon" || !strip.current) return;
    const el = strip.current;
    el.focus({ preventScroll: true }); // so the arrow keys scroll the strip
    const target = el.querySelector<HTMLImageElement>(`img[data-index="${page}"]`);
    target?.scrollIntoView({ block: "start" });
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setPage(Number((entry.target as HTMLElement).dataset.index));
        }
      },
      { root: el, rootMargin: "-45% 0px -45% 0px" },
    );
    el.querySelectorAll("img").forEach((img) => io.observe(img));
    return () => io.disconnect();
    // Re-run only when switching into webtoon or when a chapter arrives. Going by the
    // page count alone missed a next chapter with just as many pages.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, count, item]);

  /** The page slider. In vertical mode the strip has to scroll there too;
   * the scroll watcher above then keeps the number in step. */
  function jumpTo(n: number) {
    setPage(n);
    if (mode === "webtoon" && strip.current) {
      strip.current.querySelector<HTMLImageElement>(`img[data-index="${n}"]`)?.scrollIntoView({ block: "start" });
    }
  }

  function changeMode(next: Mode) {
    setMode(next);
    if (tapNav) setGuide(true);
    if (item) {
      localStorage.setItem(modeKey(item), next);
      localStorage.setItem("trove.comicmode", next);
    }
  }

  function toggleDouble() {
    const next = double ? "0" : "1";
    localStorage.setItem("trove.comicdouble", next);
    setAsked(next);
  }

  const markWide = (i: number) => (e: React.SyntheticEvent<HTMLImageElement>) => {
    const img = e.currentTarget;
    if (img.naturalWidth > img.naturalHeight * 1.1 && !wide.has(i)) setWide((w) => new Set(w).add(i));
  };

  function changeFit(next: Fit) {
    setFit(next);
    localStorage.setItem("trove.comicfit", next);
  }

  /** Vertical mode: move about a screen, keeping a little overlap so no line is skipped.
   * Going down from the very bottom opens the next chapter. */
  function scrollScreen(direction: number) {
    const el = strip.current;
    if (!el) return;
    const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 4;
    if (direction > 0 && atBottom && siblings.next) {
      navigate(`/comic/${siblings.next}`, { replace: true });
      return;
    }
    // Animated by hand: smooth scrollBy on a scrolling element is unreliable on iPad Safari.
    const from = el.scrollTop;
    // A second tap before the first has finished goes on from where that one was heading.
    const base = glide.current && glide.current.direction === direction ? glide.current.to : from;
    const to = Math.max(0, Math.min(el.scrollHeight - el.clientHeight, base + direction * el.clientHeight * 0.85));
    const mine = { to, direction };
    glide.current = mine;
    // Timed from the first frame: a frame's own time can be earlier than now, which started the move backwards.
    let started: number | null = null;
    const step = (now: number) => {
      if (glide.current !== mine) return; // a finger took over, or another tap
      started ??= now;
      const t = Math.min(1, (now - started) / 220);
      el.scrollTop = from + (to - from) * (1 - (1 - t) * (1 - t));
      glidedAt.current = now;
      if (t < 1) requestAnimationFrame(step);
      else glide.current = null;
    };
    requestAnimationFrame(step);
  }

  function onScroll(e: React.UIEvent<HTMLDivElement>) {
    if (!glide.current && e.timeStamp - glidedAt.current > 50) scrolledAt.current = e.timeStamp;
  }

  /** A tap, read from pointer events rather than "click": Safari on iPad doesn't
   * always turn a touch on a scrolling area into a click, and pointer events also
   * tell a tap (short, still) from the start of a scroll or swipe. */
  const tapStart = useRef<{ x: number; y: number; at: number; id: number } | null>(null);
  function tapHandlers(onTapAt: (x: number, y: number, el: HTMLDivElement) => void) {
    return {
      onPointerDown: (e: React.PointerEvent<HTMLDivElement>) => {
        if (!e.isPrimary || (e.pointerType === "mouse" && e.button !== 0)) return;
        // Touching a page that's still moving stops it. That isn't a tap.
        if (e.pointerType !== "mouse" && e.timeStamp - scrolledAt.current < 120) {
          tapStart.current = null;
          return;
        }
        tapStart.current = { x: e.clientX, y: e.clientY, at: Date.now(), id: e.pointerId };
      },
      onPointerUp: (e: React.PointerEvent<HTMLDivElement>) => {
        const start = tapStart.current;
        tapStart.current = null;
        if (!start || start.id !== e.pointerId) return;
        if ((e.target as HTMLElement).closest("button, a, input, select")) return;
        const moved = Math.hypot(e.clientX - start.x, e.clientY - start.y);
        if (moved > 12 || Date.now() - start.at > 600) return; // a scroll, swipe or long press
        onTapAt(e.clientX, e.clientY, e.currentTarget);
      },
      onPointerCancel: () => {
        tapStart.current = null; // the browser took over to scroll
        glide.current = null;
      },
    };
  }

  /** Vertical mode, like Suwayomi: tap the left side to go back a screen, the right
   * side to go forward, the middle for the menu bars. */
  function onStripTap(clientX: number, _y: number) {
    if (!tapNav) {
      setChrome((c) => !c);
      return;
    }
    const x = clientX / window.innerWidth;
    if (x < 0.35) scrollScreen(-1);
    else if (x > 0.65) scrollScreen(1);
    else setChrome((c) => !c);
  }

  /** Paged mode: the wheel or a two-finger swipe turns pages. A page taller than the
   * screen (fit width, original size) scrolls first and turns at its edge. */
  function onWheel(e: React.WheelEvent<HTMLDivElement>) {
    if (!scrollNav) return;
    const el = e.currentTarget;
    const horizontal = Math.abs(e.deltaX) > Math.abs(e.deltaY);
    if (!horizontal) {
      const canDown = el.scrollTop + el.clientHeight < el.scrollHeight - 2;
      const canUp = el.scrollTop > 2;
      if ((e.deltaY > 0 && canDown) || (e.deltaY < 0 && canUp)) return;
    }
    const now = Date.now();
    if (now - wheelAt.current < 450) return; // one turn per flick, not per wheel event
    wheelSum.current += horizontal ? e.deltaX : e.deltaY;
    if (Math.abs(wheelSum.current) < 40) return;
    const ahead = wheelSum.current > 0;
    wheelSum.current = 0;
    wheelAt.current = now;
    // A sideways swipe follows the reading direction; up/down is always back/forward.
    if (horizontal && mode === "rtl") (ahead ? back : forward)();
    else (ahead ? forward : back)();
    if (!horizontal) el.scrollTop = 0;
  }

  function onTouchStart(e: React.TouchEvent) {
    const t = e.touches[0];
    touch.current = e.touches.length === 1 ? { x: t.clientX, y: t.clientY } : null;
  }

  /** Paged mode: swipe sideways to turn, like a phone reader app. */
  function onTouchEnd(e: React.TouchEvent) {
    const start = touch.current;
    touch.current = null;
    if (!scrollNav || !start || e.changedTouches.length !== 1) return;
    const dx = e.changedTouches[0].clientX - start.x;
    const dy = e.changedTouches[0].clientY - start.y;
    if (Math.abs(dx) < 50 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
    // Swiping left reveals the next page in left-to-right reading, the previous in manga.
    if (mode === "rtl") (dx < 0 ? back : forward)();
    else (dx < 0 ? forward : back)();
  }

  const pageMark = (p: number) => marks.find((m) => m.item_id === id && m.locator === `page:${p}`);
  const currentMark = pageMark(page);

  async function toggleMark() {
    if (!item || !count) return;
    if (currentMark) {
      setMarks((ms) => ms.filter((m) => m.id !== currentMark.id));
      await api.deleteBookmark(currentMark.id).catch(() => undefined);
      return;
    }
    try {
      const made = await api.addBookmark(id, {
        locator: `page:${page}`,
        title: `Page ${page + 1}`,
        percent: Math.round(((page + 1) / count) * 1000) / 10,
      });
      setMarks((ms) => [...ms, { ...made, item_title: item.title, series_index: item.series_index ?? null }]);
    } catch {
      /* stays unmarked */
    }
  }

  function openMark(m: BookmarkRow) {
    const n = Number(m.locator.replace(/^page:/, ""));
    setShowMarks(false);
    if (m.item_id === id) jumpTo(Math.min(n, Math.max(0, count - 1)));
    else navigate(`/comic/${m.item_id}?page=${n}`, { replace: true });
  }

  function changeControls(next: Controls) {
    setControls(next);
    localStorage.setItem("trove.comiccontrols", next);
    if (next !== "scroll") setGuide(true);
  }

  function onTap(clientX: number, _y: number, el: HTMLDivElement) {
    const rect = el.getBoundingClientRect();
    const x = (clientX - rect.left) / rect.width;
    if (!tapNav || (x > 0.35 && x < 0.65)) {
      setChrome((c) => !c);
      return;
    }
    const leftSide = x <= 0.35;
    if (mode === "rtl") (leftSide ? forward : back)();
    else (leftSide ? back : forward)();
  }

  if (error || !item || item.id !== id) {
    const secs = waiting ? Math.floor((Date.now() - waiting.since) / 1000) : 0;
    return (
      <div className="centered">
        <div className="comic-wait">
          {waiting?.title && <div className="comic-wait-title">{waiting.title}</div>}
          {error ? (
            <div className="error">{error}</div>
          ) : (
            <>
              <div className="comic-wait-spinner" aria-hidden />
              <div className="muted">
                {waiting?.title ? "Getting the pages" : "Opening the chapter"}{secs >= 3 ? `… ${secs}s` : "…"}
              </div>
              {secs >= 12 && (
                <div className="muted small">Chapters from online sources can take a while the first time. The next chapter gets ready while you read.</div>
              )}
            </>
          )}
          {(error || secs >= 12) && (
            <div className="row" style={{ justifyContent: "center" }}>
              <button onClick={leave}>Back</button>
              <button className="primary" onClick={() => setAttempt((a) => a + 1)}>Try again</button>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="comic">
      {chrome && (
        <header className="comic-bar">
          <LeaveReader to={home} title="Back"><ChevronLeft size={18} /></LeaveReader>
          <strong className="comic-title">{item.title}</strong>
          <span className="spacer" />
          <button disabled={!siblings.prev} onClick={() => siblings.prev && navigate(`/comic/${siblings.prev}`, { replace: true })} title="Previous chapter">
            <SkipBack size={16} />
          </button>
          <button disabled={!siblings.next} onClick={() => siblings.next && navigate(`/comic/${siblings.next}`, { replace: true })} title="Next chapter">
            <SkipForward size={16} />
          </button>
          <button className={currentMark ? "primary" : ""} onClick={() => void toggleMark()} title={currentMark ? "Remove this page's bookmark (B)" : "Bookmark this page (B)"}>
            {currentMark ? <BookmarkCheck size={16} /> : <Bookmark size={16} />}
          </button>
          <button onClick={() => setShowMarks((v) => !v)} title="Bookmarks in this series">
            <ListOrdered size={16} /> {marks.length || ""}
          </button>
          <select value={mode} onChange={(e) => changeMode(e.target.value as Mode)} title="Reading mode">
            <option value="ltr">Left to right</option>
            <option value="rtl">Right to left (manga)</option>
            <option value="webtoon">Vertical (webtoon)</option>
          </select>
          {mode !== "webtoon" && (!foldable || open) && (
            <button className={double ? "primary" : ""} onClick={toggleDouble} title="Two-page spreads">
              {double ? "Two pages" : "One page"}
            </button>
          )}
          {tapNav && (
            <button onClick={() => setGuide(true)} title="Show where to tap">
              <Hand size={16} />
            </button>
          )}
          <select
            value={controls}
            onChange={(e) => changeControls(e.target.value as Controls)}
            title={mode === "webtoon"
              ? "Tap the left or right side to move a screen, scroll freely, or both"
              : "Tap the sides to turn pages, turn them with the wheel or a swipe, or both"}
          >
            <option value="both">Tap + scroll</option>
            <option value="tap">Tap only</option>
            <option value="scroll">Scroll only</option>
          </select>
          {mode !== "webtoon" && (
            <select value={fit} onChange={(e) => changeFit(e.target.value as Fit)} title="Fit">
              <option value="height">Fit height</option>
              <option value="width">Fit width</option>
              <option value="original">Original size</option>
            </select>
          )}
        </header>
      )}

      {mode === "webtoon" ? (
        <div className="webtoon" ref={strip} tabIndex={-1} onScroll={onScroll} {...tapHandlers(onStripTap)}>
          {Array.from({ length: count }, (_, i) => (
            <img key={i} data-index={i} src={pageUrl(id, i)} alt={`Page ${i + 1}`} loading="lazy"
              onLoad={(e) => { e.currentTarget.dataset.ready = ""; }} />
          ))}
          {siblings.next && (
            <button
              className="primary big next-chapter"
              onClick={(e) => {
                e.stopPropagation();
                navigate(`/comic/${siblings.next}`, { replace: true });
              }}
            >
              Next: {siblings.nextLabel} →
            </button>
          )}
        </div>
      ) : (
        <div
          className={`comic-stage fit-${fit}`}
          onScroll={onScroll}
          {...tapHandlers(onTap)}
          onWheel={onWheel}
          onTouchStart={onTouchStart}
          onTouchEnd={onTouchEnd}
        >
          {count > 0 && shown === 2 ? (
            <div className="comic-spread" style={{ flexDirection: mode === "rtl" ? "row-reverse" : "row" }}>
              <img key={page} src={pageUrl(id, page)} alt={`Page ${page + 1}`} onLoad={markWide(page)} />
              <img key={page + 1} src={pageUrl(id, page + 1)} alt={`Page ${page + 2}`} onLoad={markWide(page + 1)} />
            </div>
          ) : (
            count > 0 && <img key={page} src={pageUrl(id, page)} alt={`Page ${page + 1}`} onLoad={markWide(page)} />
          )}
          {/* Preload the next pages so turning is instant. */}
          <div style={{ display: "none" }}>
            {[1, 2, 3].map((d) =>
              page + d < count ? <img key={page + d} src={pageUrl(id, page + d)} alt="" /> : null,
            )}
          </div>
        </div>
      )}

      {guide && tapNav && (
        <TapGuide mode={mode} scroll={scrollNav} onClose={closeGuide} />
      )}

      {showMarks && (
        <aside className="comic-marks">
          <div className="row">
            <strong style={{ flex: 1 }}>Bookmarks</strong>
            <button className="icon ghost" onClick={() => setShowMarks(false)} title="Close"><X size={16} /></button>
          </div>
          {marks.length === 0 && <p className="small">None yet. Tap the bookmark button (or press B) on a page to save it.</p>}
          {marks.map((m) => (
            <div key={m.id} className={`comic-mark${m.item_id === id ? " here" : ""}`}>
              <button className="ghost" onClick={() => openMark(m)} style={{ flex: 1, textAlign: "left" }}>
                <div>{m.item_title ?? item.title}</div>
                <div className="small muted">Page {Number(m.locator.replace(/^page:/, "")) + 1}</div>
              </button>
              <button
                className="icon ghost"
                title="Remove bookmark"
                onClick={() => {
                  setMarks((ms) => ms.filter((x) => x.id !== m.id));
                  void api.deleteBookmark(m.id).catch(() => undefined);
                }}
              >
                <X size={14} />
              </button>
            </div>
          ))}
        </aside>
      )}

      {chrome && (
        <footer className="comic-bar">
          <span>
            {shown === 2 ? `${page + 1}–${page + 2}` : page + 1} / {count}
          </span>
          <input
            type="range"
            min={0}
            max={Math.max(0, count - 1)}
            value={page}
            onChange={(e) => jumpTo(Number(e.target.value))}
            style={{ flex: 1, direction: mode === "rtl" ? "rtl" : "ltr" }}
          />
          {page + shown - 1 >= count - 1 && siblings.next && (
            <Link to={`/comic/${siblings.next}`} replace>
              <button className="primary">Next: {siblings.nextLabel} →</button>
            </Link>
          )}
        </footer>
      )}
    </div>
  );
}

/** A see-through map of the tap zones over the page; any tap closes it. */
function TapGuide({ mode, scroll, onClose }: { mode: Mode; scroll: boolean; onClose: () => void }) {
  const vertical = mode === "webtoon";
  const zones = vertical
    ? [["Back a screen", "side"], ["Show / hide menu", "mid"], ["Forward a screen", "side"]]
    : mode === "rtl"
      ? [["Next page", "side"], ["Show / hide menu", "mid"], ["Previous page", "side"]]
      : [["Previous page", "side"], ["Show / hide menu", "mid"], ["Next page", "side"]];
  const extra = scroll
    ? vertical ? "You can also scroll normally." : "You can also swipe or scroll to turn pages."
    : null;
  return (
    <div
      className="tap-guide cols"
      role="dialog"
      aria-label="Where to tap"
      onClick={onClose}
    >
      {zones.map(([label, kind], i) => (
        <div key={i} className={`tap-zone ${kind}`}>
          <span>{label}</span>
        </div>
      ))}
      <div className="tap-guide-note">
        {extra && <div>{extra}</div>}
        <div className="muted">Tap anywhere to close · the hand button shows this again</div>
      </div>
    </div>
  );
}
