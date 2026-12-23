import { Check, CheckCheck, ChevronLeft, CircleCheck, ListPlus, Play } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import {
  ApiError,
  api,
  formatDuration,
  type Item,
  type Library,
  type PodcastFeed,
  type PodcastHit,
  type PodcastPreview,
  type User,
} from "../lib/api";
import { usePlayer } from "../lib/player";

export default function PodcastsPage({
  user,
  libraries,
  onLibrariesChanged,
  embedded = false,
}: {
  user: User;
  libraries: Library[];
  onLibrariesChanged: () => void;
  /** Shown as the Podcasts tab of Requests: no page title. */
  embedded?: boolean;
}) {
  const { feedId } = useParams();
  const [feeds, setFeeds] = useState<PodcastFeed[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const podcastLibraries = libraries.filter((l) => l.media_type === "podcast");

  const refresh = () => api.podcastFeeds().then(setFeeds).catch(() => undefined).finally(() => setLoaded(true));
  useEffect(() => {
    void refresh();
  }, []);

  if (feedId) {
    const feed = feeds.find((f) => f.id === Number(feedId));
    if (feed) return <Episodes feed={feed} user={user} onChanged={refresh} />;
    return loaded
      ? <p className="muted">This podcast was removed, or it isn't shared with you. <Link to="/">Go home</Link></p>
      : <p className="muted">Loading…</p>;
  }

  return (
    <>
      <div className="toolbar">
        {embedded ? <span style={{ flex: 1 }} /> : <h2 style={{ flex: 1 }}>Podcasts</h2>}
        {feeds.length > 0 && <a className="button" href={api.opmlUrl()} download>Export OPML</a>}
        {user.is_admin && (
          <label className="button">
            Import OPML
            <input
              type="file"
              accept=".opml,.xml,text/xml"
              hidden
              onChange={async (e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                try {
                  const r = await api.importOpml(f);
                  setError(null);
                  alert(`Subscribing to ${r.queued} podcast(s) in the background. They appear here as they're added.`);
                  setTimeout(() => void refresh(), 4000);
                } catch (err) {
                  setError(String(err));
                }
              }}
            />
          </label>
        )}
      </div>
      {user.is_admin && (
        <AddPodcast
          libraries={podcastLibraries}
          onAdded={refresh}
          onError={setError}
          onLibrariesChanged={onLibrariesChanged}
        />
      )}
      {error && <div className="error">{error}</div>}

      <h3>Your podcasts</h3>
      {feeds.length === 0 && <p className="muted">No subscriptions yet. Search above to add one.</p>}
      <div className="grid">
        {feeds.map((f) => (
          <Link key={f.id} to={`/podcasts/${f.id}`} className="card">
            {f.image_url ? (
              <img className="cover square" src={f.image_url} alt="" loading="lazy" />
            ) : (
              <div className="cover square">{f.title}</div>
            )}
            <div className="title">{f.title}</div>
            <div className="byline">{f.episodes} episodes</div>
          </Link>
        ))}
      </div>
    </>
  );
}

function AddPodcast({
  libraries,
  onAdded,
  onError,
  onLibrariesChanged,
}: {
  libraries: Library[];
  onAdded: () => void;
  onError: (m: string | null) => void;
  onLibrariesChanged: () => void;
}) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<PodcastHit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState<{ feed_url: string; cover: string | null } | null>(null);

  async function search(e: FormEvent) {
    e.preventDefault();
    onError(null);
    const text = q.trim();
    if (/^https?:\/\//.test(text)) {
      setPicked({ feed_url: text, cover: null });
      return;
    }
    setBusy(true);
    try {
      setHits(await api.podcastSearch(text));
    } catch (err) {
      onError(err instanceof ApiError ? err.message : "Search failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel">
      <h3>Add a podcast</h3>
      {libraries.length === 0 && (
        <div className="notice row">
          <span style={{ flex: 1 }}>You need a podcast library to subscribe. Trove can create one in your library folder.</span>
          <button
            className="primary"
            onClick={() =>
              api
                .quickSetup(["podcasts"])
                .then((r) => {
                  if (r.problems.length) onError(r.problems.join("; "));
                  onLibrariesChanged();
                })
                .catch((err) => onError(err instanceof ApiError ? err.message : "Couldn't create it"))
            }
          >
            Create podcast library
          </button>
        </div>
      )}
      <form className="row" onSubmit={search}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search podcasts by name, or paste an RSS feed URL"
          style={{ flex: 1, minWidth: 240 }}
          required
        />
        <button className="primary" disabled={busy}>{busy ? "Searching…" : "Search"}</button>
      </form>
      {hits && hits.length === 0 && <p className="muted">No podcasts found.</p>}
      {hits && hits.length > 0 && (
        <div className="grid" style={{ marginTop: 16 }}>
          {hits.map((h) => (
            <button key={h.feed_url} className="card series-card" onClick={() => setPicked(h)}>
              {h.cover ? <img className="cover square" src={h.cover} alt="" loading="lazy" /> : <div className="cover square">{h.title}</div>}
              <div className="title">{h.title}</div>
              <div className="byline">{h.author}</div>
            </button>
          ))}
        </div>
      )}
      {picked && (
        <PodcastDialog
          feedUrl={picked.feed_url}
          fallbackCover={picked.cover}
          libraries={libraries}
          onClose={() => setPicked(null)}
          onAdded={() => {
            setPicked(null);
            setHits(null);
            setQ("");
            onAdded();
          }}
        />
      )}
    </div>
  );
}

function PodcastDialog({
  feedUrl,
  fallbackCover,
  libraries,
  onClose,
  onAdded,
}: {
  feedUrl: string;
  fallbackCover: string | null;
  libraries: Library[];
  onClose: () => void;
  onAdded: () => void;
}) {
  const [info, setInfo] = useState<PodcastPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [libraryId, setLibraryId] = useState(libraries[0]?.id);
  const [download, setDownload] = useState<"none" | "latest" | "all">("latest");
  const [count, setCount] = useState(3);
  const [auto, setAuto] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .podcastPreview(feedUrl)
      .then(setInfo)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Couldn't read that feed"));
  }, [feedUrl]);

  async function add() {
    setBusy(true);
    setError(null);
    try {
      await api.subscribe({ library_id: libraryId, feed_url: feedUrl, auto_download: auto, download, download_count: count });
      onAdded();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't subscribe");
      setBusy(false);
    }
  }

  const cover = info?.image ?? fallbackCover;
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ width: "min(760px, 100%)" }} onClick={(e) => e.stopPropagation()}>
        {!info && !error && <p className="muted">Reading feed…</p>}
        {error && <div className="error">{error}</div>}
        {info && (
          <>
            <div className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}>
              {cover && <img src={cover} alt="" style={{ width: 120, height: 120, borderRadius: 8, objectFit: "cover" }} />}
              <div style={{ minWidth: 0 }}>
                <h3>{info.title}</h3>
                <div className="muted small">{info.author} · {info.episode_count} episodes</div>
                <p className="small clamp3">{info.description}</p>
              </div>
            </div>
            <div className="folder-list" style={{ minHeight: 0, maxHeight: 240 }}>
              {info.episodes.map((ep, i) => (
                <div key={i} className="small" style={{ padding: "6px 0", borderTop: "1px solid var(--border)" }}>
                  <strong>{ep.title}</strong>
                  <span className="muted">
                    {" "}· {ep.published ? new Date(ep.published).toLocaleDateString() : ""} · {formatDuration(ep.duration)}
                  </span>
                </div>
              ))}
            </div>
            <div className="stack small">
              <label className="row">
                Download now:
                <select value={download} onChange={(e) => setDownload(e.target.value as "none" | "latest" | "all")}>
                  <option value="none">Nothing (stream episodes)</option>
                  <option value="latest">The latest…</option>
                  <option value="all">Every episode</option>
                </select>
                {download === "latest" && (
                  <input type="number" min={1} max={500} value={count} onChange={(e) => setCount(Number(e.target.value))} style={{ width: 70 }} />
                )}
              </label>
              <label className="row">
                <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
                Automatically download new episodes
              </label>
              {libraries.length > 1 && (
                <label className="row">
                  Library:
                  <select value={libraryId} onChange={(e) => setLibraryId(Number(e.target.value))}>
                    {libraries.map((l) => (
                      <option key={l.id} value={l.id}>{l.name}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          </>
        )}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!info || busy || libraries.length === 0} onClick={() => void add()}>
            {busy ? "Adding…" : libraries.length === 0 ? "Create a podcast library first" : "Subscribe"}
          </button>
        </div>
      </div>
    </div>
  );
}

function Episodes({ feed, user, onChanged }: { feed: PodcastFeed; user: User; onChanged: () => void }) {
  const [episodes, setEpisodes] = useState<Item[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const player = usePlayer();

  const load = () =>
    feed.series_id
      ? api
          .items({ series_id: feed.series_id, sort: "published", order: "desc", limit: 200 })
          .then((p) => setEpisodes(p.items))
      : Promise.resolve();
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [feed.id]);

  return (
    <>
      <div className="toolbar">
        <Link to="/requests?tab=podcasts" className="row" style={{ gap: 4 }}><ChevronLeft size={16} /> Podcasts</Link>
        <h2>{feed.title}</h2>
        <button
          onClick={async () => {
            const r = await api.refreshFeed(feed.id);
            setNote(r.added ? `${r.added} new episode(s)` : "No new episodes");
            await load();
            onChanged();
          }}
        >
          Check for new
        </button>
        {user.is_admin && (
          <>
            <label className="row small">
              <input
                type="checkbox"
                checked={feed.auto_download}
                onChange={(e) => api.updateFeed(feed.id, { auto_download: e.target.checked }).then(onChanged)}
              />
              Auto-download new
            </label>
            <label className="row small" title="Older downloads are deleted from disk; the episodes stay listed for streaming">
              Keep
              <select
                value={feed.keep_latest ?? 0}
                onChange={(e) => api.updateFeed(feed.id, { keep_latest: Number(e.target.value) }).then(onChanged)}
              >
                <option value={0}>all downloads</option>
                {[1, 3, 5, 10, 25, 50].map((n) => <option key={n} value={n}>newest {n}</option>)}
              </select>
            </label>
            <button
              className="danger"
              onClick={async () => {
                if (!confirm(`Unsubscribe from ${feed.title}? Downloaded files stay on disk.`)) return;
                await api.unsubscribe(feed.id);
                onChanged();
                history.back();
              }}
            >
              Unsubscribe
            </button>
          </>
        )}
      </div>
      {feed.description && <p className="muted clamp3">{feed.description.replace(/<[^>]+>/g, "")}</p>}
      {feed.last_error && <div className="error">Last check failed: {feed.last_error}</div>}
      {note && <div className="notice">{note}</div>}
      <div className="episodes">
        {episodes.map((ep) => {
          const downloaded = ep.formats.length > 0;
          const pct = ep.progress?.percent ?? 0;
          return (
            <div key={ep.id} className="episode">
              <button className="icon play" onClick={() => void player.play(ep.id)} title="Play"><Play size={18} fill="currentColor" /></button>
              <div style={{ flex: 1, minWidth: 0 }}>
                <Link to={`/item/${ep.id}`} className="title">{ep.title}</Link>
                <div className="muted small">
                  {new Date(ep.published_at ?? ep.added_at).toLocaleDateString()} · {formatDuration(ep.duration_seconds)}
                  {pct > 0 && ` · ${Math.round(pct)}% played`}
                  {downloaded ? " · downloaded" : " · streaming"}
                </div>
              </div>
              <button
                className="icon"
                title={ep.progress?.status === "finished" ? "Mark as not played" : "Mark as played"}
                onClick={() =>
                  api.setStatus([ep.id], { status: ep.progress?.status === "finished" ? "unread" : "finished" }).then(() => void load())
                }
              >
                {ep.progress?.status === "finished" ? <CheckCheck size={16} color="var(--success)" /> : <CircleCheck size={16} />}
              </button>
              <button
                className="icon"
                title={player.queue.some((q) => q.id === ep.id) ? "Queued (click to remove)" : "Add to queue"}
                onClick={() =>
                  player.queue.some((q) => q.id === ep.id) ? player.dequeue(ep.id) : player.enqueue({ id: ep.id, title: ep.title })
                }
              >
                {player.queue.some((q) => q.id === ep.id) ? <Check size={16} /> : <ListPlus size={16} />}
              </button>
              {user.is_admin && !downloaded && (
                <button
                  onClick={async () => {
                    await api.downloadEpisode(ep.id);
                    setNote(`Downloading “${ep.title}”…`);
                    setTimeout(() => void load(), 5000);
                  }}
                >
                  Download
                </button>
              )}
            </div>
          );
        })}
      </div>
    </>
  );
}
