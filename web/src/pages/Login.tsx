import { Gem } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

import { ApiError, api, auth } from "../lib/api";

export default function LoginPage({ onAuthenticated }: { onAuthenticated: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [registering, setRegistering] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ setup_required: boolean; open_registration: boolean } | null>(null);

  // A brand-new server goes straight to creating the admin account; once one
  // exists, sign-up is only offered if the server allows it.
  useEffect(() => {
    fetch("/api/v1/auth/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => {
        if (!s) return;
        setStatus(s);
        if (s.setup_required) setRegistering(true);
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

        {error && <div className="error">{error}</div>}

        <button className="primary" type="submit" disabled={busy}>
          {busy ? "Working…" : registering ? "Create account" : "Sign in"}
        </button>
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
