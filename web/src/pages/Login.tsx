import { Gem, KeyRound } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { ApiError, api, auth } from "../lib/api";

export default function LoginPage({ onAuthenticated }: { onAuthenticated: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [registering, setRegistering] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ setup_required: boolean; open_registration: boolean } | null>(null);
  const [sso, setSso] = useState<{ enabled: boolean; name: string; only: boolean } | null>(null);
  const [params] = useSearchParams();

  // Back from the SSO provider: trade the one-time code for tokens.
  useEffect(() => {
    const code = params.get("sso");
    const ssoError = params.get("sso_error");
    if (ssoError) setError(ssoError);
    if (!code) return;
    setBusy(true);
    fetch("/api/v1/auth/oidc/exchange", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    })
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? "Sign-in failed");
        auth.save(body);
        window.history.replaceState(null, "", "#/");
        onAuthenticated();
      })
      .catch((e) => setError(String(e.message ?? e)))
      .finally(() => setBusy(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    fetch("/api/v1/auth/oidc/config")
      .then((r) => (r.ok ? r.json() : null))
      .then(setSso)
      .catch(() => undefined);
  }, []);
  const localAllowed = !sso?.only || params.get("local") === "1" || status?.setup_required;

  // A brand-new server goes straight to creating the admin account; once one
  // exists, sign-up is only offered if the server allows it.
  useEffect(() => {
    fetch("/api/v1/auth/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => {
        if (!s) return;
        setStatus(s);
        if (s.setup_required) setRegistering(true);
        // Behind Authelia/Authentik forward auth: the proxy already knows who
        // this is, so sign straight in.
        if (s.proxy_auth && !params.get("local")) {
          fetch("/api/v1/auth/proxy", { method: "POST" })
            .then(async (r) => {
              if (!r.ok) return;
              auth.save(await r.json());
              onAuthenticated();
            })
            .catch(() => undefined);
        }
      })
      .catch(() => undefined);
  }, []);
  const canRegister = !status || status.setup_required || status.open_registration;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const tokens = registering
        ? await api.register(username, password)
        : await api.login(username, password);
      auth.save(tokens);
      onAuthenticated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-page">
      <form className="panel stack login-card" onSubmit={submit}>
        <div className="brand">
          <div className="brand-mark"><Gem size={18} /></div>
          <h1>Trove</h1>
        </div>
        <p className="muted" style={{ marginTop: 0 }}>
          {registering
            ? status?.setup_required
              ? "Welcome! Create the administrator account for this server."
              : "Create an account."
            : "Sign in to your library."}
        </p>

        {sso?.enabled && !registering && (
          <a className="button primary-link" href="/api/v1/auth/oidc/login">
            <KeyRound size={16} /> Sign in with {sso.name}
          </a>
        )}
        {sso?.enabled && !registering && localAllowed && <div className="or-rule"><span>or</span></div>}

        {localAllowed && (<>
        <input
          placeholder="Username"
          value={username}
          autoComplete="username"
          onChange={(e) => setUsername(e.target.value)}
          required
        />
        <input
          type="password"
          placeholder="Password"
          value={password}
          autoComplete={registering ? "new-password" : "current-password"}
          onChange={(e) => setPassword(e.target.value)}
          minLength={registering ? 8 : undefined}
          required
        />

        </>)}
        {error && <div className="error">{error}</div>}

        {localAllowed && (
          <button className="primary" type="submit" disabled={busy}>
            {busy ? "Working…" : registering ? "Create account" : "Sign in"}
          </button>
        )}
        {canRegister && !status?.setup_required && (
          <button type="button" onClick={() => setRegistering((v) => !v)}>
            {registering ? "I already have an account" : "Create an account"}
          </button>
        )}
        {!canRegister && (
          <p className="muted small" style={{ margin: 0 }}>
            Forgot the admin password? On the server run{" "}
            <code>docker compose exec trove trove reset-password &lt;username&gt;</code>
          </p>
        )}
      </form>
    </div>
  );
}
