import ePub, { type Book, type Rendition } from "epubjs";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, auth } from "../lib/api";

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
    (cfi: string, value: number, immediate = false) => {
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

        const record = (cfi: string, immediate = false) => {
          // percentageFromCfi throws (rather than returning null) before
          // locations are generated. Thrown inside the "relocated" handler it is
          // swallowed by epub.js's emitter, so the save below would never run
          // and progress would be lost for the whole session.
          let value = 0;
          try {
            value = Math.round((book.locations.percentageFromCfi(cfi) || 0) * 100);
          } catch {
            value = 0;
          }
          setPercent(value);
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
          record(location.start.cfi);
        });

        // Resume exactly where the reader left off; a CFI is precise, a
        // percentage is not.
        await rendition.display(detail.progress?.locator ?? undefined);
        if (cancelled) return;
        setLoading(false);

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
          record(opening, true);
        }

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
      if (lastCfi) flush(lastCfi);
      window.clearTimeout(saveTimer.current);
      localRendition?.destroy();
      localBook?.destroy();
      if (renditionRef.current === localRendition) renditionRef.current = null;
      // epub.js can leave its container behind after destroy(); React does not
      // own these nodes, so clear them by hand or the next mount stacks a second
      // reader on top of the first.
      if (viewportRef.current) viewportRef.current.innerHTML = "";
    };
  }, [id, save, flush]);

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
    <div className="reader">
      <header>
        <Link to={`/item/${id}`}>
          <button>← Back</button>
        </Link>
        <strong>{title}</strong>
        <div className="spacer" />
        <button onClick={() => renditionRef.current?.prev()}>Previous</button>
        <button onClick={() => renditionRef.current?.next()}>Next</button>
      </header>

      {/* The viewport is always mounted and always empty as far as React is
          concerned: epub.js appends an iframe into it, and any React child here
          would be reconciled away on the next render. Status text is a sibling
          overlay instead. */}
      <div className="viewport-wrap">
        <div className="viewport" ref={viewportRef} />
        {loading && !error && <div className="reader-overlay muted">Opening…</div>}
        {error && <div className="reader-overlay error">{error}</div>}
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
