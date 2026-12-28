/** Read a PDF in the browser's own PDF viewer.
 *
 * The file is fetched with the auth header and shown from a blob URL, so the
 * token never ends up in a URL. The browser viewer doesn't report the page you
 * are on, so the toolbar has a page box: it opens at the saved page and saving
 * it updates progress (which also keeps KOReader/Kobo in step). While the tab
 * is visible Trove pings progress every minute, so reading time is counted.
 */
import { ArrowLeft, Save } from "lucide-react";
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import { api, auth } from "../lib/api";
import { LeaveReader } from "../lib/leaveReader";

export default function PdfReader() {
  const { itemId } = useParams();
  const id = Number(itemId);
  const [url, setUrl] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [pages, setPages] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const [startPage, setStartPage] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let blobUrl: string | null = null;
    let cancelled = false;
    (async () => {
      try {
        const detail = await api.item(id);
        if (cancelled) return;
        setTitle(detail.title);
        setPages(detail.page_count ?? null);
        const p = detail.progress?.page ?? 1;
        setPage(p || 1);
        setStartPage(p || 1);
        const r = await fetch(`/api/v1/items/${id}/file?fmt=pdf`, { headers: { Authorization: `Bearer ${auth.access ?? ""}` } });
        if (!r.ok) throw new Error(`Could not load the PDF (${r.status})`);
        const blob = await r.blob();
        if (cancelled) return;
        blobUrl = URL.createObjectURL(new Blob([blob], { type: "application/pdf" }));
        setUrl(blobUrl);
      } catch (err) {
        setError(String(err));
      }
    })();
    return () => {
      cancelled = true;
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  }, [id]);

  // Heartbeat: counts reading time while the page is open and visible.
  useEffect(() => {
    const t = setInterval(() => {
      if (document.visibilityState === "visible") void api.setProgress(id, { source: "web" }).catch(() => undefined);
    }, 60_000);
    void api.setProgress(id, { source: "web" }).catch(() => undefined);
    return () => clearInterval(t);
  }, [id]);

  async function save() {
    const percent = pages ? Math.min(100, (page / pages) * 100) : undefined;
    await api.setProgress(id, { page, percent, source: "web" });
    setSaved(true);
    setTimeout(() => setSaved(false), 1500);
  }

  return (
    <div className="reader-shell">
      <div className="reader-bar">
        <LeaveReader to={`/item/${id}`} className="button"><ArrowLeft size={16} /> Back</LeaveReader>
        <span className="reader-title" style={{ flex: 1 }}>{title}</span>
        <label className="row small">
          Page
          <input type="number" min={1} max={pages ?? undefined} value={page} onChange={(e) => setPage(Number(e.target.value) || 1)} style={{ width: 80 }} />
          {pages ? <span className="muted">of {pages}</span> : null}
        </label>
        <button onClick={() => void save()}><Save size={16} /> {saved ? "Saved" : "Save place"}</button>
      </div>
      {error && <div className="error" style={{ padding: 20 }}>{error}</div>}
      {url && <iframe className="pdf-frame" style={{ top: 52, height: "calc(100% - 52px)" }} src={`${url}#page=${startPage}`} title={title} />}
    </div>
  );
}
