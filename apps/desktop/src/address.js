"use strict";
/** Turns what someone types into the server's address, or null. No scheme means https for a name, http for a home address. */
function parseAddress(text) {
  let s = String(text || "").trim();
  if (!s || /\s/.test(s)) return null;
  if (!/^https?:\/\//i.test(s)) {
    if (/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) return null;
    const host = s.split(/[/:?#]/)[0].toLowerCase();
    const home = host === "localhost" || s.startsWith("[") || /^\d+\.\d+\.\d+\.\d+$/.test(host) || !host.includes(".") || /\.(local|lan|home|internal|home\.arpa)$/.test(host);
    s = (home ? "http://" : "https://") + s;
  }
  let u;
  try { u = new URL(s); } catch { return null; }
  if (!u.hostname || u.username || u.password) return null;
  let path = u.pathname.replace(/\/+$/, "").replace(/\/api(\/v1)?$/, "");
  return u.origin + path + "/";
}

/** Whether an address belongs to the server, taking any path it's hosted under into account. */
function isServer(url, server) {
  try { const a = new URL(url), b = new URL(server); return a.origin === b.origin && (a.pathname + "/").startsWith(b.pathname); } catch { return false; }
}
module.exports = { parseAddress, isServer };
