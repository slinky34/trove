/** How far into a book you are and how long is left, as the line under the page tells it. */

/** What the line can say, in the order that pressing it goes through. */
export const FOOT = ["chapter-page", "chapter-time", "book-time", "book-page", "none"] as const;
export type Foot = (typeof FOOT)[number];

/** A book is measured in stretches of this many characters, about a printed page each. */
export const STRETCH = 1600;
/** Seconds for a stretch before anything is known about the reader: about 250 words a minute. */
const START = 64;
const KEY = "trove.reader.pace";

export interface Spot {
  /** Stretches before this place, and in the whole book. */
  at: number;
  total: number;
  /** Stretches in this chapter, and where it ends. */
  chapter: number;
  chapterEnd: number;
  /** Pages in the printed book, if known. */
  printed: number | null;
}

export function pace(): number {
  try {
    const n = Number(localStorage.getItem(KEY));
    return n >= 15 && n <= 300 ? n : START;
  } catch {
    return START;
  }
}

/** Learns the reader's pace from the places they pass. Breaks don't count, and neither does leafing through. */
export function paceKeeper() {
  let from: number | null = null, last = 0, seconds = 0, seen = 0;
  return (at: number, now = Date.now()) => {
    const gap = (now - seen) / 1000;
    if (from === null || at < last || at - last > 6 || gap > 300) {
      from = at;
      seconds = 0;
    } else {
      seconds += gap;
    }
    last = at;
    seen = now;
    if (at - from < 3) return;
    const each = seconds / (at - from);
    if (each >= 15 && each <= 300) {
      try { localStorage.setItem(KEY, String(Math.round(pace() * 0.7 + each * 0.3))); } catch { /* private mode */ }
    }
    from = at;
    seconds = 0;
  };
}

function time(stretches: number): string {
  const minutes = Math.max(1, Math.round((stretches * pace()) / 60));
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return [h && `${h} hr${h > 1 ? "s" : ""}`, (m || !h) && `${m} min${m === 1 ? "" : "s"}`].filter(Boolean).join(" ");
}

/** What the line says, or null if that can't be told (yet). */
export function footText(foot: Foot, s: Spot | null, page: { page: number; total: number } | null): string | null {
  if (foot === "chapter-page") return page && page.total > 0 ? `Page ${page.page} of ${page.total} in this chapter` : null;
  if (!s) return null;
  if (foot === "chapter-time") {
    const left = page && page.total > 0 ? (s.chapter * (page.total - page.page + 1)) / page.total : s.chapterEnd - s.at;
    return `${time(left)} left in chapter`;
  }
  if (foot === "book-time") return `${time(s.total - s.at)} left in book`;
  if (foot === "book-page") {
    const pages = s.printed || s.total;
    return `Page ${Math.min(pages, Math.floor((s.at / s.total) * pages) + 1).toLocaleString()} of ${pages.toLocaleString()}`;
  }
  return null;
}
