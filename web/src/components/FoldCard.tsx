/** A boxed settings card whose header folds it open and shut; remembers its state per browser. */
import { ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";

export default function FoldCard({
  id,
  title,
  actions,
  defaultOpen = false,
  children,
}: {
  id: string;
  title: ReactNode;
  actions?: ReactNode;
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
    <div className={`provider foldable${open ? " open" : ""}`} style={{ marginBottom: 10 }}>
      <div className="row provider-head" style={{ alignItems: "center" }} onClick={toggle} role="button" aria-expanded={open}>
        <ChevronRight size={18} className="fold-chev" style={{ marginTop: 0 }} />
        <strong style={{ flex: 1, minWidth: 0 }}>{title}</strong>
        {actions && <div className="row" onClick={(e) => e.stopPropagation()}>{actions}</div>}
      </div>
      {open && <div style={{ marginTop: 8 }}>{children}</div>}
    </div>
  );
}
