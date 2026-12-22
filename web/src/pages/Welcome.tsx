import { Gem } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";

import { type User, api, auth } from "../lib/api";

const why = (err: unknown) => (err instanceof Error && err.message ? err.message : "Something went wrong");

function Card({ children, onSubmit }: { children: ReactNode; onSubmit?: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className="login-page">
      <form className="panel stack login-card" onSubmit={async (e: FormEvent) => {
        e.preventDefault();
        if (busy) return;
        setBusy(true);
        await onSubmit?.();
        setBusy(false);
      }}>
        <div className="brand">
          <div className="brand-mark"><Gem size={18} /></div>
          <h1>Trove</h1>
        </div>
        {children}
      </form>
    </div>
  );
}

/** A new password typed twice, since nobody else knows it to help. */
function NewPassword({ value, onChange }: { value: string; onChange: (v: string, same: boolean) => void }) {
  const [again, setAgain] = useState("");
  return (<>
    <input type="password" placeholder="New password (8+)" aria-label="New password" autoComplete="new-password" minLength={8} maxLength={256} required
      value={value} onChange={(e) => onChange(e.target.value, e.target.value === again)} />
    <input type="password" placeholder="Same password again" aria-label="Same password again" autoComplete="new-password" required
      value={again} onChange={(e) => { setAgain(e.target.value); onChange(value, value === e.target.value); }} />
  </>);
}

/** Someone still on the password an admin gave them. Nothing else works until it's changed. */
export function ChoosePasswordPage({ user, onDone, onSignOut }: { user: User; onDone: () => Promise<void>; onSignOut: () => void }) {
  const [password, setPassword] = useState("");
  const [same, setSame] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Card onSubmit={async () => {
      if (!same) { setError("The two passwords aren't the same"); return; }
      setError(null);
      try {
        auth.save(await api.changePassword(undefined, password));
        await onDone();
      } catch (err) { setError(why(err)); }
    }}>
      <p className="muted" style={{ marginTop: 0 }}>
        Welcome, {user.display_name || user.username}. The password you were given is temporary: choose your own to carry on.
      </p>
      <input type="text" autoComplete="username" value={user.username} readOnly hidden />
      <NewPassword value={password} onChange={(v, s) => { setPassword(v); setSame(s); }} />
      {error && <div className="error">{error}</div>}
      <button className="primary">Save and continue</button>
      <button type="button" onClick={onSignOut}>Sign out</button>
    </Card>
  );
}

/** A sign-up link: one person makes their own account with it. */
export function JoinPage({ token, signedInAs, onJoined, onLeave }: {
  token: string; signedInAs?: string; onJoined: () => Promise<void>; onLeave: () => void;
}) {
  const [until, setUntil] = useState<string | null>(null);
  const [dead, setDead] = useState<string | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [same, setSame] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setDead(null);
    api.checkInvite(token).then((i) => setUntil(i.expires_at)).catch((err) => setDead(why(err)));
  }, [token]);

  if (dead) return (
    <Card>
      <div className="error">{dead}</div>
      <button type="button" onClick={onLeave}>{signedInAs ? "Back to Trove" : "I already have an account"}</button>
    </Card>
  );
  if (!until) return <div className="centered muted">Loading…</div>;
  return (
    <Card onSubmit={async () => {
      if (!same) { setError("The two passwords aren't the same"); return; }
      setError(null);
      try {
        auth.save(await api.acceptInvite(token, username.trim(), password));
        await onJoined();
      } catch (err) { setError(why(err)); }
    }}>
      <p className="muted" style={{ marginTop: 0 }}>
        You're invited. Choose a username and password to make your account. This link works once, until {new Date(until).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}.
      </p>
      {signedInAs && <div className="notice">You're signed in as {signedInAs}. Making an account here signs you in as the new one instead.</div>}
      <input placeholder="Username" aria-label="Username" autoComplete="username" autoCapitalize="none" spellCheck={false} minLength={2} maxLength={64}
        pattern="[A-Za-z0-9_.@\-]+" title="Letters, numbers and . _ - @, without spaces" required value={username} onChange={(e) => setUsername(e.target.value)} />
      <NewPassword value={password} onChange={(v, s) => { setPassword(v); setSame(s); }} />
      {error && <div className="error">{error}</div>}
      <button className="primary">Create account</button>
      <button type="button" onClick={onLeave}>{signedInAs ? "Back to Trove" : "I already have an account"}</button>
    </Card>
  );
}
