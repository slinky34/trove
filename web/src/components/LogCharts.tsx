/** What you read, in numbers: pages, moods, pace, lengths, ratings, for a year or for always. */
import { useEffect, useState } from "react";

import { FORMAT_LABEL } from "./LogDialogs";
import { capital, logApi, type Goals, type LogCharts as Charts, type LogFormat } from "../lib/log";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DRIVEN: Record<string, string> = { plot: "The plot", mix: "A mix", character: "The characters" };

function Bars({ title, rows }: { title: string; rows: { name: string; count: number }[] }) {
  if (!rows.length) return null;
  const top = Math.max(...rows.map((r) => r.count));
  return (
    <div className="panel">
      <h3 style={{ marginTop: 0 }}>{title}</h3>
      {rows.map((r) => (
        <div key={r.name} className="bar-row">
          <span>{r.name}</span>
          <div className="bar"><div style={{ width: `${(r.count / top) * 100}%` }} /></div>
          <span className="muted small">{r.count.toLocaleString()}</span>
        </div>
      ))}
    </div>
  );
}

function Columns({ title, rows }: { title: string; rows: { name: string; short?: string; count: number }[] }) {
  const top = Math.max(1, ...rows.map((r) => r.count));
  if (!rows.some((r) => r.count)) return null;
  return (
    <div className="panel">
      <h3 style={{ marginTop: 0 }}>{title}</h3>
      <div className="month-bars slim">
        {rows.map((r) => (
          <div key={r.name} title={`${r.name}: ${r.count.toLocaleString()}`}>
            {r.count > 0 && <span>{r.count.toLocaleString()}</span>}
            <div className="month-bar" style={{ height: `${(r.count / top) * 80}%` }} />
            <span>{r.short ?? r.name}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function LogCharts() {
  const [year, setYear] = useState<number | undefined>(new Date().getFullYear());
  const [c, setC] = useState<Charts | null>(null);
  useEffect(() => {
    let gone = false;
    logApi.charts(year).then((r) => !gone && setC(r)).catch(() => undefined);
    return () => { gone = true; };
  }, [year]);
  if (!c) return null;
  const now = new Date().getFullYear();
  const years = c.years.includes(now) ? c.years : [now, ...c.years];
  const facts = [
    c.average_rating != null && ["Average rating", `${c.average_rating} ★`],
    c.average_pages != null && ["Average length", `${c.average_pages} pages`],
    c.average_days != null && ["Average time to finish", c.average_days === 1 ? "1 day" : `${c.average_days} days`],
    c.rereads > 0 && ["Rereads", String(c.rereads)],
    c.abandoned > 0 && ["Stopped partway", String(c.abandoned)],
    c.listened_hours > 0 && ["Audiobooks finished", `${c.listened_hours} hours`],
  ].filter(Boolean) as [string, string][];
  return (
    <>
      <div className="row" style={{ marginTop: 28 }}>
        <h3 style={{ margin: 0, flex: 1, fontSize: 21 }}>Books you finished</h3>
        <select value={year ?? ""} onChange={(e) => setYear(Number(e.target.value) || undefined)} aria-label="Year">
          {years.map((y) => <option key={y} value={y}>{y}</option>)}
          <option value="">All time</option>
        </select>
      </div>
      {c.finished === 0 ? (
        <div className="shelf-empty" style={{ marginTop: 12 }}>No books finished {year ? `in ${year}` : "yet"}.</div>
      ) : (
        <>
          <div className="stat-tiles" style={{ marginTop: 12 }}>
            <div className="stat-tile plain"><b>{c.finished}</b><span>Books</span></div>
            <div className="stat-tile plain"><b>{c.pages.toLocaleString()}</b><span>Pages</span></div>
            {facts.map(([name, value]) => <div key={name} className="stat-tile plain"><b>{value}</b><span>{name}</span></div>)}
          </div>
          <div className="stats-grid">
            {c.by_month.length > 0
              ? <Columns title="Pages by month" rows={c.by_month.map((m) => ({ name: MONTHS[m.month - 1], short: MONTHS[m.month - 1][0], count: m.pages }))} />
              : <Columns title="Books by year" rows={c.by_year.slice(-15).map((y) => ({ name: String(y.year), count: y.count }))} />}
            <Columns title="Your ratings" rows={c.ratings.map((r) => ({ name: `${r.rating}`, count: r.count }))} />
            <Bars title="Moods" rows={c.moods.map((m) => ({ ...m, name: capital(m.name) }))} />
            <Bars title="Pace" rows={c.pace.map((m) => ({ ...m, name: capital(m.name) }))} />
            <Bars title="Driven by" rows={c.driven.map((m) => ({ ...m, name: DRIVEN[m.name] }))} />
            <Bars title="Length" rows={c.lengths.filter((l) => l.count > 0)} />
            <Bars title="Format" rows={c.formats.map((f) => ({ ...f, name: FORMAT_LABEL[f.name as LogFormat] }))} />
            <Bars title="Genres" rows={c.genres} />
            <Bars title="Authors" rows={c.authors} />
          </div>
        </>
      )}
    </>
  );
}

const GOALS: { key: "books" | "pages" | "hours"; label: string; ask: string; max: number }[] = [
  { key: "books", label: "books", ask: "Books and audiobooks", max: 10000 },
  { key: "pages", label: "pages", ask: "Pages in finished books", max: 10_000_000 },
  { key: "hours", label: "hours", ask: "Hours reading and listening in Trove", max: 8784 },
];

export function GoalsPanel() {
  const [goals, setGoals] = useState<Goals | null>(null);
  const [draft, setDraft] = useState<Record<string, string> | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    logApi.goals({}).then(setGoals).catch(() => undefined);
  }, []);
  if (!goals) return null;
  const set = GOALS.filter((g) => goals[g.key].target > 0);
  const start = new Date(goals.year, 0, 1).getTime();
  // By the end of yesterday: today still has time in it.
  const gone = Math.floor((Date.now() - start) / 86_400_000) / 365;
  return (
    <div className="panel" style={{ marginTop: 18 }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>{goals.year} reading goals</h3>
        {!draft && <button onClick={() => setDraft(Object.fromEntries(GOALS.map((g) => [g.key, String(goals[g.key].target || "")])))}>{set.length ? "Change" : "Set a goal"}</button>}
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {draft ? (
        <form className="stack" style={{ gap: 12, marginTop: 12 }} onSubmit={async (e) => {
          e.preventDefault();
          try {
            setGoals(await logApi.goals(Object.fromEntries(GOALS.map((g) => [g.key, Number(draft[g.key]) || 0]))));
            setDraft(null);
            setError(null);
          } catch {
            setError("Couldn't save your goals.");
          }
        }}>
          <div className="edit-grid">
            {GOALS.map((g) => (
              <label key={g.key}>{g.ask}
                <input type="number" min={0} max={g.max} value={draft[g.key]} placeholder="No goal" onChange={(e) => setDraft({ ...draft, [g.key]: e.target.value })} />
              </label>
            ))}
          </div>
          <div className="row"><button className="primary">Save</button><button type="button" onClick={() => setDraft(null)}>Cancel</button></div>
        </form>
      ) : set.length === 0 ? (
        <p className="muted small" style={{ marginBottom: 0 }}>Aim for a number of books, pages or hours this year.</p>
      ) : (
        <div className="goal-rows">
          {set.map((g) => {
            const { target, done } = goals[g.key];
            const behind = Math.floor(target * gone - done);
            return (
              <div key={g.key}>
                <div className="row" style={{ alignItems: "baseline", gap: 8 }}>
                  <b style={{ fontSize: 24 }}>{done.toLocaleString()}</b>
                  <span className="muted">of {target.toLocaleString()} {g.label}</span>
                  <span className="muted small" style={{ marginLeft: "auto" }}>
                    {done >= target ? "Goal reached 🎉" : behind < 1 ? "On track" : `${behind.toLocaleString()} behind schedule`}
                  </span>
                </div>
                <div className="bar" style={{ height: 10, marginTop: 6 }}><div style={{ width: `${Math.min(100, (done / target) * 100)}%` }} /></div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
