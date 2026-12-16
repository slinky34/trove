import { Copy } from "lucide-react";
import { useEffect, useState } from "react";

import { PanelFold } from "../components/Fold";
import { ApiError, api, type SsoSettings } from "../lib/api";

type Values = SsoSettings["values"];

const PRESETS: Record<string, { label: string; name: string; issuer: string; scopes: string; admin: string; help: string }> = {
  authentik: {
    label: "Authentik", name: "Authentik", issuer: "https://authentik.example.com/application/o/trove",
    scopes: "openid profile email", admin: "authentik Admins",
    help: "In Authentik: Applications → Create with provider → OAuth2/OpenID, client type Confidential. The issuer is " +
      "the provider's “OpenID Configuration Issuer” (it ends in /application/o/<slug>). Groups come in the profile scope.",
  },
  authelia: {
    label: "Authelia", name: "Authelia", issuer: "https://auth.example.com",
    scopes: "openid profile email groups", admin: "admins",
    help: "In Authelia's configuration.yml, add a client under identity_providers.oidc.clients with the redirect address " +
      "below, scopes openid profile email groups, and token_endpoint_auth_method client_secret_basic. The issuer is " +
      "Authelia's own address.",
  },
  pocketid: {
    label: "Pocket ID", name: "Pocket ID", issuer: "https://id.example.com",
    scopes: "openid profile email groups", admin: "",
    help: "In Pocket ID: OIDC Clients → Add, paste the redirect address below, and keep PKCE on. The issuer is Pocket " +
      "ID's address. Pocket ID signs in with passkeys only.",
  },
  latchkey: {
    label: "Latchkey", name: "Latchkey", issuer: "http://192.168.0.107:9091",
    scopes: "openid profile email groups", admin: "admins",
    help: "In Latchkey: Apps → Connect an app → Trove, enter Trove's address, and copy the client ID and secret it " +
      "shows. Latchkey admins are in the “admins” group.",
  },
  other: {
    label: "Other (Keycloak, Zitadel, Kanidm, …)", name: "SSO", issuer: "", scopes: "openid profile email", admin: "",
    help: "Any OpenID Connect provider works. Make a confidential client with the redirect address below.",
  },
};

const msg = (err: unknown) => (err instanceof ApiError ? err.message : "Couldn't save");

export default function SsoPanel() {
  const [info, setInfo] = useState<SsoSettings | null>(null);
  const [draft, setDraft] = useState<Values | null>(null);
  const [secret, setSecret] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [test, setTest] = useState<{ ok: boolean; detail: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = (s: SsoSettings) => { setInfo(s); setDraft(s.values); setSecret(""); };
  useEffect(() => { api.ssoSettings().then(load).catch(() => undefined); }, []);
  if (!info || !draft) return null;

  const v = info.values;
  const preset = PRESETS[draft.oidc_provider || ""] ?? null;
  const changed = (Object.keys(draft) as (keyof Values)[]).filter((k) => k !== "oidc_client_secret" && draft[k] !== v[k]);
  const dirty = changed.length > 0 || secret !== "";
  const edit = (patch: Partial<Values>) => { setDraft({ ...draft, ...patch }); setNote(null); };
  const text = (k: keyof Values) => ({
    value: String(draft[k] ?? ""),
    onChange: (e: { target: { value: string } }) => edit({ [k]: e.target.value } as Partial<Values>),
  });
  const fromEnv = (k: keyof Values) =>
    info.source[k] === "env" ? <span className="muted small"> (from the environment)</span> : null;

  function pick(id: string) {
    const p = PRESETS[id];
    if (!p) { edit({ oidc_provider: "" }); return; }
    const was = PRESETS[draft!.oidc_provider || ""];
    // Fill blanks, and replace what the previous preset filled in; keep what was typed.
    const swap = (cur: string, mine: string, old?: string) => (!cur || cur === old ? mine : cur);
    edit({
      oidc_provider: id,
      oidc_name: swap(draft!.oidc_name === "SSO" ? "" : draft!.oidc_name, p.name, was?.name),
      oidc_scopes: swap(draft!.oidc_scopes === "openid profile email" ? "" : draft!.oidc_scopes, p.scopes, was?.scopes),
      oidc_admin_group: swap(draft!.oidc_admin_group, p.admin, was?.admin),
      oidc_issuer: id === "latchkey" ? swap(draft!.oidc_issuer, p.issuer) : draft!.oidc_issuer,
    });
    setTest(null);
  }

  async function save() {
    setBusy(true);
    try {
      const body: Record<string, unknown> = {};
      for (const k of changed) body[k] = draft![k];
      if (secret) body.oidc_client_secret = secret;
      const s = await api.saveSsoSettings(body);
      load(s);
      setNote(s.enabled ? `Saved. The sign-in page now shows “Sign in with ${s.values.oidc_name}”.` : "Saved.");
    } catch (err) {
      setNote(msg(err));
    } finally {
      setBusy(false);
    }
  }

  async function runTest() {
    setTest({ ok: true, detail: "Checking…" });
    try {
      setTest(await api.ssoTest(draft!.oidc_issuer));
    } catch (err) {
      setTest({ ok: false, detail: msg(err) });
    }
  }

  const proxyOn = Boolean(v.auth_proxy_header && v.auth_proxy_trusted);
  const summary = info.enabled ? `On · ${v.oidc_name}` : proxyOn ? "Proxy sign-in on" : "Off";
  return (
    <PanelFold id="single-sign-on" title="Single sign-on" meta={summary}>
      <p className="muted small">
        Let people sign in with Authentik, Authelia, Pocket ID, Latchkey or any OpenID Connect provider. Admins can
        always still sign in with their password, so a broken setup can't lock you out. KOReader, Kobo sync and OPDS
        keep using Trove's own sign-in.
      </p>

      <h4 style={{ margin: "12px 0 6px" }}>Sign in with a button (OpenID Connect)</h4>
      <div className="edit-grid">
        <label>
          Provider
          <select value={draft.oidc_provider || ""} onChange={(e) => pick(e.target.value)}>
            <option value="">Choose…</option>
            {Object.entries(PRESETS).map(([id, p]) => <option key={id} value={id}>{p.label}</option>)}
          </select>
        </label>
        <label>Button name<input {...text("oidc_name")} placeholder="SSO" /></label>
      </div>
      {preset && <p className="muted small">{preset.help}</p>}
      <label className="stack" style={{ gap: 4, margin: "8px 0" }}>
        <span className="small">Redirect address to give your provider</span>
        <span className="row">
          <code style={{ flex: 1, overflowWrap: "anywhere" }}>{info.redirect_uri}</code>
          <button type="button" title="Copy" onClick={() => void navigator.clipboard?.writeText(info.redirect_uri)}>
            <Copy size={14} />
          </button>
        </span>
        {info.external_url_is_default && (
          <span className="error small">
            Trove doesn't know its own address yet. Set TROVE_EXTERNAL_URL in your compose file to the address you open
            Trove at (for example https://trove.example.com), then recreate the container.
          </span>
        )}
      </label>
      <div className="edit-grid">
        <label>Issuer address{fromEnv("oidc_issuer")}<input {...text("oidc_issuer")} placeholder={preset?.issuer || "https://…"} /></label>
        <label>Client ID{fromEnv("oidc_client_id")}<input {...text("oidc_client_id")} autoComplete="off" /></label>
        <label>
          Client secret{fromEnv("oidc_client_secret")}
          <input type="password" value={secret} onChange={(e) => { setSecret(e.target.value); setNote(null); }}
            autoComplete="new-password" placeholder={v.oidc_client_secret ? "•••••• (stored)" : ""} />
        </label>
        <label>Scopes<input {...text("oidc_scopes")} placeholder="openid profile email" /></label>
        <label>Admin group<input {...text("oidc_admin_group")} placeholder="optional, e.g. admins" /></label>
      </div>
      <div className="stack small" style={{ gap: 6, margin: "8px 0" }}>
        <label className="row">
          <input type="checkbox" checked={draft.oidc_auto_register} onChange={(e) => edit({ oidc_auto_register: e.target.checked })} />
          Create a Trove account the first time someone signs in
        </label>
        <label className="row">
          <input type="checkbox" checked={draft.oidc_only} onChange={(e) => edit({ oidc_only: e.target.checked })} />
          Hide the password box (admins can still use it at #/login?local=1)
        </label>
        {draft.oidc_admin_group && (
          <span className="muted">
            Members of “{draft.oidc_admin_group}” become Trove admins, and others lose admin when they next sign in with SSO.
          </span>
        )}
      </div>
      <div className="row small">
        <button type="button" onClick={() => void runTest()} disabled={!draft.oidc_issuer}>Test</button>
        {test && <span className={test.ok ? "muted" : "error"}>{test.detail}</span>}
      </div>

      <details style={{ marginTop: 16 }}>
        <summary className="small">Sign in through a proxy instead (Authelia/Authentik forward auth, Latchkey gateway)</summary>
        <p className="muted small">
          Your proxy checks who people are and passes their username in a header. Trove only believes that header from
          the addresses listed here, so list just your proxy.
        </p>
        <div className="edit-grid">
          <label>Username header{fromEnv("auth_proxy_header")}<input {...text("auth_proxy_header")} placeholder="Remote-User" /></label>
          <label>Trusted proxy addresses{fromEnv("auth_proxy_trusted")}<input {...text("auth_proxy_trusted")} placeholder="172.18.0.0/16, 192.168.0.107" /></label>
          <label>Name header<input {...text("auth_proxy_name_header")} placeholder="Remote-Name" /></label>
          <label>Groups header<input {...text("auth_proxy_groups_header")} placeholder="Remote-Groups" /></label>
          <label>Admin group<input {...text("auth_proxy_admin_group")} placeholder="admins" /></label>
        </div>
        <label className="row small" style={{ marginTop: 6 }}>
          <input type="checkbox" checked={draft.auth_proxy_auto_register} onChange={(e) => edit({ auth_proxy_auto_register: e.target.checked })} />
          Create a Trove account the first time someone arrives
        </label>
      </details>

      <div className="sticky-save">
        <button type="button" className="primary" disabled={!dirty || busy} onClick={() => void save()}>Save</button>
        {dirty ? <span className="muted small">Unsaved changes</span> : note && <span className="muted small">{note}</span>}
      </div>
    </PanelFold>
  );
}
