import ePub, { type Book, type Rendition } from "epubjs";
import { ArrowLeft, ChevronLeft, ChevronRight, Highlighter, List, Trash2, Type, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, auth, fontFaceCss, type Highlight, type ReaderFont } from "../lib/api";

/** Reading look, kept per browser (like a Kindle's Aa menu). */
interface ReaderPrefs {
  theme: "light" | "sepia" | "dark" | "black";
  /** A built-in key ("publisher", "serif", …) or "custom:<family>" for a server font. */
  font: string;
  size: number; // percent
  line: number; // line-height
  width: number; // max text width in px
}
const DEFAULT_PREFS: ReaderPrefs = { theme: "light", font: "publisher", size: 100, line: 1.6, width: 720 };
const THEMES: Record<ReaderPrefs["theme"], { bg: string; fg: string; label: string }> = {
  light: { bg: "#ffffff", fg: "#1d1d1f", label: "Light" },
  sepia: { bg: "#f4ecd8", fg: "#5b4636", label: "Sepia" },
  dark: { bg: "#1e1f22", fg: "#d7d7db", label: "Dark" },
  black: { bg: "#000000", fg: "#c8c8c8", label: "Black" },
};
const FONTS: Record<string, { css: string | null; label: string }> = {
  publisher: { css: null, label: "Publisher" },
  serif: { css: "Georgia, 'Iowan Old Style', 'Palatino Linotype', serif", label: "Serif" },
  sans: { css: "-apple-system, 'Segoe UI', Inter, Roboto, sans-serif", label: "Sans" },
  dyslexic: { css: "'OpenDyslexic', 'Comic Sans MS', 'Atkinson Hyperlegible', sans-serif", label: "Readable" },
};
const HL_COLORS: Record<string, string> = {
  yellow: "#ffd60a", green: "#5ad17a", blue: "#5ab0ff", pink: "#ff7eb6", purple: "#b18cff", orange: "#ff9f43",
};

function loadPrefs(): ReaderPrefs {
  try {
    return { ...DEFAULT_PREFS, ...(JSON.parse(localStorage.getItem("trove.reader") ?? "{}") as Partial<ReaderPrefs>) };
  } catch {
    return DEFAULT_PREFS;
  }
}

/** The CSS font stack for a font choice; null keeps the book's own fonts. */
function fontCss(font: string): string | null {
  if (font.startsWith("custom:")) return `${JSON.stringify(font.slice(7))}, Georgia, serif`;
  return (FONTS[font] ?? FONTS.publisher).css;
}

/** Server fonts as @font-face rules inside one page of the book. Absolute
 * URLs: the book's iframe doesn't share the page's address. */
function addFontFaces(doc: Document | undefined, fonts: ReaderFont[]) {
  if (!doc?.head) return;
  const el = doc.getElementById("trove-reader-fonts") ?? Object.assign(doc.createElement("style"), { id: "trove-reader-fonts" });
  el.textContent = fontFaceCss(fonts, window.location.origin);
  doc.head.appendChild(el);
}

function applyPrefs(rendition: Rendition, prefs: ReaderPrefs) {
  const t = THEMES[prefs.theme];
  const themes = rendition.themes;
  themes.override("color", t.fg, true);
  themes.override("background", t.bg, true);
  themes.override("line-height", String(prefs.line), true);
  // epub.js sizes the body itself in scrolled flow, so the text column is made
  // with side padding (percent of the frame) rather than max-width + auto margins.

  const font = fontCss(prefs.font);
  if (font) themes.override("font-family", font, true);
  else themes.override("font-family", "", false);
  themes.fontSize(`${prefs.size}%`);
  // Links and text that set their own dark colours stay readable on dark themes.
  // (A stylesheet rule with !important: epub.js later writes its own inline
  // padding without !important, which would replace an inline override.)
  themes.default({
    body: { padding: `24px max(28px, calc((100% - ${prefs.width}px) / 2)) 96px !important` },
    "a, a:link, a:visited": { color: prefs.theme === "light" || prefs.theme === "sepia" ? "#1a5fb4" : "#8ab4f8 !important" },
    "p, li, span, div, h1, h2, h3, h4, h5, h6, blockquote": prefs.theme === "dark" || prefs.theme === "black"
      ? { color: "inherit !important", background: "transparent !important" } : {},
    ...(font ? { "p, li, span, div, blockquote": { "font-family": "inherit !important" } } : {}),
    "::selection": { background: "rgba(255, 214, 10, 0.45)" },
  });
}

interface TocEntry { label: string; href: string; depth: number }

function flattenToc(items: { label: string; href: string; subitems?: unknown[] }[], depth = 0): TocEntry[] {
  return items.flatMap((i) => [
    { label: i.label.trim(), href: i.href, depth },
    ...flattenToc((i.subitems ?? []) as { label: string; href: string; subitems?: unknown[] }[], depth + 1),
  ]);
}

/**
 * EPUB reader.
 *
 * The file is fetched as an ArrayBuffer with the Authorization header rather
 * than handing epub.js a URL, so the book itself never travels with a token in
 * the query string.
 *
 * Progress is saved on relocation, debounced: epub.js fires a relocation for
 * every page turn, and one PUT per turn would hammer the API and Hardcover's
 * quota alike.
 */
const SAVE_DEBOUNCE_MS = 2000;
// epub.js's "relocated" event is unreliable across flows and managers — it does
// not fire at all for some books, which silently loses every bit of a reader's
// progress. Polling the rendition's own reported location is boring, cheap and
// always correct, so it is the primary signal; the event is kept as a fast path.
const POLL_INTERVAL_MS = 5000;

export default function ReaderPage() {
  const { itemId } = useParams();
  const id = Number(itemId);
  const viewportRef = useRef<HTMLDivElement>(null);
  const renditionRef = useRef<Rendition | null>(null);
  const saveTimer = useRef<number | undefined>(undefined);

  const [title, setTitle] = useState("");
  const [percent, setPercent] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [prefs, setPrefs] = useState<ReaderPrefs>(loadPrefs);
  const [panel, setPanel] = useState<"none" | "look" | "toc" | "notes">("none");
  const [toc, setToc] = useState<TocEntry[]>([]);
  const [chapter, setChapter] = useState("");
  const [highlights, setHighlights] = useState<Highlight[]>([]);
  const [selection, setSelection] = useState<{ cfi: string; text: string } | null>(null);
  const [note, setNote] = useState("");
  const bookRef = useRef<Book | null>(null);
  const tocRef = useRef<TocEntry[]>([]);
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;
  const [serverFonts, setServerFonts] = useState<ReaderFont[]>([]);
  const fontsRef = useRef<ReaderFont[]>([]);
  fontsRef.current = serverFonts;
  const customFamilies = [...new Set(serverFonts.map((f) => f.family))];

  useEffect(() => {
    api.fonts().then(setServerFonts).catch(() => undefined);
  }, []);
  // The font faces in this page (for the font buttons) and in every page of
  // the book already on screen.
  useEffect(() => {
    addFontFaces(document, serverFonts);
    const r = renditionRef.current as unknown as { getContents?: () => { document: Document }[] } | null;
    for (const c of r?.getContents?.() ?? []) addFontFaces(c.document, serverFonts);
  }, [serverFonts]);

  const chapterFor = useCallback((href: string | undefined): string => {
    if (!href) return "";
    const base = href.split("#")[0];
    const hit = [...tocRef.current].reverse().find((t) => t.href.split("#")[0].endsWith(base) || base.endsWith(t.href.split("#")[0]));
    return hit?.label ?? "";
  }, []);

  const paint = useCallback((h: Highlight) => {
    const r = renditionRef.current;
    if (!r || !h.locator?.startsWith("epubcfi")) return;
    try {
      r.annotations.remove(h.locator, "highlight");
    } catch { /* not drawn yet */ }
    r.annotations.highlight(h.locator, { id: h.id }, () => setPanel("notes"), "trove-hl",
      { fill: HL_COLORS[h.color ?? "yellow"] ?? HL_COLORS.yellow, "fill-opacity": "0.35", "mix-blend-mode": "multiply" });
  }, []);

  /** Write a position immediately, bypassing the debounce. */
  const flush = useCallback(
    (cfi: string) => {
      void api
        .setProgress(id, { locator: cfi, status: "reading", source: "web" })
        .catch(() => {
          /* nothing useful to do while unmounting */
        });
    },
    [id],
  );

  const save = useCallback(
    (cfi: string, value: number | undefined, immediate = false) => {
      window.clearTimeout(saveTimer.current);
      const send = () =>
        void api
          .setProgress(id, { locator: cfi, percent: value, status: "reading", source: "web" })
          .catch(() => {
            /* a failed save must not interrupt reading; the next turn retries */
          });
      if (immediate) send();
      else saveTimer.current = window.setTimeout(send, SAVE_DEBOUNCE_MS);
    },
    [id],
  );

  useEffect(() => {
    let cancelled = false;
    // Locals, not refs: under StrictMode the effect runs twice and both runs are
    // async and in flight at once. Each run must destroy exactly the objects it
    // created — cleaning up via shared refs lets one run destroy the other's
    // live rendition, leaving a book on screen whose events fire into a dead
    // object (so page turns are never recorded).
    let localBook: Book | null = null;
    let localRendition: Rendition | null = null;
    let poll: number | undefined;
    let lastCfi: string | null = null;
    // Nothing is saved until the reader actually moves: just opening a book
    // must never overwrite progress made elsewhere (a Kobo at 64%, or a book
    // marked finished) with "reading, 0%".
    let openingCfi: string | null = null;
    let settled = false;
    let jumping = false;

    (async () => {
      try {
        const detail = await api.item(id);
        if (cancelled) return;
        setTitle(detail.title);

        const fmt = detail.formats.includes("epub") ? "epub" : "kepub";
        const response = await fetch(`/api/v1/items/${id}/file?fmt=${fmt}`, {
          headers: { Authorization: `Bearer ${auth.access ?? ""}` },
        });
        if (!response.ok) throw new Error(`Could not load the book (${response.status})`);
        const buffer = await response.arrayBuffer();
        if (cancelled) return;

        const container = viewportRef.current;
        // Bail before rendering if this run was superseded, otherwise a stale run
        // paints into the container the live run is using.
        if (!container) return;

        const book = ePub(buffer);
        localBook = book;
        bookRef.current = book;
        void book.loaded.navigation.then((nav) => {
          if (cancelled) return;
          const flat = flattenToc(nav.toc as unknown as { label: string; href: string; subitems?: unknown[] }[]);
          tocRef.current = flat;
          setToc(flat);
        });
        if (cancelled) return;

        // Scrolled flow rather than epub.js's paginated columns. Pagination
        // depends on the container reporting final pixel dimensions at attach
        // time; inside a flex layout it intermittently mis-sizes, leaving blank
        // pages and — worse — stopping "relocated" from firing, which silently
        // breaks progress saving. Scrolled flow has no such dependency, and
        // matches how most people read in a browser anyway.
        const rendition = book.renderTo(container, {
          width: "100%",
          height: "100%",
          flow: "scrolled-doc",
        });
        localRendition = rendition;
        renditionRef.current = rendition;
        rendition.hooks.content.register((contents: { document: Document }) => addFontFaces(contents.document, fontsRef.current));
        applyPrefs(rendition, prefsRef.current);

        rendition.on("selected", (cfiRange: string, contents: { window: Window }) => {
          void book.getRange(cfiRange).then((range) => {
            const text = range?.toString().trim();
            if (!cancelled && text) {
              setSelection({ cfi: cfiRange, text });
              setNote("");
            }
          });
          // keep the browser's own selection menu out of the way on touch screens
          void contents;
        });

        const record = (cfi: string, immediate = false) => {
          // percentageFromCfi throws (rather than returning null) before
          // locations are generated. Thrown inside the "relocated" handler it is
          // swallowed by epub.js's emitter, so the save below would never run
          // and progress would be lost for the whole session.
          if (!settled || cfi === openingCfi) return;
          let value: number | undefined;
          try {
            if (book.locations.length() > 0) value = Math.round((book.locations.percentageFromCfi(cfi) || 0) * 100);
          } catch {
            value = undefined;
          }
          if (value !== undefined) setPercent(value);
          save(cfi, value, immediate);
        };

        // display() resolves only once the rendered iframe fires `load`, which a
        // background tab defers indefinitely — so a book opened in a background
        // tab would sit under "Opening…" forever even though it had rendered.
        // Clearing the overlay on `rendered` as well makes the two independent.
        rendition.on("rendered", () => {
          if (!cancelled) setLoading(false);
        });

        // Registered before display(), which fires the first "relocated" itself.
        rendition.on("relocated", (location: { start: { cfi: string } }) => {
          if (cancelled || !location?.start?.cfi) return;
          lastCfi = location.start.cfi;
          if (jumping) openingCfi = location.start.cfi;
          else record(location.start.cfi);
          setChapter(chapterFor((location.start as unknown as { href?: string }).href));
        });

        // Resume exactly where the reader left off; a CFI is precise, a
        // percentage is not. Progress from elsewhere (a Kobo) has only a
        // percentage: that spot is found once the book's locations are known.
        const savedCfi = detail.progress?.locator?.startsWith("epubcfi") ? detail.progress.locator : undefined;
        const startPct = detail.progress?.percent ?? 0;
        await rendition.display(savedCfi);
        if (cancelled) return;
        setLoading(false);

        void api.highlights(id).then((rows) => {
          if (cancelled) return;
          const mine = rows.filter((h) => h.text);
          setHighlights(mine);
          mine.forEach(paint);
        }).catch(() => undefined);

        // currentLocation() returns a promise when the view is not ready yet, so
        // it is always awaited.
        const locate = async (): Promise<string | null> => {
          const loc = (await Promise.resolve(rendition.currentLocation())) as unknown as {
            start?: { cfi?: string };
          };
          return loc?.start?.cfi ?? null;
        };

        const opening = await locate();
        if (!cancelled && opening) {
          lastCfi = opening;
          openingCfi = opening;
        }
        setPercent(Math.round(startPct));
        settled = true;

        poll = window.setInterval(async () => {
          if (cancelled) return;
          try {
            const cfi = await locate();
            if (cfi && cfi !== lastCfi) {
              lastCfi = cfi;
              record(cfi);
            }
          } catch {
            /* transient: the view may be mid-render */
          }
        }, POLL_INTERVAL_MS);

        // Locations power the percentage only. Generating them is slow on a big
        // book, so it deliberately does not block reading or progress saving.
        void book.locations
          .generate(1600)
          .then(() => {
            if (cancelled) return;
            if (!savedCfi && startPct >= 1 && startPct <= 99 && lastCfi === openingCfi) {
              // Started elsewhere: go to that spot, and count it as the new start.
              const cfi = book.locations.cfiFromPercentage(startPct / 100);
              jumping = true;
              void rendition.display(cfi).then(async () => {
                const here = await locate();
                if (here) { lastCfi = here; openingCfi = here; }
              }).finally(() => { jumping = false; });
              return;
            }
            const loc = rendition.currentLocation() as unknown as { start?: { cfi?: string } };
            if (loc?.start?.cfi) record(loc.start.cfi);
          })
          .catch(() => {
            /* percentage stays at 0; reading and saving still work */
          });
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to open this book");
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
      window.clearInterval(poll);
      // Flush the last known position immediately — a debounced save would be
      // cancelled by the unmount and the final page of a session would be lost.
      if (lastCfi && lastCfi !== openingCfi) flush(lastCfi);
      window.clearTimeout(saveTimer.current);
      localRendition?.destroy();
      localBook?.destroy();
      if (renditionRef.current === localRendition) renditionRef.current = null;
      // epub.js can leave its container behind after destroy(); React does not
      // own these nodes, so clear them by hand or the next mount stacks a second
      // reader on top of the first.
      if (viewportRef.current) viewportRef.current.innerHTML = "";
    };
  }, [id, save, flush, chapterFor, paint]);

  useEffect(() => {
    try {
      localStorage.setItem("trove.reader", JSON.stringify(prefs));
    } catch { /* private mode */ }
    if (renditionRef.current) applyPrefs(renditionRef.current, prefs);
  }, [prefs]);

  async function saveHighlight(color: string) {
    if (!selection) return;
    const r = renditionRef.current;
    const loc = r ? ((await Promise.resolve(r.currentLocation())) as unknown as { start?: { href?: string } }) : null;
    let pct: number | undefined;
    try {
      pct = Math.round((bookRef.current?.locations.percentageFromCfi(selection.cfi) || 0) * 1000) / 10;
    } catch { pct = undefined; }
    const h = await api.addHighlight(id, {
      locator: selection.cfi, text: selection.text, note: note.trim() || null,
      chapter: chapterFor(loc?.start?.href) || null, color, percent: pct,
    });
    setHighlights((prev) => [...prev, h]);
    paint(h);
    setSelection(null);
    const win = (r?.getContents() as unknown as { window: Window }[] | undefined)?.[0]?.window;
    win?.getSelection()?.removeAllRanges();
  }

  async function removeHighlight(h: Highlight) {
    await api.deleteBookmark(h.id);
    if (h.locator) renditionRef.current?.annotations.remove(h.locator, "highlight");
    setHighlights((prev) => prev.filter((x) => x.id !== h.id));
  }

  const theme = THEMES[prefs.theme];

  // Arrow keys and space are what people actually use to turn pages.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "ArrowRight" || event.key === " ") renditionRef.current?.next();
      if (event.key === "ArrowLeft") renditionRef.current?.prev();
    }
    window.addEventListener("keyup", onKey);
    return () => window.removeEventListener("keyup", onKey);
  }, []);

  return (
    <div className={`reader reader-${prefs.theme}`} style={{ ["--page-bg" as string]: theme.bg, ["--page-fg" as string]: theme.fg }}>
      <header>
        <Link to={`/item/${id}`} className="icon-btn" title="Back"><ArrowLeft size={18} /></Link>
        <div className="reader-titles">
          <strong>{title}</strong>
          {chapter && <span className="muted">{chapter}</span>}
        </div>
        <div className="spacer" />
        <button className={`icon-btn${panel === "toc" ? " active" : ""}`} title="Contents" onClick={() => setPanel(panel === "toc" ? "none" : "toc")}><List size={18} /></button>
        <button className={`icon-btn${panel === "notes" ? " active" : ""}`} title="Highlights and notes" onClick={() => setPanel(panel === "notes" ? "none" : "notes")}>
          <Highlighter size={18} />{highlights.length > 0 && <span className="badge-dot">{highlights.length}</span>}
        </button>
        <button className={`icon-btn${panel === "look" ? " active" : ""}`} title="Text and theme" onClick={() => setPanel(panel === "look" ? "none" : "look")}><Type size={18} /></button>
      </header>

      {/* The viewport is always mounted and always empty as far as React is
          concerned: epub.js appends an iframe into it, and any React child here
          would be reconciled away on the next render. Status text is a sibling
          overlay instead. */}
      <div className="viewport-wrap">
        <button className="page-turn left" onClick={() => renditionRef.current?.prev()} aria-label="Previous"><ChevronLeft size={22} /></button>
        <div className="viewport" ref={viewportRef} />
        <button className="page-turn right" onClick={() => renditionRef.current?.next()} aria-label="Next"><ChevronRight size={22} /></button>
        {loading && !error && <div className="reader-overlay muted">Opening…</div>}
        {error && <div className="reader-overlay error">{error}</div>}

        {panel === "look" && (
          <aside className="reader-panel look">
            <div className="panel-head"><strong>Text and theme</strong><button className="icon-btn" onClick={() => setPanel("none")}><X size={16} /></button></div>
            <div className="theme-swatches">
              {(Object.keys(THEMES) as ReaderPrefs["theme"][]).map((k) => (
                <button key={k} className={`swatch${prefs.theme === k ? " on" : ""}`} style={{ background: THEMES[k].bg, color: THEMES[k].fg }}
                  onClick={() => setPrefs({ ...prefs, theme: k })}>Aa<small>{THEMES[k].label}</small></button>
              ))}
            </div>
            <label>Font</label>
            <div className="seg">
              {Object.keys(FONTS).map((k) => (
                <button key={k} className={prefs.font === k ? "on" : ""} style={{ fontFamily: FONTS[k].css ?? undefined }}
                  onClick={() => setPrefs({ ...prefs, font: k })}>{FONTS[k].label}</button>
              ))}
            </div>
            {customFamilies.length > 0 && (
              <div className="seg font-list">
                {customFamilies.map((fam) => (
                  <button key={fam} className={prefs.font === `custom:${fam}` ? "on" : ""} style={{ fontFamily: JSON.stringify(fam) }}
                    onClick={() => setPrefs({ ...prefs, font: `custom:${fam}` })}>{fam}</button>
                ))}
              </div>
            )}
            <label>Size <span className="muted">{prefs.size}%</span></label>
            <input type="range" min={70} max={200} step={5} value={prefs.size} onChange={(e) => setPrefs({ ...prefs, size: Number(e.target.value) })} />
            <label>Line spacing <span className="muted">{prefs.line.toFixed(1)}</span></label>
            <input type="range" min={1.1} max={2.4} step={0.1} value={prefs.line} onChange={(e) => setPrefs({ ...prefs, line: Number(e.target.value) })} />
            <label>Page width <span className="muted">{prefs.width}px</span></label>
            <input type="range" min={480} max={1200} step={20} value={prefs.width} onChange={(e) => setPrefs({ ...prefs, width: Number(e.target.value) })} />
            <button className="ghost" onClick={() => setPrefs(DEFAULT_PREFS)}>Reset</button>
          </aside>
        )}

        {panel === "toc" && (
          <aside className="reader-panel">
            <div className="panel-head"><strong>Contents</strong><button className="icon-btn" onClick={() => setPanel("none")}><X size={16} /></button></div>
            {toc.length === 0 && <p className="muted">This book has no table of contents.</p>}
            <ul className="toc">
              {toc.map((t, n) => (
                <li key={n} style={{ paddingLeft: t.depth * 14 }} className={t.label === chapter ? "on" : ""}>
                  <button onClick={() => { void renditionRef.current?.display(t.href); setPanel("none"); }}>{t.label}</button>
                </li>
              ))}
            </ul>
          </aside>
        )}

        {panel === "notes" && (
          <aside className="reader-panel">
            <div className="panel-head">
              <strong>Highlights</strong>
              <Link to={`/highlights?item_id=${id}`} className="muted small">All highlights</Link>
              <button className="icon-btn" onClick={() => setPanel("none")}><X size={16} /></button>
            </div>
            {highlights.length === 0 && <p className="muted">Select text to highlight it or add a note.</p>}
            <ul className="hl-list">
              {highlights.map((h) => (
                <li key={h.id} style={{ borderColor: HL_COLORS[h.color ?? "yellow"] }}>
                  <button className="hl-text" disabled={!h.locator?.startsWith("epubcfi")}
                    onClick={() => { if (h.locator) void renditionRef.current?.display(h.locator); }}>
                    “{h.text}”
                  </button>
                  {h.note && <p className="hl-note">{h.note}</p>}
                  <div className="hl-meta muted">
                    {h.chapter && <span>{h.chapter}</span>}
                    {h.source !== "web" && <span className="chip">{h.source === "koreader" ? "KOReader" : "Kobo"}</span>}
                    <span className="spacer" />
                    {h.source === "web" && <button className="icon-btn" title="Delete" onClick={() => void removeHighlight(h)}><Trash2 size={14} /></button>}
                  </div>
                </li>
              ))}
            </ul>
          </aside>
        )}

        {selection && (
          <div className="hl-toolbar">
            <p className="hl-quote">“{selection.text.length > 160 ? `${selection.text.slice(0, 160)}…` : selection.text}”</p>
            <input placeholder="Add a note (optional)" value={note} onChange={(e) => setNote(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && void saveHighlight("yellow")} />
            <div className="row">
              {Object.entries(HL_COLORS).map(([name, hex]) => (
                <button key={name} className="hl-dot" title={`Highlight ${name}`} style={{ background: hex }} onClick={() => void saveHighlight(name)} />
              ))}
              <span className="spacer" />
              <button className="ghost" onClick={() => setSelection(null)}>Cancel</button>
            </div>
          </div>
        )}
      </div>

      <footer>
        <span>{percent}%</span>
        <div className="progress-bar" style={{ flex: 1 }}>
          <div style={{ width: `${percent}%` }} />
        </div>
      </footer>
    </div>
  );
}
