import { ChevronDown, ChevronUp, RefreshCw, Tablet } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { createPortal } from "react-dom";

import FoldCard from "../components/FoldCard";
import FolderPicker from "../components/FolderPicker";
import Fold, { PanelFold } from "../components/Fold";
import { Link } from "react-router-dom";

import {
  type AdminUser,
  type ApiKeyRow,
  type Tracker,
  ApiError,
  api, localTime,
  auth,
  backupUrl,
  type Extension,
  type ExtStatus,
  extIcon,
  type DuplicateGroup,
  type KoreaderInfo,
  type Library,
  type KoreaderOverview,
  type KoreaderPrefs,
  type ReaderFont,
  fontFaceCss,
  type SeriesCard,
  type Service,
  type User,
} from "../lib/api";
import InvitesSection from "./InvitesSection";

const msg = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);

// -- Services ------------------------------------------------------------------

export function ServicesPanel() {
  const [services, setServices] = useState<Service[]>([]);
  const refresh = () => api.services().then(setServices).catch(() => undefined);
  useEffect(() => {
    void refresh();
  }, []);
  return (
    <PanelFold id="music-services" title="Music services">
      <p className="muted">
        Music requests are passed to Lidarr (albums, artists) or deemix (songs, albums). URLs are as seen from
        the Trove container. With <code>docker compose --profile music</code> that's the service name, e.g.{" "}
        <code>http://lidarr:8686</code>.
      </p>
      {services.map((s) => (
        <ServiceCard key={s.name} service={s} onChanged={refresh} />
      ))}
    </PanelFold>
  );
}

function ServiceCard({ service, onChanged }: { service: Service; onChanged: () => void }) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(service.fields.map((f) => [f.name, f.secret ? "" : String(service.values[f.name] ?? "")])),
  );
  const [open, setOpen] = useState(!service.connected);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.saveService(service.name, values, true);
      setOpen(false);
    } catch (err) {
      setError(msg(err, "Couldn't save"));
    } finally {
      setBusy(false);
      onChanged();
    }
  }

  return (
    <div className="provider">
      <div className="row">
        <strong>{service.label}</strong>
        <span className="muted small">{service.summary}</span>
        <span style={{ flex: 1 }} />
        {service.connected && !service.last_error && <span className="ok small">● {service.account_label || "connected"}</span>}
        {service.last_error && <span className="error small">● {service.last_error}</span>}
        <button onClick={() => setOpen((o) => !o)}>{open ? "Close" : service.connected ? "Edit" : "Connect"}</button>
        {service.connected && (
          <button className="danger" onClick={() => api.removeService(service.name).then(onChanged)}>
            Disconnect
          </button>
        )}
      </div>
      {open && (
        <form className="subpanel stack" onSubmit={save}>
          {service.fields.map((f) => (
            <label key={f.name} className="stack" style={{ gap: 4 }}>
              <span className="small">
                {f.label}
                {!f.required && <span className="muted"> (optional)</span>}
              </span>
              <input
                type={f.secret ? "password" : "text"}
                value={values[f.name] ?? ""}
                onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
                placeholder={f.secret && service.values[f.name] ? "•••••• (stored, leave blank to keep)" : f.placeholder}
                required={f.required && !(f.secret && service.values[f.name])}
              />
              {f.help && <span className="muted small">{f.help}</span>}
            </label>
          ))}
          <div className="row">
            <button className="primary" disabled={busy}>{busy ? "Testing…" : "Save and test"}</button>
            <a href={service.docs_url} target="_blank" rel="noreferrer" className="small">Docs</a>
          </div>
          {error && <div className="error">{error}</div>}
        </form>
      )}
    </div>
  );
}

// -- Users -----------------------------------------------------------------------

export function UsersPanel({ me }: { me: User }) {
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [autoApprove, setAutoApprove] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [libs, setLibs] = useState<Library[]>([]);
  const [access, setAccess] = useState<AdminUser | null>(null);

  const [note, setNote] = useState<string | null>(null);
  const [everyoneChapters, setEveryoneChapters] = useState(false);
  const refresh = () => api.users().then(setUsers).catch(() => undefined);
  useEffect(() => {
    void refresh();
    api.allLibraries().then(setLibs).catch(() => undefined);
    api.sourceSettings().then((c) => setEveryoneChapters(Boolean(c.chapter_upload_everyone))).catch(() => undefined);
  }, []);

  async function add(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNote(null);
    try {
      const made = await api.createUser({ username, password, is_admin: isAdmin, auto_approve_requests: autoApprove });
      setNote(`${made.username} can sign in with the password you set, and then has to choose their own.`);
      setUsername("");
      setPassword("");
      await refresh();
      // Straight on to which libraries they see and what they may do (BookOrbit-style).
      if (!made.is_admin) setAccess(made);
    } catch (err) {
      setError(msg(err, "Couldn't create the user"));
    }
  }

  const update = (id: number, body: Parameters<typeof api.updateUser>[1]) =>
    api.updateUser(id, body).then(refresh).catch((err) => setError(msg(err, "Update failed")));

  return (
    <PanelFold id="users" title="Users" meta={`${users.length} ${users.length === 1 ? "user" : "users"}`}>
      <table className="table">
        <thead>
          <tr>
            <th>User</th>
            <th>Admin</th>
            <th>Requests skip approval</th>
            <th>Personal libraries</th>
            <th>Active</th>
            <th>KOReader</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.id}>
              <td><strong>{u.display_name || u.username}</strong> <span className="muted small">{u.username}</span>
                {u.must_change_password && <div className="muted small">Hasn't chosen their own password yet</div>}</td>
              <td><input type="checkbox" checked={u.is_admin} disabled={u.id === me.id} onChange={(e) => update(u.id, { is_admin: e.target.checked })} /></td>
              <td><input type="checkbox" checked={u.auto_approve_requests || u.is_admin} disabled={u.is_admin} onChange={(e) => update(u.id, { auto_approve_requests: e.target.checked })} /></td>
              <td><input type="checkbox" aria-label={`${u.username} may have personal libraries`} checked={Boolean(u.permissions?.own_libraries) || u.is_admin} disabled={u.is_admin}
                title={u.is_admin ? "Admins always can" : "Off: they can't make personal libraries or add to them. What they already have stays."}
                onChange={(e) => update(u.id, { permissions: { ...u.permissions, own_libraries: e.target.checked } })} /></td>
              <td><input type="checkbox" checked={u.is_active} disabled={u.id === me.id} onChange={(e) => update(u.id, { is_active: e.target.checked })} /></td>
              <td className="muted small">
                {u.koreader_devices && u.koreader_devices.length > 0 ? (
                  u.koreader_devices.map((d, i) => (
                    <div key={i} title={d.last_seen_at ? `Last seen ${new Date(d.last_seen_at).toLocaleString()}` : undefined}>
                      {d.name}{d.plugin_version ? ` · plugin ${d.plugin_version}` : ""}
                    </div>
                  ))
                ) : u.kosync_username ? (
                  <>Sync as {u.kosync_username}</>
                ) : (
                  "—"
                )}
              </td>
              <td className="row" style={{ gap: 4 }}>
                {u.is_admin ? (
                  <span className="muted small" title="Admins see every library and can do everything. Untick Admin to limit this user.">Full access (admin)</span>
                ) : (
                  <button onClick={() => setAccess(u)}>Access</button>
                )}
                <button
                  onClick={() => {
                    const pw = prompt(`New password for ${u.username} (8+ characters)${u.id === me.id ? "" : ". They choose their own when they next sign in."}`);
                    if (pw) void update(u.id, { password: pw });
                  }}
                >
                  Reset password
                </button>
                {u.id !== me.id && (
                  <button
                    className="danger"
                    onClick={() => confirm(`Delete ${u.username}? Their progress and requests go too.`) && api.deleteUser(u.id).then(refresh)}
                  >
                    Delete
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h4>Chapter uploads</h4>
      <div className="stack" style={{ gap: 6 }}>
        <label className="row small">
          <input
            type="radio"
            checked={!everyoneChapters}
            onChange={() => api.saveSourceSettings({ chapter_upload_everyone: false }).then(() => setEveryoneChapters(false))}
          />
          Only admins and users given “Upload chapters” under Access (you can limit each one to certain libraries)
        </label>
        <label className="row small">
          <input
            type="radio"
            checked={everyoneChapters}
            onChange={() => api.saveSourceSettings({ chapter_upload_everyone: true }).then(() => setEveryoneChapters(true))}
          />
          Everyone, into any comic library they can see
        </label>
      </div>
      <h4>Add a user</h4>
      <form className="row" onSubmit={add}>
        <input placeholder="Username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        <input placeholder="First password (8+)" autoComplete="off" spellCheck={false} value={password} onChange={(e) => setPassword(e.target.value)} minLength={8} required />
        <label className="row small"><input type="checkbox" checked={isAdmin} onChange={(e) => setIsAdmin(e.target.checked)} /> Admin</label>
        <label className="row small"><input type="checkbox" checked={autoApprove} onChange={(e) => setAutoApprove(e.target.checked)} /> Auto-approve requests</label>
        <button className="primary">Add user</button>
      </form>
      <p className="muted small" style={{ margin: "6px 0 0" }}>Tell them the first password. They have to choose their own when they sign in with it.</p>
      {note && <div className="notice">{note}</div>}
      <InvitesSection standard={STANDARD_PERMS} access={(start, save) => (
        <AccessDialog user={start} libraries={libs} onClose={() => save({})} onSave={async (body) => save(body)} />
      )} />
      {error && <div className="error">{error}</div>}
      {access && (
        <AccessDialog
          user={access}
          libraries={libs}
          onClose={() => setAccess(null)}
          onSave={async (body) => {
            await update(access.id, body);
            setAccess(null);
          }}
        />
      )}
    </PanelFold>
  );
}

const PERM_GROUPS: { title: string; perms: [string, string][] }[] = [
  { title: "Library & books", perms: [["download", "Download books"], ["upload", "Upload books (Bookdrop)"],
    ["upload_chapters", "Upload chapters to comic series"], ["edit_metadata", "Edit metadata and covers"]] },
  { title: "Personal libraries", perms: [["own_libraries", "Make libraries of their own and add to them"]] },
  { title: "Requests", perms: [["request", "Request books, audiobooks and manga"]] },
  { title: "Devices & access", perms: [["kobo", "Kobo sync"], ["koreader", "KOReader sync"], ["opds", "OPDS access"],
    ["api_keys", "Create API keys"]] },
  { title: "Integrations", perms: [["tracking", "Tracking sync (Hardcover, AniList…)"],
    ["send_email", "Send to device / email"]] },
];
const PERM_LABEL: Record<string, string> = Object.fromEntries(PERM_GROUPS.flatMap((g) => g.perms));
const STANDARD_PERMS: Record<string, boolean> = {
  download: true, upload: false, upload_chapters: false, edit_metadata: false, own_libraries: true, request: true,
  kobo: true, koreader: true, opds: true, api_keys: true, tracking: true, send_email: true,
};

function AccessDialog({ user, libraries, onClose, onSave }: {
  user: AdminUser;
  libraries: Library[];
  onClose: () => void;
  onSave: (body: {
    library_ids: number[] | null;
    permissions: Record<string, boolean>;
    blocked_tags: string[];
    chapter_libraries: number[] | null;
  }) => Promise<void>;
}) {
  const [chapterAll, setChapterAll] = useState(!user.chapter_libraries?.length);
  const [chapterIds, setChapterIds] = useState<number[]>(user.chapter_libraries ?? []);
  const [all, setAll] = useState(!user.library_ids?.length);
  const [ids, setIds] = useState<number[]>(user.library_ids ?? []);
  const [perms, setPerms] = useState<Record<string, boolean>>({ ...user.permissions });
  const [blocked, setBlocked] = useState((user.blocked_tags ?? []).join(", "));
  const [knownTags, setKnownTags] = useState<string[]>([]);
  useEffect(() => {
    api.facets().then((f) => setKnownTags(f.tags)).catch(() => undefined);
  }, []);
  return createPortal(
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3 style={{ marginTop: 0 }}>Access for {user.display_name || user.username}</h3>
        <h4>Libraries</h4>
        <label className="row small"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Every library (including new ones)</label>
        {!all && (
          <div className="stack" style={{ gap: 6, marginTop: 8 }}>
            {libraries.map((l) => (
              <label key={l.id} className="row small">
                <input
                  type="checkbox"
                  checked={ids.includes(l.id)}
                  onChange={(e) => setIds((x) => (e.target.checked ? [...x, l.id] : x.filter((i) => i !== l.id)))}
                />
                {l.name} <span className="muted">({l.media_type})</span>
              </label>
            ))}
          </div>
        )}
        <div className="row" style={{ alignItems: "center", marginTop: 14 }}>
          <h4 style={{ margin: 0, flex: 1 }}>Permissions <span className="muted small">{Object.keys(PERM_LABEL).filter((k) => perms[k]).length} of {Object.keys(PERM_LABEL).length}</span></h4>
          <div className="seg-toggle">
            <button onClick={() => setPerms(Object.fromEntries(Object.keys(PERM_LABEL).map((k) => [k, false])))}>None</button>
            <button onClick={() => setPerms({ ...STANDARD_PERMS })}>Standard</button>
            <button onClick={() => setPerms(Object.fromEntries(Object.keys(PERM_LABEL).map((k) => [k, true])))}>Everything</button>
          </div>
        </div>
        <div className="perm-groups">
          {PERM_GROUPS.map((g) => (
            <div key={g.title} className="perm-group">
              <div className="perm-group-head"><strong>{g.title}</strong><span className="muted small">{g.perms.filter(([k]) => perms[k]).length}/{g.perms.length}</span></div>
              {g.perms.map(([k]) => (
            <div key={k}>
              <label className="row small">
                <input type="checkbox" checked={Boolean(perms[k])} onChange={(e) => setPerms((p) => ({ ...p, [k]: e.target.checked }))} />
                {PERM_LABEL[k]}
              </label>
              {k === "upload_chapters" && Boolean(perms.upload_chapters) && (
                <div className="perm-sub">
                  <label className="row small">
                    <input type="radio" checked={chapterAll} onChange={() => setChapterAll(true)} /> Into any library they can see
                  </label>
                  <label className="row small">
                    <input type="radio" checked={!chapterAll} onChange={() => setChapterAll(false)} /> Only into these libraries
                  </label>
                  {!chapterAll && (
                    <div className="stack" style={{ gap: 4, paddingLeft: 24 }}>
                      {libraries.filter((l) => l.media_type === "comic" && (all || ids.includes(l.id))).map((l) => (
                        <label key={l.id} className="row small">
                          <input
                            type="checkbox"
                            checked={chapterIds.includes(l.id)}
                            onChange={(e) => setChapterIds((x) => (e.target.checked ? [...x, l.id] : x.filter((i) => i !== l.id)))}
                          />
                          {l.name}
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
              ))}
            </div>
          ))}
        </div>
        <h4>Hide content tagged</h4>
        <input
          value={blocked}
          onChange={(e) => setBlocked(e.target.value)}
          placeholder="e.g. Adult, Mature, Hentai, Horror"
          list="known-tags"
          style={{ width: "100%" }}
        />
        <datalist id="known-tags">
          {knownTags.map((t) => <option key={t} value={t} />)}
        </datalist>
        <p className="muted small" style={{ margin: "6px 0 0" }}>
          Comma separated genres or tags. Items carrying any of them are hidden from this user everywhere, including OPDS.
        </p>
        <div className="row" style={{ justifyContent: "flex-end", marginTop: 18 }}>
          <button onClick={onClose}>Cancel</button>
          <button
            className="primary"
            disabled={(!all && ids.length === 0) || (Boolean(perms.upload_chapters) && !chapterAll && chapterIds.length === 0)}
            onClick={() =>
              void onSave({
                chapter_libraries: chapterAll ? null : chapterIds,
                library_ids: all ? null : ids,
                permissions: perms,
                blocked_tags: blocked.split(",").map((t) => t.trim()).filter(Boolean),
              })
            }
          >
            Save
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

// -- KOReader --------------------------------------------------------------------

function ago(when: string | number | null | undefined): string {
  if (!when) return "never";
  const t = typeof when === "number" ? when * 1000 : new Date(when).getTime();
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** BookOrbit-style KOReader overview: sync status, devices, activity, plugin settings. */
export function KoreaderOverviewPanel() {
  const [o, setO] = useState<KoreaderOverview | null>(null);
  const [showRetired, setShowRetired] = useState(false);
  const [libs, setLibs] = useState<Library[]>([]);
  // Plugin settings are edited here and sent with Save.
  const [draft, setDraft] = useState<KoreaderPrefs | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const load = () => api.koreaderOverview().then((x) => { setO(x); setDraft(x.settings); }).catch(() => undefined);
  useEffect(() => {
    void load();
    api.libraries().then((l) => setLibs(l.filter((x) => x.media_type !== "audiobook" && x.media_type !== "podcast"))).catch(() => undefined);
  }, []);
  if (!o || !draft) return null;
  const edit = (body: Partial<KoreaderPrefs>) => { setDraft({ ...draft, ...body }); setSaved(null); };
  const norm = (p: KoreaderPrefs) => JSON.stringify({ ...p, library_folders: Object.fromEntries(
    Object.entries(p.library_folders ?? {}).map(([k, x]) => [k, x.trim()]).filter(([, x]) => x).sort()) });
  const dirty = norm(draft) !== norm(o.settings);
  const save = async () => {
    try {
      // Library folders merge server-side one at a time; "" clears one, so send every library.
      const folders: Record<string, string> = {};
      for (const l of libs) folders[String(l.id)] = (draft.library_folders?.[String(l.id)] ?? "").trim();
      const p = await api.saveKoreaderSettings({ ...draft, library_folders: folders });
      setO({ ...o, settings: p });
      setDraft(p);
      setSaved("Saved. Your Kobo picks this up the next time Trove opens there.");
    } catch (err) {
      setSaved(msg(err, "Couldn't save"));
    }
  };
  const example = { title: "Anyone But You", author: "A. N. Boyden", series: "The Disaster Billionaires", index: "01.00" };
  const folder = draft.folder === "author" ? `${example.author}/` : draft.folder === "series" ? `Series/${example.series}/` : "";
  const file = draft.file === "index_title" ? `${example.index} - ${example.title}` : draft.file === "author_title" ? `${example.author} - ${example.title}` : example.title;
  const devices = o.devices.filter((d) => showRetired || !d.retired);
  return (
    <PanelFold id="koreader-status" title="KOReader status" meta={`last sync ${ago(o.last_sync)}`}
      actions={<button type="button" onClick={() => void load()}><RefreshCw size={14} /> Refresh</button>}>
      <div className="stack" style={{ gap: 14 }}>
      <div className="ko-stats">
        <div><span className="muted small">Sync as</span><b>{o.username}</b></div>
        <div><span className="muted small">Last sync</span><b>{ago(o.last_sync)}</b></div>
        <div><span className="muted small">Synced books</span><b>{o.synced_books}</b></div>
        <div><span className="muted small">Devices</span><b>{o.devices.filter((d) => !d.retired).length}</b></div>
      </div>
      <div className="ko-stats">
        <div><span className="muted small">Matched books</span><b>{o.matched_books}</b></div>
        <div><span className="muted small">Reading sessions</span><b>{o.reading_events}</b></div>
        <div><span className="muted small">Highlights</span><b>{o.highlights}</b></div>
        <div title="Books KOReader synced that aren't in a Trove library"><span className="muted small">Unmatched books</span><b>{o.unmatched_books}</b></div>
      </div>

      <h4 style={{ margin: "6px 0 0" }}>Devices</h4>
      <p className="muted small" style={{ margin: 0 }}>Retiring a device hides it here and keeps everything it synced.</p>
      {devices.length === 0 && <p className="muted small">No devices yet. They appear after their first sync, or when the Trove plugin opens.</p>}
      {devices.map((d) => (
        <div key={d.id} className={`ko-device${d.retired ? " retired" : ""}`}>
          <Tablet size={20} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="row" style={{ gap: 8 }}>
              <strong>{d.name}</strong>
              {d.plugin_version && <span className="muted small">plugin v{d.plugin_version}</span>}
              {d.plugin_version && <span className={`badge${d.up_to_date ? "" : " processing"}`}>{d.up_to_date ? "Up to date" : `Update to ${o.latest_plugin}`}</span>}
            </div>
            <div className="muted small">
              {d.model && d.model !== d.name ? `${d.model} · ` : ""}Last sync {ago(d.last_seen_at)} · {d.synced_books} books
              {d.last_book && <> · Last book: <em>{d.last_book}</em></>}
            </div>
          </div>
          <button onClick={() => { const n = prompt("Name this device", d.name); if (n !== null) void api.editKoreaderDevice(d.id, { name: n }).then(load); }}>Rename</button>
          <button className={d.retired ? "" : "danger"} onClick={() => void api.editKoreaderDevice(d.id, { retired: !d.retired }).then(load)}>{d.retired ? "Restore" : "Retire"}</button>
        </div>
      ))}
      {o.devices.some((d) => d.retired) && (
        <button className="linklike small" onClick={() => setShowRetired((v) => !v)}>{showRetired ? "Hide retired devices" : "Show retired devices"}</button>
      )}

      <h4 style={{ margin: "6px 0 0" }}>Plugin library</h4>
      <label className="row small">
        <input type="checkbox" checked={draft.hide_audiobooks} onChange={(e) => edit({ hide_audiobooks: e.target.checked })} />
        Hide audiobook-only books (KOReader can't play audio)
      </label>

      <h4 style={{ margin: "6px 0 0" }}>File naming</h4>
      <div className="row small" style={{ gap: 10 }}>
        <label>Folder{" "}
          <select value={draft.folder} onChange={(e) => edit({ folder: e.target.value as KoreaderPrefs["folder"] })}>
            <option value="series">Series/&lt;title&gt; (Standalone if none)</option>
            <option value="author">Author</option>
            <option value="flat">No folders</option>
          </select>
        </label>
        <label>File name{" "}
          <select value={draft.file} onChange={(e) => edit({ file: e.target.value as KoreaderPrefs["file"] })}>
            <option value="title">Title</option>
            <option value="index_title">01.00 - Title (series number)</option>
            <option value="author_title">Author - Title</option>
          </select>
        </label>
      </div>
      <div className="muted small">Example: <code>/mnt/onboard/{folder}{file}.epub</code> </div>

      {libs.length > 0 && (
        <>
          <h4 style={{ margin: "6px 0 0" }}>Where each library saves</h4>
          <p className="muted small" style={{ margin: 0 }}>
            A folder on your e-reader's storage, for each library. Downloads keep the usual layout
            inside it: Series/&lt;series title&gt;, or Standalone for books not in a series. Leave it empty for the usual place.
            These are your defaults; you can still change them on the Kobo (Trove → Settings → Downloads).
          </p>
          <div className="stack" style={{ gap: 8 }}>
            {libs.map((l) => (
              <LibraryFolderRow key={l.id} lib={l} value={draft.library_folders?.[String(l.id)] ?? ""}
                onChange={(v) => edit({ library_folders: { ...(draft.library_folders ?? {}), [String(l.id)]: v } })} />
            ))}
          </div>
        </>
      )}
      <div className="sticky-save">
        <button type="button" className="primary" disabled={!dirty} onClick={() => void save()}>Save</button>
        {dirty ? <span className="muted small">Unsaved changes</span> : saved && <span className="muted small">{saved}</span>}
      </div>
    </div></PanelFold>
  );
}

function LibraryFolderRow({ lib, value: v, onChange }: { lib: Library; value: string; onChange: (v: string) => void }) {
  const comic = lib.media_type === "comic";
  // Where a download lands: the folder typed here (or the usual one), then the
  // standard layout under it.
  const base = v.trim() ? `/mnt/onboard/${v.trim().replace(/^\/+|\/+$/g, "")}` : comic ? "/mnt/onboard/Manhwa" : "/mnt/onboard";
  const example = comic ? `${base}/<series>/Chapter 001.cbz` : `${base}/Series/<series>/<book>.epub · ${base}/Standalone/<book>.epub`;
  return (
    <div className="stack" style={{ gap: 2 }}>
      <label className="row small" style={{ gap: 10, alignItems: "center" }}>
        <span style={{ minWidth: 140 }}>{lib.name}</span>
        <span className="muted" title="The e-reader's own storage (on a Kobo, /mnt/onboard)">/mnt/onboard/</span>
        <input value={v} placeholder={comic ? "Manhwa" : "(none)"} style={{ flex: 1, maxWidth: 320 }}
          onChange={(e) => onChange(e.target.value)} />
      </label>
      <div className="muted small" style={{ marginLeft: 150 }}><code>{example}</code></div>
    </div>
  );
}

export function KoreaderPanel() {
  const [info, setInfo] = useState<KoreaderInfo | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [device, setDevice] = useState("");
  const [busy, setBusy] = useState(false);
  const [devErr, setDevErr] = useState<string | null>(null);

  useEffect(() => {
    api
      .koreader()
      .then((i) => {
        setInfo(i);
        setUsername(i.kosync_username ?? "");
      })
      .catch(() => undefined);
  }, []);

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      setInfo(await api.setKoreader(username, password));
      setPassword("");
      setSaved(true);
    } catch (err) {
      setError(msg(err, "Couldn't save"));
    }
  }

  if (!info) return null;
  async function downloadForDevice() {
    setBusy(true);
    setDevErr(null);
    try {
      const blob = await api.koreaderDevicePlugin(device.trim());
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "trove.koplugin.zip";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (err) {
      setDevErr(msg(err, "Couldn't prepare the plugin"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <PanelFold id="koreader" title="KOReader">
      <p className="muted">
        Trove works as a KOReader progress-sync server (kosync) and an OPDS catalog. The Trove plugin sets
        both up in one step, and also sends reading status and highlights back to Trove.
      </p>

      <h4>The Trove plugin (recommended)</h4>
      <p className="muted small" style={{ marginTop: 0 }}>
        Adds <strong>Trove Home</strong> to KOReader (what you're reading, new chapters and recent additions as covers; tap to
        download and read), sets up progress sync and the catalog, sends highlights and reading status back, and
        updates itself from this server.
      </p>
      <div className="row">
        <input value={device} onChange={(e) => setDevice(e.target.value)} placeholder="Device name, e.g. Kobo Libra" style={{ minWidth: 200 }} />
        <button className="primary" disabled={!device.trim() || busy} onClick={() => void downloadForDevice()}>
          {busy ? "Preparing…" : "Download for this device"}
        </button>
      </div>
      {devErr && <div className="error">{devErr}</div>}
      <ol className="small steps">
        <li>
          Unzip it into KOReader's <code>plugins/</code> folder (on a Kobo: <code>.adds/koreader/plugins/</code>), so you get{" "}
          <code>plugins/trove.koplugin/main.lua</code>. It's already signed in to Trove with its own API key (listed under
          Account → API keys, where you can revoke it).
        </li>
        <li>Restart KOReader. Trove Home opens. From then on the plugin updates itself (Trove tab → Check for updates).</li>
      </ol>
      <p className="muted small">
        Sharing the zip? Use the <a href={info.plugin_url} download>plain plugin</a> instead and sign in on the device
        (<em>Tools → Trove → Sign in</em>) with a Trove username and password.
      </p>

      <h4>Without the plugin</h4>
      <h4>1. Choose a sync login</h4>
      <p className="muted small">
        A separate login just for KOReader, because KOReader stores this password on the device.
      </p>
      <form className="row" onSubmit={save}>
        <input placeholder="Sync username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        <input
          type="password"
          placeholder={info.configured ? "New sync password" : "Sync password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          minLength={4}
          required
        />
        <button className="primary">{info.configured ? "Update" : "Save"}</button>
        {info.configured && (
          <button type="button" className="danger" onClick={() => api.clearKoreader().then(() => setInfo({ ...info, configured: false, kosync_username: null }))}>
            Turn off
          </button>
        )}
      </form>
      {saved && <div className="notice">Saved. Use these in KOReader.</div>}
      {error && <div className="error">{error}</div>}

      <h4>Then set it up by hand</h4>
      <ul className="small steps">
        <li>
          <strong>Progress sync:</strong> open a book, then <em>Tools → Progress sync → Custom sync server</em>:{" "}
          <code>{info.kosync_url}</code>, then <em>Log in</em> with your sync login. Set <em>Document matching</em> to{" "}
          <em>Binary</em> (the default) so Trove can match books in your library.
        </li>
        <li>
          <strong>Catalog:</strong> <em>File browser → ☰ → OPDS catalog → +</em>: <code>{info.opds_url}</code> with your
          Trove username and password.
        </li>
      </ul>
    </PanelFold>
  );
}

// -- Account ---------------------------------------------------------------------

export function AccountPanel() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [note, setNote] = useState<string | null>(null);

  async function change(e: FormEvent) {
    e.preventDefault();
    try {
      auth.save(await api.changePassword(current, next));
      setCurrent("");
      setNext("");
      setNote("Password changed.");
    } catch (err) {
      setNote(msg(err, "Couldn't change password"));
    }
  }

  return (
    <div className="panel" style={{ paddingTop: 6, paddingBottom: 6 }}>
      {note && <div className="notice">{note}</div>}
      <Fold id="account.password" title="Password">
        <form className="row" onSubmit={change}>
          <input type="password" placeholder="Current password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
          <input type="password" placeholder="New password (8+)" value={next} onChange={(e) => setNext(e.target.value)} minLength={8} required />
          <button className="primary">Change</button>
        </form>
      </Fold>
      <ApiKeysSection />
      <SsoSection />
      <Fold id="account.feeds" title="Podcast-app feeds">
        <div className="row">
          <span className="muted small" style={{ flex: 1 }}>
            Audiobook pages can give you a private feed link for any podcast app. Resetting breaks every link you've shared.
          </span>
          <button onClick={() => confirm("Invalidate all your feed links?") && api.resetFeeds().then(() => setNote("Feed links reset."))}>Reset feed links</button>
        </div>
      </Fold>
    </div>
  );
}

const FIELD_LABEL: Record<string, string> = {
  token: "Access token",
  username: "Username",
  password: "Password",
  remember_token: "remember_user_token cookie",
};

const HOW_TO: Record<string, ReactNode> = {
  hardcover: <>Copy your token from <a href="https://hardcover.app/account/api" target="_blank" rel="noreferrer">hardcover.app/account/api</a>.</>,
  anilist: <>Create an API client at <a href="https://anilist.co/settings/developer" target="_blank" rel="noreferrer">anilist.co/settings/developer</a> with redirect URL <code>https://anilist.co/api/v2/oauth/pin</code>, open <code>https://anilist.co/api/v2/oauth/authorize?client_id=ID&amp;response_type=token</code>, and paste the token.</>,
  readwise: <>Copy your token from <a href="https://readwise.io/access_token" target="_blank" rel="noreferrer">readwise.io/access_token</a>. New highlights go to Readwise as you make them; the Highlights page can send everything at once.</>,
  mangaupdates: <>Your mangaupdates.com login. Trove signs in once and keeps the session, not your password.</>,
  storygraph: <>Sign in at <a href="https://app.thestorygraph.com" target="_blank" rel="noreferrer">app.thestorygraph.com</a>, open your browser's developer tools → Application/Storage → Cookies, and copy the value of <code>remember_user_token</code>.</>,
};

export function TrackingSection() {
  const [rows, setRows] = useState<Tracker[] | null>(null);
  const [libs, setLibs] = useState<Library[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const load = () => api.trackers().then(setRows).catch(() => undefined);
  useEffect(() => {
    void load();
    api.libraries().then(setLibs).catch(() => undefined);
  }, []);
  // Sync and library choices are edited per tracker and sent with that tracker's Save.
  // (Every hook sits above the early return: React needs the same hooks on every render.)
  type Edit = { sync: boolean; library_ids: number[] | null };
  const [edits, setEdits] = useState<Record<string, Edit>>({});
  const [savedFor, setSavedFor] = useState<string | null>(null);
  const [syncing, setSyncing] = useState<string | null>(null);
  const [syncNote, setSyncNote] = useState<Record<string, string>>({});
  if (!rows) return null;
  const connected = rows.filter((r) => r.connected).length;

  async function connect(t: Tracker) {
    setErr(null);
    try {
      await api.connectTracker(t.provider, fields);
      setOpen(null);
      setFields({});
      await load();
    } catch (e) {
      setErr(msg(e, "Couldn't connect"));
    }
  }
  const patch = (t: Tracker, body: Partial<Edit>) => {
    setEdits((x) => ({ ...x, [t.provider]: { ...(x[t.provider] ?? { sync: t.sync, library_ids: t.library_ids }), ...body } }));
    setSavedFor(null);
  };
  const syncNow = async (t: Tracker) => {
    setSyncing(t.provider);
    setErr(null);
    try {
      const r = await api.syncTrackerNow(t.provider);
      const note = r.checked === 0
        ? "Nothing read yet to send."
        : `Checked your ${r.checked} most recent titles: ${r.sent} sent, ${r.skipped} skipped${r.failed ? `, ${r.failed} failed` : ""}.`;
      setSyncNote((x) => ({ ...x, [t.provider]: note }));
      await load();
    } catch (ex) {
      setErr(msg(ex, "Couldn't sync"));
    } finally {
      setSyncing(null);
    }
  };
  const saveTracker = async (t: Tracker) => {
    const e = edits[t.provider];
    if (!e) return;
    try {
      await api.updateTracker(t.provider, e);
      await load();
      setEdits((x) => { const n = { ...x }; delete n[t.provider]; return n; });
      setSavedFor(t.provider);
    } catch (ex) {
      setErr(msg(ex, "Couldn't save"));
    }
  };

  return (
    <Fold id="account.tracking" title="Tracking" defaultOpen meta={`${connected} of ${rows.length} connected`}>
      <p className="muted small" style={{ marginTop: 0 }}>
        Your own accounts. When you start, finish or make progress on something (here, in KOReader or on a Kobo), Trove updates
        each connected tracker that handles that kind of book. Keep a single book or series out from its page.
      </p>
      {err && <div className="error">{err}</div>}
      <div className="tracker-list">
        {rows.map((saved) => {
          const e = edits[saved.provider];
          const t = e ? { ...saved, ...e } : saved;
          const dirty = Boolean(e) && JSON.stringify({ sync: e!.sync, library_ids: e!.library_ids })
            !== JSON.stringify({ sync: saved.sync, library_ids: saved.library_ids });
          const kinds = libs.filter((l) => t.media.includes(l.media_type));
          const all = !t.library_ids;
          return (
            <div key={t.provider} className="tracker-row">
              <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
                <div>
                  <strong>{t.label}</strong>{t.experimental && <span className="badge" style={{ marginLeft: 6 }}>experimental</span>}
                  <div className="muted small">
                    {t.connected
                      ? <>Connected{t.username ? ` as ${t.username}` : ""}{t.last_sync_at ? ` · last sync ${localTime(t.last_sync_at)}` : ""}</>
                      : t.note}
                  </div>
                  {t.last_error && <div className="error small">{t.last_error}</div>}
                  {syncNote[t.provider] && <div className="muted small">{syncNote[t.provider]}</div>}
                </div>
                {t.connected ? (
                  <div className="row" style={{ flexWrap: "nowrap" }}>
                    <label className="row small"><input type="checkbox" checked={t.sync} onChange={(ev) => patch(saved, { sync: ev.target.checked })} /> Sync</label>
                    {saved.sync && (
                      <button type="button" disabled={syncing === t.provider} onClick={() => void syncNow(t)}>
                        {syncing === t.provider ? "Syncing…" : "Sync now"}
                      </button>
                    )}
                    <button className="danger" onClick={() => confirm(`Disconnect ${t.label}?`) && api.disconnectTracker(t.provider).then(load)}>Disconnect</button>
                  </div>
                ) : (
                  <button onClick={() => { setOpen(open === t.provider ? null : t.provider); setFields({}); setErr(null); }}>Connect</button>
                )}
              </div>
              {open === t.provider && !t.connected && (
                <form className="stack" style={{ gap: 8, marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); void connect(t); }}>
                  <p className="muted small" style={{ margin: 0 }}>{HOW_TO[t.provider]}</p>
                  <div className="row">
                    {t.fields.map((f) => (
                      <input key={f} placeholder={FIELD_LABEL[f] ?? f} type={f === "password" ? "password" : "text"}
                        value={fields[f] ?? ""} onChange={(e) => setFields((x) => ({ ...x, [f]: e.target.value }))} required style={{ flex: 1, minWidth: 180 }} />
                    ))}
                    <button className="primary">Connect</button>
                  </div>
                </form>
              )}
              {t.connected && t.sync && kinds.length > 1 && (
                <div className="tracker-libs small">
                  <span className="muted">Libraries:</span>
                  <label className="row"><input type="radio" checked={all} onChange={() => patch(saved, { library_ids: null })} /> All</label>
                  <label className="row"><input type="radio" checked={!all} onChange={() => patch(saved, { library_ids: kinds.map((l) => l.id) })} /> Only:</label>
                  {!all && kinds.map((l) => (
                    <label key={l.id} className="row">
                      <input type="checkbox" checked={t.library_ids!.includes(l.id)} onChange={(ev) => {
                        const next = ev.target.checked ? [...t.library_ids!, l.id] : t.library_ids!.filter((i) => i !== l.id);
                        if (next.length) patch(saved, { library_ids: next });
                      }} />
                      {l.name}
                    </label>
                  ))}
                </div>
              )}
              {t.connected && (dirty || savedFor === t.provider) && (
                <div className="row small" style={{ marginTop: 8 }}>
                  {dirty && <button type="button" className="primary" onClick={() => void saveTracker(saved)}>Save</button>}
                  <span className="muted">{dirty ? "Unsaved changes" : "Saved."}</span>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </Fold>
  );
}

function ApiKeysSection() {
  const [keys, setKeys] = useState<ApiKeyRow[] | null>(null);
  const [name, setName] = useState("");
  const [expires, setExpires] = useState("");
  const [fresh, setFresh] = useState<{ name: string; key: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [readOnly, setReadOnly] = useState(false);
  const [libs, setLibs] = useState<number[]>([]);
  const [libraries, setLibraries] = useState<Library[]>([]);
  useEffect(() => {
    api.allLibraries().then(setLibraries).catch(() => undefined);
  }, []);
  const load = () => api.apiKeys().then(setKeys).catch((e) => setErr(msg(e, "Couldn't load keys")));
  useEffect(() => {
    void load();
  }, []);
  const base = window.location.origin;

  async function create(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    try {
      const k = await api.createApiKey(name.trim(), expires ? Number(expires) : undefined,
        { read_only: readOnly, library_ids: libs.length ? libs : null });
      setFresh({ name: k.name, key: k.key });
      setName("");
      void load();
    } catch (error) {
      setErr(msg(error, "Couldn't make a key"));
    }
  }

  return (
    <Fold id="account.apikeys" title="API keys" meta={keys ? `${keys.length} ${keys.length === 1 ? "key" : "keys"}` : undefined}>
      <div className="stack" style={{ gap: 10 }}>
        <p className="muted small" style={{ margin: 0 }}>
          Let other apps (OPDS readers like Panels or KyBook, scripts, Home Assistant…) sign in as you without your password.
          In an OPDS app use <code>{base}/opds</code>, your username, and the key as the password. Anything else can send it as{" "}
          <code>Authorization: Bearer &lt;key&gt;</code> or <code>X-Api-Key: &lt;key&gt;</code>. A key can do anything you can unless you make it read-only or limit it to some libraries; revoke ones you stop using.
        </p>
        {fresh && (
          <div className="notice apikey-fresh">
            <div className="small"><strong>{fresh.name}</strong>: copy it now, it won't be shown again.</div>
            <div className="row" style={{ flexWrap: "nowrap" }}>
              <code className="apikey-value">{fresh.key}</code>
              <button type="button" onClick={() => void navigator.clipboard?.writeText(fresh.key)}>Copy</button>
            </div>
          </div>
        )}
        <form className="row" onSubmit={create}>
          <input placeholder="Name, e.g. Panels on iPad" value={name} onChange={(e) => setName(e.target.value)} maxLength={100} required style={{ flex: 1, minWidth: 180 }} />
          <select value={expires} onChange={(e) => setExpires(e.target.value)} title="Expires">
            <option value="">Never expires</option>
            <option value="30">30 days</option>
            <option value="90">90 days</option>
            <option value="365">1 year</option>
          </select>
          <button className="primary">Create key</button>
          <div className="row small" style={{ flexBasis: "100%", gap: 14 }}>
            <label className="row"><input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} /> Read-only (can browse and download, can't change anything)</label>
            {libraries.length > 1 && (
              <>
                <span className="muted">Libraries:</span>
                {libraries.map((l) => (
                  <label key={l.id} className="row">
                    <input type="checkbox" checked={libs.includes(l.id)}
                      onChange={(e) => setLibs((cur) => (e.target.checked ? [...cur, l.id] : cur.filter((i) => i !== l.id)))} />
                    {l.name}
                  </label>
                ))}
                {libs.length === 0 && <span className="muted">(none ticked = all)</span>}
              </>
            )}
          </div>
        </form>
        {err && <div className="error">{err}</div>}
        {keys && keys.length > 0 && (
          <div className="apikey-list">
            {keys.map((k) => (
              <div key={k.id} className="apikey-row">
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div><strong>{k.name}</strong> <code className="muted small">{k.prefix}…</code></div>
                  <div className="muted small">
                    Made {new Date(k.created_at).toLocaleDateString()}
                    {" · "}{k.last_used_at ? `last used ${new Date(k.last_used_at).toLocaleString()}` : "never used"}
                    {k.expires_at && ` · expires ${new Date(k.expires_at).toLocaleDateString()}`}
                    {k.read_only && " · read-only"}
                    {k.library_ids?.length ? ` · ${k.library_ids.map((i) => libraries.find((l) => l.id === i)?.name ?? `#${i}`).join(", ")} only` : ""}
                  </div>
                </div>
                <button className="danger" onClick={() => confirm(`Revoke "${k.name}"? Apps using it will be signed out.`) && api.revokeApiKey(k.id).then(load)}>Revoke</button>
              </div>
            ))}
          </div>
        )}
      </div>
    </Fold>
  );
}

function SsoSection() {
  const [cfg, setCfg] = useState<{ enabled: boolean; name: string } | null>(null);
  const [linked, setLinked] = useState(false);
  const justLinked = window.location.hash.includes("sso=linked");
  useEffect(() => {
    api.ssoConfig().then(setCfg).catch(() => undefined);
    api.me().then((u) => setLinked(Boolean(u.sso_linked))).catch(() => undefined);
  }, []);
  if (!cfg?.enabled) return null;
  return (
    <Fold id="account.sso" title="Single sign-on" meta={linked ? `Linked to ${cfg.name}` : "Not linked"} defaultOpen={justLinked}>
      {justLinked && <div className="notice">Linked. You can now sign in with {cfg.name}.</div>}
      <div className="row">
        <span className="muted small" style={{ flex: 1 }}>
          {linked ? `This account is linked to ${cfg.name}.` : `Link this account so you can sign in with ${cfg.name}.`}
        </span>
        {linked ? (
          <button onClick={() => api.ssoUnlink().then(() => setLinked(false))}>Unlink</button>
        ) : (
          <button className="primary" onClick={() => api.ssoLink().then((r) => (window.location.href = r.url))}>Link {cfg.name}</button>
        )}
      </div>
    </Fold>
  );
}

// -- Built-in sources --------------------------------------------------------------

type Field =
  | { key: string; label: string; kind: "library"; media: string; help?: string }
  | { key: string; label: string; kind: "text" | "secret"; placeholder?: string; help?: string }
  | { key: string; label: string; kind: "bool"; help?: string };

const SOURCE_SECTIONS: { title: string; intro: string; test?: string; fields: Field[] }[] = [
  {
    title: "Where downloads go",
    intro:
      "Requested items are saved here. Pick a library, or Browse to any folder on the server: if it isn't a library yet, Trove asks whether to make it one, scanned and watched. Trove must be able to write to it (mount it read-write).",
    fields: [
      { key: "book_library_id", label: "Ebooks", kind: "library", media: "book" },
      { key: "audiobook_library_id", label: "Audiobooks", kind: "library", media: "audiobook" },
      { key: "manga_library_id", label: "Manga / manhwa / comics", kind: "library", media: "comic" },
    ],
  },
  {
    title: "Manga (MangaDex)",
    intro: "Search and chapter downloads use MangaDex's public API. No account is needed.",
    test: "mangadex",
    fields: [
      { key: "manga_language", label: "Chapter language", kind: "text", placeholder: "en", help: "MangaDex language code, e.g. en, es-la, pt-br, fr." },
      { key: "manga_data_saver", label: "Data saver (smaller, lower-quality pages)", kind: "bool" },
      { key: "manga_nsfw", label: "Include adult series in search", kind: "bool" },
    ],
  },
  {
    title: "Publisher sign-ins (official chapter order)",
    intro:
      "Only needed for adult titles: Lezhin shows its chapter lists for those only to a signed-in, age-verified account. Sign in on the site in your browser, open the developer tools (Network tab), click any request to the site and copy its whole Cookie header here. It's only used to read chapter lists, never to unlock chapters. All-ages titles, WEBTOON, Tapas, Tappytoon and Manta need nothing.",
    fields: [
      { key: "lezhin_cookie", label: "Lezhin cookie", kind: "secret", help: "From lezhinus.com (or lezhin.com / lezhin.jp) while signed in." },
    ],
  },
  {
    title: "Ebooks (direct download)",
    intro:
      "Trove searches Library Genesis and downloads the file directly. With an Anna's Archive membership, its fast-download API is used first for the same files.",
    test: "direct",
    fields: [
      { key: "libgen_mirrors", label: "Libgen mirror URL(s)", kind: "text", placeholder: "https://libgen.example", help: "Comma-separated; tried in order. Trove ships no default mirror." },
      { key: "annas_base_url", label: "Anna's Archive URL (optional)", kind: "text", placeholder: "https://annas-archive.example" },
      { key: "annas_key", label: "Anna's Archive member key (optional)", kind: "secret", help: "Only used with the official fast_download API. Search still goes through Libgen." },
      { key: "book_formats", label: "Preferred formats", kind: "text", placeholder: "epub,azw3,mobi,pdf" },
      { key: "book_languages", label: "Languages", kind: "text", placeholder: "en", help: "Comma-separated ISO codes." },
      { key: "detect_language_from_path", label: "Detect language from release names", kind: "bool", help: "When a source gives no language, read tags like [EN] or [BD FR] in the release name/path, and drop results tagged with a language you didn't list." },
    ],
  },
  {
    title: "AudiobookBay (audiobooks)",
    intro:
      "Searches AudiobookBay for audiobook releases and sends the chosen one to qBittorrent (set up below). Trove ships no default domain.",
    test: "audiobookbay",
    fields: [
      { key: "abb_hostname", label: "Hostname", kind: "text", placeholder: "https://audiobookbay.example", help: "The AudiobookBay domain you use. Required to enable searches." },
      { key: "abb_max_pages", label: "Max pages to search (1-10)", kind: "text", placeholder: "3" },
      { key: "abb_exact_phrase", label: "Prefer exact-phrase search (quotes; retried without if nothing is found)", kind: "bool" },
      { key: "abb_rate_limit", label: "Delay between page requests (seconds)", kind: "text", placeholder: "1" },
    ],
  },
  {
    title: "Indexers & download clients (optional)",
    intro:
      "For audiobooks, and for ebooks that the direct sources don't have. Prowlarr searches your indexers, then qBittorrent or SABnzbd downloads. Trove files the finished download into the library above (audiobooks as Author, then Book, then the files), so both containers must share the downloads folder.",
    test: "prowlarr",
    fields: [
      { key: "prowlarr_url", label: "Prowlarr URL", kind: "text", placeholder: "http://prowlarr:9696" },
      { key: "prowlarr_api_key", label: "Prowlarr API key", kind: "secret" },
      { key: "qbittorrent_url", label: "qBittorrent URL", kind: "text", placeholder: "http://qbittorrent:8080" },
      { key: "qbittorrent_api_key", label: "qBittorrent API key", kind: "secret", help: "From qBittorrent's own settings, under Web UI. Needs qBittorrent 5.2 or newer." },
      { key: "qbittorrent_username", label: "qBittorrent username (only without an API key)", kind: "text" },
      { key: "qbittorrent_password", label: "qBittorrent password (only without an API key)", kind: "secret" },
      { key: "sabnzbd_url", label: "SABnzbd URL", kind: "text", placeholder: "http://sabnzbd:8080" },
      { key: "sabnzbd_api_key", label: "SABnzbd API key", kind: "secret" },
      { key: "client_download_path", label: "Downloads folder, as Trove sees it", kind: "text", placeholder: "/downloads", help: "The download clients' completed folder, mounted into Trove at this path." },
    ],
  },
];

// -- Official chapter order, every series at once ----------------------------------

export function ChapterOrderPanel() {
  const [rows, setRows] = useState<SeriesCard[] | null>(null);
  const [show, setShow] = useState<"all" | "missing" | "set">("all");
  const [links, setLinks] = useState<Record<number, string>>({});
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState<string | null>(null);

  const load = async () => {
    const libs = (await api.libraries()).filter((l) => l.media_type === "comic");
    const all: SeriesCard[] = [];
    for (const lib of libs) {
      const page = await api.seriesList({ library_id: lib.id, limit: 500 });
      all.push(...page.items);
    }
    all.sort((a, b) => a.name.localeCompare(b.name));
    setRows(all);
  };
  useEffect(() => {
    load().catch(() => setRows([]));
  }, []);

  const apply = async (s: SeriesCard, url: string) => {
    setNotes((n) => ({ ...n, [s.id]: "Reading…" }));
    try {
      const r = await api.setOfficialOrder(s.id, url);
      setNotes((n) => ({
        ...n,
        [s.id]: `${r.site}: ${r.official} chapters, ${r.matched} matched` + (r.partial_of ? ` (first ${r.official} of ${r.partial_of})` : ""),
      }));
      setRows((all) => all && all.map((x) => (x.id === s.id ? { ...x, official_url: url, official_site: r.site } : x)));
    } catch (err) {
      setNotes((n) => ({ ...n, [s.id]: msg(err, "Couldn't read that link") }));
    }
  };

  if (!rows) return null;
  const set = rows.filter((r) => r.official_url);
  const shown = rows.filter((r) => (show === "all" ? true : show === "set" ? r.official_url : !r.official_url));
  return (
    <PanelFold id="official-chapter-order" title="Official chapter order" meta={`${set.length} of ${rows.length} linked`}>
      <p className="muted small">
        Every comic and manhwa series, and whether it follows the publisher's chapter order (WEBTOON, Tapas, Lezhin,
        Tappytoon, Manta, Mr.Blue). {set.length} of {rows.length} have a link. Refresh after new chapters arrive so
        side stories land in their place.
      </p>
      <div className="row small" style={{ marginBottom: 12, gap: 8, flexWrap: "wrap" }}>
        {(["all", "missing", "set"] as const).map((k) => (
          <button key={k} className={show === k ? "primary" : ""} onClick={() => setShow(k)}>
            {k === "all" ? `All (${rows.length})` : k === "missing" ? `No link (${rows.length - set.length})` : `Linked (${set.length})`}
          </button>
        ))}
        <button
          disabled={!!busy || set.length === 0}
          onClick={async () => {
            for (const [i, s] of set.entries()) {
              setBusy(`Refreshing ${i + 1} of ${set.length}…`);
              await apply(s, s.official_url as string);
            }
            setBusy(null);
          }}
        >
          <RefreshCw size={14} /> {busy ?? "Refresh all linked"}
        </button>
      </div>
      <table className="table">
        <tbody>
          {shown.map((s) => (
            <tr key={s.id}>
              <td>
                <Link to={`/series/${s.id}`}>{s.name}</Link>
                {notes[s.id] && <div className="muted small">{notes[s.id]}</div>}
              </td>
              <td className="muted small">{s.official_site ?? "No link"}</td>
              <td style={{ width: "50%" }}>
                {s.official_url ? (
                  <div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                    <a className="muted small" href={s.official_url} target="_blank" rel="noreferrer">Open</a>
                    <button onClick={() => apply(s, s.official_url as string)}>Refresh</button>
                  </div>
                ) : (
                  <form
                    className="row"
                    style={{ gap: 6 }}
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (links[s.id]?.trim()) void apply(s, links[s.id].trim());
                    }}
                  >
                    <input
                      placeholder="Paste the series link"
                      value={links[s.id] ?? ""}
                      onChange={(e) => setLinks((l) => ({ ...l, [s.id]: e.target.value }))}
                      style={{ flex: 1, minWidth: 0 }}
                    />
                    <button className="primary">Set</button>
                  </form>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </PanelFold>
  );
}

/** Where a download goes when its folder was picked but not made a library. */
const PLAIN_FOLDER: Record<string, string> = { book_library_id: "book_folder", audiobook_library_id: "audiobook_folder" };

export function SourcesPanel() {
  const [values, setValues] = useState<Record<string, string | number | boolean | null> | null>(null);
  const [libraries, setLibraries] = useState<{ id: number; name: string; media_type: string; path: string }[]>([]);
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [note, setNote] = useState<string | null>(null);
  const [tests, setTests] = useState<Record<string, string>>({});
  const [picking, setPicking] = useState<{ key: string; label: string; start: string } | null>(null);
  const [folderNote, setFolderNote] = useState<string | null>(null);
  // A folder that was picked and isn't a library: what to do with it is asked first.
  const [asking, setAsking] = useState<{ key: string; label: string; path: string } | null>(null);

  useEffect(() => {
    api.sourceSettings().then(setValues).catch(() => undefined);
    api.libraries().then(setLibraries).catch(() => undefined);
  }, []);

  if (!values) return null;
  const set = (key: string, value: string | number | boolean | null) =>
    setValues((v) => ({ ...(v ?? {}), [key]: value }));

  async function save(e: FormEvent) {
    e.preventDefault();
    try {
      setValues(await api.saveSourceSettings({ ...values, ...secrets }));
      setSecrets({});
      setNote("Saved.");
    } catch (err) {
      setNote(msg(err, "Couldn't save"));
    }
  }

  async function chooseFolder(which: { key: string; label: string }, path: string, makeLibrary: boolean | null) {
    try {
      const r = await api.setDownloadFolder(which.key, path, makeLibrary);
      if (r.ask) {
        setAsking({ key: which.key, label: which.label, path: r.path });
        return;
      }
      setAsking(null);
      const plain = PLAIN_FOLDER[which.key];
      setValues((v) => ({ ...(v ?? {}), [which.key]: r.library_id, ...(plain ? { [plain]: r.library_id ? "" : r.path } : {}) }));
      setLibraries(await api.libraries());
      setFolderNote(r.created
        ? `${which.label} now download to ${r.path}. It's a new library, "${r.name}", and its first scan is running.`
        : r.library_id
          ? `${which.label} now download to ${r.path} (the ${r.name} library).`
          : `${which.label} now download to ${r.path}. It isn't a library, so they won't show up in Trove.`);
    } catch (err) {
      setAsking(null);
      setFolderNote(msg(err, "Couldn't use that folder"));
    }
  }

  return (
    <>
    {asking && (
      <div className="modal-backdrop" onClick={() => setAsking(null)}>
        <div className="modal" role="dialog" aria-label="Make this folder a library?" onClick={(e) => e.stopPropagation()}>
          <h3>Make this folder a library?</h3>
          <p><code>{asking.path}</code> isn't a library yet.</p>
          <p className="muted">
            As a library, Trove scans it now, watches it for new files, and shows what's in it.
            {PLAIN_FOLDER[asking.key]
              ? ` Otherwise ${asking.label.toLowerCase()} are only saved there and don't show up in Trove.`
              : " Manga needs a library, so Trove can keep track of its chapters."}
          </p>
          <div className="row" style={{ justifyContent: "flex-end", flexWrap: "wrap" }}>
            <button type="button" onClick={() => setAsking(null)}>Cancel</button>
            {PLAIN_FOLDER[asking.key] && (
              <button type="button" onClick={() => void chooseFolder(asking, asking.path, false)}>Only save there</button>
            )}
            <button type="button" className="primary" onClick={() => void chooseFolder(asking, asking.path, true)}>Make it a library</button>
          </div>
        </div>
      </div>
    )}
    {picking && (
      <FolderPicker
        initial={picking.start}
        onClose={() => setPicking(null)}
        onPick={(path) => {
          setPicking(null);
          void chooseFolder(picking, path, null);
        }}
      />
    )}
    <PanelFold id="sources" title="Sources" as="form" onSubmit={save}>
      <p className="muted">
        Trove finds and downloads requested books, audiobooks and manga itself, then files them into your
        libraries.
      </p>
      <SourceOrder values={values} set={set} />
      {SOURCE_SECTIONS.map((section) => (
        <FoldCard
          key={section.title}
          id={`sources.${section.title}`}
          title={section.title}
          actions={section.test && (
              <>
                {tests[section.test] && <span className="small muted">{tests[section.test]}</span>}
                <button
                  type="button"
                  onClick={async () => {
                    setTests((t) => ({ ...t, [section.test!]: "Testing…" }));
                    const r = await api.testSource(section.test!).catch((err) => ({ ok: false, detail: msg(err, "failed") }));
                    setTests((t) => ({ ...t, [section.test!]: `${r.ok ? "✓" : "✕"} ${r.detail}` }));
                  }}
                >
                  Test
                </button>
              </>
            )}
        >
          <p className="muted small">{section.intro}</p>
          {section.fields.some((f) => f.kind === "library") && folderNote && <div className="notice">{folderNote}</div>}
          <div className="stack">
            {section.fields.map((f) => {
              if (f.kind === "bool") {
                return (
                  <label key={f.key} className="row small">
                    <input type="checkbox" checked={Boolean(values[f.key])} onChange={(e) => set(f.key, e.target.checked)} />
                    {f.label}
                  </label>
                );
              }
              if (f.kind === "library") {
                const options = libraries.filter((l) => l.media_type === f.media);
                return (
                  <label key={f.key} className="row small">
                    <span style={{ minWidth: 180 }}>{f.label}</span>
                    <select
                      value={values[f.key] ? String(values[f.key]) : ""}
                      onChange={(e) => {
                        set(f.key, e.target.value ? Number(e.target.value) : null);
                        if (PLAIN_FOLDER[f.key]) set(PLAIN_FOLDER[f.key], "");
                      }}
                    >
                      <option value="">
                        {values[PLAIN_FOLDER[f.key]] ? `${values[PLAIN_FOLDER[f.key]]} (not a library)` : "— not set (requests wait) —"}
                      </option>
                      {options.map((l) => (
                        <option key={l.id} value={l.id}>{l.name} ({l.path})</option>
                      ))}
                    </select>
                    <button
                      type="button"
                      title="Pick any folder on the server; Trove asks before making it a library"
                      onClick={() => setPicking({ key: f.key, label: f.label, start: options.find((l) => l.id === values[f.key])?.path ?? "/" })}
                    >
                      Browse…
                    </button>
                  </label>
                );
              }
              const stored = f.kind === "secret" && values[f.key] === true;
              return (
                <label key={f.key} className="stack" style={{ gap: 4 }}>
                  <span className="small">{f.label}</span>
                  <div className="row">
                    <input
                      type={f.kind === "secret" ? "password" : "text"}
                      value={f.kind === "secret" ? (secrets[f.key] ?? "") : String(values[f.key] ?? "")}
                      placeholder={stored ? "•••••• (stored, leave blank to keep)" : f.placeholder}
                      onChange={(e) =>
                        f.kind === "secret"
                          ? setSecrets((s) => ({ ...s, [f.key]: e.target.value }))
                          : set(f.key, e.target.value)
                      }
                      style={{ flex: 1, maxWidth: 420 }}
                    />
                    {stored && (
                      <button type="button" className="danger" onClick={() => set(f.key, false)}>
                        Clear
                      </button>
                    )}
                  </div>
                  {f.help && <span className="muted small">{f.help}</span>}
                </label>
              );
            })}
          </div>
        </FoldCard>
      ))}
      <div className="sticky-save">
        <button className="primary">Save</button>
        {note && <span className="muted small">{note}</span>}
      </div>
    </PanelFold>
    </>
  );
}


// -- Manga extensions (Mihon / Tachiyomi repositories) ------------------------------

export function ExtensionsPanel() {
  const [status, setStatus] = useState<ExtStatus | null>(null);
  const [repos, setRepos] = useState<{ name: string; indexUrl: string }[]>([]);
  const [exts, setExts] = useState<Extension[]>([]);
  const [repoUrl, setRepoUrl] = useState("");
  const [filter, setFilter] = useState("");
  const [lang, setLang] = useState("en");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [comicLibs, setComicLibs] = useState<{ id: number; name: string; path: string }[]>([]);
  const [mangaLib, setMangaLib] = useState<number | null>(null);
  const loadStatus = () => api.extStatus().then(setStatus).catch(() => undefined);
  useEffect(() => {
    api.libraries().then((libs) => setComicLibs(libs.filter((l) => l.media_type === "comic"))).catch(() => undefined);
    api.sourceSettings().then((c) => setMangaLib((c.manga_library_id as number | null) ?? null)).catch(() => undefined);
  }, [status?.running]);
  async function loadAll(refresh = false) {
    try {
      const [r, e] = await Promise.all([api.extRepos(), api.extensions(refresh)]);
      setRepos(r);
      setExts(e);
    } catch (err) {
      setError(msg(err, "Couldn't reach the extension engine"));
    }
  }
  useEffect(() => {
    void loadStatus();
  }, []);
  useEffect(() => {
    if (status?.running) void loadAll();
  }, [status?.running]);

  async function run(label: string, fn: () => Promise<unknown>) {
    setBusy(label);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(msg(err, "That didn't work"));
    } finally {
      setBusy(null);
    }
  }

  if (!status) return null;
  const langs = Array.from(new Set(exts.map((e) => e.lang))).sort();
  const shown = exts
    .filter((e) => !lang || e.lang === lang || e.lang === "all" || e.isInstalled)
    .filter((e) => !filter || e.name.toLowerCase().includes(filter.toLowerCase()))
    .sort((a, b) => Number(b.isInstalled) - Number(a.isInstalled) || a.name.localeCompare(b.name));

  return (
    <PanelFold id="manga-extensions" title="Manga extensions" meta={exts.length ? `${exts.filter((e) => e.isInstalled).length} installed` : undefined}>
      <p className="muted">
        Add Mihon / Tachiyomi extension repositories (like Suwayomi) to search and download from many more
        manga, manhwa and comic sites. Trove runs the extensions itself; nothing else to install.
      </p>
      {!status.installed && (
        <div className="error">This Trove image was built without the extension engine.</div>
      )}
      {status.installed && (
        <label className="row">
          <input
            type="checkbox"
            checked={status.enabled}
            disabled={busy !== null}
            onChange={(e) =>
              run("enable", async () => {
                await api.extEnable(e.target.checked);
                await loadStatus();
              })
            }
          />
          <strong>Enable manga extensions</strong>
          {busy === "enable" && <span className="muted small">Starting the engine (first start takes up to a minute)…</span>}
          {status.running && <span className="ok small">● running</span>}
        </label>
      )}
      {status.installed && (
        <label className="row small" style={{ marginTop: 6 }}>
          Series go into:
          <select
            value={comicLibs.some((l) => l.id === mangaLib) ? String(mangaLib) : ""}
            onChange={(e) =>
              run("lib", async () => {
                const id = e.target.value ? Number(e.target.value) : null;
                await api.saveSourceSettings({ manga_library_id: id });
                setMangaLib(id);
                await loadStatus();
              })
            }
          >
            <option value="">{comicLibs.length ? "Automatic" : "Automatic (creates /library/manga)"}</option>
            {comicLibs.map((l) => (
              <option key={l.id} value={l.id}>{l.name} ({l.path})</option>
            ))}
          </select>
        </label>
      )}
      {error && <div className="error">{error}</div>}
      {status.error && !status.running && status.enabled && <div className="error">{status.error}</div>}

      {status.running && (
        <>
          <h4>Repositories</h4>
          {repos.length === 0 && <p className="muted small">No repositories yet.</p>}
          {repos.map((r) => (
            <div key={r.indexUrl} className="row small" style={{ marginBottom: 6 }}>
              <strong>{r.name || "Repository"}</strong>
              <code>{r.indexUrl}</code>
              <button className="danger" onClick={() => run("repo", async () => { await api.extRemoveRepo(r.indexUrl); await loadAll(); })}>
                Remove
              </button>
            </div>
          ))}
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              void run("repo", async () => {
                await api.extAddRepo(repoUrl);
                setRepoUrl("");
                await loadAll(true);
              });
            }}
          >
            <input
              value={repoUrl}
              onChange={(e) => setRepoUrl(e.target.value)}
              placeholder="Repository URL (index.pb or index.min.json)"
              style={{ flex: 1, minWidth: 280 }}
              required
            />
            <button className="primary" disabled={busy !== null}>{busy === "repo" ? "Adding…" : "Add repository"}</button>
            {repos.length === 0 && (
              <button type="button" onClick={() => setRepoUrl(status.suggested_repo)}>
                Use Keiyoushi
              </button>
            )}
          </form>

          <h4>Extensions</h4>
          <div className="row">
            <input placeholder="Filter…" value={filter} onChange={(e) => setFilter(e.target.value)} />
            <select value={lang} onChange={(e) => setLang(e.target.value)}>
              <option value="">All languages</option>
              {langs.map((l) => (
                <option key={l} value={l}>{l}</option>
              ))}
            </select>
            <button onClick={() => run("refresh", () => loadAll(true))} disabled={busy !== null}>
              {busy === "refresh" ? "Refreshing…" : "Refresh list"}
            </button>
            <span className="muted small">{exts.filter((e) => e.isInstalled).length} installed · {exts.length} available</span>
          </div>
          <div className="ext-list">
            {shown.slice(0, 300).map((e) => (
              <div key={e.pkgName} className="ext-row">
                <img src={extIcon(e.pkgName)} alt="" loading="lazy" onError={(ev) => ((ev.target as HTMLImageElement).style.visibility = "hidden")} />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className="title">
                    {e.name}{" "}
                    {e.contentWarning && e.contentWarning !== "SAFE" && <span className="badge failed">18+</span>}
                  </div>
                  <div className="muted small">{e.lang} · v{e.versionName}{e.isObsolete ? " · obsolete" : ""}</div>
                </div>
                {e.isInstalled ? (
                  <>
                    {e.hasUpdate && (
                      <button className="primary" disabled={busy !== null} onClick={() => run(e.pkgName, async () => { await api.extChange(e.pkgName, "update"); await loadAll(); })}>
                        Update
                      </button>
                    )}
                    <button className="danger" disabled={busy !== null} onClick={() => run(e.pkgName, async () => { await api.extChange(e.pkgName, "uninstall"); await loadAll(); })}>
                      {busy === e.pkgName ? "…" : "Uninstall"}
                    </button>
                  </>
                ) : (
                  <button disabled={busy !== null} onClick={() => run(e.pkgName, async () => { await api.extChange(e.pkgName, "install"); await loadAll(); })}>
                    {busy === e.pkgName ? "Installing…" : "Install"}
                  </button>
                )}
              </div>
            ))}
            {shown.length > 300 && <p className="muted small">Showing 300 of {shown.length}; filter to narrow down.</p>}
          </div>
        </>
      )}
    </PanelFold>
  );
}

// -- 0.4.0: email, device address, backups ---------------------------------------------

export function EmailPanel() {
  const [cfg, setCfg] = useState<Record<string, string | number | boolean | null> | null>(null);
  const [password, setPassword] = useState("");
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    api.sourceSettings().then(setCfg).catch(() => undefined);
  }, []);
  if (!cfg) return null;
  const set = (k: string) => (e: { target: { value: string } }) => setCfg((c) => ({ ...c, [k]: e.target.value }));
  async function save(e: FormEvent) {
    e.preventDefault();
    const body = { smtp_host: cfg!.smtp_host, smtp_port: cfg!.smtp_port, smtp_security: cfg!.smtp_security,
      smtp_user: cfg!.smtp_user, smtp_from: cfg!.smtp_from, ...(password ? { smtp_password: password } : {}) };
    setCfg(await api.saveSourceSettings(body));
    setPassword("");
    const t = await api.emailTest();
    setNote(t.ok ? `Saved. ${t.detail}` : `Saved, but: ${t.detail}`);
  }
  return (
    <PanelFold id="email-send-to-device" title="Email (Send to device)" as="form" onSubmit={save}>
      <p className="muted small">
        Lets everyone email books to their Kindle, Kobo or any e-reader address from a book's page. For Kindle,
        add the "From" address below to Amazon's <em>Approved Personal Document E-mail List</em>.
      </p>
      <div className="edit-grid">
        <label>SMTP server<input value={String(cfg.smtp_host ?? "")} onChange={set("smtp_host")} placeholder="smtp.gmail.com" /></label>
        <label>Port<input value={String(cfg.smtp_port ?? "")} onChange={set("smtp_port")} placeholder="587" inputMode="numeric" /></label>
        <label>
          Security
          <select value={String(cfg.smtp_security ?? "starttls")} onChange={set("smtp_security")}>
            <option value="starttls">STARTTLS (587)</option>
            <option value="ssl">SSL/TLS (465)</option>
            <option value="none">None</option>
          </select>
        </label>
        <label>From address<input value={String(cfg.smtp_from ?? "")} onChange={set("smtp_from")} placeholder="you@gmail.com" /></label>
        <label>Username<input value={String(cfg.smtp_user ?? "")} onChange={set("smtp_user")} /></label>
        <label>
          Password / app password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder={cfg.smtp_password ? "•••••• (stored)" : ""} />
        </label>
      </div>
      <div className="row" style={{ marginTop: 12 }}>
        <button className="primary">Save and test</button>
      </div>
      {note && <div className="notice">{note}</div>}
    </PanelFold>
  );
}

export function DeviceEmailPanel() {
  const [email, setEmail] = useState("");
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    api.preferences().then((p) => setEmail(String(p.ereader_email ?? ""))).catch(() => undefined);
  }, []);
  return (
    <PanelFold id="send-to-device" title="Send to device">
      <p className="muted small">Your Kindle / Kobo / e-reader email address. “Send to device” on a book emails it here.</p>
      <form
        className="row"
        onSubmit={async (e) => {
          e.preventDefault();
          const prefs = await api.preferences().catch(() => ({}));
          await api.savePreferences({ ...prefs, ereader_email: email.trim() });
          setNote("Saved.");
        }}
      >
        <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name_123@kindle.com" style={{ minWidth: 280 }} />
        <button className="primary">Save</button>
      </form>
      {note && <div className="notice">{note}</div>}
    </PanelFold>
  );
}

export function BackupsPanel() {
  const [list, setList] = useState<{ name: string; size: number; created: string }[]>([]);
  const [cfg, setCfg] = useState<Record<string, string | number | boolean | null> | null>(null);
  const [note, setNote] = useState<string | null>(null);
  // The schedule is edited here and sent with Save.
  const [draft, setDraft] = useState<{ enabled: boolean; every: number; keep: number; copy: string } | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const load = () => api.backups().then(setList).catch(() => undefined);
  const fromCfg = (c: Record<string, string | number | boolean | null>) => ({
    enabled: Boolean(c.backup_enabled), every: Number(c.backup_every_hours ?? 24), keep: Number(c.backup_keep ?? 7),
    copy: String(c.backup_copy_to ?? ""),
  });
  useEffect(() => {
    void load();
    api.sourceSettings().then((c) => { setCfg(c); setDraft(fromCfg(c)); }).catch(() => undefined);
  }, []);
  const dirty = cfg && draft ? JSON.stringify(fromCfg(cfg)) !== JSON.stringify({ ...draft, copy: draft.copy.trim() }) : false;
  const saveSchedule = async () => {
    if (!draft) return;
    try {
      const c = await api.saveSourceSettings({ backup_enabled: draft.enabled, backup_every_hours: draft.every,
        backup_keep: draft.keep, backup_copy_to: draft.copy.trim() });
      setCfg(c);
      setDraft(fromCfg(c));
      setSaved("Saved.");
    } catch (err) {
      setSaved(msg(err, "Couldn't save"));
    }
  };
  const edit = (d: Partial<NonNullable<typeof draft>>) => { if (draft) { setDraft({ ...draft, ...d }); setSaved(null); } };
  return (
    <PanelFold id="backups" title="Backups">
      <p className="muted small">
        A backup holds the database (libraries, progress, shelves, ratings, settings) and its encryption key. Your
        media files aren't included. Backups are kept in the data volume under <code>backups/</code>.
      </p>
      {draft && (
        <div className="row small" style={{ marginBottom: 12 }}>
          <label className="row">
            <input type="checkbox" checked={draft.enabled} onChange={(e) => edit({ enabled: e.target.checked })} />
            Automatic backups every
          </label>
          <select value={String(draft.every)} onChange={(e) => edit({ every: Number(e.target.value) })}>
            <option value="6">6 hours</option>
            <option value="12">12 hours</option>
            <option value="24">day</option>
            <option value="168">week</option>
          </select>
          keep
          <select value={String(draft.keep)} onChange={(e) => edit({ keep: Number(e.target.value) })}>
            {[3, 7, 14, 30].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </div>
      )}
      {draft && (
        <label className="stack" style={{ gap: 4, marginBottom: 12 }}>
          <span className="small">Also copy each automatic backup to (optional)</span>
          <input value={draft.copy} placeholder="/backups" onChange={(e) => edit({ copy: e.target.value })} />
          <span className="muted small">
            A folder inside the container on a different disk, so losing the data volume doesn't lose the backups too.
            Mount it in your compose file, for example <code>- /mnt/nas/trove-backups:/backups</code>, then enter{" "}
            <code>/backups</code>.
          </span>
        </label>
      )}
      {draft && (
        <div className="row small" style={{ marginBottom: 12 }}>
          <button type="button" className="primary" disabled={!dirty} onClick={() => void saveSchedule()}>Save</button>
          {dirty ? <span className="muted">Unsaved changes</span> : saved && <span className="muted">{saved}</span>}
        </div>
      )}
      <button
        onClick={async () => {
          try {
            const b = await api.createBackup();
            setNote(`Created ${b.name}`);
            void load();
          } catch (err) {
            setNote(msg(err, "Backup failed"));
          }
        }}
      >
        Back up now
      </button>
      {note && <div className="notice">{note}</div>}
      <table className="table" style={{ marginTop: 12 }}>
        <tbody>
          {list.map((b) => (
            <tr key={b.name}>
              <td><code>{b.name}</code></td>
              <td className="muted small">{new Date(b.created).toLocaleString()}</td>
              <td className="muted small">{(b.size / 1048576).toFixed(1)} MB</td>
              <td className="row" style={{ gap: 4, justifyContent: "flex-end" }}>
                <a href={backupUrl(b.name)} download><button>Download</button></a>
                <button className="danger" onClick={() => api.deleteBackup(b.name).then(load)}>Delete</button>
              </td>
            </tr>
          ))}
          {list.length === 0 && <tr><td className="muted">No backups yet.</td></tr>}
        </tbody>
      </table>
    </PanelFold>
  );
}

// -- Duplicates ------------------------------------------------------------------

const size = (n: number) => (n > 1 << 20 ? `${(n / (1 << 20)).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`);

export function DuplicatesPanel() {
  const [groups, setGroups] = useState<DuplicateGroup[] | null>(null);
  const [keep, setKeep] = useState<Record<number, number>>({});
  const [note, setNote] = useState<string | null>(null);
  const load = () => api.duplicates().then(setGroups).catch((e) => setNote(msg(e, "Couldn't look for duplicates")));
  useEffect(() => {
    void load();
  }, []);

  async function merge(gi: number, g: DuplicateGroup) {
    const keepId = keep[gi] ?? g.items[0].id;
    const remove = g.items.map((i) => i.id).filter((i) => i !== keepId);
    if (!confirm(`Merge ${remove.length} item(s) into #${keepId}? Their files become extra formats of the kept item; nothing is deleted from disk.`)) return;
    const r = await api.mergeDuplicates(keepId, remove);
    setNote(`Merged: ${r.files_moved} file(s) moved.`);
    void load();
  }

  return (
    <PanelFold id="duplicates" title="Duplicates">
      <p className="muted small">Books and audiobooks that look like the same work (same ISBN, or same title and author). Merging keeps one entry and folds the other files into it as extra formats, like Calibre.</p>
      {note && <div className="notice">{note}</div>}
      {groups === null && <div className="muted">Looking…</div>}
      {groups?.length === 0 && <div className="muted">No duplicates found.</div>}
      {groups?.map((g, gi) => (
        <div key={gi} className="dup-group">
          <div className="muted small">{g.reason}</div>
          {g.items.map((i) => (
            <label key={i.id} className="row small" style={{ gap: 8 }}>
              <input type="radio" name={`keep-${gi}`} checked={(keep[gi] ?? g.items[0].id) === i.id} onChange={() => setKeep((k) => ({ ...k, [gi]: i.id }))} />
              <Link to={`/item/${i.id}`}>{i.title}</Link>
              <span className="muted">{i.authors.join(", ")} · {i.media_type} · {i.formats.join("/") || "no files"} · {size(i.size)}</span>
            </label>
          ))}
          <button style={{ marginTop: 6 }} onClick={() => void merge(gi, g)}>Merge into selected</button>
        </div>
      ))}
    </PanelFold>
  );
}

// -- Notifications -----------------------------------------------------------------

const NOTIFY_EVENTS: [string, string][] = [
  ["notify_requests", "A request is ready (or failed)"],
  ["notify_new_chapters", "New manga/comic chapters downloaded"],
  ["notify_new_episodes", "New podcast episodes"],
  ["notify_imports", "Bookdrop imports finished"],
];

export function NotificationsPanel() {
  const [cfg, setCfg] = useState<Record<string, string | number | boolean | null> | null>(null);
  const [urls, setUrls] = useState("");
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    api.sourceSettings().then(setCfg).catch(() => undefined);
  }, []);
  if (!cfg) return null;

  async function save(e: FormEvent) {
    e.preventDefault();
    const body: Record<string, string | number | boolean> = Object.fromEntries(NOTIFY_EVENTS.map(([k]) => [k, Boolean(cfg![k])]));
    if (urls.trim()) body.notify_urls = urls;
    setCfg(await api.saveSourceSettings(body));
    setUrls("");
    const t = await api.notificationsTest();
    setNote(t.ok ? `Saved. Test sent: ${t.detail}` : `Saved, but: ${t.detail}`);
  }
  return (
    <PanelFold id="notifications" title="Notifications" as="form" onSubmit={save}>
      <p className="muted small">
        One URL per line. Discord webhook URLs post an embed, <code>https://ntfy.sh/your-topic</code> (or your own ntfy server,
        <code>?token=</code> for auth) sends a push, any other URL gets a JSON POST <code>{"{event, title, message, url}"}</code>.
      </p>
      <textarea
        rows={3}
        value={urls}
        onChange={(e) => setUrls(e.target.value)}
        placeholder={cfg.notify_urls ? "•••••• (stored — type here to replace)" : "https://discord.com/api/webhooks/…\nhttps://ntfy.sh/my-trove"}
        style={{ width: "100%" }}
      />
      <div className="stack" style={{ gap: 6, margin: "10px 0" }}>
        {NOTIFY_EVENTS.map(([k, label]) => (
          <label key={k} className="row small">
            <input type="checkbox" checked={Boolean(cfg[k])} onChange={(e) => setCfg((c) => ({ ...c, [k]: e.target.checked }))} />
            {label}
          </label>
        ))}
      </div>
      <div className="row">
        <button className="primary">Save &amp; send test</button>
        {cfg.notify_urls && (
          <button type="button" onClick={async () => { setCfg(await api.saveSourceSettings({ notify_urls: false })); setNote("Notification URLs removed."); }}>
            Remove URLs
          </button>
        )}
      </div>
      {note && <div className="notice">{note}</div>}
    </PanelFold>
  );
}

// -- Library health ----------------------------------------------------------------

export function LibraryHealthPanel() {
  const [h, setH] = useState<Awaited<ReturnType<typeof api.libraryHealth>> | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const load = () => api.libraryHealth().then(setH).catch((e) => setNote(msg(e, "Couldn't check")));
  useEffect(() => {
    void load();
  }, []);
  if (!h) return <PanelFold id="library-health" title="Library health" meta="checking…"><div className="muted">Checking…</div></PanelFold>;

  const Section = ({ title, rows, action }: { title: string; rows: { key: string; node: JSX.Element }[]; action?: JSX.Element }) => (
    <details>
      <summary className="row" style={{ cursor: "pointer" }}>
        <strong style={{ flex: 1 }}>{title}</strong>
        <span className={`badge${rows.length ? " processing" : ""}`}>{rows.length}{rows.length === 200 ? "+" : ""}</span>
      </summary>
      {rows.length > 0 && <div className="health-list small">{rows.map((r) => <div key={r.key}>{r.node}</div>)}</div>}
      {rows.length > 0 && action}
    </details>
  );

  return (
    <PanelFold id="library-health" title="Library health" actions={<button type="button" onClick={() => void load()}>Re-check</button>}>
      <div className="stack" style={{ gap: 10 }}>
      <Section
        title="Missing files"
        rows={h.missing_files.map((m) => ({ key: m.path, node: <><Link to={`/item/${m.item_id}`}>{m.title}</Link> <span className="muted">{m.path}</span></> }))}
        action={<button onClick={async () => { const r = await api.cleanLibrary({ missing_files: true }); setNote(`Forgot ${r.missing_files} missing file(s).`); void load(); }}>Forget missing files</button>}
      />
      <Section
        title="Books & audiobooks without a cover"
        rows={h.no_cover.map((m) => ({ key: String(m.item_id), node: <Link to={`/item/${m.item_id}`}>{m.title}</Link> }))}
        action={<button onClick={async () => { await api.findMissingCovers(); setNote("Looking for covers in the background; follow it in Activity (top bar)."); }}>Find missing covers</button>}
      />
      <Section title="Books & audiobooks without metadata" rows={h.no_metadata.map((m) => ({ key: String(m.item_id), node: <Link to={`/item/${m.item_id}`}>{m.title}</Link> }))} />
      <Section
        title="Empty series"
        rows={h.empty_series.map((m) => ({ key: String(m.series_id), node: <span>{m.name}</span> }))}
        action={<button onClick={async () => { const r = await api.cleanLibrary({ empty_series: true }); setNote(`Removed ${r.empty_series} empty series.`); void load(); }}>Remove empty series</button>}
      />
      <Section
        title="Series with missing volumes or chapters"
        rows={(h.series_gaps ?? []).map((m) => ({ key: String(m.series_id), node: <><Link to={`/series/${m.series_id}`}>{m.name}</Link>{" "}<span className="muted">{[m.volumes.length ? `Vol. ${m.volumes.join(", ")}` : "", m.chapters.length ? `Ch. ${m.chapters.join(", ")}` : ""].filter(Boolean).join(" · ")}</span></> }))}
      />
      <Section title="Requests stuck downloading for 2+ days" rows={h.stuck_requests.map((m) => ({ key: String(m.id), node: <Link to="/requests">{m.title}</Link> }))} />
      {note && <div className="notice">{note}</div>}
    </div></PanelFold>
  );
}

// -- release source priority (Shelfmark style) ---------------------------------------

const SOURCE_INFO: Record<string, { name: string; desc: string }> = {
  annas_fast: { name: "Anna's Archive fast downloads", desc: "Member API (needs your key); used for ebook files found by MD5" },
  libgen: { name: "Library Genesis", desc: "Ebook search + direct download from your mirrors" },
  prowlarr: { name: "Prowlarr", desc: "Your indexers → qBittorrent / SABnzbd (ebooks and audiobooks)" },
  audiobookbay: { name: "AudiobookBay", desc: "Audiobook releases → qBittorrent" },
  gutenberg: { name: "Project Gutenberg", desc: "Free ebooks out of copyright, nothing to set up" },
};

function SourceOrder({ values, set }: {
  values: Record<string, string | number | boolean | null>;
  set: (key: string, value: string | number | boolean | null) => void;
}) {
  const all = Object.keys(SOURCE_INFO);
  const listed = String(values.source_order ?? "").split(",").map((x) => x.trim()).filter((x) => all.includes(x));
  const order = [...new Set([...listed, ...all])];
  const off = new Set(String(values.source_disabled ?? "").split(",").map((x) => x.trim()).filter(Boolean));
  const move = (i: number, d: number) => {
    const next = [...order];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    set("source_order", next.join(","));
  };
  const toggle = (id: string) => {
    const next = new Set(off);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    set("source_disabled", [...next].join(","));
  };
  return (
    <FoldCard id="sources.order" title="Download sources">
      <p className="muted small">Top is tried first: it decides which result is picked automatically and which mirror serves a file. Switch off any you don't want used. Remember to Save.</p>
      <div className="stack" style={{ gap: 6 }}>
        {order.map((id, i) => (
          <div key={id} className="source-row">
            <div className="stack" style={{ gap: 0 }}>
              <button type="button" className="icon ghost" disabled={i === 0} onClick={() => move(i, -1)} title="Higher priority"><ChevronUp size={16} /></button>
              <button type="button" className="icon ghost" disabled={i === order.length - 1} onClick={() => move(i, 1)} title="Lower priority"><ChevronDown size={16} /></button>
            </div>
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 600 }}>{SOURCE_INFO[id].name}</div>
              <div className="muted small">{SOURCE_INFO[id].desc}</div>
            </div>
            <label className="switch" title={off.has(id) ? "Off" : "On"}>
              <input type="checkbox" checked={!off.has(id)} onChange={() => toggle(id)} />
              <span />
            </label>
          </div>
        ))}
      </div>
    </FoldCard>
  );
}


const WEIGHT_NAMES: Record<number, string> = {
  100: "Thin", 200: "Extra light", 300: "Light", 400: "Regular", 500: "Medium",
  600: "Semibold", 700: "Bold", 800: "Extra bold", 900: "Black",
};

/** Admin: font files on the server that everyone can pick in the EPUB reader. */
export function ReaderFontsPanel() {
  const [fonts, setFonts] = useState<ReaderFont[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [names, setNames] = useState<Record<string, string>>({});
  const load = () => api.fonts().then(setFonts).catch(() => undefined);
  useEffect(() => { void load(); }, []);
  // Show each family in its own font here too.
  useEffect(() => {
    const el = document.getElementById("trove-reader-fonts") ?? Object.assign(document.createElement("style"), { id: "trove-reader-fonts" });
    el.textContent = fontFaceCss(fonts);
    document.head.appendChild(el);
  }, [fonts]);
  const families = [...new Set(fonts.map((f) => f.family))];
  const upload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setBusy(true);
    setNote(null);
    try {
      const added = await api.addFonts([...files]);
      setNote(`Added ${added.length} font file${added.length === 1 ? "" : "s"}: ${[...new Set(added.map((f) => f.family))].join(", ")}.`);
      await load();
    } catch (err) {
      setNote(msg(err, "Couldn't add those fonts"));
    } finally {
      setBusy(false);
    }
  };
  const rename = async (family: string) => {
    const to = (names[family] ?? "").trim();
    if (!to || to === family) return;
    try {
      for (const f of fonts.filter((x) => x.family === family)) await api.editFont(f.id, { family: to });
      setNames({ ...names, [family]: "" });
      await load();
    } catch (err) {
      setNote(msg(err, "Couldn't rename"));
    }
  };
  return (
    <PanelFold id="reader-fonts" title="Reader fonts"
      meta={fonts.length ? `${families.length} famil${families.length === 1 ? "y" : "ies"}` : "None added"}>
      <p className="muted small">
        Fonts added here show up for everyone in the EPUB reader under Text and theme. Add TTF, OTF, WOFF or WOFF2
        files. Add each style of a family (Regular, Bold, Italic, Bold Italic) so bold and italic text look right. The
        family, weight and style come from the file name, like <code>Literata-BoldItalic.ttf</code>.
      </p>
      <label className="row" style={{ marginBottom: 12 }}>
        <input type="file" multiple accept=".ttf,.otf,.woff,.woff2,font/*" disabled={busy}
          onChange={(e) => { void upload(e.target.files); e.target.value = ""; }} />
        {busy && <span className="muted small">Uploading…</span>}
      </label>
      {note && <p className="small">{note}</p>}
      {families.length === 0 && <p className="muted small">No fonts yet. The reader offers Publisher, Serif, Sans and Readable.</p>}
      {families.map((family) => {
        const files = fonts.filter((f) => f.family === family);
        return (
          <div key={family} className="card" style={{ padding: 12, marginBottom: 10 }}>
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
              <strong style={{ fontFamily: JSON.stringify(family), fontSize: 20 }}>{family}</strong>
              <span className="row small" style={{ gap: 6 }}>
                <input placeholder="Rename family" value={names[family] ?? ""} style={{ width: 160 }}
                  onChange={(e) => setNames({ ...names, [family]: e.target.value })} />
                <button disabled={!(names[family] ?? "").trim() || names[family].trim() === family}
                  onClick={() => void rename(family)}>Save</button>
              </span>
            </div>
            <p style={{ fontFamily: JSON.stringify(family), margin: "8px 0" }}>
              The quick brown fox jumps over the lazy dog. <b>Bold</b> <i>Italic</i>
            </p>
            <ul className="small" style={{ listStyle: "none", padding: 0, margin: 0 }}>
              {files.map((f) => (
                <li key={f.id} className="row" style={{ justifyContent: "space-between", gap: 8, padding: "4px 0" }}>
                  <span style={{ fontFamily: JSON.stringify(family), fontWeight: f.weight, fontStyle: f.style }}>
                    {WEIGHT_NAMES[f.weight] ?? f.weight}{f.style === "italic" ? " Italic" : ""}
                  </span>
                  <span className="row" style={{ gap: 6 }}>
                    <select value={f.weight} onChange={(e) => void api.editFont(f.id, { weight: Number(e.target.value) }).then(load)}>
                      {Object.entries(WEIGHT_NAMES).map(([w, n]) => <option key={w} value={w}>{n}</option>)}
                    </select>
                    <select value={f.style} onChange={(e) => void api.editFont(f.id, { style: e.target.value as "normal" | "italic" }).then(load)}>
                      <option value="normal">Upright</option>
                      <option value="italic">Italic</option>
                    </select>
                    <span className="muted">{Math.round(f.size / 1024)} KB</span>
                    <button className="ghost" onClick={() => {
                      if (confirm(`Remove ${family} ${WEIGHT_NAMES[f.weight] ?? f.weight}${f.style === "italic" ? " Italic" : ""}?`)) {
                        void api.deleteFont(f.id).then(load);
                      }
                    }}>Remove</button>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </PanelFold>
  );
}
