import {
  BarChart3,
  Bookmark,
  BookmarkPlus,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Gem,
  Headphones,
  Home,
  Inbox,
  Layers,
  LibraryBig,
  LogOut,
  Menu,
  Mic,
  Moon,
  Search,
  Plus,
  Settings,
  Sparkles,
  Sun,
  UploadCloud,
  Users,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate, useNavigationType } from "react-router-dom";

import ActivityMenu from "./components/Activity";
import PlayerBar from "./components/PlayerBar";
import { ShelfDialog } from "./components/Shelves";
import {
  AUTH_LOST_EVENT,
  api,
  auth,
  coverUrl,
  type Item,
  type Library,
  type MediaType,
  seriesCoverUrl,
  type SeriesCard,
  type Shelf,
  type User,
} from "./lib/api";
import { ACCENTS, applyTheme, currentAccent, currentTheme } from "./lib/theme";
import { PlayerProvider, usePlayer } from "./lib/player";
import ComicReader from "./pages/ComicReader";
import Dashboard from "./pages/Dashboard";
import ItemDetailPage from "./pages/ItemDetail";
import LibraryPage from "./pages/Library";
import LoginPage from "./pages/Login";
import PdfReader from "./pages/PdfReader";
import PodcastsPage from "./pages/Podcasts";
import ReaderPage from "./pages/Reader";
import RequestsPage from "./pages/Requests";
import { AuthorPage, AuthorsPage, ShelfPage, WantToReadPage } from "./pages/Collections";
import SeriesPage from "./pages/Series";
import UploadPage from "./pages/Upload";
import SettingsPage from "./pages/Settings";
import StatsPage from "./pages/Stats";
import AboutPage from "./pages/About";
import ArtistPage from "./pages/Artist";

const ICON: Record<MediaType, typeof BookOpen> = {
  book: BookOpen,
  audiobook: Headphones,
  comic: Layers,
  podcast: Mic,
};
const GROUP: { type: MediaType; label: string }[] = [
  { type: "book", label: "Books" },
  { type: "audiobook", label: "Audiobooks" },
  { type: "comic", label: "Comics & manga" },
  { type: "podcast", label: "Podcasts" },
];

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [libraries, setLibraries] = useState<Library[]>([]);
  const [ready, setReady] = useState(false);
  const navigate = useNavigate();

  async function load() {
    if (!auth.access) {
      setReady(true);
      return;
    }
    try {
      const [me, libs] = await Promise.all([api.me(), api.libraries()]);
      setUser(me);
      setLibraries(libs);
    } catch {
      auth.clear();
    } finally {
      setReady(true);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  // Any request can discover the session is gone; drop to the login screen
  // rather than leaving the authenticated shell up with an error in it.
  useEffect(() => {
    function onAuthLost() {
      setUser(null);
      setLibraries([]);
      navigate("/login");
    }
    window.addEventListener(AUTH_LOST_EVENT, onAuthLost);
    return () => window.removeEventListener(AUTH_LOST_EVENT, onAuthLost);
  }, [navigate]);

  if (!ready) return <div className="centered muted">Loading…</div>;

  if (!user) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage onAuthenticated={load} />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }

  return (
    <PlayerProvider>
      <Shell user={user} libraries={libraries} reload={load} onSignOut={() => setUser(null)} />
    </PlayerProvider>
  );
}

function Shell({
  user,
  libraries,
  reload,
  onSignOut,
}: {
  user: User;
  libraries: Library[];
  reload: () => Promise<void>;
  onSignOut: () => void;
}) {
  const navigate = useNavigate();
  const player = usePlayer();
  const [menuOpen, setMenuOpen] = useState(false);
  const [perms, setPerms] = useState<Record<string, boolean>>({});
  useEffect(() => {
    api.myPermissions().then((p) => setPerms(p.permissions)).catch(() => undefined);
  }, [user.id]);

  function signOut() {
    player.close();
    auth.clear();
    onSignOut();
    navigate("/login");
  }

  return (
    <Routes>
      {/* Readers are full-screen, so they sit outside the app layout. */}
      <Route path="/read/:itemId" element={<ReaderPage />} />
      <Route path="/comic/:itemId" element={<ComicReader />} />
      <Route path="/pdf/:itemId" element={<PdfReader />} />
      <Route
        path="*"
        element={
          <div className={`app${player.item ? " with-player" : ""}`}>
            <aside className={`sidebar${menuOpen ? " open" : ""}`} onClick={() => setMenuOpen(false)}>
              <div className="brand">
                <div className="brand-mark"><Gem size={18} /></div>
                <h1>Trove</h1>
              </div>
              <nav>
                <NavLink to="/" end><Home size={18} /> Home</NavLink>
                <NavLink to="/all"><LibraryBig size={18} /> Browse all</NavLink>
                <NavLink to="/want-to-read"><BookmarkPlus size={18} /> Want to read</NavLink>
                <NavLink to="/authors"><Users size={18} /> Authors</NavLink>
                <NavLink to="/stats"><BarChart3 size={18} /> Stats</NavLink>
                <NavLink to="/requests"><Inbox size={18} /> Requests</NavLink>
                {(user.is_admin || perms.upload) && <NavLink to="/upload"><UploadCloud size={18} /> Upload</NavLink>}
              </nav>

              <ShelfNav user={user} />

              {GROUP.map(({ type, label }) => {
                const libs = libraries.filter((l) => l.media_type === type && l.enabled);
                if (libs.length === 0) return null;
                const Icon = ICON[type];
                return (
                  <div key={type}>
                    <div className="section">{label}</div>
                    <nav>
                      {libs.map((library) => (
                        <NavLink key={library.id} to={`/library/${library.id}`}>
                          <Icon size={18} /> <span>{library.name}</span>
                          <span className="count">{library.item_count}</span>
                        </NavLink>
                      ))}
                    </nav>
                  </div>
                );
              })}
              {libraries.length === 0 && (
                <p className="muted small" style={{ padding: "8px 10px" }}>
                  No libraries yet. {user.is_admin ? "Add one in Settings." : "Ask an admin to add one."}
                </p>
              )}

              <div className="sidebar-foot">
                <nav>
                  <NavLink to="/settings"><Settings size={18} /> Settings</NavLink>
                </nav>
                <VersionLink />
              </div>
            </aside>

            <div className="content">
              <header className="topbar">
                <button className="icon ghost menu-toggle" onClick={() => setMenuOpen((o) => !o)} aria-label="Menu">
                  <Menu size={20} />
                </button>
                <HistoryButtons />
                <GlobalSearch />
                <ActivityMenu />
                <UserMenu user={user} onSignOut={signOut} />
              </header>
              <main className="main">
                <Routes>
                  <Route path="/" element={<Dashboard libraries={libraries} user={user} />} />
                  <Route path="/all" element={<LibraryPage />} />
                  <Route path="/reading" element={<LibraryPage readingOnly />} />
                  <Route path="/library/:libraryId" element={<LibraryPage libraries={libraries} />} />
                  <Route path="/item/:itemId" element={<ItemDetailPage user={user} />} />
                  <Route path="/series/:seriesId" element={<SeriesPage user={user} />} />
                  <Route path="/shelf/:shelfId" element={<ShelfPage user={user} />} />
                  <Route path="/want-to-read" element={<WantToReadPage />} />
                  <Route path="/upload" element={<UploadPage />} />
                  <Route path="/authors" element={<AuthorsPage />} />
                  <Route path="/stats" element={<StatsPage />} />
                  <Route path="/about" element={<AboutPage />} />
                  <Route path="/music/artist/:artistId" element={<ArtistPage />} />
                  <Route path="/author/:authorId" element={<AuthorPage user={user} />} />
                  <Route path="/podcasts" element={<Navigate to="/requests?tab=podcasts" replace />} />
                  <Route path="/podcasts/:feedId" element={<PodcastsPage user={user} libraries={libraries} onLibrariesChanged={reload} />} />
                  <Route path="/requests" element={<RequestsPage user={user} libraries={libraries} onLibrariesChanged={reload} />} />
                  <Route path="/settings" element={<SettingsPage user={user} onLibrariesChanged={reload} />} />
                  <Route path="*" element={<Navigate to="/" replace />} />
                </Routes>
              </main>
            </div>
            <PlayerBar />
          </div>
        }
      />
    </Routes>
  );
}

function ShelfNav({ user }: { user: User }) {
  const [shelves, setShelves] = useState<Shelf[]>([]);
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();
  const load = () => api.shelves().then(setShelves).catch(() => undefined);
  useEffect(() => {
    void load();
    window.addEventListener("trove:shelves-changed", load);
    return () => window.removeEventListener("trove:shelves-changed", load);
  }, []);
  return (
    <div>
      <div className="section row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
        <span>Shelves</span>
        <button className="icon ghost" style={{ height: 22, minWidth: 22, padding: 0 }} title="New shelf" onClick={(e) => { e.stopPropagation(); setCreating(true); }}>
          <Plus size={15} />
        </button>
      </div>
      <nav>
        {shelves.filter((s) => s.pinned).map((s) => (
          <NavLink key={s.id} to={`/shelf/${s.id}`}>
            {s.smart ? <Sparkles size={18} /> : <Bookmark size={18} />} <span>{s.name}</span>
            <span className="count">{s.count}</span>
          </NavLink>
        ))}
        {shelves.length === 0 && <span className="muted small" style={{ padding: "4px 10px" }}>Make shelves to group books, or smart shelves that fill themselves.</span>}
      </nav>
      {creating && createPortal(
        <div onClick={(e) => e.stopPropagation()}>
          <ShelfDialog
            isAdmin={user.is_admin}
            onClose={() => setCreating(false)}
            onSaved={(s) => {
              setCreating(false);
              void load();
              navigate(`/shelf/${s.id}`);
            }}
          />
        </div>,
        document.body,
      )}
    </div>
  );
}

function UserMenu({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState(currentTheme());
  const [accent, setAccent] = useState(currentAccent());
  const name = user.display_name ?? user.username;
  useEffect(() => applyTheme(theme, accent), [theme, accent]);
  return (
    <div className="user" style={{ position: "relative" }}>
      <button className="icon ghost" title={theme === "dark" ? "Light mode" : "Dark mode"} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
        {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
      </button>
      <button className="ghost" onClick={() => setOpen((o) => !o)} style={{ padding: "4px 8px 4px 4px" }}>
        <span className="avatar">{name.slice(0, 1).toUpperCase()}</span>
        <span className="small" style={{ fontWeight: 600 }}>{name}</span>
      </button>
      {open && (
        <div className="search-results" style={{ left: "auto", right: 0, width: 240 }} onMouseLeave={() => setOpen(false)}>
          <div className="group">Accent colour</div>
          <div className="row" style={{ padding: "4px 10px 10px", gap: 8 }}>
            {ACCENTS.map((a) => (
              <button
                key={a}
                title={a}
                onClick={() => setAccent(a)}
                className="icon"
                style={{ width: 26, height: 26, minWidth: 26, borderRadius: 99, padding: 0, background: SWATCH[a], outline: a === accent ? "2px solid var(--text)" : "none", outlineOffset: 2 }}
              />
            ))}
          </div>
          <NavLink className="search-hit" to="/settings" onClick={() => setOpen(false)}><Settings size={16} /> Settings</NavLink>
          <a className="search-hit" href="#" onClick={(e) => { e.preventDefault(); onSignOut(); }}><LogOut size={16} /> Sign out</a>
        </div>
      )}
    </div>
  );
}

const SWATCH: Record<string, string> = {
  red: "#fa2d48", violet: "#8b7cf6", blue: "#5b9cff", teal: "#2dd4bf", green: "#4ade80", amber: "#f5a524", rose: "#f472b6",
};

/** Top-bar search across items and series, with keyboard navigation. */
function GlobalSearch() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Item[]>([]);
  const [series, setSeries] = useState<SeriesCard[]>([]);
  const box = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (q.trim().length < 2) {
      setItems([]);
      setSeries([]);
      return;
    }
    const t = setTimeout(() => {
      api.items({ q, limit: 8 }).then((p) => setItems(p.items)).catch(() => setItems([]));
      api.seriesList({ q, limit: 5 }).then((p) => setSeries(p.items)).catch(() => setSeries([]));
    }, 200);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        box.current?.querySelector("input")?.focus();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function go(path: string) {
    setOpen(false);
    setQ("");
    navigate(path);
  }

  const show = open && q.trim().length >= 2;
  return (
    <div className="search-box" ref={box} onBlur={(e) => !box.current?.contains(e.relatedTarget as Node) && setOpen(false)}>
      <Search size={17} />
      <input
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
          if (e.key === "Enter" && items[0]) go(`/item/${items[0].id}`);
        }}
        placeholder="Search your library…  ⌘K"
      />
      {show && (
        <div className="search-results">
          {series.length > 0 && <div className="group">Series</div>}
          {series.map((s) => (
            <a key={`s${s.id}`} className="search-hit" href={`#/series/${s.id}`} onClick={(e) => { e.preventDefault(); go(`/series/${s.id}`); }}>
              <img src={seriesCoverUrl(s.id)} alt="" />
              <div style={{ minWidth: 0 }}>
                <div className="t">{s.name}</div>
                <div className="s">{s.item_count} items</div>
              </div>
            </a>
          ))}
          {items.length > 0 && <div className="group">Titles</div>}
          {items.map((it) => (
            <a key={it.id} className="search-hit" href={`#/item/${it.id}`} onClick={(e) => { e.preventDefault(); go(`/item/${it.id}`); }}>
              {coverUrl(it) ? <img src={coverUrl(it)!} alt="" /> : <div className="ph" />}
              <div style={{ minWidth: 0 }}>
                <div className="t">{it.title}</div>
                <div className="s">{it.authors.join(", ") || it.series_name || it.media_type}</div>
              </div>
            </a>
          ))}
          {items.length === 0 && series.length === 0 && <div className="muted small" style={{ padding: 12 }}>No matches.</div>}
        </div>
      )}
    </div>
  );
}

/** "Trove 0.11.0" in the sidebar; becomes an update badge when a newer release exists. */
function VersionLink() {
  const [info, setInfo] = useState<{ version: string; newer: string | null } | null>(null);
  useEffect(() => {
    api
      .about()
      .then((a) => setInfo({ version: a.version, newer: a.latest?.newer ? a.latest.version : null }))
      .catch(() => undefined);
  }, []);
  if (!info) return null;
  return (
    <NavLink to="/about" className="version-link">
      <span>Trove {info.version}</span>
      {info.newer ? <span className="update-pill">Update v{info.newer}</span> : <span className="muted">What's new</span>}
    </NavLink>
  );
}

/** Back / forward arrows (Apple Music style). React Router keeps the history
 * position in history.state.idx, so Back is disabled on the first page. */
function HistoryButtons() {
  const navigate = useNavigate();
  const location = useLocation();
  const navType = useNavigationType();
  const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
  const [maxIdx, setMaxIdx] = useState(idx);
  useEffect(() => {
    // Opening a new page drops anything you could go forward to.
    setMaxIdx((m) => (navType === "PUSH" ? idx : Math.max(m, idx)));
  }, [location.key, navType, idx]);
  return (
    <div className="history-nav">
      <button className="icon ghost" aria-label="Back" title="Back" disabled={idx <= 0}
        onClick={() => (idx > 0 ? navigate(-1) : navigate("/"))}>
        <ChevronLeft size={20} />
      </button>
      <button className="icon ghost" aria-label="Forward" title="Forward" disabled={idx >= maxIdx}
        onClick={() => navigate(1)}>
        <ChevronRight size={20} />
      </button>
    </div>
  );
}
