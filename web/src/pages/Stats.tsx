/** Reading & listening statistics: heatmap, streaks, totals (Grimmory / ABS style). */
import { BookOpen, Flame, Headphones, Image, Mic, Timer, Trophy } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { api, coverUrl, type ReadingStats as Stats, type YearReview } from "../lib/api";

const TYPE_LABEL: Record<string, { label: string; icon: JSX.Element }> = {
  book: { label: "Reading books", icon: <BookOpen size={16} /> },
  audiobook: { label: "Audiobooks", icon: <Headphones size={16} /> },
  comic: { label: "Comics & manga", icon: <Image size={16} /> },
  podcast: { label: "Podcasts", icon: <Mic size={16} /> },
};

export function fmtHours(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const h = Math.floor(seconds / 3600);
  const m = Math.round((seconds % 3600) / 60);
  return h ? `${h}h ${m}m` : `${m}m`;
}

function Heatmap({ days, since }: { days: Stats["days"]; since: string }) {
  const map = useMemo(() => new Map(days.map((d) => [d.day, d.seconds])), [days]);
  const max = Math.max(60, ...days.map((d) => d.seconds));
  const start = new Date(`${since}T00:00:00`);
  start.setDate(start.getDate() - start.getDay()); // align to Sunday
  const today = new Date();
  const weeks: { date: Date; key: string }[][] = [];
  for (let d = new Date(start); d <= today; d.setDate(d.getDate() + 1)) {
    if (d.getDay() === 0) weeks.push([]);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    weeks[weeks.length - 1].push({ date: new Date(d), key });
  }
  const level = (s: number) => (s <= 0 ? 0 : s < max * 0.25 ? 1 : s < max * 0.5 ? 2 : s < max * 0.75 ? 3 : 4);
  return (
    <div className="heatmap" role="img" aria-label="Reading activity by day">
      {weeks.map((w, i) => (
        <div key={i} className="heat-col">
          {w.map(({ key }) => {
            const s = map.get(key) ?? 0;
            return <span key={key} className={`heat l${level(s)}`} title={`${key}: ${s ? fmtHours(s) : "no reading"}`} />;
          })}
        </div>
      ))}
    </div>
  );
}

export default function StatsPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [range, setRange] = useState(365);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.readingStats(range).then(setStats).catch((e) => setError(String(e)));
  }, [range]);

  if (error) return <div className="error">{error}</div>;
  if (!stats) return <div className="muted">Loading…</div>;

  const months = stats.finished_by_month.slice(-12);
  const monthMax = Math.max(1, ...months.map((m) => m.count));

  return (
    <>
      <div className="page-head">
        <div style={{ flex: 1 }}>
          <h2>Your stats</h2>
          <div className="sub">Time is counted while you read or listen in Trove and KOReader (with the Trove plugin).</div>
        </div>
        <select value={range} onChange={(e) => setRange(Number(e.target.value))}>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
          <option value={365}>Last year</option>
          <option value={730}>Last 2 years</option>
        </select>
      </div>

      <div className="stat-tiles">
        <div className="stat-tile"><Timer size={18} /><b>{fmtHours(stats.total_seconds)}</b><span>Time spent</span></div>
        <div className="stat-tile"><Flame size={18} /><b>{stats.streak.current} days</b><span>Current streak (best {stats.streak.longest})</span></div>
        <div className="stat-tile"><Trophy size={18} /><b>{stats.finished_total}</b><span>Finished</span></div>
        <div className="stat-tile"><BookOpen size={18} /><b>{stats.in_progress}</b><span>In progress</span></div>
      </div>

      <GoalPanel goal={stats.goal} onSaved={() => api.readingStats(range).then(setStats)} />

      <YearInReview />

      <div className="panel" style={{ marginTop: 18, overflowX: "auto" }}>
        <h3 style={{ marginTop: 0 }}>Activity</h3>
        <Heatmap days={stats.days} since={stats.since} />
        <div className="row small muted" style={{ marginTop: 8, gap: 6 }}>
          Less <span className="heat l0" /><span className="heat l1" /><span className="heat l2" /><span className="heat l3" /><span className="heat l4" /> More
        </div>
      </div>

      <div className="stats-grid">
        <div className="panel">
          <h3 style={{ marginTop: 0 }}>Time by type</h3>
          {Object.keys(stats.by_type_seconds).length === 0 && <div className="muted small">Nothing yet.</div>}
          {Object.entries(stats.by_type_seconds).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
            <div key={k} className="bar-row">
              <span className="row" style={{ gap: 6 }}>{TYPE_LABEL[k]?.icon}{TYPE_LABEL[k]?.label ?? k}</span>
              <div className="bar"><div style={{ width: `${(v / Math.max(1, stats.total_seconds)) * 100}%` }} /></div>
              <span className="muted small">{fmtHours(v)}</span>
            </div>
          ))}
        </div>

        <div className="panel">
          <h3 style={{ marginTop: 0 }}>Finished per month</h3>
          {months.length === 0 && <div className="muted small">Finish something and it shows up here.</div>}
          <div className="month-bars">
            {months.map((m) => (
              <div key={m.month} title={`${m.month}: ${m.count}`}>
                <div className="month-bar" style={{ height: `${(m.count / monthMax) * 100}%` }} />
                <span>{m.month.slice(5)}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="panel">
          <h3 style={{ marginTop: 0 }}>Top genres</h3>
          {stats.top_genres.length === 0 && <div className="muted small">No genres on finished items yet.</div>}
          {stats.top_genres.map((g) => (
            <div key={g.name} className="bar-row">
              <span>{g.name}</span>
              <div className="bar"><div style={{ width: `${(g.count / stats.top_genres[0].count) * 100}%` }} /></div>
              <span className="muted small">{g.count}</span>
            </div>
          ))}
        </div>

        <HistoryPanel />

        <div className="panel">
          <h3 style={{ marginTop: 0 }}>Top authors</h3>
          {stats.top_authors.length === 0 && <div className="muted small">Nothing finished yet.</div>}
          {stats.top_authors.map((a) => (
            <div key={a.id} className="bar-row">
              <Link to={`/author/${a.id}`}>{a.name}</Link>
              <div className="bar"><div style={{ width: `${(a.count / stats.top_authors[0].count) * 100}%` }} /></div>
              <span className="muted small">{a.count}</span>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

function GoalPanel({ goal, onSaved }: { goal: Stats["goal"]; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [target, setTarget] = useState(goal.target || 12);
  const pct = goal.target ? Math.min(100, (goal.done / goal.target) * 100) : 0;
  const dayOfYear = Math.floor((Date.now() - new Date(goal.year, 0, 1).getTime()) / 86_400_000) + 1;
  const expected = goal.target ? Math.round((goal.target * dayOfYear) / 365) : 0;

  async function save() {
    const prefs = await api.preferences();
    await api.savePreferences({ ...prefs, reading_goal: target });
    setEditing(false);
    onSaved();
  }

  return (
    <div className="panel" style={{ marginTop: 18 }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>{goal.year} reading goal</h3>
        {!editing && <button onClick={() => setEditing(true)}>{goal.target ? "Change" : "Set a goal"}</button>}
      </div>
      {editing ? (
        <div className="row" style={{ marginTop: 10 }}>
          Finish
          <input type="number" min={1} max={1000} value={target} onChange={(e) => setTarget(Number(e.target.value))} style={{ width: 90 }} />
          books and audiobooks this year
          <button className="primary" onClick={() => void save()}>Save</button>
          <button onClick={() => setEditing(false)}>Cancel</button>
        </div>
      ) : goal.target ? (
        <>
          <div className="row" style={{ alignItems: "baseline", gap: 8, marginTop: 8 }}>
            <b style={{ fontSize: 26 }}>{goal.done}</b>
            <span className="muted">of {goal.target}</span>
            <span className="muted small" style={{ marginLeft: "auto" }}>
              {goal.done >= goal.target ? "Goal reached 🎉" : goal.done >= expected ? "On track" : `${expected - goal.done} behind schedule`}
            </span>
          </div>
          <div className="bar" style={{ height: 10, marginTop: 8 }}><div style={{ width: `${pct}%` }} /></div>
        </>
      ) : (
        <p className="muted small">Pick how many books and audiobooks you want to finish this year.</p>
      )}
    </div>
  );
}

function HistoryPanel() {
  const [rows, setRows] = useState<Awaited<ReturnType<typeof api.history>>>([]);
  useEffect(() => {
    api.history(40).then(setRows).catch(() => undefined);
  }, []);
  return (
    <div className="panel" style={{ gridRow: "span 2" }}>
      <h3 style={{ marginTop: 0 }}>Recent activity</h3>
      {rows.length === 0 && <div className="muted small">Nothing yet.</div>}
      <div className="stack" style={{ gap: 6 }}>
        {rows.map((r) => (
          <div key={`${r.day}-${r.item_id}`} className="row small" style={{ gap: 8 }}>
            <span className="muted" style={{ width: 82, flex: "none" }}>{new Date(`${r.day}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" })}</span>
            <span style={{ flex: "none" }}>{TYPE_LABEL[r.media_type]?.icon}</span>
            <Link to={`/item/${r.item_id}`} style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.title}</Link>
            <span className="muted">{fmtHours(r.seconds)}{r.percent != null ? ` · ${Math.round(r.percent)}%` : ""}</span>
          </div>
        ))}
      </div>
    </div>
  );
}


const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function YearInReview() {
  const now = new Date().getFullYear();
  const [year, setYear] = useState(now);
  const [r, setR] = useState<YearReview | null>(null);
  useEffect(() => {
    setR(null);
    api.yearInReview(year).then(setR).catch(() => undefined);
  }, [year]);
  if (!r) return <div className="panel year-review muted">Loading your year…</div>;
  const max = Math.max(1, ...r.by_month_seconds);
  const earned = r.achievements.filter((a) => a.earned).length;
  return (
    <div className="panel year-review">
      <div className="row" style={{ alignItems: "center" }}>
        <h3 style={{ margin: 0, flex: 1 }}>{r.year} in review</h3>
        <button className="icon-btn" onClick={() => setYear((y) => y - 1)} aria-label="Previous year">‹</button>
        <button className="icon-btn" onClick={() => setYear((y) => Math.min(now, y + 1))} disabled={year >= now} aria-label="Next year">›</button>
      </div>
      <div className="yr-hero">
        <div><b>{r.books_finished}</b><span>books finished{r.audiobooks_finished ? ` (${r.audiobooks_finished} listened)` : ""}</span></div>
        <div><b>{fmtHours(r.seconds)}</b><span>reading and listening</span></div>
        <div><b>{r.pages_read.toLocaleString()}</b><span>pages read</span></div>
        <div><b>{r.comics_finished}</b><span>comic chapters and volumes</span></div>
        <div><b>{r.active_days}</b><span>days with reading</span></div>
      </div>
      <div className="yr-months" aria-label="Time by month">
        {r.by_month_seconds.map((s, i) => (
          <div key={i} className={`yr-bar${r.busiest_month === i + 1 ? " top" : ""}`} title={`${MONTH_NAMES[i]}: ${fmtHours(s)}`}>
            <span style={{ height: `${(s / max) * 100}%` }} />
            <small>{MONTHS[i]}</small>
          </div>
        ))}
      </div>
      <div className="yr-facts small">
        {r.busiest_month && <div>Your biggest month was <b>{MONTH_NAMES[r.busiest_month - 1]}</b>.</div>}
        {r.top_authors[0] && <div>Most read author: <b>{r.top_authors[0].name}</b> ({r.top_authors[0].count})</div>}
        {r.top_series[0] && <div>Most read series: <b>{r.top_series[0].name}</b> ({r.top_series[0].count} chapters)</div>}
        {r.longest && <div>Longest book: <Link to={`/item/${r.longest.id}`}>{r.longest.title}</Link> ({r.longest.pages} pages)</div>}
        {r.first && <div>First finished: <Link to={`/item/${r.first.id}`}>{r.first.title}</Link></div>}
        {r.goal.target > 0 && <div>Goal: {r.goal.done} of {r.goal.target}{r.goal.done >= r.goal.target ? " 🎉" : ""}</div>}
      </div>
      {r.finished.length > 0 && (
        <div className="yr-covers">
          {r.finished.slice(0, 40).map((c) => (
            <Link key={c.id} to={`/item/${c.id}`} title={c.title}>
              {c.has_cover ? <img src={coverUrl({ id: c.id, has_cover: true }) ?? ""} alt={c.title} loading="lazy" /> : <span>{c.title}</span>}
            </Link>
          ))}
        </div>
      )}
      <h4 style={{ margin: "18px 0 8px" }}>Achievements <span className="muted small">{earned} of {r.achievements.length}</span></h4>
      <div className="achievements">
        {r.achievements.map((a) => (
          <div key={a.id} className={`achievement${a.earned ? " earned" : ""}`} title={a.how}>
            <Trophy size={18} />
            <div><b>{a.title}</b><span>{a.how}</span></div>
          </div>
        ))}
      </div>
    </div>
  );
}
