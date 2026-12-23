import { ChevronRight, DownloadCloud, FolderOpen, HardDrive, Music, Search, Tablet, UserCog, Users } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

import { OPEN_PANEL, PanelFold } from "../components/Fold";
import FolderPicker from "../components/FolderPicker";
import SavedToast from "../components/SavedToast";
import { ApiError, api, localTime, type Library, type MediaType, type Provider, type User } from "../lib/api";
import {
  AccountPanel,
  BackupsPanel,
  ReaderFontsPanel,
  DuplicatesPanel,
  LibraryHealthPanel,
  NotificationsPanel,
  DeviceEmailPanel,
  EmailPanel,
  ExtensionsPanel,
  KoreaderOverviewPanel,
  KoreaderPanel,
  ServicesPanel,
  ChapterOrderPanel,
  SourcesPanel,
  UsersPanel,
} from "./SettingsExtra";
import Oops from "../components/Oops";
import SsoPanel from "./SsoPanel";
import { MusicServicesPanel } from "./MusicConnect";
import PersonalLibrariesPanel from "./PersonalLibrariesPanel";


type Tab = "libraries" | "sources" | "services" | "users" | "devices" | "account" | "system";

/** The settings tabs in groups, so the list reads as Reading / Library / Admin. */
const GROUPS: { label: string; tabs: Tab[] }[] = [
  { label: "You", tabs: ["account", "devices"] },
  { label: "Library", tabs: ["libraries", "sources", "services"] },
  { label: "Admin", tabs: ["users", "system"] },
];

/** What Settings search finds: a tab, the panel to open, and words people type. */
const SETTINGS_INDEX: { tab: Tab; panel?: string; title: string; words: string }[] = [
  { tab: "account", title: "Account & password", words: "account password name email theme profile" },
  { tab: "account", title: "Tracking (Hardcover, StoryGraph, AniList)", words: "tracking hardcover storygraph anilist mangaupdates goodreads tracker" },
  { tab: "account", title: "API keys", words: "api key keys token opds" },
  { tab: "account", panel: "integrations", title: "Metadata sources & Readwise", words: "metadata google books key amazon goodreads readwise integrations provider" },
  { tab: "devices", panel: "koreader-status", title: "KOReader status", words: "koreader kobo plugin device sync status" },
  { tab: "devices", panel: "koreader", title: "KOReader: folders and plugin settings", words: "koreader folders where saves standalone series manhwa audiobooks plugin" },
  { tab: "devices", panel: "send-to-device", title: "Send to device (email)", words: "send kindle email device" },
  { tab: "devices", panel: "kobo-devices", title: "Kobo devices (store sync)", words: "kobo store sync nickel device" },
  { tab: "libraries", panel: "libraries", title: "Libraries", words: "library libraries folder scan bookdrop add rename emoji" },
  { tab: "libraries", panel: "personal-libraries", title: "Personal libraries & Google Drive", words: "personal private own user libraries google drive client storage limit" },
  { tab: "sources", panel: "sources", title: "Sources & publisher sign-ins", words: "sources cookie lezhin tappytoon manta mangadex sign-in download folder" },
  { tab: "sources", panel: "official-chapter-order", title: "Official chapter order", words: "chapter order official side stories bonus" },
  { tab: "sources", panel: "manga-extensions", title: "Manga extensions", words: "extensions suwayomi manga source repo" },
  { tab: "services", panel: "music-services", title: "Music services", words: "music lidarr services" },
  { tab: "services", panel: "music-accounts", title: "Last.fm & Spotify", words: "music lastfm last.fm scrobble spotify playlists" },
  { tab: "users", panel: "single-sign-on", title: "Single sign-on (SSO)", words: "sso single sign-on oidc openid authentik authelia pocket id latchkey keycloak proxy login" },
  { tab: "users", panel: "users", title: "Users & access", words: "users access invite link sign up magic password admin libraries permissions" },
  { tab: "system", panel: "move-in-from-another-app", title: "Import from another app", words: "import calibre audiobookshelf kavita bookorbit move" },
  { tab: "system", panel: "email-send-to-device", title: "Email server (SMTP)", words: "email smtp mail server" },
  { tab: "system", panel: "notifications", title: "Notifications", words: "notifications discord ntfy webhook alerts" },
  { tab: "system", panel: "reader-fonts", title: "Reader fonts", words: "font fonts upload reader typeface" },
  { tab: "system", panel: "backups", title: "Backups", words: "backup backups restore database" },
  { tab: "system", panel: "library-health", title: "Library health", words: "health missing files broken covers" },
  { tab: "system", panel: "duplicates", title: "Duplicates", words: "duplicates duplicate merge" },
];

export default function SettingsPage({
  user,
  onLibrariesChanged,
}: {
  user: User;
  onLibrariesChanged: () => void;
}) {
  const tabs: { id: Tab; label: string; icon: typeof FolderOpen; admin?: boolean }[] = [
    { id: "libraries", label: "Libraries", icon: FolderOpen, admin: true },
    { id: "sources", label: "Sources & downloads", icon: DownloadCloud, admin: true },
    { id: "services", label: "Music services", icon: Music, admin: true },
    { id: "users", label: "Users", icon: Users, admin: true },
    { id: "devices", label: "KOReader & Kobo", icon: Tablet },
    { id: "account", label: "Account & metadata", icon: UserCog },
    { id: "system", label: "Email, backups & tools", icon: HardDrive, admin: true },
  ];
  const visible = tabs.filter((t) => !t.admin || user.is_admin);
  const [query, setQuery] = useState("");
  const hits = query.trim().length < 2 ? [] : SETTINGS_INDEX.filter((e) => {
    if (!visible.some((v) => v.id === e.tab)) return false;
    const q = query.trim().toLowerCase();
    return e.title.toLowerCase().includes(q) || e.words.includes(q) || e.words.split(" ").some((w) => w.startsWith(q));
  }).slice(0, 8);
  function jump(e: (typeof SETTINGS_INDEX)[number]) {
    setTab(e.tab);
    setQuery("");
    if (e.panel) {
      try { localStorage.setItem(`trove.panel.${e.panel}`, "1"); } catch { /* not remembered */ }
      setTimeout(() => window.dispatchEvent(new CustomEvent(OPEN_PANEL, { detail: e.panel })), 60);
    }
  }
  const [tab, setTab] = useState<Tab>(() => {
    const want = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("tab") as Tab | null;
    return want && visible.some((v) => v.id === want) ? want : visible[0].id;
  });
  return (
    <>
      <div className="page-head settings-head">
        <h2>Settings</h2>
        <div className="settings-search">
          <Search size={16} />
          <input type="search" placeholder="Search settings: font, cookie, backup…" value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && hits[0]) jump(hits[0]); if (e.key === "Escape") setQuery(""); }} />
          {hits.length > 0 && (
            <ul className="settings-hits">
              {hits.map((h) => (
                <li key={h.tab + h.title}>
                  <button type="button" onMouseDown={(ev) => ev.preventDefault()} onClick={() => jump(h)}>
                    <b>{h.title}</b><span className="muted small">{visible.find((v) => v.id === h.tab)?.label}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {query.trim().length >= 2 && hits.length === 0 && <div className="settings-hits muted small" style={{ padding: 10 }}>Nothing matches.</div>}
        </div>
      </div>
      <div className="settings">
        <nav className="settings-nav">
          {GROUPS.map((g) => {
            const mine = visible.filter((t) => g.tabs.includes(t.id));
            if (!mine.length) return null;
            return (
              <div key={g.label} className="settings-group">
                <span className="settings-group-label">{g.label}</span>
                {mine.map((t) => (
                  <button key={t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>
                    <t.icon size={17} /> {t.label}
                  </button>
                ))}
              </div>
            );
          })}
        </nav>
        <div className="settings-body">
          <Oops at={tab}>
          {tab === "libraries" && (
            <>
              <QuickSetup onChanged={onLibrariesChanged} />
              <Libraries onChanged={onLibrariesChanged} />
              <PersonalLibrariesPanel onChanged={onLibrariesChanged} />
            </>
          )}
          {tab === "sources" && (
            <>
              <SourcesPanel />
              <ChapterOrderPanel />
              <ExtensionsPanel />
            </>
          )}
          {tab === "services" && <><MusicServicesPanel /><ServicesPanel /></>}
          {tab === "users" && (
            <>
              <UsersPanel me={user} />
              <SsoPanel />
            </>
          )}
          {tab === "devices" && (
            <>
              <KoreaderOverviewPanel />
              <DeviceEmailPanel />
              <KoreaderPanel />
              <KoboDevices />
            </>
          )}
          {tab === "system" && (
            <>
              <ImportPanel />
              <EmailPanel />
              <NotificationsPanel />
              <ReaderFontsPanel />
              <BackupsPanel />
              <LibraryHealthPanel />
              <DuplicatesPanel />
            </>
          )}
          {tab === "account" && (
            <>
              <AccountPanel />
              <Integrations isAdmin={user.is_admin} />
            </>
          )}
          </Oops>
        </div>
      </div>
      <SavedToast />
    </>
  );
}

function QuickSetup({ onChanged }: { onChanged: () => void }) {
  const [info, setInfo] = useState<Awaited<ReturnType<typeof api.quickSetupInfo>> | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () =>
    api
      .quickSetupInfo()
      .then((i) => {
        setInfo(i);
        setChosen(i.folders.map((f) => f.folder));
      })
      .catch(() => undefined);
  useEffect(() => {
    void load();
  }, []);
  if (!info) return null;
  const setUp = info.folders.some((f) => f.exists);
  return (
    <details className="panel quick-setup" open={!setUp}>
      <summary><h3 style={{ display: "inline" }}>Quick setup</h3>{setUp && <span className="muted small"> · folders already set up; open to add more</span>}</summary>
      {!info.root_exists ? (
        <p className="muted">
          No <code>/library</code> folder is mounted. Set <code>LIBRARY_PATH</code> (in Portainer's environment
          variables, or <code>.env</code>) and redeploy, or add folders one by one below.
        </p>
      ) : (
        <>
          <p className="muted">
            Creates these folders inside <code>{info.root}</code> (your <code>LIBRARY_PATH</code>), adds each as a
            library, and makes them where requests and podcasts download to. Folders that already exist are used
            as they are.
            {!info.writable && <strong className="error"> /library isn't writable: check PUID/PGID.</strong>}
          </p>
          <div className="row">
            {info.folders.map((f) => (
              <label key={f.folder} className="row small">
                <input
                  type="checkbox"
                  checked={chosen.includes(f.folder)}
                  onChange={(e) =>
                    setChosen((c) => (e.target.checked ? [...c, f.folder] : c.filter((x) => x !== f.folder)))
                  }
                />
                <code>{f.folder}/</code> {f.name}
                {f.exists && <span className="muted">(exists)</span>}
              </label>
            ))}
          </div>
          <button
            className="primary"
            style={{ marginTop: 12 }}
            disabled={busy || chosen.length === 0}
            onClick={async () => {
              setBusy(true);
              try {
                const r = await api.quickSetup(chosen);
                setNote(
                  [
                    r.created.length && `Added ${r.created.join(", ")}.`,
                    r.existing.length && `Already set up: ${r.existing.join(", ")}.`,
                    r.problems.length && `Problems: ${r.problems.join("; ")}`,
                  ]
                    .filter(Boolean)
                    .join(" "),
                );
                onChanged();
                await load();
              } catch (err) {
                setNote(err instanceof ApiError ? err.message : "Setup failed");
              } finally {
                setBusy(false);
              }
            }}
          >
            Set up libraries
          </button>
        </>
      )}
      {note && <div className="notice">{note}</div>}
    </details>
  );
}

const TYPE_LABEL: Record<MediaType, string> = {
  book: "Ebooks",
  audiobook: "Audiobooks",
  comic: "Comics / manga / manhwa",
  podcast: "Podcasts",
  music: "Music",
};

const DEFAULT_PATH: Record<MediaType, string> = {
  book: "/library/books",
  audiobook: "/library/audiobooks",
  comic: "/library/comics",
  podcast: "/library/podcasts",
  music: "/library/music",
};

const EMOJIS = ["📚", "📖", "📕", "📗", "📘", "📙", "📓", "📔", "🎧", "🎙️", "📻", "🦸", "💥", "🐉", "🗡️", "🧙", "🔮",
  "🚀", "👽", "🕵️", "🔪", "💘", "🌹", "🔥", "😂", "👻", "🧸", "🎨", "🌸", "🍵", "⭐", "🏴‍☠️", "🌙", "🧪", "🏛️", "🌍"];

/** The library's sidebar emoji: a grid of common picks, or type your own. */
function EmojiPicker({ value, onPick }: { value: string | null; onPick: (v: string | null) => void }) {
  const [open, setOpen] = useState(false);
  const [custom, setCustom] = useState("");
  return (
    <span className="emoji-pick">
      <button type="button" className="emoji-btn" title="Choose an emoji for the sidebar" onClick={() => setOpen((o) => !o)}>
        {value || "＋"}
      </button>
      {open && (
        <div className="emoji-pop" onMouseLeave={() => setOpen(false)}>
          <div className="emoji-grid">
            {EMOJIS.map((e) => (
              <button key={e} type="button" className={e === value ? "on" : ""} onClick={() => { onPick(e); setOpen(false); }}>{e}</button>
            ))}
          </div>
          <div className="row small" style={{ marginTop: 6 }}>
            <input value={custom} onChange={(e) => setCustom(e.target.value)} placeholder="Or paste any emoji" maxLength={16} style={{ flex: 1, minWidth: 0 }} />
            <button type="button" disabled={!custom.trim()} onClick={() => { onPick(custom.trim()); setOpen(false); }}>Use</button>
            {value && <button type="button" onClick={() => { onPick(null); setOpen(false); }}>Default icon</button>}
          </div>
        </div>
      )}
    </span>
  );
}

function Libraries({ onChanged }: { onChanged: () => void }) {
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [name, setName] = useState("");
  const [mediaType, setMediaType] = useState<MediaType>("book");
  const [path, setPath] = useState("/library/books");
  const [picking, setPicking] = useState<null | "new" | number>(null);
  const [sourcesFor, setSourcesFor] = useState<Library | null>(null);
  // Library names being edited (saved with the Save button beside the name).
  const [names, setNames] = useState<Record<number, string>>({});
  useEffect(() => {
    if (window.location.hash.includes("add=1")) {
      setTimeout(() => document.getElementById("add-library")?.scrollIntoView({ behavior: "smooth", block: "center" }), 300);
    }
  }, []);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // People's own libraries have a panel of their own below.
  const refresh = () => api.allLibraries().then((all) => setLibraries(all.filter((l) => !l.owner))).catch(() => undefined);
  useEffect(() => {
    void refresh();
  }, []);
  // While a scan runs, keep counts and the Scan/Cancel button current.
  const anyScanning = libraries.some((l) => l.scanning);
  useEffect(() => {
    if (!anyScanning) return;
    const t = setInterval(() => void refresh(), 3000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [anyScanning]);

  function fail(err: unknown, fallback: string) {
    setError(err instanceof ApiError ? err.message : fallback);
  }

  async function add(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createLibrary({ name: name || TYPE_LABEL[mediaType], path, media_type: mediaType });
      setName("");
      setNotice("Library added. The first scan is running.");
      await refresh();
      onChanged();
    } catch (err) {
      fail(err, "Could not add the library");
    } finally {
      setBusy(false);
    }
  }

  async function change(fn: () => Promise<unknown>, fallback: string) {
    setError(null);
    try {
      await fn();
      await refresh();
      onChanged();
    } catch (err) {
      fail(err, fallback);
    }
  }

  return (
    <PanelFold id="libraries" title="Libraries" meta={`${libraries.length} ${libraries.length === 1 ? "library" : "libraries"}`}>
      <p className="muted">
        Pick any folder the container can see: everything under <code>/library</code>, plus any optional extra
        mounts you added to the stack.
      </p>

      <h4 id="add-library">Add a library</h4>
      <div className="add-library-wrap">
      <form className="add-library" onSubmit={add}>
        <select
          value={mediaType}
          onChange={(e) => {
            const t = e.target.value as MediaType;
            setMediaType(t);
            setPath(DEFAULT_PATH[t]);
          }}
        >
          {(Object.keys(TYPE_LABEL) as MediaType[]).map((t) => (
            <option key={t} value={t}>{TYPE_LABEL[t]}</option>
          ))}
        </select>
        <input placeholder={`Name (e.g. ${TYPE_LABEL[mediaType]})`} value={name} onChange={(e) => setName(e.target.value)} />
        <input value={path} onChange={(e) => setPath(e.target.value)} required placeholder="Folder, e.g. /library/books" />
        <button type="button" onClick={() => setPicking("new")}>Browse…</button>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Adding…" : "Add and scan"}
        </button>
      </form>
      </div>
      {mediaType === "podcast" && (
        <p className="muted small">Podcast folders must be mounted read-write: Trove downloads episodes into them.</p>
      )}

      <div className="stack" style={{ marginBottom: 20 }}>
        {libraries.map((library) => (
          <div key={library.id} className="library-row">
            <EmojiPicker value={library.icon ?? null}
              onPick={(icon) => change(() => api.updateLibrary(library.id, { icon }), "Update failed")} />
            <input
              value={names[library.id] ?? library.name}
              onChange={(e) => setNames((n) => ({ ...n, [library.id]: e.target.value }))}
              onKeyDown={(e) => { if (e.key === "Enter") (e.currentTarget.nextElementSibling as HTMLButtonElement | null)?.click(); }}
              style={{ fontWeight: 600, width: 180 }}
            />
            {names[library.id] !== undefined && names[library.id].trim() !== library.name && names[library.id].trim() !== "" && (
              <button type="button" className="primary"
                onClick={() => change(async () => {
                  await api.updateLibrary(library.id, { name: names[library.id].trim() });
                  setNames((n) => { const x = { ...n }; delete x[library.id]; return x; });
                  setNotice(`Renamed to ${names[library.id].trim()}.`);
                }, "Rename failed")}>Save</button>
            )}
            <span className="badge">{TYPE_LABEL[library.media_type]}</span>
            <code>{library.path}</code>
            <span className="muted small">
              {library.item_count} {library.media_type === "music" ? "songs" : "items"} ·{" "}
              {library.last_scan_at ? `scanned ${localTime(library.last_scan_at)}` : "never scanned"}
            </span>
            <span style={{ flex: 1 }} />
            {library.media_type !== "podcast" && library.media_type !== "music" && (
              <label className="row small" title="Match new items with metadata providers after each scan">
                <input
                  type="checkbox"
                  checked={library.fetch_metadata}
                  onChange={(e) =>
                    change(() => api.updateLibrary(library.id, { fetch_metadata: e.target.checked }), "Update failed")
                  }
                />
                Auto metadata
              </label>
            )}
            <label className="row small">
              <input
                type="checkbox"
                checked={library.enabled}
                onChange={(e) => change(() => api.updateLibrary(library.id, { enabled: e.target.checked }), "Update failed")}
              />
              Enabled
            </label>
            {library.scanning ? (
              <button className="danger" onClick={() => change(() => api.cancelScan(library.id), "Couldn't cancel")}>
                Cancel scan
              </button>
            ) : (
              <button
                onClick={() =>
                  change(async () => {
                    await api.scanLibrary(library.id);
                    setNotice(`Scanning ${library.name}… progress is in Activity (top right).`);
                  }, "Scan failed")
                }
              >
                Scan
              </button>
            )}
            {library.media_type !== "podcast" && library.media_type !== "music" && (
              <button
                className={library.bookdrop_path ? "primary" : ""}
                title={library.bookdrop_path
                  ? `Bookdrop folder: ${library.bookdrop_path}. Files put there import into ${library.name}.`
                  : "Give this library a Bookdrop folder of its own"}
                onClick={() => {
                  const next = prompt(
                    `Bookdrop folder for ${library.name}. Files put there (or uploaded to it) import into this library. ` +
                      "Use a folder outside your libraries. Leave it empty to turn it off.",
                    library.bookdrop_path ?? `/library/bookdrop/${library.name}`,
                  );
                  if (next === null) return;
                  change(async () => {
                    await api.updateLibrary(library.id, { bookdrop_path: next.trim() });
                    setNotice(next.trim() ? `Files in ${next.trim()} now import into ${library.name}.` : `${library.name} no longer has its own Bookdrop folder.`);
                  }, "Couldn't set the Bookdrop folder");
                }}
              >
                Bookdrop{library.bookdrop_path ? " ✓" : ""}
              </button>
            )}
            {library.media_type !== "music" && <button title="Which metadata providers this library uses, in what order" onClick={() => setSourcesFor(library)}>
              Sources
            </button>}
            {library.media_type === "music" && <button
              title="Look for missing covers, years, genres and pictures of artists. Nothing that is already there is changed."
              onClick={() => api.refreshLibraryMetadata(library.id)
                .then(() => setNotice(`Looking for what's missing in ${library.name}. Activity shows how far it is.`))
                .catch((err) => fail(err, "Couldn't start looking"))}
            >
              Fill in missing metadata
            </button>}
            {library.media_type !== "music" && <button
              title="Re-match every unlocked item with the metadata providers"
              onClick={() =>
                api
                  .refreshLibraryMetadata(library.id)
                  .then(() => setNotice(`Refreshing metadata for ${library.name} in the background.`))
                  .catch((err) => fail(err, "Could not refresh metadata"))
              }
            >
              Refresh metadata
            </button>}
            <button
              className="danger"
              onClick={() =>
                confirm(`Remove “${library.name}” from Trove? Files on disk are not touched, but reading progress for its items is lost.`) &&
                change(() => api.deleteLibrary(library.id), "Delete failed")
              }
            >
              Remove
            </button>
          </div>
        ))}
        {libraries.length === 0 && <span className="muted">No libraries yet.</span>}
      </div>

      {picking !== null && (
        <FolderPicker
          initial={path || "/"}
          onClose={() => setPicking(null)}
          onPick={(picked) => {
            setPath(picked);
            if (!name) setName(picked.split("/").filter(Boolean).pop() ?? "");
            setPicking(null);
          }}
        />
      )}
      {error && <div className="error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}
      {sourcesFor && <SourcesDialog library={sourcesFor} onClose={() => setSourcesFor(null)} />}
    </PanelFold>
  );
}

/**
 * Integrations panel.
 *
 * Rendered from the provider registry the server exposes, so a provider added
 * on the backend shows up here with its own fields and help text without any
 * change to this file.
 */
function Integrations({ isAdmin }: { isAdmin: boolean }) {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [error, setError] = useState<string | null>(null);

  const refresh = () => api.providers().then(setProviders).catch(() => undefined);
  useEffect(() => {
    void refresh();
  }, []);

  return (
    <PanelFold id="integrations" title="Integrations">
      <p className="muted">
        Nothing is connected until you connect it. Trove makes no requests to these
        services — and scans never contact them at all — until a provider below is
        switched on.
      </p>
      {error && <div className="error">{error}</div>}
      <div className="stack">
        {providers.map((provider) => (
          <ProviderCard
            key={provider.name}
            provider={provider}
            isAdmin={isAdmin}
            onChanged={refresh}
            onError={setError}
          />
        ))}
        {providers.length === 0 && <span className="muted">Loading…</span>}
      </div>
    </PanelFold>
  );
}

function ProviderCard({
  provider,
  isAdmin,
  onChanged,
  onError,
}: {
  provider: Provider;
  isAdmin: boolean;
  onChanged: () => void;
  onError: (message: string | null) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  function fail(err: unknown) {
    onError(err instanceof ApiError ? err.message : "Something went wrong");
  }

  async function run(label: string, fn: () => Promise<unknown>) {
    setBusy(label);
    onError(null);
    setResult(null);
    try {
      await fn();
      onChanged();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(null);
    }
  }

  async function test() {
    setBusy("test");
    onError(null);
    try {
      const outcome = await api.testProvider(provider.name, values);
      setResult(
        outcome.ok
          ? `Connection OK${outcome.account_label ? ` — ${outcome.account_label}` : ""}`
          : `Failed: ${outcome.detail ?? "unknown error"}`,
      );
    } catch (err) {
      fail(err);
    } finally {
      setBusy(null);
    }
  }

  const status = provider.undecryptable
    ? "Credentials unreadable"
    : !provider.connected
    ? "Not connected"
    : provider.enabled
      ? `Connected${provider.account_label ? ` as ${provider.account_label}` : ""}`
      : "Connected (disabled)";

  return (
    <div className={`provider foldable${open ? " open" : ""}`}>
      <div className="row provider-head" style={{ justifyContent: "space-between" }} onClick={() => setOpen((o) => !o)} role="button" aria-expanded={open}>
        <ChevronRight size={18} className="fold-chev" />
        <div style={{ flex: 1, minWidth: 0 }}>
          <strong>{provider.label}</strong>{" "}
          <span
            className={
              provider.undecryptable
                ? "error"
                : provider.connected && provider.enabled
                  ? "ok"
                  : "muted"
            }
          >
            · {status}
          </span>
          <div className="muted" style={{ fontSize: 13 }}>
            {provider.summary}
          </div>
        </div>
        <a href={provider.docs_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
          Docs
        </a>
      </div>

      {open && (<>
      {provider.notes && (
        <p className="muted" style={{ fontSize: 13, marginBottom: 8 }}>
          {provider.notes}
        </p>
      )}
      {provider.last_error && (
        <div className="error" style={{ fontSize: 13 }}>
          Last error: {provider.last_error}
        </div>
      )}

      {!isAdmin ? (
        <p className="muted" style={{ fontSize: 13 }}>
          Only an administrator can change server integrations.
        </p>
      ) : (
        <>
          {provider.fields.map((field) => (
            <label key={field.name} className="stack" style={{ gap: 4, marginBottom: 8 }}>
              <span style={{ fontSize: 13 }}>{field.label}</span>
              <input
                type={field.secret ? "password" : "text"}
                placeholder={
                  provider.connected ? "•••••••• (leave blank to keep)" : field.placeholder
                }
                value={values[field.name] ?? ""}
                onChange={(e) => setValues({ ...values, [field.name]: e.target.value })}
              />
              {field.help && (
                <span className="muted" style={{ fontSize: 12 }}>
                  {field.help}
                </span>
              )}
            </label>
          ))}

          <div className="row">
            <button onClick={test} disabled={busy !== null}>
              {busy === "test" ? "Testing…" : "Test connection"}
            </button>
            <button
              className="primary"
              disabled={busy !== null}
              onClick={() =>
                run("connect", () => api.connectProvider(provider.name, values, true))
              }
            >
              {busy === "connect" ? "Connecting…" : provider.connected ? "Update" : "Connect"}
            </button>
            {provider.connected && (
              <>
                <button
                  disabled={busy !== null}
                  onClick={() =>
                    run("toggle", () =>
                      api.setProviderEnabled(provider.name, !provider.enabled),
                    )
                  }
                >
                  {provider.enabled ? "Disable" : "Enable"}
                </button>
                <button
                  className="danger"
                  disabled={busy !== null}
                  onClick={() => run("disconnect", () => api.disconnectProvider(provider.name))}
                >
                  Disconnect
                </button>
              </>
            )}
          </div>
          {result && (
            <p className="muted" style={{ fontSize: 13, marginTop: 8 }}>
              {result}
            </p>
          )}
        </>
      )}

      {provider.supports_user_accounts && <PersonalAccount provider={provider} />}
      </>)}
    </div>
  );
}

/** Per-user account link. Separate from the instance connection because reading
 *  status belongs to a person, not to a server. */
function PersonalAccount({ provider }: { provider: Provider }) {
  const [token, setToken] = useState("");
  const [linked, setLinked] = useState(provider.user_linked);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function link(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      await api.linkHardcover(token.trim());
      setToken("");
      setLinked(true);
      setMessage("Your account is linked. Reading status will sync.");
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : "Could not link the account");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="subpanel">
      <strong style={{ fontSize: 13 }}>Your {provider.label} account</strong>
      <p className="muted" style={{ fontSize: 13, margin: "4px 0 8px" }}>
        {linked
          ? "Linked. Your reading status syncs with your own account."
          : `Optional. Link your own ${provider.label} account so your reading status syncs to it${
              provider.supports_reading_sync ? "" : ""
            }. Your token is only ever used for your own data.`}
      </p>
      <form className="row" onSubmit={link}>
        <input
          type="password"
          placeholder="Your personal access token"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          required
          style={{ minWidth: 280 }}
        />
        <button type="submit" disabled={busy}>
          {busy ? "Verifying…" : linked ? "Replace token" : "Link my account"}
        </button>
      </form>
      {message && (
        <p className="muted" style={{ fontSize: 13 }}>
          {message}
        </p>
      )}
    </div>
  );
}

function KoboDevices() {
  const [devices, setDevices] = useState<{ id: number; name: string; last_sync_at: string | null }[]>(
    [],
  );
  const [name, setName] = useState("");
  const [created, setCreated] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = () => api.koboDevices().then(setDevices).catch(() => undefined);
  useEffect(() => {
    void refresh();
  }, []);

  async function add(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      const device = await api.createKoboDevice(name);
      setCreated(device.sync_url);
      setName("");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not register the device");
    }
  }

  return (
    <PanelFold id="kobo-devices" title="Kobo devices">
      <p className="muted">
        Register a device to get its sync URL, then set <code>api_endpoint</code> in
        <code>.kobo/Kobo/Kobo eReader.conf</code> on the device to that URL.
      </p>

      <div className="stack" style={{ marginBottom: 16 }}>
        {devices.map((device) => (
          <div key={device.id} className="row">
            <strong style={{ minWidth: 140 }}>{device.name}</strong>
            <span className="muted">
              {device.last_sync_at
                ? `last synced ${localTime(device.last_sync_at)}`
                : "never synced"}
            </span>
            <button
              className="danger"
              onClick={() => api.deleteKoboDevice(device.id).then(refresh)}
            >
              Revoke
            </button>
          </div>
        ))}
        {devices.length === 0 && <span className="muted">No devices registered.</span>}
      </div>

      {created && (
        <div className="notice">
          <strong>Sync URL — copy it now.</strong> It contains the device's only credential and
          is not shown again.
          <div style={{ marginTop: 8 }}>
            <code>{created}</code>
          </div>
        </div>
      )}

      <form className="row" onSubmit={add}>
        <input
          placeholder="Device name (e.g. Kobo Clara)"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
        <button className="primary" type="submit">
          Register device
        </button>
      </form>
      {error && <div className="error">{error}</div>}
    </PanelFold>
  );
}

type SourcesState = Awaited<ReturnType<typeof api.metadataSources>>;

/** BookOrbit-style source picker: which providers a library uses, best first. */
function SourcesDialog({ library, onClose }: { library: Library; onClose: () => void }) {
  const [state, setState] = useState<SourcesState | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.metadataSources(library.id).then(setState).catch((e) => setError(e instanceof ApiError ? e.message : "Couldn't load"));
  }, [library.id]);
  if (!state) return null;
  const used = state.sources.filter((s) => s.used);
  const unused = state.sources.filter((s) => !s.used);
  const move = (i: number, d: number) => {
    const list = [...used];
    const [x] = list.splice(i, 1);
    list.splice(i + d, 0, x);
    setState({ ...state, custom: true, sources: [...list, ...unused] });
  };
  const toggle = (name: string, on: boolean) => {
    const sources = state.sources.map((s) => (s.name === name ? { ...s, used: on } : s));
    const u = sources.filter((s) => s.used), rest = sources.filter((s) => !s.used);
    setState({ ...state, custom: true, sources: [...u, ...rest] });
  };
  async function save(reset = false) {
    try {
      await api.saveMetadataSources(library.id, reset ? null : used.map((s) => s.name), state!.fill_gaps);
      onClose();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't save");
    }
  }
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ width: "min(620px, 100%)" }} onClick={(e) => e.stopPropagation()}>
        <h3 style={{ marginTop: 0 }}>Metadata sources · {library.name}</h3>
        <p className="muted small" style={{ marginTop: 0 }}>
          Tried top to bottom: the first confident match is used. Untick a source to skip it for this library.
        </p>
        <div className="source-list">
          {used.map((s, i) => (
            <div key={s.name} className="source-row">
              <input type="checkbox" checked onChange={() => toggle(s.name, false)} />
              <span className="source-rank">{i + 1}</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <strong>{s.label}</strong>{!s.available && <span className="badge" style={{ marginLeft: 6 }}>off server-wide</span>}
                <div className="muted small">{s.summary}</div>
              </div>
              <button className="icon" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up">↑</button>
              <button className="icon" disabled={i === used.length - 1} onClick={() => move(i, 1)} aria-label="Move down">↓</button>
            </div>
          ))}
          {unused.map((s) => (
            <div key={s.name} className="source-row off">
              <input type="checkbox" checked={false} onChange={() => toggle(s.name, true)} />
              <span className="source-rank">–</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <strong>{s.label}</strong>{!s.available && <span className="badge" style={{ marginLeft: 6 }}>off server-wide</span>}
                <div className="muted small">{s.summary}</div>
              </div>
            </div>
          ))}
        </div>
        <label className="small" style={{ marginTop: 12, display: "flex", gap: 8, alignItems: "flex-start" }}>
          <input type="checkbox" style={{ marginTop: 3, flex: "none" }} checked={state.fill_gaps} onChange={(e) => setState({ ...state, fill_gaps: e.target.checked })} />
          Fill gaps from the next sources (a missing cover, description, publisher… comes from the next source that knows the book)
        </label>
        <p className="muted small">Sources marked "off server-wide" are skipped until switched on under Account &amp; metadata → Integrations.</p>
        {error && <div className="error">{error}</div>}
        <div className="row" style={{ justifyContent: "space-between", marginTop: 12 }}>
          <button onClick={() => void save(true)} disabled={!state.custom}>Reset to default</button>
          <div className="row">
            <button onClick={onClose}>Cancel</button>
            <button className="primary" disabled={used.length === 0} onClick={() => void save()}>Save</button>
          </div>
        </div>
      </div>
    </div>
  );
}

const IMPORT_SOURCES: { id: string; label: string; help: string; fields: { name: string; label: string; secret?: boolean; multiline?: boolean }[] }[] = [
  {
    id: "calibre-web",
    label: "Calibre-Web",
    help: "First add your Calibre library folder (the one with metadata.db) as a Books library and scan it: Trove reads Calibre's details directly. Then point this at Calibre-Web's app.db (mount its config folder) to bring over read status and shelves.",
    fields: [
      { name: "app_db", label: "Path to app.db, e.g. /config/calibre-web/app.db" },
      { name: "username", label: "Calibre-Web username (blank = the first user)" },
    ],
  },
  {
    id: "audiobookshelf",
    label: "Audiobookshelf",
    help: "Listening progress, finished books, bookmarks and collections for the account whose API token you use (Audiobookshelf → Settings → Users → your account → API token).",
    fields: [
      { name: "url", label: "Address, e.g. http://192.168.1.10:13378" },
      { name: "token", label: "API token", secret: true },
      { name: "path_map", label: "If its folders differ from Trove's: one per line, theirs=Trove's, e.g. /audiobooks=/library/audiobooks", multiline: true },
    ],
  },
  {
    id: "kavita",
    label: "Kavita",
    help: "Chapters read, want to read, ratings and collections for the account whose API key you use (Kavita → User settings → 3rd Party Clients). Series are matched by name and chapter number.",
    fields: [
      { name: "url", label: "Address, e.g. http://192.168.1.10:5000" },
      { name: "api_key", label: "API key", secret: true },
    ],
  },
];

type ImportReport = {
  matched: number; books_seen: number; progress: number; finished: number; bookmarks: number;
  shelves: number; ratings: number; unmatched: string[]; unmatched_count: number; dry_run: boolean;
};

function ImportPanel() {
  const [source, setSource] = useState(IMPORT_SOURCES[0].id);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [users, setUsers] = useState<{ id: number; username: string }[]>([]);
  const [target, setTarget] = useState<string>("");
  const [report, setReport] = useState<ImportReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.users().then((u) => setUsers(u)).catch(() => undefined);
  }, []);
  const spec = IMPORT_SOURCES.find((x) => x.id === source)!;
  async function run(dry: boolean) {
    setBusy(true);
    setError(null);
    try {
      setReport(await api.importFrom(source, fields, dry, target ? Number(target) : undefined));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Import failed");
    } finally {
      setBusy(false);
    }
  }
  return (
    <PanelFold id="move-in-from-another-app" title="Move in from another app">
      <p className="muted small" style={{ marginTop: 0 }}>
        Brings reading state over from the app you're replacing. Nothing in the other app is changed. Check first: it shows what matches before anything is written.
      </p>
      <div className="tabs">
        {IMPORT_SOURCES.map((x) => (
          <button key={x.id} className={`tab${source === x.id ? " active" : ""}`} onClick={() => { setSource(x.id); setFields({}); setReport(null); setError(null); }}>{x.label}</button>
        ))}
      </div>
      <p className="muted small">{spec.help}</p>
      <div className="stack" style={{ gap: 8 }}>
        {spec.fields.map((f) => f.multiline ? (
          <textarea key={f.name} rows={2} placeholder={f.label} value={fields[f.name] ?? ""} onChange={(e) => setFields((x) => ({ ...x, [f.name]: e.target.value }))} />
        ) : (
          <input key={f.name} type={f.secret ? "password" : "text"} placeholder={f.label} value={fields[f.name] ?? ""} onChange={(e) => setFields((x) => ({ ...x, [f.name]: e.target.value }))} />
        ))}
        <label className="row small">
          Into Trove account
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="">Mine</option>
            {users.map((u) => <option key={u.id} value={u.id}>{u.username}</option>)}
          </select>
        </label>
      </div>
      <div className="row" style={{ marginTop: 12 }}>
        <button disabled={busy} onClick={() => void run(true)}>{busy ? "Checking…" : "Check what matches"}</button>
        <button className="primary" disabled={busy || !report || !report.dry_run} onClick={() => void run(false)}>Import</button>
      </div>
      {error && <div className="error">{error}</div>}
      {report && (
        <div className="notice" style={{ marginTop: 12 }}>
          <strong>{report.dry_run ? "Would import" : "Imported"}:</strong> {report.matched} of {report.books_seen} matched ·{" "}
          {report.finished} finished · {report.progress} in progress · {report.bookmarks} bookmarks · {report.shelves} shelves
          {report.ratings ? ` · ${report.ratings} ratings` : ""}
          {report.unmatched_count > 0 && (
            <div className="small muted" style={{ marginTop: 6 }}>
              Not in Trove ({report.unmatched_count}): {report.unmatched.join(", ")}{report.unmatched_count > report.unmatched.length ? "…" : ""}
            </div>
          )}
        </div>
      )}
    </PanelFold>
  );
}
