/**
 * The web app's own book and comic readers, packed for the phone, tablet and Mac apps
 * (npm run build:readers), so reading looks and works the same in both.
 *
 * The app around this page holds the sign-in. This page never sees it: API calls are handed
 * to the app, and the book, page images and fonts come from the app at the usual addresses.
 *
 * Page -> app: {type: "loaded" | "api" | "setting" | "bars" | "leave", ...}
 * App -> page: TroveApp.start({path, settings, foldable}), TroveApp.answer(n, status, body),
 *              TroveApp.insets(top, bottom) where the page can't tell the safe areas itself,
 *              TroveApp.foldable() on a phone that turns out to fold,
 *              TroveApp.keyboard(height) when the keyboard covers the page,
 *              TroveApp.leave() for the phone's own Back, so the place is saved first
 */
import { useEffect, useLayoutEffect } from "react";
import ReactDOM from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";

import ComicReader from "./pages/ComicReader";
import ReaderPage from "./pages/Reader";
import "./styles.css";
import "./readerApp.css";

type Host = {
  webkit?: { messageHandlers?: { trove?: { postMessage: (s: string) => void } } };
  TroveHost?: { postMessage: (s: string) => void };
  TroveApp?: unknown;
};
const host = window as unknown as Host;

function tell(message: Record<string, unknown>) {
  const text = JSON.stringify(message);
  if (host.webkit?.messageHandlers?.trove) host.webkit.messageHandlers.trove.postMessage(text);
  else host.TroveHost?.postMessage(text);
}

/* ---------- API calls go through the app ---------- */

const waiting = new Map<number, (r: Response) => void>();
let calls = 0;
const realFetch = window.fetch.bind(window);
window.fetch = (input, init) => {
  const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  // The book itself is served by the app, whole.
  if (!url.startsWith("/api/v1/") || /^\/api\/v1\/items\/\d+\/file/.test(url)) return realFetch(input, init);
  return new Promise((resolve) => {
    const n = ++calls;
    waiting.set(n, resolve);
    tell({ type: "api", n, method: (init?.method ?? "GET").toUpperCase(), path: url.slice("/api/v1".length), body: (init?.body as string | undefined) ?? null });
  });
};

/* ---------- Settings are kept by the app ---------- */

function keepSettings(saved: Record<string, string>) {
  for (const [k, v] of Object.entries(saved)) localStorage.setItem(k, v);
  const set = Storage.prototype.setItem;
  Storage.prototype.setItem = function (key: string, value: string) {
    set.call(this, key, value);
    if (key.startsWith("trove.")) tell({ type: "setting", key, value: String(value) });
  };
}

/** The app follows the device's light or dark setting. */
function followTheme() {
  const light = window.matchMedia("(prefers-color-scheme: light)");
  const apply = () => { document.documentElement.dataset.theme = light.matches ? "light" : "dark"; };
  apply();
  light.addEventListener("change", apply);
  document.documentElement.dataset.accent = "red";
}

/** Tells the app when the bars come and go, so it can do the same with the status bar. */
function watchBars(root: HTMLElement) {
  let last = "";
  const check = () => {
    const reader = root.querySelector<HTMLElement>(".reader");
    const comic = root.querySelector(".comic");
    const shown = reader ? !reader.classList.contains("bars-hidden") : comic ? !!comic.querySelector("header.comic-bar") : true;
    const paper = reader?.style.getPropertyValue("--page-bg") || (comic ? "#000000" : "");
    const now = JSON.stringify({ type: "bars", shown, paper, comic: !!comic });
    if (now !== last) { last = now; tell(JSON.parse(now)); }
  };
  new MutationObserver(check).observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "style"] });
}

/** Anywhere that isn't a reader is the app's own screen. */
function Leave() {
  const { pathname } = useLocation();
  useEffect(() => tell({ type: "leave", path: pathname }), [pathname]);
  return null;
}

let leave = () => {};
function Back() {
  const go = useNavigate();
  useEffect(() => { leave = () => go("/"); }, [go]);
  return null;
}

/** Each book gets a fresh reader. */
function Book() {
  const { itemId } = useParams();
  return <ReaderPage key={itemId} />;
}

function Shell({ path }: { path: string }) {
  useLayoutEffect(() => document.documentElement.classList.add("in-app"), []);
  return (
    <MemoryRouter initialEntries={["/", path]} initialIndex={1}>
      <Back />
      <Routes>
        <Route path="/read/:itemId" element={<Book />} />
        <Route path="/comic/:itemId" element={<ComicReader />} />
        <Route path="*" element={<Leave />} />
      </Routes>
    </MemoryRouter>
  );
}

// Never inside one of a book's own frames.
if (window === window.top) {
  const root = document.getElementById("root")!;
  let started = false;
  host.TroveApp = {
    start({ path, settings, foldable }: { path: string; settings: Record<string, string>; foldable?: boolean }) {
      if (started) return;
      started = true;
      document.documentElement.classList.toggle("foldable", !!foldable);
      keepSettings(settings);
      followTheme();
      watchBars(root);
      ReactDOM.createRoot(root).render(<Shell path={path} />);
    },
    insets(top: number, bottom: number) {
      document.documentElement.style.setProperty("--safe-top", `${top}px`);
      document.documentElement.style.setProperty("--safe-bottom", `${bottom}px`);
    },
    foldable() {
      document.documentElement.classList.add("foldable");
      window.dispatchEvent(new Event("resize"));
    },
    /** Lifts the box being typed in above the keyboard. Shrinking the page instead would lay the whole book out again. */
    keyboard(height: number) {
      const field = document.activeElement as HTMLElement | null;
      root.style.transform = "";
      if (!height || !field?.matches("input, textarea")) return;
      const box = (field.offsetParent ?? field).getBoundingClientRect();
      const lift = Math.min(box.bottom + 8 - (window.innerHeight - height), field.getBoundingClientRect().top - 90);
      if (lift > 0) root.style.transform = `translateY(${-lift}px)`;
    },
    leave: () => leave(),
    answer(n: number, status: number, body: string | null) {
      const resolve = waiting.get(n);
      waiting.delete(n);
      resolve?.(new Response(status === 204 ? null : body, { status, headers: { "Content-Type": "application/json" } }));
    },
  };
  tell({ type: "loaded" });
}
