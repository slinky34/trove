/** Top-bar Activity: what Trove is doing right now (scans, downloads, imports). */
import { Activity as ActivityIcon, CheckCircle2, Loader2, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { api, type ActivityState, hitCover } from "../lib/api";

function ago(iso: string | null | undefined): string {
  if (!iso) return "";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

export default function ActivityMenu() {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<ActivityState | null>(null);
  const box = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const s = await api.activity();
        if (alive) setState(s);
      } catch {
        /* signed out or offline */
      }
      // Poll fast while something runs or the panel is open, slowly otherwise.
      if (alive) timer = window.setTimeout(tick, open || (state?.active ?? 0) > 0 ? 3000 : 20000);
    };
    void tick();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, state?.active]);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const active = state?.active ?? 0;
  return (
    <div className="activity" ref={box}>
      <button className={`icon ghost activity-btn${active ? " busy" : ""}`} title="Activity" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        {active ? <Loader2 size={18} className="spin" /> : <ActivityIcon size={18} />}
        {active > 0 && <span className="activity-count">{active}</span>}
      </button>
      {open && (
        <div className="activity-pop">
          <div className="activity-head">Activity</div>
          {state && state.items.length === 0 && <div className="muted small activity-empty">Nothing running right now.</div>}
          {state?.items.map((it, i) => {
            const pct = it.progress && it.progress[1] ? Math.min(100, (it.progress[0] / it.progress[1]) * 100) : null;
            const body = (
              <>
                {it.cover ? <img src={hitCover(it.cover) ?? ""} alt="" /> : <div className="activity-ico"><Loader2 size={16} className="spin" /></div>}
                <div className="activity-text">
                  <div className="activity-title">{it.title}</div>
                  <div className="muted small">{it.detail}</div>
                  {it.cancel && (
                    <button
                      className="linklike small activity-cancel"
                      onClick={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        api.cancelActivity(it.cancel!)
                          // A request that had finished already comes back as available, with a note.
                          .then((r) => r.status === "available" && r.note && alert(r.note))
                          .catch((err) => alert(err instanceof Error ? err.message : "Couldn't cancel it"));
                      }}
                    >
                      Cancel
                    </button>
                  )}
                  <div className={`activity-bar${pct === null ? " indeterminate" : ""}`}>
                    <div style={pct === null ? undefined : { width: `${pct}%` }} />
                  </div>
                </div>
              </>
            );
            return it.link ? (
              <Link key={i} to={it.link} className="activity-row" onClick={() => setOpen(false)}>{body}</Link>
            ) : (
              <div key={i} className="activity-row">{body}</div>
            );
          })}
          {state && state.recent.length > 0 && (
            <>
              <div className="activity-head" style={{ marginTop: 6 }}>Recently finished</div>
              {state.recent.map((r, i) => (
                <div key={i} className="activity-row done">
                  <div className="activity-ico">{r.ok ? <CheckCircle2 size={16} color="var(--success)" /> : <XCircle size={16} color="var(--danger)" />}</div>
                  <div className="activity-text">
                    <div className="activity-title">{r.title}</div>
                    <div className="muted small">{[r.detail, ago(r.finished)].filter(Boolean).join(" · ")}</div>
                  </div>
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}
