import { BookOpen, Clock, Headphones, Download, Lock, Pencil, Play, RefreshCw, Search, Send, FileOutput, Tablet, ListPlus, Rss, ListOrdered, Trash2 } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { isAudio } from "../components/ItemCard";
import { EditMetadataDialog, FindMetadataDialog } from "../components/MetadataDialogs";
import { isDone, ReadingDates, ShelfMenu, StarRating, statusLabel, StatusMenu } from "../components/Shelves";
import {
  ApiError,
  api,
  bustCovers,
  cleanAuthors,
  coverUrl,
  fileUrl,
  formatDuration,
  type Chapter,
  type Highlight,
  type ItemDetail,
  type ReviewInfo,
  type User,
} from "../lib/api";
import { usePlayer } from "../lib/player";
import { JournalPanel, NextButton, OpinionPanel, ReadsPanel, useLog } from "../components/ReadingLog";
import TrackingToggle from "../components/TrackingToggle";
import { AudioTools, Sessions } from "../components/AudioTools";

const COMIC_FORMATS = ["cbz", "cbr", "cb7", "zip", "rar", "7z"];

export default function ItemDetailPage({ user }: { user: User }) {
  const player = usePlayer();
  const [highlights, setHighlights] = useState<Highlight[]>([]);
  const [review, setReview] = useState<ReviewInfo | null>(null);
  const { itemId } = useParams();
  const [item, setItem] = useState<ItemDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<null | "edit" | "find">(null);
  const [note, setNote] = useState<string | null>(null);
  const [convertTo, setConvertTo] = useState<string[]>([]);
  const [version, setVersion] = useState(0);
  const [canEdit, setCanEdit] = useState(user.is_admin);
  useEffect(() => {
    if (user.is_admin) return;
    api.myPermissions().then((p) => setCanEdit(Boolean(p.permissions.edit_metadata))).catch(() => undefined);
  }, [user.is_admin]);
  const reload = () => setVersion((v) => v + 1);
  const navigate = useNavigate();
  // Books and audiobooks have a page in the reading log; a chapter or an episode has just a rating.
  const logged = item?.media_type === "book" || item?.media_type === "audiobook";
  const log = useLog({ itemId: logged ? item.id : undefined, version, onSaved: reload });
  const mayEdit = canEdit || Boolean(item?.mine);

  async function remove() {
    if (!item) return;
    const n = item.files.length;
    if (!confirm(`Delete “${item.title}”? ${n > 1 ? `Its ${n} files are` : "Its file is"} deleted from the server too. This can't be undone.`)) return;
    try {
      await (item.mine ? api.deleteMyItem(item.id) : api.deleteItem(item.id));
      navigate(`/library/${item.library_id}`, { replace: true });
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Couldn't delete it");
    }
  }

  useEffect(() => {
    let cancelled = false;
    api
      .item(Number(itemId))
      .then((data) => !cancelled && setItem(data))
      .then(() => api.review(Number(itemId)).then((r) => !cancelled && setReview(r)).catch(() => undefined))
      .then(() => api.highlights(Number(itemId)))
      .then((rows) => !cancelled && rows && setHighlights(rows))
      .catch((err) => !cancelled && setError(err instanceof ApiError ? err.message : "Failed"));
    return () => {
      cancelled = true;
    };
  }, [itemId, version]);

  useEffect(() => {
    if (!user.is_admin) return;
    api.convertOptions(Number(itemId)).then((o) => setConvertTo(o.targets)).catch(() => setConvertTo([]));
  }, [itemId, version, user.is_admin]);

  if (error) return <div className="error">{error}</div>;
  if (!item) return <p className="muted">Loading…</p>;

  const cover = coverUrl(item);
  const readable = item.formats.includes("epub") || item.formats.includes("kepub");
  const comic = item.formats.some((f) => COMIC_FORMATS.includes(f));
  const audio = isAudio(item);
  const percent = item.progress?.percent ?? 0;
  const description = item.media_type === "podcast"
    ? (item.description ?? "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim()
    : item.description;

  const average = review?.average != null && review.count > 1 && (
    <span className="muted small">Average {review.average} ★ from {review.count}</span>
  );
  const others = review && review.others.length > 0 && (
    <>
      <h4>Others on this server</h4>
      {review.others.map((o, i) => (
        <div key={i} className="highlight">
          <div className="row small"><strong>{o.user}</strong>{o.rating != null && <StarRating value={o.rating} size={14} />}</div>
          {o.review && <div style={{ whiteSpace: "pre-wrap" }}>{o.review}</div>}
        </div>
      ))}
    </>
  );

  const refresh = async () => {
    setNote("Refreshing…");
    try {
      const m = await api.refreshItem(item.id);
      bustCovers();
      setNote(`Updated from ${m.provider_label ?? m.provider}.`);
      reload();
    } catch (err) {
      setNote(err instanceof ApiError ? err.message : "Refresh failed");
    }
  };
  const year = item.published_at ? new Date(item.published_at).getFullYear() : null;

  return (
    <>
      <div className="detail-hero">
        {cover && <div className="hero-clip"><div className="hero-backdrop" style={{ backgroundImage: `url("${cover}")` }} /></div>}
        {cover ? (
          <img className={`detail-cover${audio ? " square" : ""}`} src={cover} alt="" />
        ) : (
          <div className={`detail-cover${audio ? " square" : ""}`} />
        )}
        <div className="detail-info">
          {item.series_name && (
            <div className="small" style={{ fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em" }}>
              {item.series_id ? <Link to={`/series/${item.series_id}`}>{item.series_name}</Link> : item.series_name}
              {item.series_index != null && <span className="muted"> · #{item.series_index}</span>}
            </div>
          )}
          <h2>{item.title}</h2>
          {item.subtitle && <div className="detail-sub">{item.subtitle}</div>}
          <div className="people">
            {item.authors.length ? <>by <AuthorLinks names={cleanAuthors(item.authors)} /></> : <span className="muted">Unknown author</span>}
            {item.narrators.length > 0 && <> · narrated by <AuthorLinks names={item.narrators} /></>}
          </div>
          <div className="meta-chips">
            {year && <span className="badge">{year}</span>}
            {item.page_count != null && <span className="badge">{item.page_count} {item.media_type === "comic" ? "pages" : "sections"}</span>}
            {item.duration_seconds != null && <span className="badge"><Clock size={12} /> {formatDuration(item.duration_seconds)}</span>}
            {item.language && <span className="badge">{item.language}</span>}
            {item.formats.map((f) => <span key={f} className="badge" style={{ textTransform: "uppercase" }}>{f}</span>)}
            {item.metadata_locked && <span className="badge" title="Locked against automatic changes"><Lock size={12} /> Locked</span>}
          </div>
          {item.editions && item.editions.length > 0 && (
            <div className="editions row small">
              {item.editions.map((e) => (
                <Link key={e.id} to={`/item/${e.id}`} className="edition-chip">
                  {e.media_type === "audiobook" ? <Headphones size={14} /> : <BookOpen size={14} />}
                  {e.media_type === "audiobook" ? "Also an audiobook" : "Also an ebook"}
                  {e.media_type === "audiobook" && e.narrators.length > 0 && <span className="muted">· {e.narrators[0]}</span>}
                  {e.media_type !== "audiobook" && e.formats.length > 0 && <span className="muted">· {e.formats.map((f) => f.toUpperCase()).join(", ")}</span>}
                </Link>
              ))}
            </div>
          )}
          {percent > 0 && !isDone(item.progress?.status) && (
            <div style={{ maxWidth: 420 }}>
              <div className="progress-bar"><div style={{ width: `${Math.min(100, percent)}%` }} /></div>
              <div className="muted small">{Math.round(percent)}% complete</div>
            </div>
          )}
          <ReadingDates progress={item.progress} />

          <div className="actions">
            {readable && (
              <Link to={`/read/${item.id}`}>
                <button className="primary big"><BookOpen size={18} /> {percent > 0 && percent < 97 ? `Continue · ${Math.round(percent)}%` : "Read"}</button>
              </Link>
            )}
            {!readable && !comic && item.formats.includes("pdf") && (
              <Link to={`/pdf/${item.id}`}>
                <button className="primary big">
                  <BookOpen size={18} /> {item.progress?.page ? `Continue · page ${item.progress.page}` : "Read"}
                </button>
              </Link>
            )}
            {comic && !readable && (
              <Link to={`/comic/${item.id}`}>
                <button className="primary big">
                  <BookOpen size={18} /> {percent > 0 && percent < 100 ? `Continue · page ${(item.progress?.page ?? 0) + 1}` : "Read"}
                </button>
              </Link>
            )}
            {audio && (item.formats.length > 0 || item.enclosure_url) && (
              <button className="primary big" onClick={() => void player.play(item.id)}>
                <Play size={18} fill="currentColor" /> {percent > 0 && percent < 99 ? `Resume · ${formatDuration(item.progress?.audio_position_seconds)}` : "Play"}
              </button>
            )}
            {audio && (item.formats.length > 0 || item.enclosure_url) && player.item && player.item.id !== item.id && (
              <button
                onClick={() => {
                  const queued = player.queue.some((q) => q.id === item.id);
                  if (queued) player.dequeue(item.id);
                  else player.enqueue({ id: item.id, title: item.title });
                }}
              >
                <ListPlus size={16} /> {player.queue.some((q) => q.id === item.id) ? "Queued" : "Add to queue"}
              </button>
            )}
            {item.media_type === "book" && convertTo.map((to) => (
              <button
                key={to}
                title={to === "kepub" ? "Kobo-friendly EPUB (page counts and per-chapter progress on Kobo)" : "Make an EPUB copy for any reader"}
                onClick={async () => {
                  await api.convertItem(item.id, to);
                  setConvertTo((c) => c.filter((x) => x !== to));
                  setNote(`Converting to ${to.toUpperCase()} in the background (see Activity). The new format appears here when done.`);
                }}
              >
                <FileOutput size={16} /> Convert to {to.toUpperCase()}
              </button>
            ))}
            {item.media_type === "audiobook" && item.formats.length > 0 && (
              <button
                title="A private feed for Overcast, Pocket Casts, AntennaPod…"
                onClick={async () => {
                  const { url } = await api.feedLink(item.id);
                  try {
                    await navigator.clipboard.writeText(url);
                    setNote("Podcast feed link copied. Add it in your podcast app as a feed URL. Keep it private.");
                  } catch {
                    prompt("Copy this private feed URL into your podcast app:", url);
                  }
                }}
              >
                <Rss size={16} /> Podcast app feed
              </button>
            )}
            {item.media_type === "podcast" && item.formats.length === 0 && user.is_admin && (
              <button onClick={() => api.downloadEpisode(item.id).then(() => setNote("Downloading in the background."))}>
                <Download size={16} /> Download episode
              </button>
            )}
            {item.media_type === "audiobook" && item.formats.length > 0 && (
              <ItemChapters itemId={item.id} initial={item.chapters} onPlay={(t) => void player.play(item.id, t)} />
            )}
            {item.formats.map((fmt) => (
              <a key={fmt} href={fileUrl(item.id, fmt)} download>
                <button><Download size={16} /> {fmt.toUpperCase()}</button>
              </a>
            ))}
            <StatusMenu
              status={item.progress?.status ?? "unread"}
              media={item.media_type}
              onPick={async (status) => {
                try {
                  await api.setStatus([item.id], { status });
                  setNote(`Marked as “${statusLabel(status, item.media_type)}”.`);
                  reload();
                } catch (err) {
                  setNote(err instanceof ApiError ? err.message : "Couldn't save that");
                }
              }}
            />
            {logged && <NextButton log={log} />}
            <ShelfMenu itemIds={[item.id]} onDone={setNote} />
            {(item.media_type === "book" || item.media_type === "comic") && item.formats.length > 0 && (
              <button
                title="Email this to your Kindle / Kobo / e-reader address"
                onClick={async () => {
                  setNote("Sending…");
                  try {
                    const r = await api.sendItem(item.id);
                    setNote(`Sent ${r.format.toUpperCase()} to ${r.sent_to}.`);
                  } catch (err) {
                    if (err instanceof ApiError && err.message.includes("address")) {
                      const email = prompt("Your e-reader's email address (e.g. name_123@kindle.com)");
                      if (!email) return setNote(null);
                      try {
                        const r = await api.sendItem(item.id, email);
                        setNote(`Sent ${r.format.toUpperCase()} to ${r.sent_to}. Address saved.`);
                      } catch (e2) {
                        setNote(e2 instanceof ApiError ? e2.message : "Couldn't send");
                      }
                    } else setNote(err instanceof ApiError ? err.message : "Couldn't send");
                  }
                }}
              >
                <Send size={16} /> Send to device
              </button>
            )}
            {item.media_type !== "audiobook" && item.media_type !== "podcast" && item.formats.length > 0 && (
              <button title="The Kobo downloads it at its next sync" onClick={async () => {
                try {
                  const r = await api.sendToKobo([item.id]);
                  setNote(r.added ? "Queued for your Kobo: it downloads at the next sync (or tap Sync now on the Kobo)." : "Already waiting for your Kobo.");
                } catch (err) {
                  setNote(err instanceof ApiError ? err.message : "Couldn't queue it");
                }
              }}>
                <Tablet size={16} /> Send to Kobo
              </button>
            )}
            {mayEdit && <button onClick={() => setDialog("edit")}><Pencil size={16} /> Edit</button>}
            {mayEdit && <button onClick={() => setDialog("find")}><Search size={16} /> Find metadata</button>}
            {mayEdit && <button className="icon" title="Refresh metadata from its source" onClick={() => void refresh()}><RefreshCw size={16} /></button>}
            {(item.can_delete || item.mine) && <button className="danger" onClick={() => void remove()}><Trash2 size={16} /> Delete</button>}
          </div>
          <TrackingToggle itemId={item.id} media={item.media_type} libraryId={item.library_id} />
          {item.media_type === "audiobook" && <AudioTools item={item} isAdmin={user.is_admin} onChanged={() => setVersion((v) => v + 1)} />}

          {item.tags.length > 0 && (
            <div className="row small" style={{ gap: 6 }}>
              {item.tags.map((t) => (
                <Link key={t} to={`/all?tag=${encodeURIComponent(t)}`} className="chip chip-link" title={`Everything tagged ${t}`}>{t}</Link>
              ))}
            </div>
          )}
        </div>
      </div>

      {note && <div className="notice">{note}</div>}
      {dialog === "find" && (
        <FindMetadataDialog
          item={item}
          onClose={() => setDialog(null)}
          onApplied={() => {
            setDialog(null);
            setNote("Metadata applied.");
            reload();
          }}
        />
      )}
      {dialog === "edit" && (
        <EditMetadataDialog
          item={item}
          onClose={() => setDialog(null)}
          onSaved={() => {
            setDialog(null);
            setNote("Saved. This item is locked against automatic changes.");
            reload();
          }}
        />
      )}

      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(260px, 340px)", gap: 22, alignItems: "start" }} className="detail-body">
        <div>
          {logged && <OpinionPanel log={log} average={average} others={others} />}
          {logged && <JournalPanel log={log} />}
          {review && !logged && (
            <div className="panel">
              <div className="row" style={{ justifyContent: "space-between" }}>
                <h3 style={{ margin: 0 }}>Your rating</h3>
                {average}
              </div>
              <div className="row" style={{ margin: "10px 0" }}>
                <StarRating
                  value={review.rating}
                  size={26}
                  onChange={async (v) => {
                    await api.setStatus([item.id], v == null ? { clear_rating: true } : { rating: v });
                    setReview({ ...review, rating: v });
                  }}
                />
                {review.rating != null && <span className="muted">{review.rating} / 5</span>}
              </div>
              <textarea
                rows={3}
                style={{ width: "100%" }}
                placeholder="Write a review. Others on this server can read it."
                defaultValue={review.review ?? ""}
                onBlur={async (e) => {
                  if ((review.review ?? "") === e.target.value) return;
                  await api.setStatus([item.id], { review: e.target.value });
                  setReview({ ...review, review: e.target.value });
                  setNote("Review saved.");
                }}
              />
              {others}
            </div>
          )}
          {description && (
            <div className="panel">
              <h3>About</h3>
              <p className="detail-desc" style={{ margin: 0 }}>{description}</p>
            </div>
          )}

          {item.chapters.length > 1 && (
            <details className="panel">
              <summary>{item.chapters.length} chapters</summary>
              <ol className="chapters">
                {item.chapters.map((c, i) => (
                  <li key={i}>
                    <button className="linklike" onClick={() => void player.play(item.id, c.start)}>{c.title}</button>
                    <span className="muted small"> {formatDuration(c.start)}</span>
                  </li>
                ))}
              </ol>
            </details>
          )}

          {highlights.length > 0 && (
            <details className="panel">
              <summary>{highlights.length} highlights</summary>
              {highlights.map((h) => (
                <blockquote key={h.id} className="highlight">
                  {h.text}
                  {h.note && <div className="muted small">Note: {h.note}</div>}
                  <div className="muted small">{[h.chapter, h.source].filter(Boolean).join(" · ")}</div>
                </blockquote>
              ))}
            </details>
          )}
        </div>

        <div>
        {logged && <ReadsPanel log={log} />}
        <div className="panel">
          <h3>Details</h3>
          <dl className="meta-table">
            {item.authors.length > 0 && <><dt>{item.media_type === "comic" ? "Writers" : "Authors"}</dt><dd>{cleanAuthors(item.authors).join(", ")}</dd></>}
            {item.narrators.length > 0 && <><dt>Narrators</dt><dd>{item.narrators.join(", ")}</dd></>}
            {item.series_name && <><dt>Series</dt><dd>{item.series_name}{item.series_index != null ? ` #${item.series_index}` : ""}</dd></>}
            {item.publisher && <><dt>Publisher</dt><dd>{item.publisher}</dd></>}
            {year && <><dt>Published</dt><dd>{year}</dd></>}
            {item.language && <><dt>Language</dt><dd>{item.language}</dd></>}
            {item.isbn13 && <><dt>ISBN</dt><dd>{item.isbn13}</dd></>}
            {item.duration_seconds != null && <><dt>Length</dt><dd>{formatDuration(item.duration_seconds)}</dd></>}
            {item.page_count != null && <><dt>Pages</dt><dd>{item.page_count}</dd></>}
            {Object.entries(item.custom_fields ?? {}).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}
            <dt>Added</dt><dd>{new Date(item.added_at).toLocaleDateString()}</dd>
          </dl>
          {item.files.length > 0 && (
            <>
              <h4>Files</h4>
              {item.files.map((f) => (
                <div key={f.id} className="small" style={{ padding: "6px 0", borderTop: "1px solid var(--border)" }}>
                  <span className="badge" style={{ textTransform: "uppercase" }}>{f.fmt}</span>{" "}
                  <span className="muted">{(f.size_bytes / 1048576).toFixed(1)} MB{f.missing ? " · missing" : ""}</span>
                  {f.location && <div className="muted" style={{ overflowWrap: "anywhere", marginTop: 4 }}>{f.location}</div>}
                </div>
              ))}
            </>
          )}
        </div>
        </div>
      </div>
      {item.media_type !== "podcast" && <Sessions itemId={item.id} audio={item.media_type === "audiobook"} />}
    </>
  );
}

/** Author names that link to their author pages (looked up by name). */
function AuthorLinks({ names }: { names: string[] }) {
  return (
    <>
      {names.map((n, i) => (
        <span key={n}>
          {i > 0 && ", "}
          <AuthorLink name={n} />
        </span>
      ))}
    </>
  );
}

function AuthorLink({ name }: { name: string }) {
  const [id, setId] = useState<number | null>(null);
  useEffect(() => {
    api.authors({ q: name, limit: 5 }).then((r) => setId(r.items.find((a) => a.name === name)?.id ?? null)).catch(() => undefined);
  }, [name]);
  return id ? <Link to={`/author/${id}`}><strong>{name}</strong></Link> : <strong>{name}</strong>;
}

/** Chapters button in the action row: a list to jump to, read from the file
 *  (asking the server fills them in for M4Bs scanned before 0.35.73). */
function ItemChapters({ itemId, initial, onPlay }: { itemId: number; initial: Chapter[]; onPlay: (t: number) => void }) {
  const [open, setOpen] = useState(false);
  const [chapters, setChapters] = useState<Chapter[]>(initial);
  const [loading, setLoading] = useState(false);
  useEffect(() => setChapters(initial), [itemId, initial]);
  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && chapters.length <= 1) {
      setLoading(true);
      try {
        const info = await api.audio(itemId);
        if (info.chapters?.length) setChapters(info.chapters);
      } catch {
        /* ignore */
      } finally {
        setLoading(false);
      }
    }
  }
  return (
    <div className="sleep-menu">
      <button onClick={() => void toggle()} aria-expanded={open} title="Jump to a chapter">
        <ListOrdered size={16} /> Chapters{chapters.length > 1 ? ` (${chapters.length})` : ""}
      </button>
      {open && (
        <div className="pop chapters-pop item-chapters-pop">
          {loading ? (
            <div className="muted small" style={{ padding: "8px 10px" }}>Reading chapters…</div>
          ) : chapters.length > 1 ? (
            chapters.map((c, i) => (
              <button key={i} onClick={() => { onPlay(c.start); setOpen(false); }}>
                <span className="ch-title">{c.title}</span>
                <span className="muted small">{formatDuration(c.start)}</span>
              </button>
            ))
          ) : (
            <div className="muted small" style={{ padding: "8px 10px", maxWidth: 260 }}>
              This audiobook's file has no chapters. Use Audiobook tools → Chapters below to find them from Audible.
            </div>
          )}
        </div>
      )}
    </div>
  );
}
