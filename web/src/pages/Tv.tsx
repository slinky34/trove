/** Signing in on a TV: type the code it shows, check what's asking, and approve it. */
import { Check, Tv } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { ApiError, request, type User } from "../lib/api";

const say = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : "That didn't work.");
const plain = (code: string) => code.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 6);
const shown = (code: string) => (code.length > 3 ? `${code.slice(0, 3)}-${code.slice(3)}` : code);

export default function TvPage({ user }: { user: User }) {
  const [params] = useSearchParams();
  const [code, setCode] = useState(plain(params.get("code") ?? ""));
  const [name, setName] = useState<string | null>(null);
  const [done, setDone] = useState<"in" | "refused" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function attempt(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try { await work(); } catch (e) { setError(say(e)); } finally { setBusy(false); }
  }
  const look = () => attempt(async () => { setName((await request<{ name: string }>(`/auth/code/${plain(code)}`)).name); });
  const decide = (allow: boolean) => attempt(async () => {
    await request(`/auth/code/${plain(code)}`, { method: "POST", body: JSON.stringify({ allow }) });
    setDone(allow ? "in" : "refused");
  });

  // From the picture code on the TV: it's filled in already, but still asks.
  useEffect(() => { if (code.length === 6) void look(); }, []);

  return (
    <div className="stack" style={{ maxWidth: 460, margin: "0 auto" }}>
      <h1><Tv size={26} /> Sign in on a TV</h1>
      <section className="panel stack">
        {done ? (
          <>
            <p>{done === "in" ? <><Check size={18} /> <strong>{name}</strong> is signing in as {user.display_name || user.username}. You can go back to the TV.</> : "It wasn't signed in."}</p>
            <div className="row"><Link className="button" to="/">Done</Link></div>
          </>
        ) : name ? (
          <>
            <p>Sign in <strong>{name}</strong> as <strong>{user.display_name || user.username}</strong>?</p>
            <p className="muted small">It will open your libraries and your place in everything. Only approve a TV that's showing <strong>{shown(plain(code))}</strong> in front of you.</p>
            <div className="row">
              <button className="primary" disabled={busy} onClick={() => void decide(true)}>Sign it in</button>
              <button disabled={busy} onClick={() => void decide(false)}>No</button>
            </div>
          </>
        ) : (
          <form className="stack" onSubmit={(e: FormEvent) => { e.preventDefault(); void look(); }}>
            <label className="stack">
              <span className="muted small">The code on the TV</span>
              <input autoFocus autoComplete="off" autoCapitalize="characters" spellCheck={false} placeholder="ABC-DEF"
                style={{ fontSize: "1.6rem", letterSpacing: "0.15em", textAlign: "center" }}
                value={shown(code)} onChange={(e) => setCode(plain(e.target.value))} />
            </label>
            <div className="row"><button className="primary" disabled={busy || code.length < 6}>Continue</button></div>
          </form>
        )}
        {error && <p className="error" role="alert">{error}</p>}
      </section>
    </div>
  );
}
