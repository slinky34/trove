/*
 * The EPUB page shared by every Trove app. The app around it owns the buttons, the taps and
 * the saving; this only lays out the book and says where it is.
 *
 * App -> page: TroveReader.open({...}), next(), prev(), go(href), goPercent(0-100), style({...})
 * Page -> app: {type: "ready"|"toc"|"place"|"locations"|"error", ...}
 *
 * Places are EPUB CFIs, the same as Trove's web reader saves, so they carry across.
 */
(function () {
  "use strict";
  const THEMES = {
    light: ["#1d1d1f", "#ffffff"], sepia: ["#4b3a26", "#f6ecd9"],
    dark: ["#d6d9e0", "#15181f"], black: ["#c9ccd3", "#000000"],
  };
  let book = null, rendition = null, toc = [], look = {}, located = false, busy = Promise.resolve();

  function tell(message) {
    const text = JSON.stringify(message);
    if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.trove) window.webkit.messageHandlers.trove.postMessage(text);
    else if (window.TroveHost) window.TroveHost.postMessage(text);
    else (window.troveLog = window.troveLog || []).push(message);
  }

  function flatten(items, depth) {
    return items.reduce((all, i) => all.concat([{ label: (i.label || "").trim(), href: i.href, depth }], flatten(i.subitems || [], depth + 1)), []);
  }

  function chapterAt(href) {
    const file = (href || "").split("#")[0];
    let found = null;
    for (const t of toc) if (t.href.split("#")[0].endsWith(file) || file.endsWith(t.href.split("#")[0])) { found = t; break; }
    return found ? found.label : null;
  }

  function percentOf(location) {
    if (!located) return null;
    if (location.atEnd) return 100;
    const p = book.locations.percentageFromCfi(location.start.cfi);
    return typeof p === "number" && isFinite(p) ? Math.round(p * 1000) / 10 : null;
  }

  function report(location) {
    if (!location || !location.start || !location.start.cfi) return;
    tell({ type: "place", cfi: location.start.cfi, percent: percentOf(location), chapter: chapterAt(location.start.href),
      page: location.start.displayed ? location.start.displayed.page : null, pages: location.start.displayed ? location.start.displayed.total : null });
  }

  function applyLook() {
    const [fg, bg] = THEMES[look.theme] || THEMES.light;
    const dark = look.theme === "dark" || look.theme === "black";
    document.documentElement.style.setProperty("--bg", bg);
    if (!rendition) return;
    const t = rendition.themes;
    t.override("color", fg, true);
    t.override("background", bg, true);
    t.override("line-height", String(look.line || 1.5), true);
    t.override("font-family", look.font || "", !!look.font);
    t.fontSize((look.size || 100) + "%");
    t.default({
      "a, a:link, a:visited": { color: (dark ? "#ff8a98" : "#c2183a") + " !important" },
      "p, li, span, div, h1, h2, h3, h4, h5, h6, blockquote": dark ? { color: "inherit !important", background: "transparent !important" } : {},
      "img, svg": { "max-width": "100% !important" },
    });
  }

  async function open(options) {
    try {
      look = options.look || {};
      applyLook();
      const answer = await fetch(options.url || "book.epub");
      if (!answer.ok) throw new Error("The book couldn't be read.");
      book = ePub(await answer.arrayBuffer());
      await book.ready;
      toc = flatten(book.navigation ? book.navigation.toc : [], 0);
      tell({ type: "toc", toc });
      rendition = book.renderTo("view", { width: "100%", height: "100%", flow: "paginated", spread: "auto", minSpreadWidth: 900 });
      applyLook();
      if (options.locations) { try { book.locations.load(options.locations); located = book.locations.length() > 0; } catch (e) { located = false; } }
      const cfi = (options.cfi || "").startsWith("epubcfi") ? options.cfi : null;
      let shown = false;
      if (cfi) { try { await rendition.display(cfi); shown = true; } catch (e) { /* the file changed since */ } }
      if (!shown && located && options.percent > 0) { await rendition.display(book.locations.cfiFromPercentage(options.percent / 100)); shown = true; }
      if (!shown) await rendition.display();
      const opened = rendition.currentLocation();
      // Opening a book isn't reading it: nothing is reported until the place really moves.
      let last = opened && opened.start ? opened.start.cfi : null;
      let settled = !(options.percent > 0 && !cfi && !located);
      rendition.on("relocated", (l) => { if (!l || !l.start || !settled || l.start.cfi === last) return; last = l.start.cfi; report(l); });
      // epub.js empties the page when its size changes, and forgets where it was if that comes early.
      let redraw = 0;
      const refit = () => { clearTimeout(redraw); redraw = setTimeout(() => move(() => rendition.display(last || undefined)), 120); };
      rendition.on("resized", refit);
      if (rendition.manager && rendition.manager.views && rendition.manager.views.length === 0) refit();
      tell({ type: "ready", chapter: opened && opened.start ? chapterAt(opened.start.href) : null, percent: opened && opened.start ? percentOf(opened) : null });
      if (!located) {
        await book.locations.generate(1200);
        located = book.locations.length() > 0;
        if (located) {
          tell({ type: "locations", data: book.locations.save() });
          // A Kobo only knows a percentage; go there now that it means something.
          if (!settled) await rendition.display(book.locations.cfiFromPercentage(options.percent / 100));
        }
        settled = true;
        const now = rendition.currentLocation();
        if (now && now.start) { last = now.start.cfi; tell({ type: "ready", chapter: chapterAt(now.start.href), percent: percentOf(now) }); }
      }
    } catch (e) {
      tell({ type: "error", message: String((e && e.message) || e) });
    }
  }

  // One move at a time, or fast taps lose pages.
  function move(step) { busy = busy.then(step).catch(() => undefined); return true; }
  window.TroveReader = {
    open,
    next: () => rendition && move(() => rendition.next()),
    prev: () => rendition && move(() => rendition.prev()),
    go: (href) => rendition && move(() => rendition.display(href)),
    goPercent: (p) => located && move(() => rendition.display(book.locations.cfiFromPercentage(Math.min(0.999, Math.max(0, p / 100))))),
    style: (next) => {
      look = Object.assign({}, look, next);
      const at = rendition && rendition.currentLocation();
      applyLook();
      if (at && at.start) move(() => rendition.display(at.start.cfi));
      return true;
    },
  };
  tell({ type: "loaded" });
})();
