/** A collapsible settings section; remembers open/closed per browser. */
import { ChevronRight } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

/** Window event (detail = panel id) that opens a PanelFold and scrolls to it. */
export const OPEN_PANEL = "trove:open-panel";

export default function Fold({
  id,
  title,
  meta,
  defaultOpen = false,
  children,
}: {
  id: string;
  title: ReactNode;
  meta?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const key = `trove.fold.${id}`;
  const [open, setOpen] = useState<boolean>(() => {
    try {
      const v = localStorage.getItem(key);
      return v === null ? defaultOpen : v === "1";
    } catch {
      return defaultOpen;
    }
  });
  const toggle = () =>
    setOpen((o) => {
      try {
        localStorage.setItem(key, o ? "0" : "1");
      } catch {
        /* not remembered */
      }
      return !o;
    });
  return (
    <section className={`fold${open ? " open" : ""}`}>
      <button type="button" className="fold-head" onClick={toggle} aria-expanded={open}>
        <ChevronRight size={18} className="fold-chev" />
        <span className="fold-title">{title}</span>
        {meta && <span className="fold-meta">{meta}</span>}
      </button>
      {open && <div className="fold-body">{children}</div>}
    </section>
  );
}

function remembered(key: string, fallback: boolean): boolean {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : v === "1";
  } catch {
    return fallback;
  }
}

/** A whole settings panel that starts collapsed (title, chevron, a short summary) and
 * opens on tap; remembered per browser. `as="form"` keeps a panel that saves on submit. */
export function PanelFold({
  id,
  title,
  meta,
  actions,
  defaultOpen = false,
  as = "div",
  onSubmit,
  children,
}: {
  id: string;
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  defaultOpen?: boolean;
  as?: "div" | "form";
  onSubmit?: (e: FormEvent<HTMLFormElement>) => void;
  children: ReactNode;
}) {
  const key = `trove.panel.${id}`;
  const [open, setOpen] = useState<boolean>(() => remembered(key, defaultOpen));
  const boxRef = useRef<HTMLElement | null>(null);
  // Settings search asks a panel to open and come into view.
  useEffect(() => {
    const on = (e: Event) => {
      if ((e as CustomEvent<string>).detail !== id) return;
      setOpen(true);
      try { localStorage.setItem(key, "1"); } catch { /* not remembered */ }
      requestAnimationFrame(() => boxRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    };
    window.addEventListener(OPEN_PANEL, on);
    return () => window.removeEventListener(OPEN_PANEL, on);
  }, [id, key]);
  const toggle = () =>
    setOpen((o) => {
      try {
        localStorage.setItem(key, o ? "0" : "1");
      } catch {
        /* not remembered */
      }
      return !o;
    });
  const head = (
    <div className="panel-fold-head">
      <button type="button" onClick={toggle} aria-expanded={open}>
        <ChevronRight size={18} className="fold-chev" />
        <h3>{title}</h3>
        {meta != null && meta !== "" && <span className="fold-meta">{meta}</span>}
      </button>
      {open && actions}
    </div>
  );
  const cls = `panel panel-fold${open ? " open" : ""}`;
  if (as === "form") {
    return (
      <form className={cls} onSubmit={onSubmit} ref={(el) => { boxRef.current = el; }} data-panel={id}>
        {head}
        {open && <div className="panel-fold-body">{children}</div>}
      </form>
    );
  }
  return (
    <div className={cls} ref={(el) => { boxRef.current = el; }} data-panel={id}>
      {head}
      {open && <div className="panel-fold-body">{children}</div>}
    </div>
  );
}
