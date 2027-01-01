/** Each library's page opens the way you left it: kept on the server, per person and per library. */
import { api, type Library, type LibraryView } from "./api";

/** Changes made since the libraries were loaded. */
const changed = new Map<number, LibraryView>();
const ALL = "trove.allview";

/** With no library it's Browse all, which this browser remembers by itself. */
export function savedView(library?: Library): LibraryView {
  if (library) return { ...library.my_view, ...changed.get(library.id) };
  try {
    return JSON.parse(localStorage.getItem(ALL) ?? "{}") as LibraryView;
  } catch {
    return {};
  }
}

export function keepView(library: Library | undefined, next: LibraryView) {
  if (library) {
    changed.set(library.id, { ...changed.get(library.id), ...next });
    void api.keepLibraryView(library.id, next).catch(() => undefined);
    return;
  }
  try {
    localStorage.setItem(ALL, JSON.stringify({ ...savedView(), ...next }));
  } catch { /* private mode */ }
}
