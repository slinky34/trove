/**
 * Every highlight and note in one place, from the web reader, KOReader and Kobo:
 * search, filter by colour or where it was made, export, or send to Readwise.
 */
import { Download, Highlighter, Search, Send } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, ApiError, coverUrl, type HighlightFilter, type HighlightRow } from "../lib/api";

const COLORS: Record<string, string> = {
  yellow: "#ffd60a", green: "#5ad17a", blue: "#5ab0ff", pink: "#ff7eb6", purple: "#b18cff", orange: "#ff9f43",
  red: "#ff5c5c", gray: "#9a9a9a",
};
const SOURCE: Record<string, string> = { web: "Web reader", koreader: "KOReader", kobo: "Kobo" };

export default function HighlightsPage() {
  const [params, setParams] = useSearchParams();
  const [rows, setRows] = useState<HighlightRow[] | null>(null);
  const [q, setQ] = useState(params.get("q") ?? "");
  const [msg, setMsg] = useState<string | null>(null);
  const filter: HighlightFilter = useMemo(() => ({
    q: params.get("q") ?? undefined,
    source: params.get("source") ?? undefined,
    color: params.get("color") ?? undefined,
    item_id: params.get("item_id") ? Number(params.get("item_id")) : undefined,
  }), [params]);

  useEffect(() => {
    setRows(null);
    api.allHighlights(filter).then(setRows).catch(() => setRows([]));
  }, [filter]);

  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const books = useMemo(() => {
    const out = new Map<number, { book: string; authors: string[]; rows: HighlightRow[] }>();
    (rows ?? []).forEach((r) => {
      const b = out.get(r.item_id) ?? { book: r.book, authors: r.authors, rows: [] };
      b.rows.push(r);
      out.set(r.item_id, b);
    });
    out.forEach((b) => b.rows.sort((a, c) => (a.percent ?? 0) - (c.percent ?? 0)));
    return [...out.entries()];
  }, [rows]);

  async function readwise() {
    setMsg(null);
    try {
      const r = await api.sendToReadwise();
      setMsg(`Sent ${r.sent} highlights to Readwise.`);
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Couldn't reach Readwise");
    }
  }

  return (
    <>
      <div className="page-head">
        <div style={{ flex: 1 }}>
          <h2><Highlighter size={22} style={{ verticalAlign: "-3px" }} /> Highlights</h2>
          <p>{rows ? `${rows.length} highlight${rows.length === 1 ? "" : "s"} across ${books.length} book${books.length === 1 ? "" : "s"}` : "Loading…"}</p>
        </div>
        <div className="row" style={{ gap: 8 }}>
          {(["markdown", "csv", "json"] as const).map((f) => (
            <a key={f} className="button" href={api.highlightsExportUrl(f, filter)} download>
              <Download size={15} /> {f === "markdown" ? "Markdown" : f.toUpperCase()}
            </a>
          ))}
          <button onClick={() => void readwise()} title="Connect Readwise in Settings → Tracking"><Send size={15} /> Readwise</button>
        </div>
      </div>
      {msg && <div className="notice">{msg}</div>}

      <div className="hl-hub-filters">
        <form style={{ display: "contents" }} onSubmit={(e) => { e.preventDefault(); set("q", q.trim() || null); }}>
          <input placeholder="Search highlights, notes and titles" value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="submit"><Search size={15} /></button>
        </form>
        <select value={filter.source ?? ""} onChange={(e) => set("source", e.target.value || null)}>
          <option value="">Everywhere</option>
          {Object.entries(SOURCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={filter.color ?? ""} onChange={(e) => set("color", e.target.value || null)}>
          <option value="">Any colour</option>
          {Object.keys(COLORS).map((c) => <option key={c} value={c}>{c[0].toUpperCase() + c.slice(1)}</option>)}
        </select>
        {filter.item_id && <button className="chip" onClick={() => set("item_id", null)}>One book only ✕</button>}
      </div>

      {rows && rows.length === 0 && (
        <div className="notice">
          No highlights yet. Select text in the web reader, or sync highlights from KOReader with the Trove plugin.
        </div>
      )}

      {books.map(([itemId, b]) => (
        <section key={itemId} className="hl-book">
          <div className="hl-book-head">
            <img src={coverUrl({ id: itemId, has_cover: true }) ?? ""} alt="" loading="lazy" onError={(e) => (e.currentTarget.style.visibility = "hidden")} />
            <div>
              <h3><Link to={`/item/${itemId}`}>{b.book}</Link></h3>
              <span className="muted small">{b.authors.join(", ")} · {b.rows.length} highlight{b.rows.length === 1 ? "" : "s"}</span>
            </div>
          </div>
          {b.rows.map((r) => (
            <div key={r.id} className="hl-card" style={{ borderColor: COLORS[r.color ?? "yellow"] ?? COLORS.yellow }}>
              <blockquote>{r.text}</blockquote>
              {r.note && <p className="hl-note">{r.note}</p>}
              <div className="hl-meta muted">
                {r.chapter && <span>{r.chapter}</span>}
                {r.percent != null && <span>{Math.round(r.percent)}%</span>}
                <span className="chip">{SOURCE[r.source] ?? r.source}</span>
                <span className="spacer" />
                {r.source === "web" && r.locator?.startsWith("epubcfi") && <Link to={`/read/${itemId}`} className="small">Open</Link>}
              </div>
            </div>
          ))}
        </section>
      ))}
    </>
  );
}
