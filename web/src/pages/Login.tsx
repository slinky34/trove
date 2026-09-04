import { type FormEvent, useState } from "react";

import { ApiError, api, auth } from "../lib/api";

export default function LoginPage({ onAuthenticated }: { onAuthenticated: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [registering, setRegistering] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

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
    <div className="centered">
      <form className="panel stack" onSubmit={submit}>
        <h1 style={{ margin: 0 }}>Trove</h1>
        <p className="muted" style={{ marginTop: 0 }}>
          {registering
            ? "Create an account. The first account on a new server becomes the administrator."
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
        <button type="button" onClick={() => setRegistering((v) => !v)}>
          {registering ? "I already have an account" : "Create the first account"}
        </button>
      </form>
    </div>
  );
}
