/** The parts of epub.js's scrolling this changes. Its own types leave them out. */
interface Chapter {
  displayed?: boolean;
  section: { next(): unknown; prev(): unknown };
  display(request: unknown): Promise<Chapter>;
  show(): void;
  destroy(): void;
}
interface Scroller {
  container: HTMLElement;
  request: unknown;
  trimTimeout?: number;
  views: { all(): Chapter[]; first(): Chapter | undefined; last(): Chapter | undefined };
  q: { enqueue(task: () => unknown): void };
  append(section: unknown): Chapter;
  prepend(section: unknown): Chapter;
  trim(): unknown;
  bounds(): { height: number };
  isVisible(view: Chapter, before: number, after: number, box: unknown): boolean;
  check(): Promise<unknown>;
  update(offset?: number): Promise<unknown>;
}

/** How long without movement counts as standing still. */
const STILL_MS = 150;

/**
 * Makes a book read by scrolling keep its chapters on screen and in place. epub.js by itself:
 * - waits for scrolling to stop before it loads the chapter you are already looking at, and drops
 *   chapters late without looking again. Both leave a blank page.
 * - adds the chapter above while the page still moves. iPhone and iPad ignore the scroll position
 *   set to make up for it during a bounce, so a flick up lands a whole chapter too early.
 * This loads chapters two screens ahead, while scrolling too, and changes what is above the reader
 * only when the page stands still. Returns what undoes it.
 */
export function steadyScroll(manager: unknown, holder: HTMLElement): () => void {
  const m = manager as Scroller;
  let moved = 0;
  let timer: number | undefined;
  let later: number | undefined;
  let asked = false;
  let over = false;

  const wait = () => {
    const top = m.container.scrollTop;
    const bouncing = top < 0 || top > Math.max(0, m.container.scrollHeight - m.container.clientHeight) + 1;
    return bouncing ? STILL_MS : Math.max(0, moved + STILL_MS - performance.now());
  };
  const near = (view: Chapter) => {
    const box = m.bounds();
    return m.isVisible(view, box.height * 2, box.height * 2, box);
  };
  const look = () => {
    if (asked || over) return;
    asked = true;
    m.q.enqueue(() => { asked = false; return over ? undefined : m.check(); });
  };
  const whenStill = (task: () => void) => {
    window.clearTimeout(later);
    later = window.setTimeout(() => {
      if (over) return;
      if (wait() > 0) whenStill(task); else task();
    }, Math.max(20, wait()));
  };

  m.update = () => Promise.all(m.views.all().map((view) => {
    if (near(view)) {
      if (view.displayed) { view.show(); return undefined; }
      return view.display(m.request).then((v) => v.show(), () => undefined);
    }
    m.q.enqueue(() => { if (m.views.all().includes(view) && !near(view)) view.destroy(); });
    return undefined;
  }));

  m.check = async () => {
    for (;;) {
      if (over) return false;
      const box = m.container;
      const margin = box.clientHeight * 2;
      const next = m.views.last()?.section.next();
      const prev = m.views.first()?.section.prev();
      if (next && box.scrollTop + box.clientHeight + margin >= box.scrollHeight) {
        await m.append(next).display(m.request).catch(() => undefined);
      } else if (prev && box.scrollTop < margin && wait() === 0) {
        await m.prepend(prev).display(m.request).catch(() => undefined);
      } else break;
    }
    await m.update();
    // What is left needs the page to stand still: the chapter above, and dropping far ones.
    if (wait() > 0) whenStill(look);
    else m.q.enqueue(() => { if (!over && wait() === 0) m.trim(); });
    return false;
  };

  const onScroll = () => {
    moved = performance.now();
    timer ??= window.setTimeout(() => { timer = undefined; look(); }, 80);
  };
  holder.addEventListener("scroll", onScroll, true);
  return () => {
    over = true;
    window.clearTimeout(timer);
    window.clearTimeout(later);
    holder.removeEventListener("scroll", onScroll, true);
  };
}
