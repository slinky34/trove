import { type FormEvent, useEffect, useState } from "react";

import { ApiError, api, type Library, type MediaType, type Provider, type User } from "../lib/api";

export default function SettingsPage({
  user,
  onLibrariesChanged,
}: {
  user: User;
  onLibrariesChanged: () => void;
}) {
  return (
    <>
      <div className="toolbar">
        <h2>Settings</h2>
      </div>
      {user.is_admin && <Libraries onChanged={onLibrariesChanged} />}
      <Integrations isAdmin={user.is_admin} />
      <KoboDevices />
    </>
  );
}

function Libraries({ onChanged }: { onChanged: () => void }) {
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [name, setName] = useState("");
  const [path, setPath] = useState("/books");
  const [mediaType, setMediaType] = useState<MediaType>("book");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = () => api.libraries().then(setLibraries).catch(() => undefined);
  useEffect(() => {
    void refresh();
  }, []);

  async function add(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createLibrary({ name, path, media_type: mediaType });
      setName("");
      await refresh();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add the library");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel">
      <h3>Libraries</h3>
      <p className="muted">
        Paths are as seen <em>inside the container</em>. The default compose file mounts your
        media at <code>/books</code>, <code>/audiobooks</code> and <code>/comics</code>.
      </p>

      <div className="stack" style={{ marginBottom: 20 }}>
        {libraries.map((library) => (
          <div key={library.id} className="row">
            <strong style={{ minWidth: 140 }}>{library.name}</strong>
            <code>{library.path}</code>
            <span className="muted">
              {library.media_type} · {library.item_count} items
            </span>
            <span className="muted">
              {library.last_scan_at
                ? `scanned ${new Date(library.last_scan_at).toLocaleString()}`
                : "never scanned"}
            </span>
            <button onClick={() => api.scanLibrary(library.id).then(refresh)}>Scan now</button>
            {/* Explicit, because scanning never contacts a metadata provider. */}
            <button
              onClick={() =>
                api
                  .enrichLibrary(library.id)
                  .then((r) => setNotice(`Updated ${r.applied} item(s) in ${library.name}.`))
                  .catch((err) =>
                    setError(
                      err instanceof ApiError ? err.message : "Could not fetch metadata",
                    ),
                  )
              }
            >
              Fetch metadata
            </button>
          </div>
        ))}
        {libraries.length === 0 && <span className="muted">No libraries yet.</span>}
      </div>

      <form className="row" onSubmit={add}>
        <input
          placeholder="Name (e.g. Books)"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
        <input
          placeholder="/books"
          value={path}
          onChange={(e) => setPath(e.target.value)}
          required
          style={{ minWidth: 200 }}
        />
        <select value={mediaType} onChange={(e) => setMediaType(e.target.value as MediaType)}>
          <option value="book">Ebooks</option>
          <option value="audiobook">Audiobooks</option>
          <option value="comic">Comics / manga</option>
        </select>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Adding…" : "Add and scan"}
        </button>
      </form>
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
    <div className="provider">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div>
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
        <a href={provider.docs_url} target="_blank" rel="noreferrer">
          Docs
        </a>
      </div>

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
