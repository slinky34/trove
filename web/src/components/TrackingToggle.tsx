import { useEffect, useState } from "react";

import { api, type Tracker } from "../lib/api";

/** "Sync to Hardcover, StoryGraph" on a book or series page: off keeps it out of every tracker.
 * Only trackers that would really get this library are named; when the library is left out of
 * every connected tracker (Settings → Tracking → Libraries), the page says so instead of a tick. */
export default function TrackingToggle({ itemId, seriesId, media, libraryId }: { itemId?: number; seriesId?: number; media: string; libraryId?: number }) {
  const [all, setAll] = useState<Tracker[]>([]);
  const [state, setState] = useState<{ excluded: boolean; by_series?: boolean } | null>(null);
  useEffect(() => {
    api.trackers().then((t) => setAll(t.filter((x) => x.connected && x.sync && x.media.includes(media)))).catch(() => undefined);
    (itemId ? api.itemTracking(itemId) : api.seriesTracking(seriesId!)).then(setState).catch(() => undefined);
  }, [itemId, seriesId, media]);
  const trackers = all.filter((t) => !t.library_ids || libraryId == null || t.library_ids.includes(libraryId));
  if (!state || all.length === 0) return null;
  if (trackers.length === 0) {
    const names = all.map((t) => t.label).join(", ");
    return (
      <span className="tracking-toggle" title="Settings → Account & metadata → Tracking → Libraries">
        Not synced to {names}: this library is turned off for {all.length === 1 ? "it" : "them"} in Settings
      </span>
    );
  }
  const names = trackers.map((t) => t.label).join(", ");
  async function flip(on: boolean) {
    const r = itemId ? await api.setItemTracking(itemId, !on) : await api.setSeriesTracking(seriesId!, !on);
    setState((s) => ({ ...s, excluded: r.excluded }));
  }
  return (
    <label className="tracking-toggle" title={state.by_series ? "The whole series is kept out of tracking (series page)" : undefined}>
      <input type="checkbox" checked={!state.excluded} disabled={state.by_series} onChange={(e) => void flip(e.target.checked)} />
      {seriesId ? `Sync this series to ${names}` : `Sync to ${names}`}
      {state.by_series && <span className="muted">(off for the series)</span>}
    </label>
  );
}
