import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";

import { AUTH_LOST_EVENT, api, auth, type Library, type User } from "./lib/api";
import ItemDetailPage from "./pages/ItemDetail";
import LibraryPage from "./pages/Library";
import LoginPage from "./pages/Login";
import ReaderPage from "./pages/Reader";
import SettingsPage from "./pages/Settings";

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

  function signOut() {
    auth.clear();
    setUser(null);
    navigate("/login");
  }

  return (
    <Routes>
      {/* The reader is full-screen, so it sits outside the sidebar layout. */}
      <Route path="/read/:itemId" element={<ReaderPage />} />
      <Route
        path="*"
        element={
          <div className="app">
            <aside className="sidebar">
              <h1>Trove</h1>
              <nav>
                <NavLink to="/" end>
                  All items
                </NavLink>
                <NavLink to="/reading">Continue reading</NavLink>
              </nav>

              <div className="section">Libraries</div>
              <nav>
                {libraries.length === 0 && (
                  <span className="muted" style={{ fontSize: 13 }}>
                    None yet — add one in Settings.
                  </span>
                )}
                {libraries.map((library) => (
                  <NavLink key={library.id} to={`/library/${library.id}`}>
                    {library.name}{" "}
                    <span className="muted">({library.item_count})</span>
                  </NavLink>
                ))}
              </nav>

              <div className="section">Account</div>
              <nav>
                <NavLink to="/settings">Settings</NavLink>
                {/* eslint-disable-next-line jsx-a11y/anchor-is-valid */}
                <a href="#" onClick={signOut}>
                  Sign out ({user.display_name ?? user.username})
                </a>
              </nav>
            </aside>

            <main className="main">
              <Routes>
                <Route path="/" element={<LibraryPage />} />
                <Route path="/reading" element={<LibraryPage readingOnly />} />
                <Route path="/library/:libraryId" element={<LibraryPage />} />
                <Route path="/item/:itemId" element={<ItemDetailPage />} />
                <Route
                  path="/settings"
                  element={<SettingsPage user={user} onLibrariesChanged={load} />}
                />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </main>
          </div>
        }
      />
    </Routes>
  );
}
