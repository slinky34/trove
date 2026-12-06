"""Music requests: search Deezer's public catalogue, fulfil with deemix or Lidarr.

Ported from Jukebox's downloaders. deemix fetches exactly what was picked (a
track or an album). Lidarr works in albums: it adds the album (and its artist,
without monitoring the artist's other albums) and searches for it. An artist
request in Lidarr monitors the whole artist.
"""

from __future__ import annotations

import asyncio
import logging
import re
from difflib import SequenceMatcher
from typing import Any

import httpx

from trove.services.registry import ServiceError

log = logging.getLogger(__name__)
TIMEOUT = httpx.Timeout(30.0)
DEEZER = "https://api.deezer.com"


def _norm(s: str) -> str:
    s = re.sub(r"\s*[\(\[].*?[\)\]]", "", (s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, _norm(a), _norm(b)).ratio()


# -- Deezer search -----------------------------------------------------------


async def deezer_search(q: str, kind: str = "album", limit: int = 20) -> list[dict[str, Any]]:
    """kind: track | album | artist. Returns request-shaped hits."""
    kind = kind if kind in ("track", "album", "artist") else "album"
    path = "/search" if kind == "track" else f"/search/{kind}"
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.get(DEEZER + path, params={"q": q[:200], "limit": limit})
        r.raise_for_status()
        data = r.json().get("data", [])
    out = []
    for d in data:
        if kind == "artist":
            out.append(
                {
                    "type": "artist",
                    "id": d.get("id"),
                    "title": d.get("name", ""),
                    "artist": d.get("name", ""),
                    "cover": d.get("picture_medium"),
                    "link": d.get("link"),
                    "subtitle": f"{d.get('nb_album', 0)} albums",
                }
            )
        elif kind == "album":
            out.append(
                {
                    "type": "album",
                    "id": d.get("id"),
                    "title": d.get("title", ""),
                    "artist": (d.get("artist") or {}).get("name", ""),
                    "artist_id": (d.get("artist") or {}).get("id"),
                    "cover": d.get("cover_medium"),
                    "link": d.get("link"),
                    "subtitle": f"{d.get('nb_tracks', '?')} tracks · {d.get('record_type', 'album')}",
                }
            )
        else:
            album = d.get("album") or {}
            out.append(
                {
                    "type": "track",
                    "id": d.get("id"),
                    "title": d.get("title", ""),
                    "artist": (d.get("artist") or {}).get("name", ""),
                    "artist_id": (d.get("artist") or {}).get("id"),
                    "album": album.get("title", ""),
                    "cover": album.get("cover_medium"),
                    "link": d.get("link"),
                    "subtitle": album.get("title", ""),
                }
            )
    return out


async def deezer_artist(artist_id: int) -> dict[str, Any]:
    """Artist page: profile, top tracks and discography, as request-shaped hits."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        a, top, albums = await asyncio.gather(
            client.get(f"{DEEZER}/artist/{artist_id}"),
            client.get(f"{DEEZER}/artist/{artist_id}/top", params={"limit": 10}),
            client.get(f"{DEEZER}/artist/{artist_id}/albums", params={"limit": 200}),
        )
    for r in (a, top, albums):
        r.raise_for_status()
    info = a.json()
    if info.get("error"):
        raise ServiceError("Deezer has no such artist")
    name = info.get("name", "")
    artist_hit = {"type": "artist", "id": info.get("id"), "title": name, "artist": name,
                  "cover": info.get("picture_xl") or info.get("picture_big"), "link": info.get("link"),
                  "subtitle": f"{info.get('nb_album', 0)} albums"}
    tracks = []
    for d in top.json().get("data", []):
        album = d.get("album") or {}
        tracks.append({"type": "track", "id": d.get("id"), "title": d.get("title", ""), "artist": name,
                       "album": album.get("title", ""), "cover": album.get("cover_medium"), "link": d.get("link"),
                       "subtitle": album.get("title", ""), "duration": d.get("duration")})
    discography = []
    for d in albums.json().get("data", []):
        kind = (d.get("record_type") or "album").lower()
        discography.append({"type": "album", "id": d.get("id"), "title": d.get("title", ""), "artist": name,
                            "cover": d.get("cover_big") or d.get("cover_medium"), "link": d.get("link"),
                            "subtitle": f"{kind} · {(d.get('release_date') or '')[:4]}".strip(" ·"),
                            "record_type": kind, "year": (d.get("release_date") or "")[:4] or None})
    discography.sort(key=lambda x: x.get("year") or "", reverse=True)
    return {"artist": artist_hit, "fans": info.get("nb_fan"), "top": tracks, "albums": discography}


# -- deemix ------------------------------------------------------------------


class Deemix:
    name = "deemix"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.url = cfg["url"].rstrip("/")
        self.arl = cfg["arl"]
        b = str(cfg.get("bitrate") or "")
        self.bitrate = int(b) if b.isdigit() else None

    async def _login(self, client: httpx.AsyncClient) -> None:
        r = await client.post(f"{self.url}/api/loginArl", json={"arl": self.arl, "force": True})
        r.raise_for_status()
        d = r.json() if r.content else {}
        if d.get("status") in (0, False) or d.get("error"):
            raise ServiceError("deemix didn't accept the ARL. It may have expired.")

    async def test(self) -> str:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            try:
                await self._login(client)
            except httpx.HTTPError as e:
                raise ServiceError(f"Couldn't reach deemix: {e}") from e
        return "logged in to Deezer"

    async def request(self, hit: dict[str, Any]) -> str:
        link = hit.get("link")
        if not link:
            raise ServiceError("This request has no Deezer link for deemix to fetch")
        body = {"url": link, "bitrate": self.bitrate}
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            try:
                await self._login(client)
                r = await client.post(f"{self.url}/api/addToQueue", json=body)
                r.raise_for_status()
                d = r.json() if r.content else {}
            except httpx.HTTPError as e:
                raise ServiceError(f"Couldn't reach deemix: {e}") from e
        if d.get("result") is False:
            raise ServiceError(
                f"deemix refused it: {d.get('errid') or d.get('data') or 'unknown error'}"
            )
        return "Sent to deemix"


# -- Lidarr ------------------------------------------------------------------


class Lidarr:
    name = "lidarr"

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.url = cfg["url"].rstrip("/")
        self.h = {"X-Api-Key": cfg["api_key"]}
        self.root = cfg.get("root_folder") or None
        self.quality = cfg.get("quality_profile") or None
        self.metadata = cfg.get("metadata_profile") or None

    async def _api(self, client: httpx.AsyncClient, method: str, path: str, **kw) -> Any:
        try:
            r = await client.request(method, f"{self.url}/api/v1{path}", headers=self.h, **kw)
        except httpx.HTTPError as e:
            raise ServiceError(f"Couldn't reach Lidarr: {e}") from e
        if r.status_code == 401:
            raise ServiceError("Lidarr didn't accept the API key")
        if r.is_error:
            raise ServiceError(f"Lidarr said {r.status_code}: {r.text[:200]}")
        return r.json() if r.content else None

    @staticmethod
    def _pick(items: list[dict], wanted: str | None, what: str) -> dict:
        if wanted:
            for it in items:
                if str(it.get("id")) == str(wanted) or (it.get("name") or it.get("path")) == wanted:
                    return it
            raise ServiceError(f"Lidarr has no {what} called {wanted!r}")
        if not items:
            raise ServiceError(f"Lidarr has no {what} set up yet")
        return items[0]

    async def _defaults(self, client: httpx.AsyncClient) -> dict[str, Any]:
        root = self._pick(await self._api(client, "GET", "/rootfolder"), self.root, "root folder")
        qual = self._pick(
            await self._api(client, "GET", "/qualityprofile"), self.quality, "quality profile"
        )
        meta = self._pick(
            await self._api(client, "GET", "/metadataprofile"), self.metadata, "metadata profile"
        )
        return {
            "rootFolderPath": root["path"],
            "qualityProfileId": qual["id"],
            "metadataProfileId": meta["id"],
        }

    async def test(self) -> str:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            status = await self._api(client, "GET", "/system/status")
            await self._defaults(client)
        return f"Lidarr {status.get('version', '')}".strip()

    async def request(self, hit: dict[str, Any]) -> str:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            if hit.get("type") == "artist":
                return await self._artist(client, hit)
            return await self._album(client, hit)

    async def _artist(self, client: httpx.AsyncClient, hit: dict[str, Any]) -> str:
        name = hit.get("artist") or hit.get("title") or ""
        found = await self._api(client, "GET", "/artist/lookup", params={"term": name}) or []
        best = max(found, key=lambda a: similar(a.get("artistName", ""), name), default=None)
        if not best or similar(best.get("artistName", ""), name) < 0.8:
            raise ServiceError(f"Lidarr couldn't find the artist {name!r}")
        if best.get("id"):
            await self._api(
                client, "POST", "/command", json={"name": "ArtistSearch", "artistId": best["id"]}
            )
            return f"Lidarr is searching for {best['artistName']}"
        best.update(
            await self._defaults(client),
            monitored=True,
            monitorNewItems="all",
            addOptions={"monitor": "all", "searchForMissingAlbums": True},
        )
        await self._api(client, "POST", "/artist", json=best)
        return f"Added {best['artistName']} to Lidarr"

    async def _album(self, client: httpx.AsyncClient, hit: dict[str, Any]) -> str:
        album_name = hit.get("album") if hit.get("type") == "track" else hit.get("title")
        artist_name = hit.get("artist") or ""
        if not album_name:
            raise ServiceError("Don't know which album this is on, so Lidarr can't get it")
        found = (
            await self._api(
                client, "GET", "/album/lookup", params={"term": f"{artist_name} {album_name}"}
            )
            or []
        )
        best, best_s = None, 0.0
        for a in found:
            art = (a.get("artist") or {}).get("artistName", "")
            if artist_name and similar(art, artist_name) < 0.7:
                continue
            s = similar(a.get("title", ""), album_name)
            if s > best_s:
                best, best_s = a, s
        if not best or best_s < 0.6:
            raise ServiceError(f"Lidarr couldn't find the album {album_name!r}")
        title = f"{best.get('title')} by {(best.get('artist') or {}).get('artistName', '?')}"
        if best.get("id"):
            await self._api(
                client, "PUT", "/album/monitor", json={"albumIds": [best["id"]], "monitored": True}
            )
            await self._monitor_artist(client, best.get("artistId"))
            await self._api(
                client, "POST", "/command", json={"name": "AlbumSearch", "albumIds": [best["id"]]}
            )
            return f"Lidarr is searching for {title}"
        d = await self._defaults(client)
        best["monitored"] = True
        best["addOptions"] = {"searchForNewAlbum": True}
        artist = best.get("artist") or {}
        artist.update(
            d,
            monitored=True,
            monitorNewItems="none",
            addOptions={"monitor": "none", "searchForMissingAlbums": False},
        )
        best["artist"] = artist
        added = await self._api(client, "POST", "/album", json=best) or {}
        await self._monitor_artist(client, added.get("artistId"))
        return f"Added {title} to Lidarr"

    async def _monitor_artist(self, client: httpx.AsyncClient, artist_id: Any) -> None:
        """Adding with monitor "none" leaves a new artist unmonitored, and Lidarr
        only grabs albums of monitored artists, so an upcoming album would never
        be fetched on release. Monitor the artist; its other albums stay
        unmonitored (monitorNewItems "none")."""
        if not artist_id:
            return
        artist = await self._api(client, "GET", f"/artist/{artist_id}") or {}
        if artist.get("monitored") is False:
            artist.update(monitored=True, monitorNewItems="none")
            await self._api(client, "PUT", f"/artist/{artist_id}", json=artist)
