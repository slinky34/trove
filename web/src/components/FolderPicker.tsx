import { CornerLeftUp, Folder } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";

/** Browse the server's (container's) folders and pick one, Audiobookshelf-style. */
export default function FolderPicker({
  initial = "/",
  onPick,
  onClose,
}: {
  initial?: string;
  onPick: (path: string) => void;
  onClose: () => void;
}) {
  const [path, setPath] = useState(initial);
  const [listing, setListing] = useState<Awaited<ReturnType<typeof api.browse>> | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .browse(path)
      .then((l) => {
        setListing(l);
        setError(null);
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "Can't open that folder"));
  }, [path]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Choose a folder</h3>
        <div className="row">
          <input value={path} onChange={(e) => setPath(e.target.value)} style={{ flex: 1 }} />
        </div>
        {error && <div className="error">{error}</div>}
        <div className="folder-list">
          {listing?.parent && (
            <button className="folder" onClick={() => setPath(listing.parent!)}><CornerLeftUp size={16} /> ..</button>
          )}
          {listing?.entries.map((e) => (
            <button key={e.path} className="folder" onClick={() => setPath(e.path)}>
              <Folder size={16} /> {e.name}
              {e.media_file_count > 0 && (
                <span className="muted"> · {e.media_file_count >= 200 ? "200+" : e.media_file_count} media files</span>
              )}
            </button>
          ))}
          {listing && listing.entries.length === 0 && <p className="muted">No sub-folders.</p>}
        </div>
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button onClick={onClose}>Cancel</button>
          <button className="primary" disabled={!listing} onClick={() => listing && onPick(listing.path)}>
            Use {listing?.path ?? path}
          </button>
        </div>
      </div>
    </div>
  );
}
