/** "Read next": sequels, prequels, spin-offs and side stories of a series. */
import { Link2, Plus, RefreshCw, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api, ApiError, type SeriesCard, type SeriesLinkRow } from "../lib/api";

const RELATIONS = ["sequel", "prequel", "side story", "spin-off", "main story", "alternative", "related"];

export default function SeriesLinks({ seriesId, admin }: { seriesId: number; admin: boolean }) {
  const [links, setLinks] = useState<SeriesLinkRow[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SeriesCard[]>([]);
  const [relation, setRelation] = useState("sequel");
  const [msg, setMsg] = useState<string | null>(null);

  const load = () => api.seriesLinks(seriesId).then(setLinks).catch(() => setLinks([]));
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seriesId]);

  useEffect(() => {
    if (!adding || q.trim().length < 2) return setHits([]);
    const t = window.setTimeout(() => {
      api.seriesList({ q: q.trim(), limit: 8 }).then((p) => setHits(p.items.filter((s) => s.id !== seriesId))).catch(() => setHits([]));
    }, 250);
    return () => window.clearTimeout(t);
  }, [q, adding, seriesId]);

  async function lookup() {
    setMsg(null);
    try {
      const r = await api.lookupSeriesLinks(seriesId);
      setMsg(r.found ? `AniList lists ${r.found} related series.` : "AniList has no related series for this one.");
      await load();
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Lookup failed");
    }
  }

  if (!links) return null;
  if (links.length === 0 && !admin) return null;
  return (
    <div className="series-links-wrap">
      <div className="row small" style={{ gap: 8, alignItems: "center", margin: "6px 0" }}>
        <strong><Link2 size={14} style={{ verticalAlign: "-2px" }} /> Related</strong>
        {admin && <button className="chip" onClick={() => setAdding((a) => !a)}><Plus size={12} /> Link</button>}
        {admin && <button className="chip" onClick={() => void lookup()} title="Look up on AniList"><RefreshCw size={12} /> AniList</button>}
        {msg && <span className="muted">{msg}</span>}
      </div>
      <div className="series-links">
        {links.map((l) => {
          const body = (
            <>
              <span className="rel">{l.relation}</span>
              <span>{l.title ?? "Untitled"}</span>
            </>
          );
          return (
            <span key={`${l.id}-${l.series_id}`} className={`series-link${l.in_library ? "" : " away"}`}>
              {l.in_library && l.series_id ? <Link to={`/series/${l.series_id}`}>{body}</Link>
                : l.anilist_id ? <a href={`https://anilist.co/manga/${l.anilist_id}`} target="_blank" rel="noreferrer">{body}</a>
                : body}
              {admin && l.source === "manual" && (
                <button className="icon-btn" style={{ width: 20, height: 20 }} title="Remove link"
                  onClick={() => void api.deleteSeriesLink(seriesId, l.id).then(load)}><X size={12} /></button>
              )}
            </span>
          );
        })}
      </div>
      {adding && (
        <div className="panel row small" style={{ marginTop: 8 }}>
          <select value={relation} onChange={(e) => setRelation(e.target.value)}>
            {RELATIONS.map((r) => <option key={r}>{r}</option>)}
          </select>
          <input autoFocus placeholder="Find a series in your library" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} />
          <div style={{ flexBasis: "100%", display: "flex", flexWrap: "wrap", gap: 6 }}>
            {hits.map((h) => (
              <button key={h.id} className="chip" onClick={() => void api.addSeriesLink(seriesId, h.id, relation).then(() => { setAdding(false); setQ(""); return load(); })}>
                {h.name}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
