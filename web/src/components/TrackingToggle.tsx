import { useEffect, useState } from "react";

import { api, type Tracker } from "../lib/api";

/** "Sync to Hardcover, StoryGraph" on a book or series page: off keeps it out of every tracker. */
export default function TrackingToggle({ itemId, seriesId, media }: { itemId?: number; seriesId?: number; media: string }) {
  const [trackers, setTrackers] = useState<Tracker[]>([]);
  const [state, setState] = useState<{ excluded: boolean; by_series?: boolean } | null>(null);
  useEffect(() => {
    api.trackers().then((t) => setTrackers(t.filter((x) => x.connected && x.sync && x.media.includes(media)))).catch(() => undefined);
    (itemId ? api.itemTracking(itemId) : api.seriesTracking(seriesId!)).then(setState).catch(() => undefined);
  }, [itemId, seriesId, media]);
  if (!state || trackers.length === 0) return null;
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
