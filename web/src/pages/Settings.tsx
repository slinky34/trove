import { type FormEvent, useEffect, useState } from "react";

import { ApiError, api, type Library, type MediaType, type User } from "../lib/api";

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
      <Hardcover />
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
    </div>
  );
}

function Hardcover() {
  const [linked, setLinked] = useState<string | null>(null);
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .integrations()
      .then((list) => {
        const hc = list.find((i) => i.provider === "hardcover");
        setLinked(hc?.remote_username ?? null);
      })
      .catch(() => undefined);
  }, []);

  async function link(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.linkHardcover(token.trim());
      setToken("");
      const list = await api.integrations();
      setLinked(list.find((i) => i.provider === "hardcover")?.remote_username ?? null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not link the account");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="panel">
      <h3>Hardcover</h3>
      {linked ? (
        <p>
          Linked as <strong>{linked}</strong>. Reading status is synced to your Hardcover
          library.
        </p>
      ) : (
        <p className="muted">
          Link your account to pull book metadata and push your reading status. Create a token
          at <a href="https://hardcover.app/account/api" target="_blank" rel="noreferrer">
          hardcover.app → Settings → Hardcover API</a>.
        </p>
      )}
      <form className="row" onSubmit={link}>
        <input
          type="password"
          placeholder="Personal access token"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          required
          style={{ minWidth: 320 }}
        />
        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Verifying…" : linked ? "Replace token" : "Link account"}
        </button>
      </form>
      {error && <div className="error">{error}</div>}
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
