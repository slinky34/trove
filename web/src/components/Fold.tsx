/** A collapsible settings section; remembers open/closed per browser. */
import { ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";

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
