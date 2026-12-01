import { ChevronRight, DownloadCloud, FolderOpen, HardDrive, Music, Tablet, UserCog, Users } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

import FolderPicker from "../components/FolderPicker";
import { ApiError, api, type Library, type MediaType, type Provider, type User } from "../lib/api";
import {
  AccountPanel,
  BackupsPanel,
  DuplicatesPanel,
  LibraryHealthPanel,
  NotificationsPanel,
  DeviceEmailPanel,
  EmailPanel,
  ExtensionsPanel,
  KoreaderPanel,
  ServicesPanel,
  SourcesPanel,
  UsersPanel,
} from "./SettingsExtra";


type Tab = "libraries" | "sources" | "services" | "users" | "devices" | "account" | "system";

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
  const [tab, setTab] = useState<Tab>(() => {
    const want = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("tab") as Tab | null;
    return want && visible.some((v) => v.id === want) ? want : visible[0].id;
  });
  return (
    <>
      <div className="page-head">
        <h2>Settings</h2>
      </div>
      <div className="settings">
        <nav className="settings-nav">
          {visible.map((t) => (
            <button key={t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>
              <t.icon size={17} /> {t.label}
            </button>
          ))}
        </nav>
        <div className="settings-body">
          {tab === "libraries" && (
            <>
              <QuickSetup onChanged={onLibrariesChanged} />
              <Libraries onChanged={onLibrariesChanged} />
            </>
          )}
          {tab === "sources" && (
            <>
              <SourcesPanel />
              <ExtensionsPanel />
            </>
          )}
          {tab === "services" && <ServicesPanel />}
          {tab === "users" && <UsersPanel me={user} />}
          {tab === "devices" && (
            <>
              <DeviceEmailPanel />
              <KoreaderPanel />
              <KoboDevices />
            </>
          )}
          {tab === "system" && (
            <>
              <EmailPanel />
              <NotificationsPanel />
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
        </div>
      </div>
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
  return (
    <div className="panel">
      <h3>Quick setup</h3>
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
    </div>
  );
}

const TYPE_LABEL: Record<MediaType, string> = {
  book: "Ebooks",
  audiobook: "Audiobooks",
  comic: "Comics / manga / manhwa",
  podcast: "Podcasts",
};

const DEFAULT_PATH: Record<MediaType, string> = {
  book: "/library/books",
  audiobook: "/library/audiobooks",
  comic: "/library/comics",
  podcast: "/library/podcasts",
};

function Libraries({ onChanged }: { onChanged: () => void }) {
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [name, setName] = useState("");
  const [mediaType, setMediaType] = useState<MediaType>("book");
  const [path, setPath] = useState("/library/books");
  const [picking, setPicking] = useState<null | "new" | number>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = () => api.libraries().then(setLibraries).catch(() => undefined);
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
    <div className="panel">
      <h3>Libraries</h3>
      <p className="muted">
        Pick any folder the container can see: everything under <code>/library</code>, plus any optional extra
        mounts you added to the stack.
      </p>

      <div className="stack" style={{ marginBottom: 20 }}>
        {libraries.map((library) => (
          <div key={library.id} className="library-row">
            <input
              defaultValue={library.name}
              onBlur={(e) =>
                e.target.value !== library.name &&
                change(() => api.updateLibrary(library.id, { name: e.target.value }), "Rename failed")
              }
              style={{ fontWeight: 600, width: 180 }}
            />
            <span className="badge">{TYPE_LABEL[library.media_type]}</span>
            <code>{library.path}</code>
            <span className="muted small">
              {library.item_count} items ·{" "}
              {library.last_scan_at ? `scanned ${new Date(library.last_scan_at).toLocaleString()}` : "never scanned"}
            </span>
            <span style={{ flex: 1 }} />
            {library.media_type !== "podcast" && (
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
            <button
              title="Re-match every unlocked item with the metadata providers"
              onClick={() =>
                api
                  .refreshLibraryMetadata(library.id)
                  .then(() => setNotice(`Refreshing metadata for ${library.name} in the background.`))
                  .catch((err) => fail(err, "Could not refresh metadata"))
              }
            >
              Refresh metadata
            </button>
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

      <h4>Add a library</h4>
      <form className="row" onSubmit={add}>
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
        <input value={path} onChange={(e) => setPath(e.target.value)} required style={{ minWidth: 220 }} />
        <button type="button" onClick={() => setPicking("new")}>Browse…</button>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Adding…" : "Add and scan"}
        </button>
      </form>
      {mediaType === "podcast" && (
        <p className="muted small">Podcast folders must be mounted read-write: Trove downloads episodes into them.</p>
      )}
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
    </div>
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
    <div className="panel">
      <h3>Integrations</h3>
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
    </div>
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
    <div className="panel">
      <h3>Kobo devices</h3>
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
                ? `last synced ${new Date(device.last_sync_at).toLocaleString()}`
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
    </div>
  );
}
