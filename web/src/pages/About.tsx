/** Version and release notes ("What's new"), from the CHANGELOG shipped with Trove. */
import { ArrowUpCircle, ExternalLink, Gem } from "lucide-react";
import { Fragment, type ReactNode, useEffect, useState } from "react";

import { api } from "../lib/api";

type About = Awaited<ReturnType<typeof api.about>>;

/** Inline markdown: **bold**, `code`, [links](url). Builds elements; no raw HTML. */
function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    if (t.startsWith("**")) out.push(<strong key={k++}>{t.slice(2, -2)}</strong>);
    else if (t.startsWith("`")) out.push(<code key={k++}>{t.slice(1, -1)}</code>);
    else {
      const lm = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(t)!;
      const safe = /^https?:\/\//.test(lm[2]) ? lm[2] : undefined;
      out.push(<a key={k++} href={safe} target="_blank" rel="noreferrer">{lm[1]}</a>);
    }
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

type Release = { version: string; lines: string[] };

function split(md: string): { intro: string[]; releases: Release[] } {
  const intro: string[] = [];
  const releases: Release[] = [];
  for (const line of md.split("\n")) {
    const h = /^##\s+(.+)$/.exec(line);
    if (h) releases.push({ version: h[1].trim(), lines: [] });
    else if (releases.length) releases[releases.length - 1].lines.push(line);
    else if (!line.startsWith("# ")) intro.push(line);
  }
  return { intro, releases };
}

/** Block markdown for one release: ### headings, - lists (with wrapped lines), paragraphs. */
function Body({ lines }: { lines: string[] }) {
  const blocks: ReactNode[] = [];
  let list: string[] = [];
  let para: string[] = [];
  const flush = () => {
    if (list.length) {
      blocks.push(<ul key={blocks.length}>{list.map((li, i) => <li key={i}>{inline(li)}</li>)}</ul>);
      list = [];
    }
    if (para.length) {
      blocks.push(<p key={blocks.length}>{inline(para.join(" "))}</p>);
      para = [];
    }
  };
  for (const raw of lines) {
    const line = raw.trimEnd();
    if (!line.trim()) { flush(); continue; }
    const h3 = /^###\s+(.+)$/.exec(line);
    if (h3) { flush(); blocks.push(<h4 key={blocks.length}>{h3[1]}</h4>); continue; }
    const li = /^\s*[-*]\s+(.+)$/.exec(line);
    if (li) { if (para.length) flush(); list.push(li[1]); continue; }
    if (list.length && /^\s{2,}\S/.test(raw)) { list[list.length - 1] += " " + line.trim(); continue; }
    para.push(line.trim());
  }
  flush();
  return <>{blocks}</>;
}

export default function AboutPage() {
  const [about, setAbout] = useState<About | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  useEffect(() => {
    api.about().then(setAbout).catch((e) => setError(String(e)));
  }, []);
  if (error) return <div className="error">{error}</div>;
  if (!about) return <p className="muted">Loading…</p>;
  const { releases } = split(about.changelog);
  const shown = showAll ? releases : releases.slice(0, 5);

  return (
    <div className="about">
      <header className="about-head">
        <div className="brand-mark about-mark"><Gem size={28} /></div>
        <div>
          <h2>Trove</h2>
          <div className="muted">Version {about.version}</div>
        </div>
        <span style={{ flex: 1 }} />
        {about.latest?.newer ? (
          <a className="button primary-link" href={about.latest.url ?? about.repo} target="_blank" rel="noreferrer">
            <ArrowUpCircle size={16} /> Update available: v{about.latest.version}
          </a>
        ) : about.latest ? (
          <span className="badge">Up to date</span>
        ) : null}
        <a className="button" href={`${about.repo}/releases`} target="_blank" rel="noreferrer">
          <ExternalLink size={15} /> Releases on GitHub
        </a>
      </header>
      {about.latest?.newer && (
        <div className="notice">
          To update, pull the new image and redeploy (Portainer: Stacks → trove → "Pull and redeploy").
          Database changes are applied automatically on start.
        </div>
      )}

      <h3 className="about-title">What's new</h3>
      {releases.length === 0 && <p className="muted">Release notes aren't included in this build.</p>}
      {shown.map((r) => (
        <Fragment key={r.version}>
          <section className={`release${r.version === about.version ? " current" : ""}`}>
            <div className="release-head">
              <h3>{r.version}</h3>
              {r.version === about.version && <span className="badge">Installed</span>}
            </div>
            <div className="release-body"><Body lines={r.lines} /></div>
          </section>
        </Fragment>
      ))}
      {releases.length > 5 && (
        <button onClick={() => setShowAll((v) => !v)}>{showAll ? "Show fewer" : `Show all ${releases.length} releases`}</button>
      )}
    </div>
  );
}
