/** Music artist page (Apple Music style): profile, top songs, albums, singles. */
import { Check, ChevronLeft, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ApiError, api, formatDuration, type MusicHit } from "../lib/api";

type ArtistData = Awaited<ReturnType<typeof api.musicArtist>>;

function RequestButton({ hit, small }: { hit: MusicHit; small?: boolean }) {
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  const [msg, setMsg] = useState<string | null>(null);
  async function go() {
    setState("busy");
    try {
      await api.createRequest({
        kind: "music",
        title: hit.title,
        creator: hit.artist || null,
        cover_url: hit.cover ?? null,
        year: hit.year ?? null,
        source: "deezer",
        payload: hit as unknown as Record<string, unknown>,
      });
      setState("done");
    } catch (err) {
      setState("error");
      setMsg(err instanceof ApiError ? err.message : "Couldn't request");
    }
  }
  if (state === "done") return <span className={`req-done${small ? " small" : ""}`}><Check size={14} /> Requested</span>;
  return (
    <button className={small ? "icon ghost" : "primary"} title={msg ?? `Request ${hit.type}`} disabled={state === "busy"} onClick={(e) => { e.preventDefault(); void go(); }}>
      <Plus size={small ? 16 : 18} />
      {!small && (hit.type === "artist" ? "Request artist" : "Request")}
    </button>
  );
}

function AlbumGrid({ title, items }: { title: string; items: MusicHit[] }) {
  if (!items.length) return null;
  return (
    <section className="am-section">
      <h3>{title}</h3>
      <div className="am-grid">
        {items.map((a) => (
          <div key={a.id} className="am-album">
            <div className="am-art">
              {a.cover ? <img src={a.cover} alt="" loading="lazy" /> : <div className="am-art-empty" />}
              <div className="am-art-action"><RequestButton hit={a} small /></div>
            </div>
            <div className="am-album-title" title={a.title}>{a.title}</div>
            <div className="am-album-sub">{a.year ?? ""}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

export default function ArtistPage() {
  const { artistId } = useParams();
  const navigate = useNavigate();
  const [data, setData] = useState<ArtistData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setData(null);
    api.musicArtist(Number(artistId)).then(setData).catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, [artistId]);

  if (error) return <div className="error">{error}</div>;
  if (!data) return <p className="muted">Loading…</p>;
  const albums = data.albums.filter((a) => a.record_type === "album" || a.record_type === "compile");
  const singles = data.albums.filter((a) => a.record_type === "single" || a.record_type === "ep");

  return (
    <div className="am-artist">
      <button className="linklike row" style={{ gap: 4, marginBottom: 10 }} onClick={() => navigate(-1)}>
        <ChevronLeft size={16} /> Back
      </button>
      <header className="am-hero">
        {data.artist.cover && <div className="am-hero-bg" style={{ backgroundImage: `url(${data.artist.cover})` }} />}
        <div className="am-hero-inner">
          {data.artist.cover ? <img className="am-avatar" src={data.artist.cover} alt="" /> : <div className="am-avatar" />}
          <div>
            <h1>{data.artist.title}</h1>
            <div className="am-meta">
              {data.albums.length} releases{data.fans ? ` · ${data.fans.toLocaleString()} fans on Deezer` : ""}
            </div>
            <div className="row" style={{ marginTop: 14, gap: 8 }}>
              <RequestButton hit={data.artist} />
              <Link className="button" to="/requests?tab=music">Search music</Link>
            </div>
          </div>
        </div>
      </header>

      {data.top.length > 0 && (
        <section className="am-section">
          <h3>Top Songs</h3>
          <div className="am-tracks">
            {data.top.map((t, i) => (
              <div key={t.id} className="am-track">
                {t.cover ? <img src={t.cover} alt="" /> : <div className="am-track-art" />}
                <span className="am-track-n">{i + 1}</span>
                <div className="am-track-text">
                  <div className="am-track-title">{t.title}</div>
                  <div className="am-track-sub">{t.album}</div>
                </div>
                <span className="am-track-dur">{t.duration ? formatDuration(t.duration) : ""}</span>
                <RequestButton hit={t} small />
              </div>
            ))}
          </div>
        </section>
      )}

      <AlbumGrid title="Albums" items={albums} />
      <AlbumGrid title="Singles & EPs" items={singles} />
    </div>
  );
}
