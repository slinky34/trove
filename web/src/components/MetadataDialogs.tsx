import { type FormEvent, useEffect, useState } from "react";

import { ApiError, api, bustCovers, formatDuration, type ItemDetail, type MetadataMatch } from "../lib/api";

const msg = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);
const list = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

/** Search every enabled provider and apply the chosen record (BookOrbit-style). */
export function FindMetadataDialog({
  item,
  onClose,
  onApplied,
}: {
  item: ItemDetail;
  onClose: () => void;
  onApplied: () => void;
}) {
  const initialTitle = item.media_type === "comic" && item.series_name ? item.series_name : item.title;
  const [title, setTitle] = useState(initialTitle);
  const [author, setAuthor] = useState(item.authors[0] ?? "");
  const [results, setResults] = useState<MetadataMatch[] | null>(null);
  const [provider, setProvider] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);

  async function search(e?: FormEvent) {
    e?.preventDefault();
    setBusy("search");
    setError(null);
    try {
      const r = await api.itemMatches(item.id, { q: title, author: author || "", provider: provider || undefined });
      setResults(r.matches);
      setWarnings(r.errors);
    } catch (err) {
      setError(msg(err, "Search failed"));
    } finally {
      setBusy(null);
    }
  }
  useEffect(() => {
    void search();
    // Search once on open with the item's own title.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function apply(m: MetadataMatch) {
    setBusy(m.provider + m.remote_id);
    setError(null);
    try {
      await api.applyMatch(item.id, m.provider, m.remote_id);
      bustCovers();
      onApplied();
    } catch (err) {
      setError(msg(err, "Couldn't apply that match"));
      setBusy(null);
    }
  }

  const providers = Array.from(new Set((results ?? []).map((r) => r.provider_label ?? r.provider)));
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ width: "min(860px, 100%)" }} onClick={(e) => e.stopPropagation()}>
        <h3>Find metadata</h3>
        <form className="row" onSubmit={search}>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title" style={{ flex: 2, minWidth: 200 }} />
          <input value={author} onChange={(e) => setAuthor(e.target.value)} placeholder="Author (optional)" style={{ flex: 1, minWidth: 140 }} />
          <button className="primary" disabled={busy !== null}>{busy === "search" ? "Searching…" : "Search"}</button>
        </form>
        {providers.length > 1 && (
          <div className="row small">
            Show:
            <select value={provider} onChange={(e) => setProvider(e.target.value)}>
              <option value="">All providers</option>
              {(results ?? [])
                .filter((r, i, a) => a.findIndex((x) => x.provider === r.provider) === i)
                .map((r) => (
                  <option key={r.provider} value={r.provider}>{r.provider_label ?? r.provider}</option>
                ))}
            </select>
          </div>
        )}
        {error && <div className="error">{error}</div>}
        {warnings.map((w) => <div key={w} className="notice small">{w}</div>)}
        <div className="folder-list" style={{ maxHeight: "60vh" }}>
          {results?.length === 0 && (
            <p className="muted">
              No matches{warnings.length ? " from the providers that answered" : ""}. Try a shorter title, or drop the author.
              {" "}Indie and Kindle-only books are often only on Google Books (with an API key) or Hardcover.
            </p>
          )}
          {(results ?? [])
            .filter((r) => !provider || r.provider === provider)
            .map((m) => (
              <div key={m.provider + m.remote_id} className="match">
                {m.cover_url ? <img src={m.cover_url} alt="" loading="lazy" /> : <div className="req-nocover" />}
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className="title">
                    {m.title}
                    {m.subtitle && <span className="muted">: {m.subtitle}</span>}
                  </div>
                  <div className="small">
                    {[m.authors.join(", "), m.narrators.length ? `narrated by ${m.narrators.join(", ")}` : null]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                  <div className="muted small">
                    {[
                      m.series_name && `${m.series_name}${m.series_index != null ? ` #${m.series_index}` : ""}`,
                      m.published_at && new Date(m.published_at).getFullYear(),
                      m.publisher,
                      m.page_count && `${m.page_count} pages`,
                      m.duration_seconds && formatDuration(m.duration_seconds),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                  {m.description && <div className="muted small clamp3">{m.description}</div>}
                </div>
                <div className="stack" style={{ alignItems: "flex-end", gap: 6 }}>
                  <span className="badge">{m.provider_label ?? m.provider}</span>
                  <button className="primary" disabled={busy !== null} onClick={() => void apply(m)}>
                    {busy === m.provider + m.remote_id ? "Applying…" : "Use this"}
                  </button>
                </div>
              </div>
            ))}
        </div>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}

/** Edit every field by hand; saving locks the item against automatic updates. */
export function EditMetadataDialog({
  item,
  onClose,
  onSaved,
}: {
  item: ItemDetail;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [f, setF] = useState({
    title: item.title,
    subtitle: item.subtitle ?? "",
    authors: item.authors.join(", "),
    narrators: item.narrators.join(", "),
    series: item.series_name ?? "",
    index: item.series_index != null ? String(item.series_index) : "",
    year: item.published_at ? String(new Date(item.published_at).getFullYear()) : "",
    publisher: item.publisher ?? "",
    language: item.language ?? "",
    isbn: item.isbn13 ?? "",
    tags: item.tags.join(", "),
    description: item.description ?? "",
    locked: item.metadata_locked,
    kind: item.chapter_kind ?? "",
    volume: item.volume_number != null ? String(item.volume_number) : "",
    custom: Object.entries(item.custom_fields ?? {}).map(([k, v]) => `${k}: ${v}`).join("\n"),
  });
  const [coverUrlInput, setCoverUrlInput] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((v) => ({ ...v, [k]: e.target.value }));

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.updateItem(item.id, {
        title: f.title,
        subtitle: f.subtitle || null,
        authors: list(f.authors),
        narrators: list(f.narrators),
        series_name: f.series || null,
        series_index: f.index ? Number(f.index) : null,
        published_year: f.year ? Number(f.year) : null,
        publisher: f.publisher || null,
        language: f.language || null,
        isbn13: f.isbn || null,
        tags: list(f.tags),
        description: f.description || null,
        metadata_locked: f.locked,
        custom_fields: Object.fromEntries(
          f.custom.split("\n").map((line) => {
            const at = line.indexOf(":");
            return at > 0 ? [line.slice(0, at).trim(), line.slice(at + 1).trim()] : ["", ""];
          }).filter(([k, v]) => k && v),
        ),
        ...(item.media_type === "comic"
          ? {
              chapter_kind: (f.kind || null) as "volume" | "chapter" | "special" | null,
              volume_number: f.volume ? Number(f.volume) : null,
            }
          : {}),
      });
      if (file) await api.uploadCover(item.id, file);
      else if (coverUrlInput) await api.setCoverUrl(item.id, coverUrlInput);
      if (file || coverUrlInput) bustCovers();
      onSaved();
    } catch (err) {
      setError(msg(err, "Couldn't save"));
      setBusy(false);
    }
  }

  const audio = item.media_type === "audiobook" || item.media_type === "podcast";
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <form className="modal edit-form" style={{ width: "min(760px, 100%)" }} onClick={(e) => e.stopPropagation()} onSubmit={save}>
        <h3>Edit metadata</h3>
        <div className="edit-grid">
          <label>Title<input value={f.title} onChange={set("title")} required /></label>
          <label>Subtitle<input value={f.subtitle} onChange={set("subtitle")} /></label>
          <label>{item.media_type === "comic" ? "Writers" : "Authors"} <span className="muted">(comma-separated)</span><input value={f.authors} onChange={set("authors")} /></label>
          {audio && <label>Narrators<input value={f.narrators} onChange={set("narrators")} /></label>}
          <label>Series<input value={f.series} onChange={set("series")} /></label>
          <label>{item.media_type === "comic" ? "Volume / chapter" : "Series #"}<input value={f.index} onChange={set("index")} inputMode="decimal" /></label>
          {item.media_type === "comic" && (
            <label>
              Type
              <select value={f.kind} onChange={set("kind")}>
                <option value="">Automatic (from the file name)</option>
                <option value="chapter">Chapter</option>
                <option value="volume">Volume</option>
                <option value="special">Special</option>
              </select>
            </label>
          )}
          {item.media_type === "comic" && <label>Volume<input value={f.volume} onChange={set("volume")} inputMode="decimal" /></label>}
          <label>Year<input value={f.year} onChange={set("year")} inputMode="numeric" /></label>
          <label>Publisher<input value={f.publisher} onChange={set("publisher")} /></label>
          <label>Language<input value={f.language} onChange={set("language")} placeholder="en" /></label>
          {!audio && item.media_type !== "comic" && <label>ISBN-13<input value={f.isbn} onChange={set("isbn")} /></label>}
          <label className="wide">Tags / genres <span className="muted">(comma-separated)</span><input value={f.tags} onChange={set("tags")} /></label>
          <label className="wide">Description<textarea rows={6} value={f.description} onChange={set("description")} /></label>
          <label className="wide">Custom fields <span className="muted">(one per line, “Name: value”; Calibre's custom columns show here)</span>
            <textarea rows={3} value={f.custom} onChange={set("custom")} placeholder={"Read in: 2019\nShelf: Living room"} /></label>
          <label>Cover image URL<input value={coverUrlInput} onChange={(e) => setCoverUrlInput(e.target.value)} placeholder="https://…" /></label>
          <label>…or upload a cover<input type="file" accept="image/*" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
        </div>
        <label className="row small">
          <input type="checkbox" checked={f.locked} onChange={(e) => setF((v) => ({ ...v, locked: e.target.checked }))} />
          Lock: rescans and automatic metadata won't change this item
        </label>
        {error && <div className="error">{error}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
        </div>
      </form>
    </div>
  );
}
