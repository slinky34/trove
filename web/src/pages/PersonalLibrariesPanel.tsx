/** Settings → Libraries, for admins: Google Drive's client, a storage limit, and who keeps how much. */
import { Lock, Trash2, Users } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

import { PanelFold } from "../components/Fold";
import { ApiError, api, type DriveStatus, type PersonalLibrary, type SourceSettings } from "../lib/api";
import { fmtBytes } from "./MyLibraries";

export default function PersonalLibrariesPanel({ onChanged }: { onChanged: () => void }) {
  const [cfg, setCfg] = useState<SourceSettings | null>(null);
  const [drive, setDrive] = useState<DriveStatus | null>(null);
  const [list, setList] = useState<PersonalLibrary[]>([]);
  const [secret, setSecret] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => Promise.all([
    api.sourceSettings().then(setCfg), api.drive().then(setDrive), api.personalLibraries().then(setList),
  ]).catch((err) => setError(err instanceof ApiError ? err.message : "Couldn't load this"));
  useEffect(() => void load(), []);
  const field = (k: string) => ({
    value: String(cfg?.[k] ?? ""),
    onChange: (e: { target: { value: string } }) => setCfg((c) => ({ ...c, [k]: e.target.value }) as SourceSettings),
  });
  async function save(e: FormEvent) {
    e.preventDefault();
    if (!cfg) return;
    setError(null);
    try {
      await api.saveSourceSettings({
        google_client_id: String(cfg.google_client_id ?? "").trim(),
        own_library_limit_gb: Math.max(0, Number(cfg.own_library_limit_gb) || 0),
        ...(secret.trim() ? { google_client_secret: secret.trim() } : {}),
      } as SourceSettings);
      setSecret("");
      await load();
      setNote("Saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save");
    }
  }
  return (
    <PanelFold id="personal-libraries" title="Personal libraries & Google Drive" as="form" onSubmit={save}
      meta={drive ? `${list.length} ${list.length === 1 ? "library" : "libraries"} · Google Drive ${drive.available ? "on" : "off"}` : undefined}>
      <p className="muted">
        Everyone can make libraries of their own under My libraries. They're private until shared: here you see how much
        space each one takes, not what's in it. Switch this off for someone in Users, under Access.
      </p>
      <label>
        Most space each person may use, in GB (0 = no limit)
        <input type="number" min={0} step="any" {...field("own_library_limit_gb")} style={{ maxWidth: 140, display: "block" }} />
      </label>

      <h4>Google Drive</h4>
      <p className="muted small">
        Google needs to know your server before anyone can connect a Drive. In the{" "}
        <a href="https://console.cloud.google.com/apis/library/drive.googleapis.com" target="_blank" rel="noreferrer">Google Cloud console</a>,
        make a project and switch on the Google Drive API. Under{" "}
        <a href="https://console.cloud.google.com/auth/overview" target="_blank" rel="noreferrer">Google Auth Platform</a> set the
        audience to External and publish the app, or people have to connect again every 7 days. Then make a client of
        the type “Web application” with this redirect address:
      </p>
      <p><code style={{ overflowWrap: "anywhere" }}>{drive?.redirect_uri}</code></p>
      {drive?.problem && <div className="error">{drive.problem}</div>}
      <div className="edit-grid">
        <label>Client ID<input {...field("google_client_id")} placeholder="….apps.googleusercontent.com" autoComplete="off" /></label>
        <label>
          Client secret
          <input type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="off"
            placeholder={cfg?.google_client_secret ? "•••••• (stored)" : ""} />
        </label>
      </div>
      <p className="muted small">
        Google shows people a warning that it hasn't checked this app, because it's your own. They can go on through
        “Advanced”.
      </p>
      <div className="row"><button className="primary">Save</button></div>
      {note && <div className="notice">{note}</div>}
      {error && <div className="error">{error}</div>}

      {list.length > 0 && <h4>Everyone's libraries</h4>}
      {list.map((l) => (
        <div key={l.id} className="library-row">
          <strong>{l.owner}</strong>
          <span>{l.name}</span>
          <span className="muted small">{l.item_count} {l.item_count === 1 ? "item" : "items"} · {fmtBytes(l.size_bytes)}</span>
          <span style={{ flex: 1 }} />
          <span className="chip">{l.shared ? <><Users size={13} /> Everyone</> : <><Lock size={13} /> Private</>}</span>
          <button type="button" className="icon danger" title="Delete" aria-label={`Delete ${l.owner}'s ${l.name}`} onClick={async () => {
            if (!confirm(`Delete ${l.owner}'s library “${l.name}” with its ${l.item_count} items? The files can't be brought back.`)) return;
            try {
              await api.deletePersonalLibrary(l.id);
              await load();
              onChanged();
            } catch (err) {
              setError(err instanceof ApiError ? err.message : "Couldn't delete it");
            }
          }}><Trash2 size={16} /></button>
        </div>
      ))}
    </PanelFold>
  );
}
