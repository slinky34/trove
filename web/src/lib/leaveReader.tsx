/** Closing a reader, without leaving it behind in Back.
 *
 * A reader takes up one place in the browser's history. Closing it goes back to
 * the page it was opened from, or puts the book's own page in the reader's place,
 * so Back from there never opens the reader again. */
import { useCallback, useEffect, type MouseEvent, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

const KEY = "trove.trail";

/** React Router keeps the place in history here. The apps' packed reader has none. */
const place = () => (window.history.state as { idx?: number } | null)?.idx ?? 0;

function trail(): Record<number, string> {
  try {
    return (JSON.parse(sessionStorage.getItem(KEY) ?? "{}") as Record<number, string> | null) ?? {};
  } catch {
    return {};
  }
}

/** Notes which page is at each place in history, so it survives a reload. */
export function useTrail() {
  const { pathname, key } = useLocation();
  useEffect(() => {
    try {
      sessionStorage.setItem(KEY, JSON.stringify({ ...trail(), [place()]: pathname }));
    } catch {
      /* private windows can refuse; closing a reader still works */
    }
  }, [pathname, key]);
}

/** `known` is false while the reader can't say yet which page is the book's own. */
export function useLeaveReader(to: string, known = true) {
  const navigate = useNavigate();
  return useCallback(() => {
    const at = place();
    if (at > 0 && (!known || trail()[at - 1] === to)) navigate(-1);
    else navigate(to, { replace: true });
  }, [navigate, to, known]);
}

/** The reader's own Back. Still a link, so it can be opened in a new tab. */
export function LeaveReader({ to, className, title, children }: { to: string; className?: string; title?: string; children: ReactNode }) {
  const leave = useLeaveReader(to);
  function onClick(e: MouseEvent) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    leave();
  }
  return <Link to={to} className={className} title={title} onClick={onClick}>{children}</Link>;
}
