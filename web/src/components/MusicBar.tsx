/** The player along the bottom while music is on. */
import { ChevronDown, ListMusic, Pause, Play, Repeat, Repeat1, Shuffle, SkipBack, SkipForward, Volume1, Volume2, VolumeX, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { albumCover, clock, musicPlayer, quality, useMusic } from "../lib/music";
import { Art, LoveButton, SongMenu } from "./MusicParts";
import { usePhone } from "./PlayerBar";

/** Seconds into the song, kept current while this is on screen. */
function usePosition(playing: boolean): number {
  const [, beat] = useState(0);
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => beat((n) => n + 1), 250);
    return () => clearInterval(t);
  }, [playing]);
  return musicPlayer.position;
}

function Seek() {
  const { playing } = useMusic();
  const position = usePosition(playing);
  const [drag, setDrag] = useState<number | null>(null);
  const total = musicPlayer.duration;
  const at = drag ?? Math.min(position, total);
  const drop = () => { if (drag !== null) { musicPlayer.seek(drag); setDrag(null); } };
  return (
    <div className="pb-seek">
      <span>{clock(at)}</span>
      <input type="range" aria-label="Place in the song" min={0} max={total || 1} step={0.5} value={at}
        onChange={(e) => setDrag(Number(e.target.value))} onPointerUp={drop} onKeyUp={drop} onBlur={drop}
        style={{ ["--pct" as string]: `${total ? (at / total) * 100 : 0}%` }} />
      <span>-{clock(Math.max(0, total - at))}</span>
    </div>
  );
}

function MiniProgress() {
  const { playing } = useMusic();
  const position = usePosition(playing);
  return <div className="mini-progress"><div style={{ width: `${musicPlayer.duration ? (position / musicPlayer.duration) * 100 : 0}%` }} /></div>;
}

function Queue({ onNavigate }: { onNavigate?: () => void }) {
  const { queue, index } = useMusic();
  const now = useRef<HTMLDivElement>(null);
  useEffect(() => { now.current?.scrollIntoView({ block: "nearest" }); }, [index]);
  // A shuffled library can be thousands of songs long: show what's near.
  const from = Math.max(0, index - 20);
  const part = queue.slice(from, index + 120);
  return (
    <div className="queue">
      {part.map((q, i) => {
        const at = from + i;
        return (
          <div key={q.key} ref={at === index ? now : undefined} className={`queue-row${at === index ? " on" : at < index ? " past" : ""}`}>
            <button onClick={() => { musicPlayer.jump(at); onNavigate?.(); }}>
              <Art album={{ id: q.song.album_id, title: q.song.album, cover: q.song.cover }} w={96} />
              <span className="song-text"><span className="song-title">{q.song.title}</span><span className="song-artist">{q.song.artist}</span></span>
            </button>
            {at !== index && <button className="icon ghost" title={`Take ${q.song.title} out of the queue`} onClick={() => musicPlayer.remove(q.key)}><X size={14} /></button>}
          </div>
        );
      })}
      {index + 120 < queue.length && <p className="muted small" style={{ padding: "4px 10px" }}>and {queue.length - index - 120} more</p>}
    </div>
  );
}

function QueueButton() {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", key); };
  }, [open]);
  return (
    <div className="sleep-menu" ref={box}>
      <button className={`icon${open ? " active" : ""}`} title="Up next" aria-expanded={open} onClick={() => setOpen(!open)}><ListMusic size={18} /></button>
      {open && <div className="pop queue-pop"><div className="queue-head">Playing next</div><Queue /></div>}
    </div>
  );
}

function ShuffleButton() {
  const { shuffle } = useMusic();
  return <button className={`icon mode${shuffle ? " on" : ""}`} aria-pressed={shuffle} title={shuffle ? "Shuffle is on" : "Shuffle"} onClick={() => musicPlayer.setShuffle(!shuffle)}><Shuffle size={17} /></button>;
}
function RepeatButton() {
  const { repeat } = useMusic();
  const next = repeat === "off" ? "all" : repeat === "all" ? "one" : "off";
  const label = { off: "Repeat", all: "Repeating everything", one: "Repeating this song" }[repeat];
  return <button className={`icon mode${repeat !== "off" ? " on" : ""}`} title={label} onClick={() => musicPlayer.setRepeat(next)}>{repeat === "one" ? <Repeat1 size={17} /> : <Repeat size={17} />}</button>;
}

export default function MusicBar() {
  const state = useMusic();
  const phone = usePhone();
  const [sheet, setSheet] = useState(false);
  const [showQueue, setShowQueue] = useState(false);
  const song = state.queue[state.index]?.song;
  if (!song) return null;
  const cover = albumCover(song.album_id, song.cover, 800);
  const last = state.index + 1 >= state.queue.length && state.repeat !== "all";
  const art = <Art album={{ id: song.album_id, title: song.album, cover: song.cover }} w={phone && sheet ? 800 : 160} />;
  const big = phone && sheet;
  const playButton = (
    <button className="icon play" title={state.playing ? "Pause" : "Play"} onClick={(e) => { e.stopPropagation(); musicPlayer.toggle(); }}>
      {state.playing ? <Pause size={big ? 34 : 20} fill="currentColor" /> : <Play size={big ? 34 : 20} fill="currentColor" />}
    </button>
  );
  const back = <button className="icon" title="Previous" onClick={(e) => { e.stopPropagation(); musicPlayer.previous(); }}><SkipBack size={big ? 28 : 18} fill="currentColor" /></button>;
  const forward = <button className="icon" title="Next" disabled={last} onClick={(e) => { e.stopPropagation(); musicPlayer.next(); }}><SkipForward size={big ? 28 : 18} fill="currentColor" /></button>;

  if (phone) {
    return (
      <>
        <div className="playerbar mini music" onClick={() => setSheet(true)} role="button" aria-label="Open player">
          <MiniProgress />
          {art}
          <div className="mini-text">
            <div className="pb-title">{song.title}</div>
            <div className="pb-sub">{state.error ?? song.artist}</div>
          </div>
          {!sheet && playButton}
          {!sheet && forward}
        </div>
        {sheet && (
          <div className="now-playing music" role="dialog" aria-label="Now playing">
            <div className="np-backdrop" style={cover ? { backgroundImage: `url("${cover}")` } : undefined} />
            <header>
              <button className="icon" title="Close" onClick={() => setSheet(false)}><ChevronDown size={26} /></button>
              <span>Now playing</span>
              <button className="icon" title="Stop and close the player" onClick={() => { setSheet(false); musicPlayer.close(); }}><X size={22} /></button>
            </header>
            {showQueue ? <Queue /> : <div className="np-cover">{art}</div>}
            <div className="np-line">
              <div>
                <Link to={`/music/album/${song.album_id}`} className="np-title" onClick={() => setSheet(false)}>{song.title}</Link>
                <Link to={`/music/by/${song.artist_id}`} className="np-sub" onClick={() => setSheet(false)}>{song.artist}</Link>
              </div>
              <LoveButton song={song} size={24} />
            </div>
            <Seek />
            <div className="np-quality">{state.error ?? quality(song)}</div>
            <div className="np-controls">{back}{playButton}{forward}</div>
            <div className="np-tools">
              <ShuffleButton /><RepeatButton />
              <button className={`icon mode${showQueue ? " on" : ""}`} title="Up next" aria-pressed={showQueue} onClick={() => setShowQueue(!showQueue)}><ListMusic size={19} /></button>
              <SongMenu song={song} />
            </div>
          </div>
        )}
      </>
    );
  }

  const Speaker = state.volume === 0 ? VolumeX : state.volume < 0.5 ? Volume1 : Volume2;
  return (
    <div className="playerbar music">
      <div className="pb-meta">
        <Link to={`/music/album/${song.album_id}`}>{art}</Link>
        <div>
          <Link to={`/music/album/${song.album_id}`} className="pb-title">{song.title}</Link>
          {state.error ? <div className="pb-sub error">{state.error}</div>
            : <Link to={`/music/by/${song.artist_id}`} className="pb-sub" title={quality(song)}>{song.artist}</Link>}
        </div>
        <LoveButton song={song} />
      </div>
      <div className="pb-controls">
        <div className="row" style={{ justifyContent: "center", gap: 6 }}><ShuffleButton />{back}{playButton}{forward}<RepeatButton /></div>
        <Seek />
      </div>
      <div className="pb-right">
        <button className="icon" title={state.volume === 0 ? "Sound on" : "Mute"} onClick={() => musicPlayer.setVolume(state.volume === 0 ? 1 : 0)}><Speaker size={18} /></button>
        <input className="volume" type="range" aria-label="Volume" min={0} max={1} step={0.02} value={state.volume}
          onChange={(e) => musicPlayer.setVolume(Number(e.target.value))} style={{ ["--pct" as string]: `${state.volume * 100}%` }} />
        <QueueButton />
        <button className="icon" title="Close player" onClick={musicPlayer.close}><X size={18} /></button>
      </div>
    </div>
  );
}
