import { ChevronLeft, SkipBack, SkipForward } from "lucide-react";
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
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { readerPath } from "../components/ItemCard";
import { api, type ItemDetail, pageUrl } from "../lib/api";

type Mode = "ltr" | "rtl" | "webtoon";
type Fit = "height" | "width" | "original";

function modeKey(item: ItemDetail) {
  return item.series_id ? `trove.comicmode.series.${item.series_id}` : "trove.comicmode";
}

export default function ComicReader() {
  const { itemId } = useParams();
  const id = Number(itemId);
  const navigate = useNavigate();
  const [item, setItem] = useState<ItemDetail | null>(null);
  const [count, setCount] = useState(0);
  const [page, setPage] = useState(0);
  const [mode, setMode] = useState<Mode>("ltr");
  const [fit, setFit] = useState<Fit>(() => (localStorage.getItem("trove.comicfit") as Fit) || "height");
  const [chrome, setChrome] = useState(true);
  const [double, setDouble] = useState(() => localStorage.getItem("trove.comicdouble") === "1");
  const [wide, setWide] = useState<Set<number>>(() => new Set());
  const [error, setError] = useState<string | null>(null);
  const strip = useRef<HTMLDivElement | null>(null);
  const [siblings, setSiblings] = useState<{ prev: number | null; next: number | null; nextLabel: string | null }>({
    prev: null,
    next: null,
    nextLabel: null,
  });
  const saveTimer = useRef<number | undefined>(undefined);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    setItem(null);
    api
      .item(id)
      .then(async (detail) => {
        // Not a comic archive (an EPUB or PDF chapter, or audio): open it in its own reader.
        const path = readerPath(detail) ?? `/item/${detail.id}`;
        if (!path.startsWith("/comic/")) {
          if (!cancelled) navigate(path, { replace: true });
          return;
        }
        const pages = await api.pageCount(id);
        if (cancelled) return;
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
        setPage(detail.progress?.status === "finished" ? 0 : Math.min(resume, Math.max(0, pages.count - 1)));
      })
      .catch((err) => setError(String(err?.message ?? err)));
    return () => {
      cancelled = true;
    };
  }, [id, navigate]);

  // Save progress, debounced, whenever the page changes.
  useEffect(() => {
    if (!item || !count) return;
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      const percent = count > 1 ? (page / (count - 1)) * 100 : 100;
      void api
        .setProgress(id, {
          page,
          percent: Math.round(percent * 10) / 10,
          status: page >= count - 1 ? "finished" : "reading",
          source: "web",
        })
        .catch(() => undefined);
    }, 600);
  }, [page, count, item, id]);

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
        navigate(`/comic/${siblings.next}`);
        return;
      }
      if (delta < 0 && page === 0 && siblings.prev) {
        navigate(`/comic/${siblings.prev}`);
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
      if (mode === "webtoon") return;
      if (e.key === "ArrowRight" || e.key === "d") (mode === "rtl" ? back : forward)();
      else if (e.key === "ArrowLeft" || e.key === "a") (mode === "rtl" ? forward : back)();
      else if (e.key === " " || e.key === "PageDown") forward();
      else if (e.key === "PageUp") back();
      else if (e.key === "Escape") navigate(-1);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode, forward, back, navigate]);

  // Webtoon: work out the current page from scroll position.
  useEffect(() => {
    if (mode !== "webtoon" || !strip.current) return;
    const el = strip.current;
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
    // Re-run only when switching into webtoon or when the page count arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, count]);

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
    if (item) {
      localStorage.setItem(modeKey(item), next);
      localStorage.setItem("trove.comicmode", next);
    }
  }

  function toggleDouble() {
    setDouble((d) => {
      localStorage.setItem("trove.comicdouble", d ? "0" : "1");
      return !d;
    });
  }

  const markWide = (i: number) => (e: React.SyntheticEvent<HTMLImageElement>) => {
    const img = e.currentTarget;
    if (img.naturalWidth > img.naturalHeight * 1.1 && !wide.has(i)) setWide((w) => new Set(w).add(i));
  };

  function changeFit(next: Fit) {
    setFit(next);
    localStorage.setItem("trove.comicfit", next);
  }

  function onTap(e: React.MouseEvent<HTMLDivElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width;
    if (x > 0.35 && x < 0.65) {
      setChrome((c) => !c);
      return;
    }
    const leftSide = x <= 0.35;
    if (mode === "rtl") (leftSide ? forward : back)();
    else (leftSide ? back : forward)();
  }

  if (error) return <div className="centered error">{error}</div>;
  if (!item) return <div className="centered muted">Loading…</div>;

  return (
    <div className="comic">
      {chrome && (
        <header className="comic-bar">
          <Link to={item.series_id ? `/series/${item.series_id}` : `/item/${item.id}`}><ChevronLeft size={18} /></Link>
          <strong className="comic-title">{item.title}</strong>
          <span className="spacer" />
          <button disabled={!siblings.prev} onClick={() => siblings.prev && navigate(`/comic/${siblings.prev}`)} title="Previous chapter">
            <SkipBack size={16} />
          </button>
          <button disabled={!siblings.next} onClick={() => siblings.next && navigate(`/comic/${siblings.next}`)} title="Next chapter">
            <SkipForward size={16} />
          </button>
          <select value={mode} onChange={(e) => changeMode(e.target.value as Mode)} title="Reading mode">
            <option value="ltr">Left to right</option>
            <option value="rtl">Right to left (manga)</option>
            <option value="webtoon">Vertical (webtoon)</option>
          </select>
          {mode !== "webtoon" && (
            <button className={double ? "primary" : ""} onClick={toggleDouble} title="Two-page spreads">
              {double ? "Two pages" : "One page"}
            </button>
          )}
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
        <div className="webtoon" ref={strip} onClick={() => setChrome((c) => !c)}>
          {Array.from({ length: count }, (_, i) => (
            <img key={i} data-index={i} src={pageUrl(id, i)} alt={`Page ${i + 1}`} loading="lazy" />
          ))}
          {siblings.next && (
            <button
              className="primary big next-chapter"
              onClick={(e) => {
                e.stopPropagation();
                navigate(`/comic/${siblings.next}`);
              }}
            >
              Next: {siblings.nextLabel} →
            </button>
          )}
        </div>
      ) : (
        <div className={`comic-stage fit-${fit}`} onClick={onTap}>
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
            <Link to={`/comic/${siblings.next}`}>
              <button className="primary">Next: {siblings.nextLabel} →</button>
            </Link>
          )}
        </footer>
      )}
    </div>
  );
}
