"""MangaDex: built-in manga / manhwa / manhua source (official public API).

Search, list chapters, and download chapter pages straight into CBZ files with
a ComicInfo.xml, so the normal scanner picks them up like any other comic.

API notes (https://api.mangadex.org/docs/):
* every request needs a real User-Agent;
* the general API allows ~5 requests/second per IP;
* page images come from an "at-home" server per chapter, which allows ~40
  chapter lookups per minute, so downloads are deliberately paced.
"""

from __future__ import annotations

import asyncio
import io
import logging
import time
import zipfile
from typing import Any
from xml.sax.saxutils import escape

import httpx

log = logging.getLogger(__name__)

API = "https://api.mangadex.org"
COVERS = "https://uploads.mangadex.org/covers"
UA = "Trove/0.2 (self-hosted media server)"
TIMEOUT = httpx.Timeout(30.0, read=60.0)


class MangaDexError(Exception):
    pass


class _Pacer:
    """Minimum spacing between calls, shared by every caller in the process."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            delay = self._last + self.interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()


_api_pacer = _Pacer(0.25)  # 4/s
_athome_pacer = _Pacer(1.6)  # ~37/min


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True)


async def _get(
    client: httpx.AsyncClient, path: str, params: Any = None, pacer: _Pacer = _api_pacer
) -> dict:
    for attempt in range(4):
        await pacer.wait()
        try:
            r = await client.get(API + path, params=params)
        except httpx.HTTPError as exc:
            if attempt == 3:
                raise MangaDexError(f"Couldn't reach MangaDex: {exc}") from exc
            await asyncio.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 429:
            await asyncio.sleep(int(r.headers.get("Retry-After", "10")))
            continue
        if r.status_code >= 400:
            raise MangaDexError(f"MangaDex said {r.status_code}: {r.text[:200]}")
        return r.json()
    raise MangaDexError("MangaDex is rate-limiting us; try again shortly")


def _pick(texts: dict[str, str] | None, *langs: str) -> str:
    texts = texts or {}
    for lang in (*langs, "en", "ja-ro", "ko-ro", "zh-ro"):
        if texts.get(lang):
            return texts[lang]
    return next(iter(texts.values()), "")


def _manga_hit(m: dict) -> dict[str, Any]:
    attrs = m.get("attributes") or {}
    main = attrs.get("title") or {}
    # Prefer an English title; MangaDex's main title is often romanized.
    title = main.get("en") or next(
        (alt["en"] for alt in attrs.get("altTitles") or [] if alt.get("en")), ""
    ) or _pick(main)
    if not title:
        for alt in attrs.get("altTitles") or []:
            title = _pick(alt)
            if title:
                break
    cover = None
    authors = []
    for rel in m.get("relationships") or []:
        if rel.get("type") == "cover_art" and (rel.get("attributes") or {}).get("fileName"):
            cover = f"{COVERS}/{m['id']}/{rel['attributes']['fileName']}.256.jpg"
        if rel.get("type") in ("author", "artist") and (rel.get("attributes") or {}).get("name"):
            name = rel["attributes"]["name"]
            if name not in authors:
                authors.append(name)
    origin = attrs.get("originalLanguage") or ""
    kind = {"ko": "Manhwa", "zh": "Manhua", "zh-hk": "Manhua", "ja": "Manga"}.get(origin, "Comic")
    return {
        "id": m["id"],
        "title": title or "Untitled",
        "authors": authors,
        "cover": cover,
        "year": str(attrs.get("year") or "") or None,
        "status": attrs.get("status"),
        "kind": kind,
        "origin": origin,
        "description": _pick(attrs.get("description"))[:1000],
        "languages": attrs.get("availableTranslatedLanguages") or [],
        "tags": [_pick((t.get("attributes") or {}).get("name")) for t in attrs.get("tags") or []],
    }


async def search(q: str, limit: int = 24, nsfw: bool = False) -> list[dict[str, Any]]:
    ratings = ["safe", "suggestive"] + (["erotica", "pornographic"] if nsfw else [])
    params = [("title", q[:200]), ("limit", str(limit)), ("order[relevance]", "desc")]
    params += [("includes[]", x) for x in ("cover_art", "author", "artist")]
    params += [("contentRating[]", r) for r in ratings]
    async with _client() as client:
        data = await _get(client, "/manga", params)
    return [_manga_hit(m) for m in data.get("data") or []]


async def manga(manga_id: str) -> dict[str, Any]:
    params = [("includes[]", x) for x in ("cover_art", "author", "artist")]
    async with _client() as client:
        data = await _get(client, f"/manga/{manga_id}", params)
    return _manga_hit(data["data"])


async def chapters(manga_id: str, language: str = "en") -> list[dict[str, Any]]:
    """Every readable chapter in `language`, one per chapter number (the first
    group to upload it wins), oldest first."""
    out: list[dict[str, Any]] = []
    offset = 0
    async with _client() as client:
        while True:
            params = [
                ("translatedLanguage[]", language),
                ("limit", "500"),
                ("offset", str(offset)),
                ("order[volume]", "asc"),
                ("order[chapter]", "asc"),
                ("includeExternalUrl", "0"),
                ("includeEmptyPages", "0"),
                *[
                    ("contentRating[]", r)
                    for r in ("safe", "suggestive", "erotica", "pornographic")
                ],
                ("includes[]", "scanlation_group"),
            ]
            data = await _get(client, f"/manga/{manga_id}/feed", params)
            batch = data.get("data") or []
            for c in batch:
                a = c.get("attributes") or {}
                if a.get("externalUrl") or not a.get("pages"):
                    continue
                group = next(
                    (
                        (r.get("attributes") or {}).get("name")
                        for r in c.get("relationships") or []
                        if r.get("type") == "scanlation_group"
                    ),
                    None,
                )
                out.append(
                    {
                        "id": c["id"],
                        "chapter": a.get("chapter"),
                        "volume": a.get("volume"),
                        "title": a.get("title") or "",
                        "pages": a.get("pages"),
                        "group": group,
                        "published": a.get("publishAt"),
                    }
                )
            offset += len(batch)
            if not batch or offset >= (data.get("total") or 0):
                break
    seen: set[str] = set()
    unique = []
    for c in out:
        key = c["chapter"] or f"oneshot-{c['id']}"
        if key in seen:
            continue
        seen.add(key)
        unique.append(c)

    def order(c: dict) -> float:
        try:
            return float(c["chapter"])
        except (TypeError, ValueError):
            return 1e9

    return sorted(unique, key=order)


def _comicinfo(series: dict, ch: dict, language: str) -> str:
    rtl = series.get("origin") == "ja"
    fields = {
        "Series": series["title"],
        "Number": ch.get("chapter") or "",
        "Volume": ch.get("volume") or "",
        "Title": ch.get("title") or "",
        "Writer": ", ".join(series.get("authors") or []),
        "Summary": series.get("description") or "",
        "Genre": ", ".join(t for t in series.get("tags") or [] if t),
        "LanguageISO": language,
        "Web": f"https://mangadex.org/chapter/{ch['id']}",
        "PageCount": str(ch.get("pages") or ""),
        "ScanInformation": ch.get("group") or "",
        "Manga": "YesAndRightToLeft" if rtl else "Yes",
    }
    released = parse_release(ch.get("published"))
    if released:
        fields.update(Year=str(released.year), Month=str(released.month), Day=str(released.day))
    body = "".join(f"<{k}>{escape(v)}</{k}>" for k, v in fields.items() if v)
    return f'<?xml version="1.0" encoding="utf-8"?><ComicInfo>{body}</ComicInfo>'


async def download_chapter(
    series: dict, ch: dict, language: str, data_saver: bool = False
) -> bytes:
    """Fetch all pages of one chapter and return a CBZ (zip) in memory."""
    async with _client() as client:
        home = await _get(client, f"/at-home/server/{ch['id']}", pacer=_athome_pacer)
        base = home["baseUrl"]
        info = home["chapter"]
        kind, files = ("data-saver", info["dataSaver"]) if data_saver else ("data", info["data"])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            for index, name in enumerate(files, start=1):
                url = f"{base}/{kind}/{info['hash']}/{name}"
                for attempt in range(3):
                    try:
                        r = await client.get(url)
                        r.raise_for_status()
                        break
                    except httpx.HTTPError as exc:
                        if attempt == 2:
                            raise MangaDexError(f"Page {index} failed: {exc}") from exc
                        await asyncio.sleep(2)
                ext = name.rsplit(".", 1)[-1].lower() if "." in name else "jpg"
                zf.writestr(f"{index:04d}.{ext}", r.content)
            zf.writestr("ComicInfo.xml", _comicinfo(series, ch, language))
    return buf.getvalue()


async def cover_bytes(url: str) -> bytes | None:
    try:
        async with _client() as client:
            r = await client.get(url.replace(".256.jpg", ""))
            r.raise_for_status()
            return r.content
    except httpx.HTTPError:
        return None


def parse_release(value):
    """A MangaDex publishAt / MangaUpdates release_date / ISO string → aware datetime."""
    import datetime as dt

    if not value:
        return None
    try:
        out = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return out if out.tzinfo else out.replace(tzinfo=dt.UTC)
