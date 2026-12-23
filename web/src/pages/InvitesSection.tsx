import { type FormEvent, type ReactNode, useEffect, useState } from "react";

import { type AdminUser, type Invite, type InviteAccess, api, localTime } from "../lib/api";

const UNITS: Record<string, number> = { hours: 1, days: 24, weeks: 168 };

/** Links that let someone make their own account. `access` opens the same choices as Users → Access. */
export default function InvitesSection({ standard, access }: {
  standard: Record<string, boolean>;
  access: (start: AdminUser, save: (a: InviteAccess) => void) => ReactNode;
}) {
  const [open, setOpen] = useState<Invite[]>([]);
  const [note, setNote] = useState("");
  const [amount, setAmount] = useState(7);
  const [unit, setUnit] = useState("days");
  const [autoApprove, setAutoApprove] = useState(false);
  const [chosen, setChosen] = useState<InviteAccess | null>(null);
  const [choosing, setChoosing] = useState(false);
  const [made, setMade] = useState<(Invite & { url: string }) | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const refresh = () => api.invites().then(setOpen).catch(() => undefined);
  useEffect(() => { void refresh(); }, []);
  const hours = amount * UNITS[unit];
  const why = (err: unknown) => (err instanceof Error ? err.message : "That didn't work");

  async function make(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setCopied(false);
    try {
      const m = await api.createInvite({ note: note.trim() || null, expires_in_hours: hours, access: { ...chosen, auto_approve_requests: autoApprove } });
      // A server that was never told its own address says localhost, which is no use to anyone else.
      const url = new URL(m.url);
      if (["localhost", "127.0.0.1"].includes(url.hostname)) m.url = `${window.location.origin}/${url.hash}`;
      setMade(m);
      setNote("");
      await refresh();
    } catch (err) { setError(why(err)); }
  }

  return (<>
    <h4>Invite with a link</h4>
    <p className="muted small" style={{ marginTop: 0 }}>Whoever opens the link picks their own username and password. Each link makes one account, and never an admin.</p>
    <form className="row" onSubmit={make}>
      <input placeholder="Who it's for (optional)" aria-label="Who it's for" maxLength={128} value={note} onChange={(e) => setNote(e.target.value)} />
      <label className="row small">Works for
        <input type="number" min={1} max={Math.floor(8784 / UNITS[unit])} step={1} required aria-label="How long the link works" style={{ width: 80 }}
          value={amount || ""} onChange={(e) => setAmount(Number(e.target.value))} />
        <select aria-label="Hours, days or weeks" value={unit} onChange={(e) => setUnit(e.target.value)}>
          {Object.keys(UNITS).map((u) => <option key={u}>{u}</option>)}
        </select>
      </label>
      <button type="button" onClick={() => setChoosing(true)}>Access: {chosen ? "chosen" : "standard"}</button>
      <label className="row small"><input type="checkbox" checked={autoApprove} onChange={(e) => setAutoApprove(e.target.checked)} /> Auto-approve requests</label>
      <button className="primary">Make link</button>
    </form>
    {error && <div className="error">{error}</div>}
    {made && (
      <div className="notice">
        <div className="row">
          <input readOnly value={made.url} aria-label="Sign-up link" style={{ flex: 1, minWidth: 0 }} onFocus={(e) => e.target.select()} />
          {navigator.clipboard && <button type="button" onClick={() => void navigator.clipboard.writeText(made.url).then(() => setCopied(true))}>{copied ? "Copied" : "Copy"}</button>}
        </div>
        <div className="small" style={{ marginTop: 6 }}>Send this{made.note ? ` to ${made.note}` : ""}. It works once, until {localTime(made.expires_at)}, and isn't shown again.</div>
      </div>
    )}
    {open.some((i) => i.used_by) && <h4>Signed up with a link</h4>}
    {open.filter((i) => i.used_by).map((i) => (
      <div key={i.id} className="row small">
        <span style={{ flex: 1 }}><strong>{i.used_by}</strong> <span className="muted">
          · {i.note ? `link for ${i.note}` : "link without a name"} · {localTime(i.used_at!)}{i.account_exists ? "" : " · account deleted since"}</span></span>
        <button type="button" title="Take this off the list. The account stays." onClick={() => api.deleteInvite(i.id).then(refresh).catch((err) => setError(why(err)))}>Remove</button>
      </div>
    ))}
    {open.some((i) => !i.used_by) && <h4>Links not used yet</h4>}
    {open.filter((i) => !i.used_by).map((i) => (
      <div key={i.id} className="row small">
        <span style={{ flex: 1 }}>{i.note || "Link"} <span className="muted">· works until {localTime(i.expires_at)}</span></span>
        <button type="button" className="danger" onClick={() => api.deleteInvite(i.id).then(() => { if (made?.id === i.id) setMade(null); return refresh(); }).catch((err) => setError(why(err)))}>Withdraw</button>
      </div>
    ))}
    {choosing && access({
      id: 0, username: "whoever uses the link", display_name: null, is_admin: false, is_active: true, auto_approve_requests: false, kosync_username: null,
      library_ids: chosen?.library_ids ?? null, permissions: chosen?.permissions ?? standard, blocked_tags: chosen?.blocked_tags ?? [], chapter_libraries: chosen?.chapter_libraries ?? null,
    }, (a) => { if ("library_ids" in a) setChosen(a); setChoosing(false); })}
  </>);
}
