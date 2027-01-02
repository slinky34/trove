import ePub, { type Book, EpubCFI, type Rendition } from "epubjs";
import { ArrowLeft, Bookmark, BookmarkCheck, ChevronLeft, ChevronRight, Highlighter, List, Maximize, Minimize, Moon, NotebookPen, Trash2, Type, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, auth, type BookmarkRow, fontFaceCss, type Highlight, type ReaderFont } from "../lib/api";
import { LeaveReader } from "../lib/leaveReader";
import { LITERATA } from "../lib/readerFonts";
import { FOOT, type Foot, footText, paceKeeper, type Spot, STRETCH } from "../lib/readingPace";
import { steadyScroll } from "../lib/steadyScroll";

/** The part of epub.js's Contents this page uses (one loaded part of the book). */
type EpubContents = { document: Document; cfiFromRange: (range: Range) => string };

/** Reading look, kept per browser (like a Kindle's Aa menu). */
interface ReaderPrefs {
  /** One long scroll, or a page (two side by side on a wide screen) at a time. */
  mode: "scroll" | "pages";
  theme: "light" | "sepia" | "dark" | "black";
  /** A built-in key ("publisher", "serif", …) or "custom:<family>" for a server font. */
  font: string;
  size: number; // percent
  line: number; // line-height
  width: number; // max text width in px
  /** Night light: a warm filter over the page (and optional dimming). */
  night: boolean;
  warmth: number; // 0–100
  dim: number; // 0–70
  /** What the line under the page says. */
  foot: Foot;
}
const DEFAULT_PREFS: ReaderPrefs = { mode: "scroll", theme: "light", font: "publisher", size: 100, line: 1.6, width: 720, night: false, warmth: 45, dim: 0, foot: "chapter-page" };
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
  literata: { css: "Literata, Georgia, serif", label: "Literata" },
  // Book faces that come with iPad, iPhone and Mac (other devices fall back
  // to a close match).
  iowan: { css: "'Iowan Old Style', 'Palatino Linotype', Georgia, serif", label: "Iowan" },
  georgia: { css: "Georgia, 'Times New Roman', serif", label: "Georgia" },
  palatino: { css: "Palatino, 'Palatino Linotype', 'Book Antiqua', serif", label: "Palatino" },
  baskerville: { css: "Baskerville, 'Baskerville Old Face', 'Libre Baskerville', Georgia, serif", label: "Baskerville" },
  charter: { css: "Charter, 'Bitstream Charter', 'Sitka Text', Georgia, serif", label: "Charter" },
  athelas: { css: "Athelas, 'Iowan Old Style', Georgia, serif", label: "Athelas" },
  avenir: { css: "'Avenir Next', Avenir, 'Segoe UI', Roboto, sans-serif", label: "Avenir" },
  optima: { css: "Optima, Candara, 'Segoe UI', sans-serif", label: "Optima" },
  helvetica: { css: "'Helvetica Neue', Helvetica, Arial, sans-serif", label: "Helvetica" },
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

/** The faces one page of the book needs: the server's, and Trove's own if it's the one chosen. */
const facesFor = (fonts: ReaderFont[], font: string) => (font === "literata" ? [...LITERATA, ...fonts] : fonts);

/** Done when the chosen font is there, or after a moment without it. Text laid out before
 * its font arrives moves to other pages when it does. */
function fontReady(doc: Document | undefined, font: string): Promise<unknown> {
  const family = font === "literata" ? "Literata" : font.startsWith("custom:") ? font.slice(7) : null;
  if (!family || !doc?.fonts) return Promise.resolve();
  const all = ["", "italic ", "bold ", "italic bold "].map((s) => doc.fonts.load(`${s}16px ${JSON.stringify(family)}`));
  return Promise.race([Promise.allSettled(all), new Promise((r) => window.setTimeout(r, 1500))]);
}

/** Where `text` appears in a page of the book, ignoring differences in
 * spacing and line breaks. Highlights made on a Kobo or in KOReader carry
 * the quoted text but no epub position, so this is how they are placed. */
function findTextRange(doc: Document | undefined, text: string): Range | null {
  if (!doc?.body) return null;
  const want = text.replace(/\s+/g, " ").trim();
  if (want.length < 3) return null;
  const nodes: Text[] = [];
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n as Text);
  // The page's text with runs of spaces squeezed to one, and for each kept
  // character the node and offset it came from.
  let flat = "";
  const from: [number, number][] = [];
  let lastSpace = true;
  nodes.forEach((node, ni) => {
    const v = node.data;
    for (let i = 0; i < v.length; i++) {
      const space = /\s/.test(v[i]);
      if (space && lastSpace) continue;
      flat += space ? " " : v[i];
      from.push([ni, i]);
      lastSpace = space;
    }
  });
  let at = flat.indexOf(want);
  if (at < 0) at = flat.toLowerCase().indexOf(want.toLowerCase());
  if (at < 0) return null;
  const [sn, so] = from[at];
  const [en, eo] = from[at + want.length - 1];
  const range = doc.createRange();
  range.setStart(nodes[sn], so);
  range.setEnd(nodes[en], eo + 1);
  return range;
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
    // In pages the columns are cut from epub.js's own padding, so it's left alone.
    ...(prefs.mode === "pages"
      ? { "img, svg, video": { "max-width": "100% !important", "max-height": "calc(100vh - 48px) !important", "object-fit": "contain", "break-inside": "avoid" } }
      : { body: { padding: `24px max(28px, calc((100% - ${prefs.width}px) / 2)) 48px !important` } }),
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
/** From this width up, pages are shown two at a time, like an open book. */
const SPREAD_AT = 900;

/** The room for the page: whole, even pixels, because a fraction of one adds up over a
 * chapter's columns until the text is cut at the edge. Null while there's no room yet. */
function pageRoom(el: HTMLElement, textWidth: number): { width: number; height: number } | null {
  const wide = el.clientWidth, height = Math.floor(el.clientHeight);
  if (wide < 50 || height < 50) return null;
  const most = wide >= SPREAD_AT ? Math.max(SPREAD_AT, textWidth * 2) : textWidth;
  return { width: Math.floor(Math.min(wide, most) / 2) * 2, height };
}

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
  const [bookmarks, setBookmarks] = useState<BookmarkRow[]>([]);
  const [here, setHere] = useState<{ start: string; end: string } | null>(null);
  const hereRef = useRef(here);
  hereRef.current = here;
  const panelRef = useRef(panel);
  panelRef.current = panel;
  const [pageNote, setPageNote] = useState<string | null>(null);
  const [bars, setBars] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  /** Full screen done by Trove itself (no browser full screen, as on the iPad PWA). */
  const [immersive, setImmersive] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const bookRef = useRef<Book | null>(null);
  const tocRef = useRef<TocEntry[]>([]);
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;
  const [serverFonts, setServerFonts] = useState<ReaderFont[]>([]);
  const fontsRef = useRef<ReaderFont[]>([]);
  const paged = prefs.mode === "pages";
  /** Turns a page in pages mode, or goes a screen on when scrolling. */
  const turn = useCallback((way: 1 | -1) => {
    const r = renditionRef.current;
    anchorRef.current = null;
    turningRef.current = Promise.resolve(way > 0 ? r?.next() : r?.prev()).catch(() => undefined);
    // On a touch screen the bars lie over the page, so they make way for the text.
    if (prefsRef.current.mode === "pages" && window.matchMedia("(pointer: coarse)").matches) setBars(false);
  }, []);
  /** Goes to a place in the book. */
  const goTo = useCallback((target: string) => {
    anchorRef.current = null;
    void renditionRef.current?.display(target).then(() => holdRef.current?.(target));
  }, []);
  /** When scrolling: keeps a place at the top while the chapters around it load. */
  const holdRef = useRef<((target: string, keepHeld?: boolean) => Promise<void>) | null>(null);
  /** The page turn under way, if any. */
  const turningRef = useRef<Promise<unknown>>(Promise.resolve());
  const probeRef = useRef<HTMLDivElement>(null);
  const onKeyRef = useRef<(event: KeyboardEvent) => void>(() => undefined);
  const headerRef = useRef<HTMLElement>(null);
  const [pageOf, setPageOf] = useState<{ page: number; total: number } | null>(null);
  const [spot, setSpot] = useState<Spot | null>(null);
  /** The book itself, kept so that switching between pages and scrolling doesn't fetch it again. */
  const fileRef = useRef<{ id: number; buffer: ArrayBuffer; locations?: string } | null>(null);
  /** Where switching between pages and scrolling left off. */
  const resumeRef = useRef<{ id: number; cfi: string; percent: number } | null>(null);
  /** In pages mode, the words being read, until the reader moves: a new text size, a turned
   * screen and a reopened book all come back to them. Going by the top of the page instead
   * would creep towards the front of the book with every change. */
  const anchorRef = useRef<string | null>(null);
  const percentRef = useRef(0);
  percentRef.current = percent;
  const highlightsRef = useRef<Highlight[]>([]);
  highlightsRef.current = highlights;
  /** Positions found for highlights from KOReader/Kobo, by highlight id. */
  const placedRef = useRef(new Map<number, string>());
  fontsRef.current = serverFonts;
  const customFamilies = [...new Set(serverFonts.map((f) => f.family))];

  useEffect(() => {
    api.fonts().then(setServerFonts).catch(() => undefined);
  }, []);
  // The font faces in this page (for the font buttons) and in every page of
  // the book already on screen.
  useEffect(() => {
    addFontFaces(document, [...LITERATA, ...serverFonts]);
    const r = renditionRef.current as unknown as { getContents?: () => { document: Document }[] } | null;
    for (const c of r?.getContents?.() ?? []) addFontFaces(c.document, facesFor(serverFonts, prefsRef.current.font));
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

  const placeHighlights = useCallback((contents: EpubContents, list: Highlight[]) => {
    for (const h of list) {
      if (h.locator?.startsWith("epubcfi") || !h.text || placedRef.current.has(h.id)) continue;
      const range = findTextRange(contents.document, h.text);
      if (!range) continue;
      try {
        const cfi = contents.cfiFromRange(range);
        placedRef.current.set(h.id, cfi);
        paint({ ...h, locator: cfi });
      } catch { /* not a range epub.js can describe */ }
    }
  }, [paint]);

  /** Where a highlight is in the book: its own position, or one found from its text. */
  const whereIs = useCallback((h: Highlight): string | null => {
    if (h.locator?.startsWith("epubcfi")) return h.locator;
    const found = placedRef.current.get(h.id);
    if (found) return found;
    const book = bookRef.current;
    if (h.percent != null && book && book.locations.length() > 0) {
      try { return book.locations.cfiFromPercentage(h.percent > 1 ? h.percent / 100 : h.percent); } catch { /* no locations yet */ }
    }
    if (h.chapter) {
      const t = tocRef.current.find((e) => e.label.trim() === h.chapter?.trim());
      if (t) return t.href;
    }
    return null;
  }, []);

  /** Write a position immediately, bypassing the debounce. */
  const flush = useCallback(
    (cfi: string, value?: number) => {
      void api
        .setProgress(id, { locator: cfi, percent: value, status: "reading", source: "web" })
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
    /** The place being held at the top while chapters load around it. */
    let held: string | null = null;
    const scroller: { current?: () => void } = {};
    let settling = false;
    let holding: number | undefined;
    // Nothing is saved until the reader actually moves: just opening a book
    // must never overwrite progress made elsewhere (a Kobo at 64%, or a book
    // marked finished) with "reading, 0%".
    let openingCfi: string | null = null;
    let settled = false;
    let jumping = false;
    /** The last percentage worked out, and the place it belongs to. */
    let known: { cfi: string; value: number } | null = null;
    /** Whether the place on screen is really the reader's, not just the front of the book. */
    let placed = false;
    let sized: ResizeObserver | undefined;
    let hide: number | undefined;
    setLoading(true);
    setPageOf(null);
    setSpot(null);
    /** The chapter (its place in the spine) each measured stretch of the book is in. */
    let chapters: number[] = [];
    let printed: number | null = null;
    const learn = paceKeeper();
    /** Where a place is in the book, for the line under the page. */
    const mark = (book: Book, cfi: string) => {
      if (!chapters.length) return;
      try {
        const at = Math.max(0, Number(book.locations.locationFromCfi(cfi)));
        const mine = (new EpubCFI(cfi) as unknown as { spinePos: number }).spinePos;
        const after = chapters.findIndex((c) => c > mine);
        setSpot({ at, total: chapters.length, chapter: Math.max(1, chapters.filter((c) => c === mine).length), chapterEnd: after < 0 ? chapters.length : after, printed });
        if (!document.hidden) learn(at);
      } catch { /* not a place that can be measured */ }
    };
    const flushLast = () => {
      if (!lastCfi || lastCfi === openingCfi) return;
      const at = (paged && anchorRef.current) || lastCfi;
      flush(at, known?.cfi === at ? known.value : undefined);
    };

    (async () => {
      try {
        const detail = await api.item(id);
        if (cancelled) return;
        setTitle(detail.title);
        printed = detail.page_count;

        if (fileRef.current?.id !== id) {
          const fmt = detail.formats.includes("epub") ? "epub" : "kepub";
          const response = await fetch(`/api/v1/items/${id}/file?fmt=${fmt}`, {
            headers: { Authorization: `Bearer ${auth.access ?? ""}` },
          });
          if (!response.ok) throw new Error(`Could not load the book (${response.status})`);
          const buffer = await response.arrayBuffer();
          if (cancelled) return;
          fileRef.current = { id, buffer };
        }
        const file = fileRef.current;

        const container = viewportRef.current;
        // Bail before rendering if this run was superseded, otherwise a stale run
        // paints into the container the live run is using.
        if (!container) return;

        const book = ePub(file.buffer);
        localBook = book;
        bookRef.current = book;
        void book.loaded.navigation.then((nav) => {
          if (cancelled) return;
          const flat = flattenToc(nav.toc as unknown as { label: string; href: string; subitems?: unknown[] }[]);
          tocRef.current = flat;
          setToc(flat);
        });
        if (cancelled) return;

        // Scrolling is one continuous scroll through the whole book: the next
        // chapter is loaded below the current one, so there's no tapping to
        // move between chapters. Pages get their size in pixels, and again
        // whenever the room changes: left to work it out inside a flex layout
        // epub.js can mis-size its columns, leaving blank pages and stopping
        // "relocated", which breaks progress saving.
        const room = paged ? pageRoom(container, prefsRef.current.width) : null;
        const rendition = book.renderTo(container, {
          ...(paged
            ? { width: room?.width ?? 320, height: room?.height ?? 480, flow: "paginated", manager: "default", spread: "auto", minSpreadWidth: SPREAD_AT }
            : { width: "100%", height: "100%", flow: "scrolled", manager: "continuous" }),
          // In the apps only: WebKit can ignore our listeners in a frame that may not run
          // scripts, which loses taps and selections. A book's own scripts stay blocked there
          // by reader.html's Content-Security-Policy, which its frames inherit.
          allowScriptedContent: document.documentElement.classList.contains("in-app"),
        });
        localRendition = rendition;
        renditionRef.current = rendition;
        // epub.js divides a chapter into pages, and finds the place in it, before it applies the
        // text size and font. The place then lands on an earlier page the bigger the text is, so
        // each chapter gets its look first.
        rendition.on("started", () => {
          type Styled = { contents: { document: Document }; load(html: string): Promise<unknown> };
          const manager = (rendition as unknown as { manager: { View: new (...args: unknown[]) => Styled } }).manager;
          const themes = rendition.themes as unknown as { inject(c: unknown): void; overrides(c: unknown): void };
          if (!paged) scroller.current = steadyScroll(manager, container);
          const View = manager.View;
          manager.View = class extends View {
            async load(html: string) {
              const loaded = await super.load(html);
              if (!cancelled) {
                addFontFaces(this.contents.document, facesFor(fontsRef.current, prefsRef.current.font));
                themes.inject(this.contents);
                themes.overrides(this.contents);
                await fontReady(this.contents.document, prefsRef.current.font);
              }
              return loaded;
            }
          };
        });
        // Highlights from KOReader/Kobo: found by their text as each part of the book loads.
        rendition.hooks.content.register((contents: EpubContents) => placeHighlights(contents, highlightsRef.current));
        // iPad Safari selects with a long press and handles, which epub.js's
        // own "selected" event often misses: watch the selection ourselves and
        // offer the highlight bar once the handles stop moving.
        rendition.hooks.content.register((contents: EpubContents) => {
          const doc = contents.document;
          let timer: number | undefined;
          doc.addEventListener("selectionchange", () => {
            window.clearTimeout(timer);
            timer = window.setTimeout(() => {
              const sel = doc.defaultView?.getSelection();
              if (!sel || sel.isCollapsed || sel.rangeCount === 0 || cancelled) return;
              const range = sel.getRangeAt(0);
              const text = range.toString().trim();
              if (!text) return;
              try {
                const cfi = contents.cfiFromRange(range);
                setSelection((cur) => (cur?.cfi === cfi ? cur : { cfi, text }));
              } catch { /* a range epub.js can't place: leave it */ }
            }, 450);
          });
        });
        applyPrefs(rendition, prefsRef.current);
        /** Books that read right to left turn the other way round. */
        const rtl = () => (book.packaging?.metadata as { direction?: string } | undefined)?.direction === "rtl";
        if (paged) {
          // A swipe turns the page.
          rendition.hooks.content.register((contents: EpubContents) => {
            let from: { x: number; y: number; at: number } | null = null;
            contents.document.addEventListener("touchstart", (e) => {
              const t = e.touches[0];
              from = e.touches.length === 1 ? { x: t.screenX, y: t.screenY, at: e.timeStamp } : null;
            }, { passive: true });
            contents.document.addEventListener("touchend", (e) => {
              const t = e.changedTouches[0];
              const start = from;
              from = null;
              if (!start || !t || e.timeStamp - start.at > 800 || contents.document.defaultView?.getSelection()?.toString()) return;
              const dx = t.screenX - start.x, dy = t.screenY - start.y;
              if (Math.abs(dx) < 40 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
              turn((dx < 0) !== rtl() ? 1 : -1);
            }, { passive: true });
          });
        }
        // After a click the keyboard belongs to the book's own frame.
        rendition.on("keyup", (e: KeyboardEvent) => { if (paged) onKeyRef.current(e); });

        rendition.on("selected", (cfiRange: string, contents: { window: Window }) => {
          void book.getRange(cfiRange).then((range) => {
            const text = range?.toString().trim();
            if (!cancelled && text) {
              setSelection((cur) => (cur?.cfi === cfiRange ? cur : { cfi: cfiRange, text }));
            }
          });
          // keep the browser's own selection menu out of the way on touch screens
          void contents;
        });

        // A tap on the page (not a text selection) shows or hides the bars.
        rendition.on("click", (event: MouseEvent) => {
          const win = (event.view ?? null) as Window | null;
          if (win?.getSelection()?.toString()) return;
          // A link goes to another place.
          if ((event.target as HTMLElement | null)?.closest?.("a")) { anchorRef.current = null; return; }
          const frame = win?.frameElement?.getBoundingClientRect();
          const outer = viewportRef.current?.getBoundingClientRect();
          if (paged && frame && outer) {
            // The sides turn the page; the middle shows or hides the bars.
            const x = (frame.left + event.clientX - outer.left) / outer.width;
            if (x < 0.25 || x > 0.75) { turn((x > 0.75) !== rtl() ? 1 : -1); return; }
          }
          setBars((b) => !b);
        });

        const record = (cfi: string, atEnd = false) => {
          // percentageFromCfi throws (rather than returning null) before
          // locations are generated. Thrown inside the "relocated" handler it is
          // swallowed by epub.js's emitter, so the save below would never run
          // and progress would be lost for the whole session.
          if (!settled || settling || cfi === openingCfi) return;
          // Another page only because the page changed size: still at the same words.
          if (paged && anchorRef.current) cfi = anchorRef.current;
          let value: number | undefined;
          try {
            if (book.locations.length() > 0) value = Math.round((book.locations.percentageFromCfi(cfi) || 0) * 100);
          } catch {
            value = undefined;
          }
          // The place is the top of the screen, which never gets to 100% by itself.
          if (atEnd && value !== undefined) value = 100;
          if (value !== undefined) { setPercent(value); known = { cfi, value }; }
          save(cfi, value);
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
          if (cancelled || settling || !location?.start?.cfi) return;
          if (paged) setPageOf((location.start as unknown as { displayed?: { page: number; total: number } }).displayed ?? null);
          lastCfi = location.start.cfi;
          mark(book, location.start.cfi);
          setHere({ start: location.start.cfi, end: (location as unknown as { end?: { cfi?: string } }).end?.cfi ?? location.start.cfi });
          if (jumping) openingCfi = location.start.cfi;
          else record(location.start.cfi, (location as unknown as { atEnd?: boolean }).atEnd);
          setChapter(chapterFor((location.start as unknown as { href?: string }).href));
        });

        // currentLocation() returns a promise when the view is not ready yet, so
        // it is always awaited.
        const locate = async (): Promise<string | null> => {
          const loc = (await Promise.resolve(rendition.currentLocation())) as unknown as {
            start?: { cfi?: string };
          };
          return loc?.start?.cfi ?? null;
        };

        // Resume exactly where the reader left off; a CFI is precise, a
        // percentage is not. Progress from elsewhere (a Kobo) has only a
        // percentage: that spot is found once the book's locations are known.
        const resume = resumeRef.current?.id === id ? resumeRef.current : null;
        await book.opened;
        if (cancelled) return;
        const storedCfi = resume?.cfi ?? (detail.progress?.locator?.startsWith("epubcfi") ? detail.progress.locator : undefined);
        // The file may have changed since: a place in a chapter that isn't there would open blank.
        const savedCfi = storedCfi && book.spine.get(storedCfi) ? storedCfi : undefined;
        const startPct = resume?.percent ?? detail.progress?.percent ?? 0;
        placed = !!savedCfi || startPct < 1 || startPct > 99;
        anchorRef.current = paged ? savedCfi ?? null : null;
        // When scrolling, the chapter above loads after the place is shown and pushes it away, and
        // epub.js makes up for that by the wrong amount. Hold the place until the chapters around
        // it are there, and after that until the reader moves.
        if (!paged) {
          const release = () => { held = null; settling = false; settle(); };
          let settle = () => {};
          let still = 0, tall = 0, top = 0;
          rendition.on("touchstart", release);
          rendition.on("mousedown", release);
          rendition.on("keydown", release);
          rendition.hooks.content.register((contents: EpubContents) => {
            contents.document.addEventListener("wheel", release, { passive: true });
          });
          const tick = () => {
            const box = container.querySelector<HTMLElement>(".epub-container");
            if (!box || !held) return;
            // Moved, with everything still the same height: that was the reader.
            if (still > 0 && box.scrollHeight === tall && Math.abs(box.scrollTop - top) > 2) { release(); return; }
            const target = held;
            const index = (book.spine.get(target) as { index?: number } | null)?.index;
            if (index === undefined) { release(); return; }
            const shown = (rendition.getContents() as unknown as (EpubContents & { sectionIndex: number; range(cfi: string): Range | null })[])
              .find((c) => c.sectionIndex === index);
            const frame = shown?.document.defaultView?.frameElement?.getBoundingClientRect();
            if (!shown || !frame) return;
            let at = 0;
            try {
              if (target.startsWith("epubcfi")) {
                const range = shown.range(target);
                const node = range?.startContainer;
                // An empty range has no size, so measure the letter after it.
                if (range?.collapsed && node?.nodeType === 3 && range.startOffset < (node.textContent?.length ?? 0)) range.setEnd(node, range.startOffset + 1);
                at = range?.getBoundingClientRect().top ?? 0;
              } else if (target.includes("#")) {
                at = shown.document.getElementById(decodeURIComponent(target.split("#")[1]))?.getBoundingClientRect().top ?? 0;
              }
            } catch { /* not a place in this chapter: its start will do */ }
            const off = frame.top + at - box.getBoundingClientRect().top;
            const before = box.scrollTop;
            if (Math.abs(off) > 2) box.scrollTop += off;
            still = Math.abs(box.scrollTop - before) <= 2 && box.scrollHeight === tall ? still + 1 : 0;
            tall = box.scrollHeight;
            top = box.scrollTop;
            settling = still < 6;
            if (!settling) settle();
          };
          holding = window.setInterval(tick, 60);
          holdRef.current = (target, keepHeld) => new Promise((resolve) => {
            settle();
            if (!keepHeld || !held) held = target;
            still = 0;
            settling = true;
            // Whatever happens, never keep the book waiting.
            const limit = window.setTimeout(() => settle(), 3000);
            settle = () => { window.clearTimeout(limit); settle = () => {}; settling = false; resolve(); };
          });
        } else holdRef.current = null;
        const keep = () => {
          const place = held ?? lastCfi ?? savedCfi;
          if (place) void holdRef.current?.(place);
        };
        // A new size clears the page, and epub.js only draws it again once it knows the place.
        // Turning the phone while a book opens would leave it blank.
        rendition.on("resized", () => {
          if (cancelled) return;
          if (!(rendition.location as { start?: unknown } | undefined)?.start) void rendition.display(savedCfi);
          keep();
        });
        await rendition.display(savedCfi);
        if (cancelled) return;
        setLoading(false);
        if (!paged) {
          // Another width breaks the lines elsewhere, and the text runs on past the place.
          let last = container.clientWidth;
          sized = new ResizeObserver(() => {
            if (cancelled || container.clientWidth === last || !container.clientWidth) return;
            last = container.clientWidth;
            keep();
          });
          sized.observe(container);
        }
        if (savedCfi) await holdRef.current?.(savedCfi);
        if (cancelled) return;
        if (paged) {
          let last = room ? `${room.width}x${room.height}` : "";
          sized = new ResizeObserver(() => {
            const now = pageRoom(container, prefsRef.current.width);
            if (!now || cancelled || `${now.width}x${now.height}` === last) return;
            last = `${now.width}x${now.height}`;
            // epub.js goes back to the last place it reported, which undoes a turn made just
            // before: wait for the turn, and say where the reader is now.
            void turningRef.current.then(async () => {
              const at = (anchorRef.current ??= await locate());
              // Its types leave out the third argument, the place to show.
              const resize = rendition.resize.bind(rendition) as (w: number, h: number, cfi?: string) => void;
              if (!cancelled) resize(now.width, now.height, at ?? undefined);
            }).catch(() => undefined);
          });
          sized.observe(container);
          // The bars cover the first lines on a touch screen: show them, then get out of the way.
          if (window.matchMedia("(pointer: coarse)").matches) {
            hide = window.setTimeout(() => { if (panelRef.current === "none") setBars(false); }, 2500);
          }
        }

        void api.highlights(id).then((rows) => {
          if (cancelled) return;
          const mine = rows.filter((h) => h.text);
          setHighlights(mine);
          highlightsRef.current = mine;
          mine.forEach(paint);
          const loaded = (rendition as unknown as { getContents: () => EpubContents[] }).getContents?.() ?? [];
          loaded.forEach((c) => placeHighlights(c, mine));
        }).catch(() => undefined);
        void api.bookmarks(id).then((rows) => { if (!cancelled) setBookmarks(rows); }).catch(() => undefined);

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
            if (cfi && !settling && cfi !== lastCfi) {
              lastCfi = cfi;
              mark(book, cfi);
              const loc = (await Promise.resolve(rendition.currentLocation())) as unknown as { end?: { cfi?: string }; atEnd?: boolean };
              setHere({ start: cfi, end: loc?.end?.cfi ?? cfi });
              record(cfi, loc?.atEnd);
            }
          } catch {
            /* transient: the view may be mid-render */
          }
        }, POLL_INTERVAL_MS);

        // Locations power the percentage only. Generating them is slow on a big
        // book, so it deliberately does not block reading or progress saving.
        void (file.locations ? Promise.resolve(book.locations.load(file.locations)) : book.locations.generate(STRETCH))
          .then(() => {
            if (cancelled) return;
            file.locations = book.locations.save();
            chapters = (JSON.parse(file.locations) as string[]).map((c) => (new EpubCFI(c) as unknown as { spinePos: number }).spinePos);
            if (lastCfi) mark(book, lastCfi);
            if (!savedCfi && startPct >= 1 && startPct <= 99 && lastCfi === openingCfi) {
              // Started elsewhere: go to that spot, and count it as the new start.
              const cfi = book.locations.cfiFromPercentage(startPct / 100);
              jumping = true;
              void rendition.display(cfi).then(() => holdRef.current?.(cfi)).then(async () => {
                const here = await locate();
                if (here) { lastCfi = here; openingCfi = here; placed = true; }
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

    // Put away mid-page: save now, the timers may not run again.
    const onHide = () => { if (document.hidden) flushLast(); };
    document.addEventListener("visibilitychange", onHide);

    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", onHide);
      window.clearInterval(poll);
      window.clearInterval(holding);
      scroller.current?.();
      holdRef.current = null;
      window.clearTimeout(hide);
      sized?.disconnect();
      if (lastCfi && (placed || lastCfi !== openingCfi)) resumeRef.current = { id, cfi: (paged || lastCfi === openingCfi ? anchorRef.current : null) ?? lastCfi, percent: percentRef.current };
      // Flush the last known position immediately — a debounced save would be
      // cancelled by the unmount and the final page of a session would be lost.
      flushLast();
      window.clearTimeout(saveTimer.current);
      localRendition?.destroy();
      localBook?.destroy();
      if (renditionRef.current === localRendition) renditionRef.current = null;
      // epub.js can leave its container behind after destroy(); React does not
      // own these nodes, so clear them by hand or the next mount stacks a second
      // reader on top of the first.
      if (viewportRef.current) viewportRef.current.innerHTML = "";
    };
  }, [id, paged, turn, save, flush, chapterFor, paint, placeHighlights]);

  useEffect(() => {
    try {
      localStorage.setItem("trove.reader", JSON.stringify(prefs));
    } catch { /* private mode */ }
    const r = renditionRef.current;
    if (!r) return;
    const shown = ((r as unknown as { getContents?: () => { document: Document }[] }).getContents?.() ?? []).map((c) => c.document);
    for (const d of shown) addFontFaces(d, facesFor(fontsRef.current, prefs.font));
    // Bigger or smaller text moves everything: stay with the same words.
    const reading = hereRef.current?.start;
    applyPrefs(r, prefs);
    if (prefs.mode !== "pages") {
      if (reading) void holdRef.current?.(reading, true);
      return;
    }
    const at = (anchorRef.current ??= reading ?? null);
    let over = false;
    const timer = window.setTimeout(async () => {
      await Promise.all(shown.map((d) => fontReady(d, prefs.font)));
      if (over || renditionRef.current !== r) return;
      const now = viewportRef.current && pageRoom(viewportRef.current, prefs.width);
      // Still opening: there is no page to change yet.
      if (now && (r as unknown as { manager?: unknown }).manager) r.resize(now.width, now.height);
      if (at) void r.display(at);
    }, 300);
    return () => { over = true; window.clearTimeout(timer); };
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

  /** The bookmark on the part of the book that's on screen, if any. */
  const cfi = new EpubCFI();
  const bookmarkHere = here ? bookmarks.find((b) => {
    if (!b.locator.startsWith("epubcfi")) return false;
    try {
      return cfi.compare(b.locator, here.start) >= 0 && cfi.compare(b.locator, here.end) <= 0;
    } catch { return false; }
  }) : undefined;

  function percentOf(locator: string): number | undefined {
    try {
      const book = bookRef.current;
      if (!book || book.locations.length() === 0) return undefined;
      return Math.round((book.locations.percentageFromCfi(locator) || 0) * 1000) / 10;
    } catch { return undefined; }
  }

  async function toggleBookmark() {
    if (bookmarkHere) {
      await api.deleteBookmark(bookmarkHere.id);
      setBookmarks((prev) => prev.filter((b) => b.id !== bookmarkHere.id));
      return;
    }
    if (!here) return;
    const b = await api.addBookmark(id, { locator: here.start, title: chapter || title, percent: percentOf(here.start) });
    setBookmarks((prev) => [...prev, b].sort((x, y) => (x.percent ?? 0) - (y.percent ?? 0)));
  }

  /** A note on this page (no text selected): kept as a bookmark with a note. */
  async function savePageNote() {
    const text = (pageNote ?? "").trim();
    if (!text || !here) { setPageNote(null); return; }
    if (bookmarkHere) {
      const b = await api.editBookmark(bookmarkHere.id, { note: text });
      setBookmarks((prev) => prev.map((x) => (x.id === b.id ? b : x)));
    } else {
      const b = await api.addBookmark(id, { locator: here.start, title: chapter || title, note: text, percent: percentOf(here.start) });
      setBookmarks((prev) => [...prev, b].sort((x, y) => (x.percent ?? 0) - (y.percent ?? 0)));
    }
    setPageNote(null);
  }

  async function removeBookmark(b: BookmarkRow) {
    await api.deleteBookmark(b.id);
    setBookmarks((prev) => prev.filter((x) => x.id !== b.id));
  }

  // Full screen where the browser allows it (iPad Safari, desktop). Where it
  // doesn't (iPhone), the button still hides the bars.
  useEffect(() => {
    const onChange = () => {
      const on = !!(document.fullscreenElement ?? (document as unknown as { webkitFullscreenElement?: Element }).webkitFullscreenElement);
      setFullscreen(on);
      setImmersive(false);
      if (on) setBars(false);
    };
    document.addEventListener("fullscreenchange", onChange);
    document.addEventListener("webkitfullscreenchange", onChange);
    return () => {
      document.removeEventListener("fullscreenchange", onChange);
      document.removeEventListener("webkitfullscreenchange", onChange);
    };
  }, []);

  function toggleFullscreen() {
    const doc = document as unknown as { webkitFullscreenElement?: Element; webkitExitFullscreen?: () => void };
    // Installed on the home screen (the iPad PWA) there's no browser bar to
    // hide and Safari has no full screen for pages: hiding Trove's own bars
    // and the status bar strip is what full screen means there.
    const standalone = window.matchMedia("(display-mode: standalone)").matches
      || (navigator as unknown as { standalone?: boolean }).standalone === true;
    if (standalone || immersive) {
      const on = !immersive;
      setImmersive(on);
      setFullscreen(on);
      setBars(!on);
      return;
    }
    if (document.fullscreenElement || doc.webkitFullscreenElement) {
      if (document.exitFullscreen) void document.exitFullscreen();
      else doc.webkitExitFullscreen?.();
      setBars(true);
      return;
    }
    const el = rootRef.current as unknown as { requestFullscreen?: () => Promise<void>; webkitRequestFullscreen?: () => void } | null;
    const fallback = () => { setImmersive(true); setFullscreen(true); setBars(false); };
    if (el?.requestFullscreen) void el.requestFullscreen().catch(fallback);
    else if (el?.webkitRequestFullscreen) el.webkitRequestFullscreen();
    else fallback();
  }

  const theme = THEMES[prefs.theme];

  // A new selection starts with an empty note.
  const selCfi = selection?.cfi;
  useEffect(() => { setNote(""); }, [selCfi]);

  // Behind the reader (the strip under it on an iPad home-screen app, the
  // overscroll area): the page's own colour, not the app's.
  useEffect(() => {
    const html = document.documentElement;
    const was = html.style.background;
    html.style.background = theme.bg;
    document.body.style.background = theme.bg;
    return () => { html.style.background = was; document.body.style.background = ""; };
  }, [theme.bg]);

  // Arrow keys and space are what people actually use to turn pages.
  onKeyRef.current = (event) => {
    if ((event.target as HTMLElement | null)?.closest?.("input, textarea, button")) return;
    if (event.key === "ArrowRight" || event.key === " " || event.key === "PageDown") turn(1);
    if (event.key === "ArrowLeft" || event.key === "PageUp") turn(-1);
    if (event.key === "Escape") setBars(true);
  };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => onKeyRef.current(event);
    window.addEventListener("keyup", onKey);
    return () => window.removeEventListener("keyup", onKey);
  }, []);
  // In the apps the status bar goes with the bars, and the safe area with it. The page keeps
  // the room it had, or every tap would move the words to other pages.
  useEffect(() => {
    const probe = probeRef.current, root = rootRef.current;
    if (!paged || !probe || !root) return;
    let wide = 0, top = 0, bottom = 0;
    const measure = () => {
      const s = getComputedStyle(probe);
      if (wide !== window.innerWidth) { wide = window.innerWidth; top = 0; bottom = 0; }
      top = Math.max(top, parseFloat(s.paddingTop) || 0);
      bottom = Math.max(bottom, parseFloat(s.paddingBottom) || 0);
      root.style.setProperty("--page-top", `${top}px`);
      root.style.setProperty("--page-bottom", `${bottom}px`);
    };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(probe, { box: "border-box" });
    window.addEventListener("resize", measure);
    return () => { watch.disconnect(); window.removeEventListener("resize", measure); };
  }, [paged]);
  // The panels start under the top bar, which lies over the page on touch screens.
  useEffect(() => {
    const h = headerRef.current?.offsetHeight;
    if (h) rootRef.current?.style.setProperty("--bar-h", `${h}px`);
  }, [bars, paged, panel]);

  // Pages in the chapter aren't known when scrolling: that stop is left out.
  const feet = FOOT.filter((f) => f !== "chapter-page" || paged);
  const foot = feet.includes(prefs.foot) ? prefs.foot : feet[0];
  const says = footText(foot, spot, pageOf, percent) ?? (foot === "none" || foot === "chapter-page" ? null : "Measuring the book…");
  const nextFoot = () => setPrefs({ ...prefs, foot: feet[(feet.indexOf(foot) + 1) % feet.length] });

  return (
    <div ref={rootRef} className={`reader reader-${prefs.theme}${bars ? "" : " bars-hidden"}${immersive ? " immersive" : ""}${paged ? " paged" : ""}`} style={{ ["--page-bg" as string]: theme.bg, ["--page-fg" as string]: theme.fg }}>
      {prefs.night && (
        <div className="night-light" aria-hidden style={{
          ["--warm" as string]: String(prefs.warmth / 100), ["--dim" as string]: String(prefs.dim / 100),
        }} />
      )}
      <div ref={probeRef} className="safe-probe" aria-hidden />
      <header ref={headerRef}>
        <LeaveReader to={`/item/${id}`} className="icon-btn" title="Back"><ArrowLeft size={18} /></LeaveReader>
        <div className="reader-titles">
          <strong>{title}</strong>
          {chapter && <span className="muted">{chapter}</span>}
        </div>
        <div className="spacer" />
        <button className={`icon-btn${bookmarkHere ? " active" : ""}`} title={bookmarkHere ? "Remove bookmark" : "Bookmark this page"} onClick={() => void toggleBookmark()}>
          {bookmarkHere ? <BookmarkCheck size={18} /> : <Bookmark size={18} />}
        </button>
        <button className={`icon-btn${prefs.night ? " active" : ""}`} title="Night light" onClick={() => setPrefs({ ...prefs, night: !prefs.night })}><Moon size={18} /></button>
        <button className="icon-btn" title={fullscreen ? "Exit full screen" : "Full screen"} onClick={toggleFullscreen}>
          {fullscreen ? <Minimize size={18} /> : <Maximize size={18} />}
        </button>
        <button className={`icon-btn${panel === "toc" ? " active" : ""}`} title="Contents" onClick={() => setPanel(panel === "toc" ? "none" : "toc")}><List size={18} /></button>
        <button className={`icon-btn${panel === "notes" ? " active" : ""}`} title="Notes, highlights and bookmarks" onClick={() => setPanel(panel === "notes" ? "none" : "notes")}>
          <Highlighter size={18} />{highlights.length + bookmarks.length > 0 && <span className="badge-dot">{highlights.length + bookmarks.length}</span>}
        </button>
        <button className={`icon-btn${panel === "look" ? " active" : ""}`} title="Text and theme" onClick={() => setPanel(panel === "look" ? "none" : "look")}><Type size={18} /></button>
      </header>

      {/* The viewport is always mounted and always empty as far as React is
          concerned: epub.js appends an iframe into it, and any React child here
          would be reconciled away on the next render. Status text is a sibling
          overlay instead. */}
      <div className="viewport-wrap">
        <button className="page-turn left" onClick={() => turn(-1)} aria-label="Previous"><ChevronLeft size={22} /></button>
        <div className="viewport" ref={viewportRef} />
        <button className="page-turn right" onClick={() => turn(1)} aria-label="Next"><ChevronRight size={22} /></button>
        {loading && !error && <div className="reader-overlay muted">Opening…</div>}
        {error && <div className="reader-overlay error">{error}</div>}

        {panel === "look" && (
          <aside className="reader-panel look">
            <div className="panel-head"><strong>Text and theme</strong><button className="icon-btn" onClick={() => setPanel("none")}><X size={16} /></button></div>
            <div className="seg" role="group" aria-label="How the book moves">
              <button className={paged ? "" : "on"} aria-pressed={!paged} onClick={() => setPrefs({ ...prefs, mode: "scroll" })}>Scroll</button>
              <button className={paged ? "on" : ""} aria-pressed={paged} onClick={() => setPrefs({ ...prefs, mode: "pages" })}>Pages</button>
            </div>
            <div className="theme-swatches">
              {(Object.keys(THEMES) as ReaderPrefs["theme"][]).map((k) => (
                <button key={k} className={`swatch${prefs.theme === k ? " on" : ""}`} style={{ background: THEMES[k].bg, color: THEMES[k].fg }}
                  onClick={() => setPrefs({ ...prefs, theme: k })}>Aa<small>{THEMES[k].label}</small></button>
              ))}
            </div>
            <label>Font</label>
            <div className="seg font-list">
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
            <label className="check-row">
              <span>Night light</span>
              <input type="checkbox" checked={prefs.night} onChange={(e) => setPrefs({ ...prefs, night: e.target.checked })} />
            </label>
            {prefs.night && <>
              <label>Warmth <span className="muted">{prefs.warmth}%</span></label>
              <input type="range" min={0} max={100} step={5} value={prefs.warmth} onChange={(e) => setPrefs({ ...prefs, warmth: Number(e.target.value) })} />
              <label>Dim <span className="muted">{prefs.dim}%</span></label>
              <input type="range" min={0} max={70} step={5} value={prefs.dim} onChange={(e) => setPrefs({ ...prefs, dim: Number(e.target.value) })} />
            </>}
            <button className="ghost" onClick={() => setPrefs({ ...DEFAULT_PREFS, mode: prefs.mode })}>Reset</button>
          </aside>
        )}

        {panel === "toc" && (
          <aside className="reader-panel">
            <div className="panel-head"><strong>Contents</strong><button className="icon-btn" onClick={() => setPanel("none")}><X size={16} /></button></div>
            {toc.length === 0 && <p className="muted">This book has no table of contents.</p>}
            <ul className="toc">
              {toc.map((t, n) => (
                <li key={n} style={{ paddingLeft: t.depth * 14 }} className={t.label === chapter ? "on" : ""}>
                  <button onClick={() => { goTo(t.href); setPanel("none"); }}>{t.label}</button>
                </li>
              ))}
            </ul>
          </aside>
        )}

        {panel === "notes" && (
          <aside className="reader-panel">
            <div className="panel-head">
              <strong>Notes</strong>
              <Link to={`/highlights?item_id=${id}`} className="muted small">All highlights</Link>
              <button className="icon-btn" onClick={() => setPanel("none")}><X size={16} /></button>
            </div>
            {pageNote === null ? (
              <button className="ghost" onClick={() => setPageNote(bookmarkHere?.note ?? "")}><NotebookPen size={15} /> {bookmarkHere?.note ? "Edit the note on this page" : "Add a note on this page"}</button>
            ) : (
              <div className="page-note">
                <textarea autoFocus rows={3} placeholder="Your note" value={pageNote} onChange={(e) => setPageNote(e.target.value)} />
                <div className="row"><span className="spacer" /><button className="ghost" onClick={() => setPageNote(null)}>Cancel</button><button className="primary" onClick={() => void savePageNote()}>Save note</button></div>
              </div>
            )}
            <h4 className="panel-sub">Bookmarks and notes</h4>
            {bookmarks.length === 0 && <p className="muted small">Tap the bookmark button at the top to mark a page.</p>}
            <ul className="hl-list">
              {bookmarks.map((b) => (
                <li key={b.id} className="bm-row">
                  <button className="hl-text" disabled={!b.locator.startsWith("epubcfi")}
                    onClick={() => { goTo(b.locator); setPanel("none"); }}>
                    <strong>{b.title || "Bookmark"}</strong>{b.percent != null && <span className="muted"> · {Math.round(b.percent)}%</span>}
                  </button>
                  {b.note && <p className="hl-note">{b.note}</p>}
                  <div className="hl-meta muted">
                    <span className="spacer" />
                    <button className="icon-btn" title="Delete" onClick={() => void removeBookmark(b)}><Trash2 size={14} /></button>
                  </div>
                </li>
              ))}
            </ul>
            <h4 className="panel-sub">Highlights</h4>
            {highlights.length === 0 && <p className="muted small">Select text to highlight it or add a note to it.</p>}
            <ul className="hl-list">
              {highlights.map((h) => (
                <li key={h.id} style={{ borderColor: HL_COLORS[h.color ?? "yellow"] }}>
                  <button className="hl-text" disabled={!whereIs(h)}
                    onClick={() => { const at = whereIs(h); if (at) goTo(at); }}>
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
        <button className="foot-says" title="Change what this says" aria-label={`${says ?? "Nothing shown"}. Press to change`} onClick={nextFoot}>{says}</button>
        <div className="progress-bar">
          <div style={{ width: `${percent}%` }} />
        </div>
        {foot !== "none" && <span>{percent}%</span>}
      </footer>
    </div>
  );
}
