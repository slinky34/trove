"""Playlists kept somewhere else: public Spotify, Apple Music and Deezer links, a person's
own Spotify, their Plex server, and the file the Music app on a Mac exports.

Requests for a pasted link only ever go to that service's own address, built from the id in
the link and never to the link itself, so a link can't make the server fetch anything else.

Each playlist comes back as a `Found`; its songs are {title, artist, album, duration
(seconds), key}, where `key` is the song's id there.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import plistlib
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import __version__
from trove.config import get_settings
from trove.models import UserIntegration

log = logging.getLogger(__name__)

# The public pages only answer something that looks like a browser.
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
MOST = 10_000  # songs in one playlist
SPOTIFY = "spotify"
PLEX = "plex"
transport: httpx.AsyncBaseTransport | None = None  # replaced in tests


class CantRead(Exception):
    """Something to tell the person."""


@dataclass
class Found:
    source: str
    ref: str
    name: str
    songs: list[dict] = field(default_factory=list)
    # Only the start of it could be read, so a song that isn't in `songs` may still be there.
    partial: bool = False
    note: str | None = None


def _http(timeout: float = 25, **kw: Any) -> httpx.AsyncClient:
    if transport is not None:
        kw["transport"] = transport
    return httpx.AsyncClient(timeout=timeout, **kw)


def _song(title: Any, artist: Any, album: Any, ms: Any, key: Any) -> dict:
    try:
        seconds = float(ms or 0) / 1000
    except (TypeError, ValueError):
        seconds = 0.0
    return {"title": str(title or "")[:1000].replace("\xa0", " "), "artist": str(artist or "")[:1000].replace("\xa0", " "),
            "album": str(album or "")[:1000], "duration": seconds, "key": str(key or "")[:480]}


# -- links ----------------------------------------------------------------------


def parse_link(url: str) -> tuple[str, str]:
    """(source, reference) for a playlist's link."""
    url = (url or "").strip()
    if m := re.search(r"(?:open\.spotify\.com/(?:intl-[\w-]+/)?(?:embed/)?playlist/|spotify:playlist:)([A-Za-z0-9]{10,40})", url):
        return SPOTIFY, m[1]
    if m := re.search(r"music\.apple\.com/([a-z]{2})/playlist/(?:[^/?#]+/)?(pl\.[A-Za-z0-9.-]{6,80})", url):
        return "apple", f"{m[1]}/{m[2]}"
    if m := re.search(r"deezer\.com/(?:[a-z]{2}/)?playlist/(\d{1,20})", url):
        return "deezer", m[1]
    if re.search(r"deezer\.page\.link|link\.deezer\.com|spotify\.link", url):
        raise CantRead("That's a short share link. Open it, then copy the address your browser shows.")
    raise CantRead("Paste the link of a public Spotify, Apple Music or Deezer playlist.")


async def _page(url: str) -> httpx.Response:
    async with _http(follow_redirects=True, headers={"User-Agent": UA, "Accept-Language": "en"}) as http:
        r = await http.get(url)
    if r.status_code in (400, 404):
        raise CantRead("That playlist doesn't exist, or isn't public.")
    if r.status_code != 200:
        raise CantRead(f"{urlparse(url).hostname} answered with an error ({r.status_code}). Try again later.")
    return r


def _embedded(html: str, script: str) -> Any:
    m = re.search(rf'<script[^>]*id="{script}"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m[1]) if m else None


async def spotify_page(ref: str) -> Found:
    data = _embedded((await _page(f"https://open.spotify.com/embed/playlist/{ref}")).text, "__NEXT_DATA__")
    try:
        entity = data["props"]["pageProps"]["state"]["data"]["entity"]
        songs = [_song(t["title"], t.get("subtitle"), "", t.get("duration"), t.get("uri"))
                 for t in entity.get("trackList") or [] if t.get("title")]
    except (KeyError, TypeError):
        raise CantRead("Couldn't read that Spotify playlist. Is it public?") from None
    partial = len(songs) >= 100
    return Found(SPOTIFY, ref, entity.get("name") or "Spotify playlist", songs, partial,
                 "Spotify shows only a playlist's first 100 songs to people who aren't signed in." if partial else None)


async def apple_page(ref: str) -> Found:
    store, pid = ref.split("/", 1)
    r = await _page(f"https://music.apple.com/{store}/playlist/{quote(pid)}")
    data = _embedded(r.content.decode("utf-8", "replace"), "serialized-server-data")
    name, songs = "Apple Music playlist", []
    try:
        pages = data["data"] if isinstance(data, dict) else data
        for section in pages[0]["data"]["sections"]:
            items = section.get("items") or []
            if section.get("itemKind") == "containerDetailHeaderLockup" and items:
                name = items[0].get("title") or name
            elif section.get("itemKind") == "trackLockup":
                for t in items:
                    if not t.get("title"):
                        continue
                    artist = ", ".join(a.get("title") or "" for a in t.get("subtitleLinks") or []) or t.get("artistName")
                    album = ((t.get("tertiaryLinks") or [{}])[0] or {}).get("title")
                    ids = (t.get("contentDescriptor") or {}).get("identifiers") or {}
                    songs.append(_song(t["title"], artist, album, t.get("duration"), ids.get("storeAdamID")))
    except (KeyError, TypeError, IndexError):
        raise CantRead("Couldn't read that Apple Music playlist. Is it public?") from None
    if not songs:
        raise CantRead("That Apple Music playlist is empty, or isn't public.")
    partial = len(songs) >= 100
    return Found("apple", ref, name, songs, partial,
                 "Apple Music's page shows only a playlist's first 100 songs. The Music app's export has all of them."
                 if partial else None)


async def deezer(ref: str) -> Found:
    data = (await _page(f"https://api.deezer.com/playlist/{ref}")).json()
    if "error" in data:
        raise CantRead("That Deezer playlist doesn't exist, or isn't public.")
    out = Found("deezer", ref, data.get("title") or "Deezer playlist")
    page = data.get("tracks") or {}
    while True:
        out.songs += [_song(t.get("title"), (t.get("artist") or {}).get("name"), (t.get("album") or {}).get("title"),
                            (t.get("duration") or 0) * 1000, t.get("id")) for t in page.get("data") or [] if t.get("title")]
        following = page.get("next")
        if not following or len(out.songs) >= MOST:
            break
        if urlparse(following).hostname != "api.deezer.com":
            break
        page = (await _page(following.replace("http://", "https://"))).json()
    out.partial = len(out.songs) >= MOST
    return out


# -- a person's own Spotify -------------------------------------------------------
# Spotify gives an app (which the server's admin makes) the playlists its signed-in person
# made or helps with. Access has to be renewed by signing in again every six months.

SCOPES = "playlist-read-private playlist-read-collaborative user-library-read"
API = "https://api.spotify.com/v1"
LIKED = "liked"
_spotify_access: dict[int, tuple[str, float]] = {}


def spotify_redirect() -> str:
    return get_settings().external_url.rstrip("/") + "/api/v1/music/spotify/callback"


async def spotify_app(session: AsyncSession) -> tuple[str, str]:
    from trove.sources import settings as source_settings

    cfg = await source_settings.load(session)
    return str(cfg.get("spotify_client_id") or "").strip(), str(cfg.get("spotify_client_secret") or "").strip()


def spotify_consent(client_id: str, state: str) -> str:
    return "https://accounts.spotify.com/authorize?" + urlencode({
        "client_id": client_id, "response_type": "code", "redirect_uri": spotify_redirect(), "scope": SCOPES, "state": state})


async def integration(session: AsyncSession, user_id: int, provider: str) -> UserIntegration | None:
    return await session.scalar(select(UserIntegration).where(
        UserIntegration.user_id == user_id, UserIntegration.provider == provider))


async def keep(session: AsyncSession, user_id: int, provider: str, token: str, name: str, remote_id: str | None = None) -> None:
    row = await integration(session, user_id, provider) or UserIntegration(user_id=user_id, provider=provider)
    row.access_token, row.remote_username = token, (name or "")[:128] or None
    row.remote_user_id = (remote_id or "")[:64] or None
    row.sync_progress, row.enabled, row.last_error = False, True, None
    session.add(row)
    await session.commit()
    _spotify_access.pop(user_id, None)


async def _spotify_token(session: AsyncSession, form: dict[str, str]) -> dict:
    client_id, secret = await spotify_app(session)
    if not client_id or not secret:
        raise CantRead("Spotify isn't set up on this server.")
    basic = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    async with _http() as http:
        r = await http.post("https://accounts.spotify.com/api/token", data=form, headers={"Authorization": f"Basic {basic}"})
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code == 200 and data.get("access_token"):
        return data
    if data.get("error") == "invalid_grant":
        raise CantRead("Spotify needs you to sign in again. It asks for that every six months.")
    raise CantRead(f"Spotify refused: {data.get('error_description') or data.get('error') or r.status_code}")


async def spotify_connect(session: AsyncSession, user_id: int, code: str) -> None:
    data = await _spotify_token(session, {"grant_type": "authorization_code", "code": code, "redirect_uri": spotify_redirect()})
    async with _http() as http:
        r = await http.get(API + "/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    if r.status_code == 403:
        raise CantRead("Spotify only lets people in that the server's admin has added to its Spotify app.")
    me = r.json() if r.status_code == 200 else {}
    if not data.get("refresh_token"):
        raise CantRead("Spotify didn't give lasting access. Try again.")
    await keep(session, user_id, SPOTIFY, data["refresh_token"], me.get("display_name") or me.get("id") or "", me.get("id"))


async def _spotify_get(session: AsyncSession, row: UserIntegration, url: str) -> httpx.Response:
    user_id = row.user_id
    token, until = _spotify_access.get(user_id, ("", 0.0))
    if until < time.time() + 60:
        try:
            data = await _spotify_token(session, {"grant_type": "refresh_token", "refresh_token": row.access_token})
        except CantRead as exc:
            row.last_error = str(exc)
            await session.commit()
            raise
        token = data["access_token"]
        _spotify_access[user_id] = (token, time.time() + float(data.get("expires_in") or 3600))
        if data.get("refresh_token"):
            row.access_token = data["refresh_token"]
        row.last_error = None
        await session.commit()
    async with _http() as http:
        r = await http.get(url, headers={"Authorization": f"Bearer {token}"})
    if r.status_code == 401:
        _spotify_access.pop(user_id, None)
    if r.status_code == 429:
        raise CantRead("Spotify is busy. Try again in a few minutes.")
    return r


async def spotify_lists(session: AsyncSession, row: UserIntegration) -> list[dict]:
    out = [{"ref": LIKED, "name": "Liked songs", "songs": None}]
    url: str | None = API + "/me/playlists?limit=50"
    while url and len(out) < 1000:
        r = await _spotify_get(session, row, url)
        if r.status_code != 200:
            raise CantRead(f"Spotify answered with an error ({r.status_code}).")
        data = r.json()
        for p in data.get("items") or []:
            if p and p.get("id"):
                mine = (p.get("owner") or {}).get("id") == row.remote_user_id or bool(p.get("collaborative"))
                out.append({"ref": p["id"], "name": p.get("name") or "Playlist",
                            "songs": (p.get("items") or p.get("tracks") or {}).get("total"),
                            # Only what its public page shows can be read of someone else's.
                            "note": None if mine else "Someone else's: only its first 100 songs"})
        url = data.get("next") if str(data.get("next") or "").startswith(API + "/") else None
    return out


async def spotify(session: AsyncSession, user_id: int, ref: str) -> Found:
    row = await integration(session, user_id, SPOTIFY)
    if row is None:
        if ref == LIKED:
            raise CantRead("Connect Spotify to bring over your liked songs.")
        return await spotify_page(ref)
    out = Found(SPOTIFY, ref, "Liked songs")
    if ref != LIKED:
        r = await _spotify_get(session, row, f"{API}/playlists/{quote(ref)}")
        if r.status_code in (403, 404):
            return await spotify_page(ref)
        if r.status_code != 200:
            raise CantRead(f"Spotify answered with an error ({r.status_code}).")
        out.name = r.json().get("name") or "Spotify playlist"
    url: str | None = f"{API}/me/tracks?limit=50" if ref == LIKED else f"{API}/playlists/{quote(ref)}/items?limit=50"
    while url and len(out.songs) < MOST:
        r = await _spotify_get(session, row, url)
        if r.status_code in (403, 404) and ref != LIKED:
            return await spotify_page(ref)  # someone else's, or one of Spotify's own
        if r.status_code != 200:
            raise CantRead(f"Spotify answered with an error ({r.status_code}).")
        data = r.json()
        for it in data.get("items") or []:
            t = it.get("item") or it.get("track") or {}
            if t.get("name") and t.get("type", "track") == "track":
                out.songs.append(_song(t["name"], ", ".join(a.get("name") or "" for a in t.get("artists") or []),
                                       (t.get("album") or {}).get("name"), t.get("duration_ms"), t.get("uri")))
        url = data.get("next") if str(data.get("next") or "").startswith(API + "/") else None
    out.partial = len(out.songs) >= MOST
    return out


# -- Plex ----------------------------------------------------------------------------


def _plex_headers(token: str | None = None) -> dict[str, str]:
    # The same for this server every time, so Plex lists it once among a person's devices.
    ident = hashlib.sha256(b"plex client\0" + get_settings().secret_key.encode()).hexdigest()[:32]
    out = {"Accept": "application/json", "X-Plex-Product": "Trove", "X-Plex-Version": __version__,
           "X-Plex-Client-Identifier": ident}
    return out | ({"X-Plex-Token": token} if token else {})


async def plex_start() -> dict:
    """{id, code, url}: the person approves at `url`, and then `plex_finish` has their token."""
    headers = _plex_headers()
    async with _http() as http:
        r = await http.post("https://plex.tv/api/v2/pins", params={"strong": "true"}, headers=headers)
    if r.status_code >= 400:
        raise CantRead(f"Plex answered with an error ({r.status_code}).")
    d = r.json()
    url = "https://app.plex.tv/auth#?" + urlencode({
        "clientID": headers["X-Plex-Client-Identifier"], "code": d["code"], "context[device][product]": "Trove"})
    return {"id": d["id"], "code": d["code"], "url": url}


async def plex_finish(pin: dict) -> dict | None:
    """{token, name} once they've said yes, else None."""
    async with _http() as http:
        r = await http.get(f"https://plex.tv/api/v2/pins/{pin['id']}", params={"code": pin["code"]}, headers=_plex_headers())
        if r.status_code == 404:
            raise CantRead("That took too long. Start again.")
        token = r.json().get("authToken") if r.status_code == 200 else None
        if not token:
            return None
        me = await http.get("https://plex.tv/api/v2/user", headers=_plex_headers(token))
    d = me.json() if me.status_code == 200 else {}
    return {"token": token, "name": d.get("friendlyName") or d.get("username") or d.get("title") or ""}


async def _plex_servers(token: str) -> list[dict]:
    async with _http() as http:
        r = await http.get("https://plex.tv/api/v2/resources", params={"includeHttps": 1}, headers=_plex_headers(token))
    if r.status_code == 401:
        raise CantRead("Plex needs you to sign in again.")
    if r.status_code != 200:
        raise CantRead(f"Plex answered with an error ({r.status_code}).")
    return [s for s in r.json() if "server" in str(s.get("provides")) and s.get("clientIdentifier")]


async def _plex_address(server: dict) -> str | None:
    """An address of this Plex server that Trove can reach. The token is only sent to one
    that says it's the server Plex told us about."""
    links = sorted(server.get("connections") or [], key=lambda c: (bool(c.get("relay")), not c.get("local"),
                                                                   c.get("protocol") != "https"))
    async with _http(4) as http:
        for c in links[:12]:
            uri = str(c.get("uri") or "").rstrip("/")
            if not uri.startswith(("https://", "http://")):
                continue
            try:
                r = await http.get(uri + "/identity", headers={"Accept": "application/json"})
                if r.status_code == 200 and r.json()["MediaContainer"]["machineIdentifier"] == server["clientIdentifier"]:
                    return uri
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue
    return None


async def _plex_get(uri: str, token: str, path: str, **params: Any) -> list[dict]:
    async with _http(60) as http:
        r = await http.get(uri + path, params=params, headers=_plex_headers(token))
    if r.status_code == 404:
        raise CantRead("That playlist isn't on Plex any more.")
    if r.status_code != 200:
        raise CantRead(f"Your Plex server answered with an error ({r.status_code}).")
    return (r.json().get("MediaContainer") or {}).get("Metadata") or []


async def plex_lists(row: UserIntegration) -> list[dict]:
    out, silent = [], []
    servers = await _plex_servers(row.access_token)
    for s in servers:
        uri = await _plex_address(s)
        if uri is None:
            silent.append(s.get("name") or "Plex")
            continue
        for p in await _plex_get(uri, s.get("accessToken") or row.access_token, "/playlists", playlistType="audio"):
            out.append({"ref": f"{s['clientIdentifier']}/{p['ratingKey']}", "name": p.get("title") or "Playlist",
                        "songs": p.get("leafCount"), "note": s.get("name") if len(servers) > 1 else None})
    if not out and silent:
        raise CantRead(f"Trove can't reach your Plex server ({', '.join(silent)}). Is it on?")
    return out


async def plex(session: AsyncSession, user_id: int, ref: str) -> Found:
    row = await integration(session, user_id, PLEX)
    if row is None:
        raise CantRead("Connect Plex first.")
    machine, _, key = ref.partition("/")
    if not key.isdigit():
        raise CantRead("That isn't a Plex playlist.")
    server = next((s for s in await _plex_servers(row.access_token) if s["clientIdentifier"] == machine), None)
    if server is None:
        raise CantRead("That Plex server isn't yours any more.")
    uri = await _plex_address(server)
    if uri is None:
        raise CantRead(f"Trove can't reach your Plex server ({server.get('name') or 'Plex'}). Is it on?")
    token = server.get("accessToken") or row.access_token
    about = await _plex_get(uri, token, f"/playlists/{key}")
    songs = await _plex_get(uri, token, f"/playlists/{key}/items")
    return Found(PLEX, ref, (about[0].get("title") if about else None) or "Plex playlist", [
        # The song's own artist when it differs from the album's, as on a compilation.
        _song(t["title"], t.get("originalTitle") or t.get("grandparentTitle"), t.get("parentTitle"), t.get("duration"), t.get("ratingKey"))
        for t in songs[:MOST] if t.get("title") and t.get("type", "track") == "track"], len(songs) > MOST)


# -- the Music app's export ----------------------------------------------------------


def apple_file(data: Any) -> list[Found]:
    """Every playlist in a file from File > Library > Export (one playlist, or the library)."""
    try:
        root = plistlib.load(data, fmt=plistlib.FMT_XML)
        tracks, lists = root["Tracks"], root["Playlists"]
    except Exception:  # plistlib raises whatever its parser does
        raise CantRead("That isn't a file from the Music app. In Music on a Mac, choose File, Library, "
                       "then Export Playlist with the format XML, or Export Library.") from None
    out = []
    for p in lists:
        # The whole library, its Music and Films sections, and folders aren't playlists.
        if p.get("Master") or p.get("Distinguished Kind") or p.get("Folder") or p.get("Visible") is False:
            continue
        songs = []
        for it in (p.get("Playlist Items") or [])[:MOST]:
            t = tracks.get(str(it.get("Track ID"))) or {}
            if t.get("Name") and not t.get("Has Video") and not t.get("Podcast"):
                songs.append(_song(t["Name"], t.get("Artist") or t.get("Album Artist"), t.get("Album"), t.get("Total Time"),
                                   t.get("Persistent ID") or t.get("Track ID")))
        if songs:
            name = str(p.get("Name") or "Playlist")
            out.append(Found("apple", "file:" + str(p.get("Playlist Persistent ID") or name)[:200], name, songs))
    if not out:
        raise CantRead("There are no playlists with songs in that file.")
    return out


async def read(session: AsyncSession, user_id: int, source: str, ref: str) -> Found:
    try:
        if source == SPOTIFY:
            return await spotify(session, user_id, ref)
        if source == PLEX:
            return await plex(session, user_id, ref)
        if source == "deezer":
            return await deezer(ref)
        if source == "apple" and not ref.startswith("file:"):
            return await apple_page(ref)
    except httpx.HTTPError as exc:
        raise CantRead(f"The server couldn't reach {source.title()}. Try again later.") from exc
    except ValueError as exc:  # an answer that isn't JSON
        raise CantRead(f"{source.title()} gave an answer Trove doesn't understand.") from exc
    raise CantRead("That playlist can't be read again. Bring it in with a new file.")
