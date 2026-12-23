import {
  BarChart3,
  Bookmark,
  BookmarkPlus,
  BookOpen,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Gem,
  Headphones,
  Home,
  Inbox,
  Layers,
  Library as LibraryIcon,
  LibraryBig,
  LogOut,
  Menu,
  Mic,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Flag,
  Search,
  Plus,
  Settings,
  Sparkles,
  Sun,
  UploadCloud,
  Users,
  Highlighter,
  FolderHeart,
  Music,
} from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useNavigationType, useParams } from "react-router-dom";

import ActivityMenu from "./components/Activity";
import Oops from "./components/Oops";
import MusicBar from "./components/MusicBar";
import PlayerBar from "./components/PlayerBar";
import ReadingBar from "./components/ReadingBar";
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
import { type Album, albumCover, type Artist, artistPicture, music, musicPlayer, type Song, useMusic } from "./lib/music";
import { PlayerProvider, usePlayer } from "./lib/player";
import ComicReader from "./pages/ComicReader";
import Dashboard from "./pages/Dashboard";
import ItemDetailPage from "./pages/ItemDetail";
import LibraryPage from "./pages/Library";
import LoginPage from "./pages/Login";
import MusicPages from "./pages/Music";
import { ChoosePasswordPage, JoinPage } from "./pages/Welcome";
import PdfReader from "./pages/PdfReader";
import PodcastsPage from "./pages/Podcasts";
import HighlightsPage from "./pages/Highlights";
import ReaderPage from "./pages/Reader";
import RequestsPage from "./pages/Requests";
import { AuthorPage, AuthorsPage, SeriesBrowsePage, ShelfPage, WantToReadPage } from "./pages/Collections";
import SeriesPage from "./pages/Series";
import MyLibrariesPage from "./pages/MyLibraries";
import UploadPage from "./pages/Upload";
import SettingsPage from "./pages/Settings";
import StatsPage from "./pages/Stats";
import TvPage from "./pages/Tv";
import AboutPage from "./pages/About";
import ArtistPage from "./pages/Artist";

const ICON: Record<MediaType, typeof BookOpen> = {
  book: BookOpen,
  audiobook: Headphones,
  comic: Layers,
  podcast: Mic,
  music: Music,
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
  const [musicIds, setMusicIds] = useState<number[]>([]);
  const [ready, setReady] = useState(false);
  const navigate = useNavigate();
  const { pathname, search } = useLocation();

  // A TV's code opened while signed out is still there after signing in, wherever that ends up.
  useEffect(() => {
    if (!ready || user?.must_change_password) return;
    if (!user) {
      if (pathname === "/tv") sessionStorage.setItem("trove.next", pathname + search);
      return;
    }
    const next = sessionStorage.getItem("trove.next");
    sessionStorage.removeItem("trove.next");
    if (next && pathname !== "/tv") navigate(next, { replace: true });
  }, [ready, user]);

  async function load() {
    if (!auth.access) {
      setReady(true);
      return;
    }
    try {
      const me = await api.me();
      const libs = me.must_change_password ? [] : await api.allLibraries();
      setUser(me);
      setMusicIds(libs.filter((l) => l.media_type === "music" && l.enabled).map((l) => l.id));
      setLibraries(libs.filter((l) => l.media_type !== "music"));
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

  const invite = pathname.match(/^\/invite\/([^/]+)/)?.[1];
  if (invite) {
    const leave = () => navigate("/", { replace: true });
    return <JoinPage token={invite} signedInAs={user?.username} onLeave={leave}
      onJoined={async () => { setUser(null); await load(); leave(); }} />;
  }

  if (user?.must_change_password) {
    return <ChoosePasswordPage user={user} onDone={load} onSignOut={() => { auth.clear(); setUser(null); }} />;
  }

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
      <Shell user={user} libraries={libraries} musicIds={musicIds} reload={load} onSignOut={() => setUser(null)} />
    </PlayerProvider>
  );
}

function Shell({
  user,
  libraries,
  musicIds,
  reload,
  onSignOut,
}: {
  user: User;
  libraries: Library[];
  musicIds: number[];
  reload: () => Promise<void>;
  onSignOut: () => void;
}) {
  const navigate = useNavigate();
  const player = usePlayer();
  const songs = useMusic();
  const hasMusic = musicIds.length > 0;
  // One thing plays at a time: a book and a song each put the other away.
  const { close: closeBook } = player;
  useEffect(() => { if (songs.playing) closeBook(); }, [songs.playing]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (player.playing) musicPlayer.close(); }, [player.playing]);
  const [menuOpen, setMenuOpen] = useState(false);
  const here = useLocation();
  // Any navigation (a tab, a link, back) closes the phone/tablet menu.
  useEffect(() => { setMenuOpen(false); }, [here.key]);
  const [rail, setRail] = useStoredFlag("trove.sidebar.rail", false);
  const [perms, setPerms] = useState<Record<string, boolean>>({});
  useEffect(() => {
    api.myPermissions().then((p) => setPerms(p.permissions)).catch(() => undefined);
  }, [user.id]);

  function signOut() {
    player.close();
    musicPlayer.close();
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
          <div className={`app${player.item || songs.queue.length ? " with-player" : ""}`}>
            {menuOpen && <div className="sidebar-scrim" onClick={() => setMenuOpen(false)} aria-hidden="true" />}
            <aside className={`sidebar${menuOpen ? " open" : ""}${rail ? " rail" : ""}`} onClick={() => setMenuOpen(false)}>
              <div className="brand">
                <div className="brand-mark"><Gem size={17} /></div>
                <h1>Trove</h1>
                <button
                  className="icon ghost rail-toggle"
                  title={rail ? "Expand sidebar" : "Collapse sidebar"}
                  aria-label={rail ? "Expand sidebar" : "Collapse sidebar"}
                  onClick={(e) => { e.stopPropagation(); setRail(!rail); }}
                >
                  {rail ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}
                </button>
              </div>

              <nav className="nav-primary">
                <NavItem to="/" end icon={Home} label="Home" />
                <NavItem to="/reading" icon={Clock} label="In progress" />
                <NavItem to="/all" icon={LibraryBig} label="Browse all" />
                {hasMusic && <NavItem to="/music" icon={Music} label="Music" />}
                <NavItem to="/authors" icon={Users} label="Authors" />
                <NavItem to="/series-all" icon={LibraryIcon} label="Series" />
                <NavItem to="/want-to-read" icon={BookmarkPlus} label="Want to read" />
                <NavItem to="/highlights" icon={Highlighter} label="Highlights" />
              </nav>

              <NavSection
                id="libraries"
                label="Libraries"
                rail={rail}
                action={user.is_admin || perms.own_libraries ? (
                  <button className="icon ghost section-add" title="Add a library" aria-label="Add a library"
                    onClick={(e) => { e.stopPropagation(); navigate(user.is_admin ? "/settings?tab=libraries&add=1" : "/my-libraries"); }}>
                    <Plus size={14} />
                  </button>
                ) : undefined}
              >
                {GROUP.flatMap(({ type }) =>
                  libraries
                    .filter((l) => l.media_type === type && l.enabled)
                    .map((library) => (
                      <NavItem
                        key={library.id}
                        to={`/library/${library.id}`}
                        icon={ICON[type]}
                        label={library.name}
                        count={library.item_count}
                        tint={type}
                        emoji={library.icon}
                      />
                    )),
                )}
                {(perms.own_libraries || libraries.some((l) => l.mine)) && (
                  <NavItem to="/my-libraries" icon={FolderHeart} label="My libraries" />
                )}
                {libraries.length === 0 && (
                  <p className="muted small nav-hint">
                    No libraries yet. {user.is_admin ? "Add one in Settings." : "Make your own under My libraries."}
                  </p>
                )}
              </NavSection>

              <ShelfNav user={user} rail={rail} />

              <NavSection id="manage" label="Activity" rail={rail}>
                <NavItem to="/requests" icon={Inbox} label="Requests" />
                {(user.is_admin || perms.upload) && <NavItem to="/upload" icon={UploadCloud} label="Upload" />}
                <NavItem to="/stats" icon={BarChart3} label="Stats" />
              </NavSection>

              <div className="sidebar-foot">
                <nav>
                  <NavItem to="/settings" icon={Settings} label="Settings" />
                </nav>
                {!rail && <VersionLink />}
              </div>
            </aside>

            <div className="content">
              <header className="topbar">
                <button className="icon ghost menu-toggle" onClick={() => setMenuOpen((o) => !o)} aria-label="Menu">
                  <Menu size={20} />
                </button>
                <HistoryButtons />
                <GlobalSearch hasMusic={hasMusic} />
                <ActivityMenu />
                <UserMenu user={user} onSignOut={signOut} />
              </header>
              <main className="main">
                <Oops at={here.pathname}>
                <Routes>
                  <Route path="/" element={<Dashboard libraries={libraries} user={user} />} />
                  <Route path="/all" element={<LibraryPage />} />
                  <Route path="/reading" element={<LibraryPage readingOnly />} />
                  <Route path="/library/:libraryId" element={<LibraryRoute libraries={libraries} musicIds={musicIds} isAdmin={user.is_admin} />} />
                  <Route path="/item/:itemId" element={<ItemDetailPage user={user} />} />
                  <Route path="/series/:seriesId" element={<SeriesPage user={user} />} />
                  <Route path="/shelf/:shelfId" element={<ShelfPage user={user} />} />
                  <Route path="/want-to-read" element={<WantToReadPage />} />
                  <Route path="/my-libraries" element={<MyLibrariesPage onChanged={reload} />} />
                  <Route path="/upload" element={<UploadPage />} />
                  <Route path="/authors" element={<AuthorsPage user={user} />} />
                  <Route path="/series-all" element={<SeriesBrowsePage />} />
                  <Route path="/highlights" element={<HighlightsPage />} />
                  <Route path="/stats" element={<StatsPage />} />
                  <Route path="/tv" element={<TvPage user={user} />} />
                  <Route path="/about" element={<AboutPage />} />
                  <Route path="/music/artist/:artistId" element={<ArtistPage />} />
                  <Route path="/music/*" element={<MusicPages isAdmin={user.is_admin} />} />
                  <Route path="/author/:authorId" element={<AuthorPage user={user} />} />
                  <Route path="/podcasts" element={<Navigate to="/requests?tab=podcasts" replace />} />
                  <Route path="/podcasts/:feedId" element={<PodcastsPage user={user} libraries={libraries} onLibrariesChanged={reload} />} />
                  <Route path="/requests" element={<RequestsPage user={user} libraries={libraries} onLibrariesChanged={reload} />} />
                  <Route path="/settings" element={<SettingsPage user={user} onLibrariesChanged={reload} />} />
                  <Route path="*" element={<Navigate to="/" replace />} />
                </Routes>
                </Oops>
              </main>
            </div>
            {player.item ? <PlayerBar /> : <MusicBar />}
            <ReadingBar />
            <MobileTabs music={hasMusic} onMore={() => setMenuOpen((o) => !o)} />
          </div>
        }
      />
    </Routes>
  );
}

/** Phones: a tab bar along the bottom (like an app) instead of reaching for the menu. */
function MobileTabs({ onMore, music }: { onMore: () => void; music: boolean }) {
  const tabs = [
    { to: "/", icon: Home, label: "Home", end: true },
    { to: "/reading", icon: Clock, label: "Reading" },
    { to: "/all", icon: LibraryBig, label: "Browse" },
    ...(music ? [{ to: "/music", icon: Music, label: "Music" }] : []),
  ];
  return (
    <nav className="mobile-tabs" aria-label="Main">
      {tabs.map((t) => (
        <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => (isActive ? "on" : "")}>
          <t.icon size={22} />
          <span>{t.label}</span>
        </NavLink>
      ))}
      <button type="button" onClick={() => { window.scrollTo({ top: 0 }); window.dispatchEvent(new Event("trove:search")); }}>
        <Search size={22} />
        <span>Search</span>
      </button>
      <button type="button" onClick={onMore}>
        <Menu size={22} />
        <span>More</span>
      </button>
    </nav>
  );
}

function ShelfNav({ user, rail }: { user: User; rail: boolean }) {
  const [shelves, setShelves] = useState<Shelf[]>([]);
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();
  const load = () => api.shelves().then(setShelves).catch(() => undefined);
  useEffect(() => {
    void load();
    window.addEventListener("trove:shelves-changed", load);
    return () => window.removeEventListener("trove:shelves-changed", load);
  }, []);
  const pinned = shelves.filter((s) => s.pinned);
  return (
    <>
      <NavSection
        id="shelves"
        label="Shelves"
        rail={rail}
        action={
          <button className="icon ghost section-add" title="New shelf" aria-label="New shelf" onClick={(e) => { e.stopPropagation(); setCreating(true); }}>
            <Plus size={14} />
          </button>
        }
      >
        {pinned.map((s) => (
          <NavItem key={s.id} to={`/shelf/${s.id}`} icon={s.smart ? Sparkles : Bookmark} label={s.name} count={s.count} />
        ))}
        {pinned.length === 0 && !rail && (
          <span className="muted small nav-hint">
            {shelves.length === 0 ? "Group books on shelves, or make smart shelves that fill themselves." : "Pin a shelf to keep it here."}
          </span>
        )}
      </NavSection>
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
    </>
  );
}

/** A boolean kept in localStorage (a per-browser convenience, so it never blocks rendering). */
function useStoredFlag(key: string, initial: boolean): [boolean, (v: boolean) => void] {
  const [value, setValue] = useState<boolean>(() => {
    try {
      const raw = localStorage.getItem(key);
      return raw === null ? initial : raw === "1";
    } catch {
      return initial;
    }
  });
  const set = (v: boolean) => {
    setValue(v);
    try {
      localStorage.setItem(key, v ? "1" : "0");
    } catch {
      /* storage unavailable: keep it for this visit only */
    }
  };
  return [value, set];
}

/** One sidebar link: icon (optionally on a media-type tint), label, count. */
function NavItem({
  to,
  icon: Icon,
  label,
  count,
  tint,
  end,
  emoji,
}: {
  to: string;
  icon: typeof BookOpen;
  label: string;
  count?: number;
  tint?: MediaType;
  end?: boolean;
  emoji?: string | null;
}) {
  return (
    <NavLink to={to} end={end} title={label}>
      <span className={`nav-icon${tint ? ` tint-${tint}` : ""}${emoji ? " emoji" : ""}`}>{emoji ? emoji : <Icon size={tint ? 14 : 17} />}</span>
      <span className="nav-label">{label}</span>
      {count !== undefined && <span className="count">{count}</span>}
    </NavLink>
  );
}

/** A titled, collapsible group of sidebar links; its open state is remembered. */
function NavSection({
  id,
  label,
  rail,
  action,
  children,
}: {
  id: string;
  label: string;
  rail: boolean;
  action?: ReactNode;
  children: ReactNode;
}) {
  const [collapsed, setCollapsed] = useStoredFlag(`trove.sidebar.${id}.collapsed`, true);
  const open = rail || !collapsed;
  return (
    <div className={`nav-section${open ? "" : " collapsed"}`}>
      <div className="section">
        <button
          className="section-toggle"
          aria-expanded={open}
          onClick={(e) => { e.stopPropagation(); setCollapsed(!collapsed); }}
        >
          <ChevronDown size={13} className="chev" />
          <span>{label}</span>
        </button>
        {action}
      </div>
      {open && <nav>{children}</nav>}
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
          <NavLink className="search-hit" to="/about?report=1" onClick={() => setOpen(false)}><Flag size={16} /> Report a problem</NavLink>
          <a className="search-hit" href="#" onClick={(e) => { e.preventDefault(); onSignOut(); }}><LogOut size={16} /> Sign out</a>
        </div>
      )}
    </div>
  );
}

const SWATCH: Record<string, string> = {
  red: "#fa2d48", violet: "#8b7cf6", blue: "#5b9cff", teal: "#2dd4bf", green: "#4ade80", amber: "#f5a524", rose: "#f472b6",
};

/** A library's page. Music has pages of its own, and a library can be gone. */
function LibraryRoute({ libraries, musicIds, isAdmin }: { libraries: Library[]; musicIds: number[]; isAdmin: boolean }) {
  const { libraryId } = useParams();
  if (musicIds.some((id) => String(id) === libraryId)) return <Navigate to="/music" replace />;
  if (!libraries.some((l) => String(l.id) === libraryId)) {
    return <div className="notice">This library was removed, or it isn't shared with you. <Link to="/">Go home</Link></div>;
  }
  return <LibraryPage libraries={libraries} isAdmin={isAdmin} />;
}

const NO_MUSIC = { artists: [] as Artist[], albums: [] as Album[], tracks: [] as Song[] };

/** Top-bar search across items, series and music, with keyboard navigation. */
function GlobalSearch({ hasMusic }: { hasMusic: boolean }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Item[]>([]);
  const [series, setSeries] = useState<SeriesCard[]>([]);
  const [heard, setHeard] = useState(NO_MUSIC);
  const [searched, setSearched] = useState("");
  const box = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (q.trim().length < 2) {
      setItems([]);
      setSeries([]);
      setHeard(NO_MUSIC);
      return;
    }
    let old = false; // an answer to what was typed before this
    const t = setTimeout(() => {
      const found = <T,>(ask: Promise<T>, none: T, show: (r: T) => void) => ask.catch(() => none).then((r) => { if (!old) show(r); });
      void Promise.all([
        found(api.items({ q, limit: 8 }).then((p) => p.items), [], setItems),
        found(api.seriesList({ q, limit: 5 }).then((p) => p.items), [], setSeries),
        found(hasMusic ? music.search(q) : Promise.resolve(NO_MUSIC), NO_MUSIC, setHeard),
      ]).then(() => { if (!old) setSearched(q); });
    }, 200);
    return () => { old = true; clearTimeout(t); };
  }, [q, hasMusic]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        box.current?.querySelector("input")?.focus();
      }
    }
    // The phone tab bar's Search tab.
    const focus = () => box.current?.querySelector("input")?.focus();
    window.addEventListener("keydown", onKey);
    window.addEventListener("trove:search", focus);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("trove:search", focus);
    };
  }, []);

  function go(path: string) {
    setOpen(false);
    setQ("");
    navigate(path);
  }

  const show = open && q.trim().length >= 2;
  const heardAny = heard.artists.length + heard.albums.length + heard.tracks.length > 0;
  return (
    // Safari (iPad, iPhone) doesn't move focus to a tapped link, so the blur
    // carries no relatedTarget: closing straight away unmounted the results
    // before the tap landed, and tapping a result did nothing. Taps on the
    // results keep focus in the box, and closing waits a moment.
    <div className="search-box" ref={box} onBlur={(e) => {
      if (box.current?.contains(e.relatedTarget as Node)) return;
      window.setTimeout(() => { if (!box.current?.contains(document.activeElement)) setOpen(false); }, 250);
    }}>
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
          if (e.key === "Enter" && searched === q) {
            if (items[0]) go(`/item/${items[0].id}`);
            else if (series[0]) go(`/series/${series[0].id}`);
            else if (heardAny) go(`/music/search?q=${encodeURIComponent(q.trim())}`);
          }
        }}
        placeholder="Search your library…  ⌘K"
      />
      {show && (
        <div className="search-results" onMouseDown={(e) => e.preventDefault()}>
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
          {heardAny && <div className="group">Music</div>}
          {heard.artists.slice(0, 3).map((a) => (
            <MusicHit key={`r${a.id}`} to={`/music/artist/${a.id}`} go={go} picture={artistPicture(a)} title={a.name} sub="Artist" round />
          ))}
          {heard.albums.slice(0, 4).map((a) => (
            <MusicHit key={`l${a.id}`} to={`/music/album/${a.id}`} go={go} picture={albumCover(a.id, a.cover, 100)} title={a.title} sub={`Album · ${a.artist}`} />
          ))}
          {heard.tracks.slice(0, 5).map((t) => (
            <MusicHit key={`t${t.id}`} to={`/music/album/${t.album_id}`} go={go} picture={albumCover(t.album_id, t.cover, 100)} title={t.title} sub={`Song · ${t.artist}`} />
          ))}
          {heardAny && (
            <a className="search-hit small" href={`#/music/search?q=${encodeURIComponent(q.trim())}`}
              onClick={(e) => { e.preventDefault(); go(`/music/search?q=${encodeURIComponent(q.trim())}`); }}>All music for “{q.trim()}”</a>
          )}
          {items.length === 0 && series.length === 0 && !heardAny && (
            <div className="muted small" style={{ padding: 12 }}>{searched === q ? "No matches." : "Searching…"}</div>
          )}
        </div>
      )}
    </div>
  );
}

function MusicHit({ to, go, picture, title, sub, round }: { to: string; go: (path: string) => void; picture: string | null; title: string; sub: string; round?: boolean }) {
  const shape = { height: 32, borderRadius: round ? 99 : 4 };
  return (
    <a className="search-hit" href={`#${to}`} onClick={(e) => { e.preventDefault(); go(to); }}>
      {picture ? <img src={picture} alt="" style={shape} /> : <div className="ph" style={shape} />}
      <div style={{ minWidth: 0 }}>
        <div className="t">{title}</div>
        <div className="s">{sub}</div>
      </div>
    </a>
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
