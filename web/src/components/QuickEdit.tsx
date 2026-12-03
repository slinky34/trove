import { Pencil, RefreshCw, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { ApiError, api, bustCovers, type ItemDetail, type SeriesDetail } from "../lib/api";
import { SeriesEditDialog, SeriesFindDialog } from "../pages/Series";
import { EditMetadataDialog, FindMetadataDialog } from "./MetadataDialogs";

// Fetched once per page load: may this user edit metadata?
let canEditPromise: Promise<boolean> | null = null;
function canEdit(): Promise<boolean> {
  canEditPromise ??= api
    .myPermissions()
    .then((p) => Boolean(p.permissions.edit_metadata))
    .catch(() => false);
  return canEditPromise;
}

type Open =
  | { kind: "item"; mode: "edit" | "find"; item: ItemDetail }
  | { kind: "series"; mode: "edit" | "find"; s: SeriesDetail }
  | null;

/** Pencil on a cover: edit, find or refresh metadata without opening the book or series. */
export default function QuickEdit({ itemId, seriesId, onChanged }: { itemId?: number; seriesId?: number; onChanged?: () => void }) {
  const [allowed, setAllowed] = useState(false);
  const [menu, setMenu] = useState(false);
  const [open, setOpen] = useState<Open>(null);
  const [toast, setToast] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void canEdit().then(setAllowed);
  }, []);
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setMenu(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 3500);
    return () => clearTimeout(t);
  }, [toast]);

  if (!allowed) return null;

  const stop = (e: React.SyntheticEvent) => {
    e.preventDefault();
    e.stopPropagation();
  };

  async function choose(e: React.MouseEvent, mode: "edit" | "find" | "refresh") {
    stop(e);
    setMenu(false);
    try {
      if (seriesId != null) {
        const s = await api.seriesDetail(seriesId);
        if (mode === "refresh") {
          const ids = [...s.volumes, ...s.chapters, ...s.specials].map((x) => x.id);
          await api.refreshMetadata(ids);
          setToast(`Refreshing metadata for ${ids.length} ${ids.length === 1 ? "item" : "items"}…`);
        } else setOpen({ kind: "series", mode, s });
      } else if (itemId != null) {
        if (mode === "refresh") {
          await api.refreshMetadata([itemId]);
          setToast("Refreshing metadata…");
        } else setOpen({ kind: "item", mode, item: await api.item(itemId) });
      }
    } catch (err) {
      setToast(err instanceof ApiError ? err.message : "That didn't work");
    }
  }

  const done = () => {
    setOpen(null);
    bustCovers();
    onChanged?.();
  };

  return (
    // Dialogs go to <body> (cards can be transformed, which traps fixed overlays).
    // Their clicks still bubble through React to the card's link, so stop them
    // here, but only cancel the default for clicks on the pencil itself.
    <div
      className="quick-edit"
      ref={ref}
      onClick={(e) => {
        e.stopPropagation();
        if (ref.current?.contains(e.target as Node)) e.preventDefault();
      }}
    >
      <button className="quick-edit-btn" title="Edit" aria-label="Edit" onClick={(e) => { stop(e); setMenu((m) => !m); }}>
        <Pencil size={15} />
      </button>
      {menu && (
        <div className="quick-edit-menu" role="menu">
          <button role="menuitem" onClick={(e) => choose(e, "edit")}><Pencil size={14} /> Edit details</button>
          <button role="menuitem" onClick={(e) => choose(e, "find")}><Search size={14} /> Find metadata</button>
          <button role="menuitem" onClick={(e) => choose(e, "refresh")}><RefreshCw size={14} /> Refresh metadata</button>
        </div>
      )}
      {toast && createPortal(<div className="quick-edit-toast">{toast}</div>, document.body)}
      {open && createPortal(<>
      {open?.kind === "item" && open.mode === "edit" && <EditMetadataDialog item={open.item} onClose={() => setOpen(null)} onSaved={done} />}
      {open?.kind === "item" && open.mode === "find" && <FindMetadataDialog item={open.item} onClose={() => setOpen(null)} onApplied={done} />}
      {open?.kind === "series" && open.mode === "edit" && <SeriesEditDialog s={open.s} onClose={() => setOpen(null)} onSaved={done} />}
      {open?.kind === "series" && open.mode === "find" && <SeriesFindDialog s={open.s} onClose={() => setOpen(null)} onApplied={done} />}
      </>, document.body)}
    </div>
  );
}
