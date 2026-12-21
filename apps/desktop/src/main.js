"use strict";
/*
 * Trove for Windows and Linux. The server's own web app runs in the window, so it always
 * matches the server; this adds the window, the menu, and remembering which server is yours.
 * The web app gets no bridge into this process. Only the local Connect page has one.
 */
const { app, BrowserWindow, Menu, ipcMain, net, screen, session, shell } = require("electron");
const fs = require("node:fs"), path = require("node:path"), { pathToFileURL } = require("node:url");
const { parseAddress, isServer } = require("./address");

const CONNECT = path.join(__dirname, "connect.html"), CONNECT_URL = pathToFileURL(CONNECT).href;
let win = null, settings = {}, problem = "";
const file = () => path.join(app.getPath("userData"), "settings.json");
function read() { try { settings = JSON.parse(fs.readFileSync(file(), "utf8")) || {}; } catch { settings = {}; } settings.server = parseAddress(settings.server); }
function write() { try { fs.mkdirSync(path.dirname(file()), { recursive: true }); fs.writeFileSync(file() + ".new", JSON.stringify(settings)); fs.renameSync(file() + ".new", file()); } catch (e) { console.error("settings not saved:", e.message); } }

function outside(url) { if (/^(https?|mailto):/i.test(url)) shell.openExternal(url); }
function bounds() {
  const b = settings.bounds; const fallback = { width: 1280, height: 860 };
  if (!b || !(b.width > 300) || !(b.height > 300)) return fallback;
  // A window remembered on a monitor that's gone would open where nobody can see it.
  const seen = screen.getAllDisplays().some(({ workArea: w }) => b.x < w.x + w.width - 80 && b.x + b.width > w.x + 80 && b.y >= w.y - 10 && b.y < w.y + w.height - 80);
  return seen ? { x: b.x, y: b.y, width: b.width, height: b.height } : { width: b.width, height: b.height };
}
function connect(message = "") { problem = message; if (win) win.loadFile(CONNECT); }
function openServer() { if (win && settings.server) win.loadURL(settings.server).catch(() => { /* did-fail-load says why */ }); }

function why(code, text) {
  if (/CERT|SSL/.test(text)) return "The server's security certificate isn't trusted by this computer, so Trove didn't connect.";
  if (code === -105 || code === -137) return "That address wasn't found. Check the spelling.";
  return "Can't reach your server. Check that it's running and that you're on the right network.";
}

function createWindow() {
  win = new BrowserWindow({ ...bounds(), minWidth: 380, minHeight: 480, title: "Trove", backgroundColor: "#0a0d13", show: false, icon: path.join(__dirname, "icon.png"),
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false, spellcheck: false } });
  if (settings.maximized) win.maximize();
  win.once("ready-to-show", () => win.show());
  win.on("close", () => { settings.bounds = win.getNormalBounds(); settings.maximized = win.isMaximized(); write(); });
  win.on("closed", () => { win = null; });
  const web = win.webContents;
  web.setWindowOpenHandler(({ url }) => { if (settings.server && isServer(url, settings.server)) web.loadURL(url); else outside(url); return { action: "deny" }; });
  web.on("will-navigate", (e) => {
    const here = web.getURL();
    // Single sign-on goes server -> provider -> server in this window. The first hop is a redirect,
    // so a link in Trove itself that leads elsewhere still opens in the browser.
    const signingIn = !here.startsWith("file:") && settings.server && !isServer(here, settings.server);
    if (e.url === CONNECT_URL || (settings.server && isServer(e.url, settings.server))) return;
    if (signingIn && /^https?:/i.test(e.url)) return;
    e.preventDefault(); if (!here.startsWith("file:")) outside(e.url);
  });
  web.on("did-fail-load", (_e, code, text, _url, main) => { if (main && code !== -3) connect(why(code, text)); });
  web.on("render-process-gone", (_e, d) => { if (d.reason !== "clean-exit") setTimeout(openServer, 500); });
  if (settings.server) openServer(); else connect();
}

function menu() {
  const go = (d) => { const h = win && win.webContents.navigationHistory; if (!h) return; if (d < 0 && h.canGoBack()) h.goBack(); if (d > 0 && h.canGoForward()) h.goForward(); };
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: "&Trove", submenu: [
      { label: "Home", accelerator: "Alt+Home", click: openServer },
      { label: "Open in browser", click: () => settings.server && shell.openExternal(settings.server) },
      { label: "Change server…", click: () => connect() }, { type: "separator" }, { role: "quit" }] },
    { role: "editMenu" },
    { label: "&View", submenu: [
      { label: "Back", accelerator: "Alt+Left", click: () => go(-1) }, { label: "Forward", accelerator: "Alt+Right", click: () => go(1) }, { role: "reload" }, { type: "separator" },
      { role: "zoomIn" }, { role: "zoomOut" }, { role: "resetZoom" }, { type: "separator" }, { role: "togglefullscreen" }] },
  ]));
}

// Only the Connect page on disk may use these.
const local = (e) => e.senderFrame && e.senderFrame.url.split(/[?#]/)[0] === CONNECT_URL;
ipcMain.handle("state", (e) => local(e) ? { server: settings.server || "", problem } : null);
ipcMain.handle("connect", async (e, text) => {
  if (!local(e)) return null;
  const server = parseAddress(text);
  if (!server) return "That doesn't look like a server address.";
  try {
    const r = await net.fetch(server + "api/v1/auth/status", { signal: AbortSignal.timeout(10000), credentials: "omit" });
    const body = r.ok ? await r.json().catch(() => null) : null;
    if (!body || typeof body.setup_required !== "boolean") return "Something answered at that address, but it isn't Trove.";
  } catch (err) { return why(0, String(err && err.message)); }
  settings.server = server; write(); openServer();
  return "";
});

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.setAppUserModelId("com.omiegfx.trove");
  app.on("second-instance", () => { if (!win) createWindow(); else { if (win.isMinimized()) win.restore(); win.focus(); } });
  app.on("window-all-closed", () => app.quit());
  app.whenReady().then(() => {
    read(); menu();
    const allowed = (p, url) => ["fullscreen", "clipboard-sanitized-write"].includes(p) && !!settings.server && isServer(url, settings.server);
    session.defaultSession.setPermissionRequestHandler((_w, p, done, d) => done(allowed(p, d.requestingUrl)));
    session.defaultSession.setPermissionCheckHandler((_w, p, origin) => allowed(p, settings.server && origin && new URL(settings.server).origin === new URL(origin).origin ? settings.server : origin));
    createWindow();
  });
}
