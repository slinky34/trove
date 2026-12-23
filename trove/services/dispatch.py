"""Routes a request to whatever fulfils it, and follows it to completion.

* book / audiobook -> Trove's built-in book sources (trove/sources/books.py)
* manga            -> Trove's built-in MangaDex downloader (trove/sources/manga.py)
* music            -> Lidarr or deemix (external services)

Lifecycle: pending -> approved -> processing -> available
                                   \\-> failed (with a note; admin can retry)
"""

from __future__ import annotations

import asyncio
import json
import logging
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import Item, Library, MediaRequest, MediaType, Series
from trove.models.music import Album, MusicArtist, Track
from trove.services.music import Deemix, Lidarr, deezer_search, similar
from trove.services.registry import ServiceError, ServiceNotConnected, ServiceStore
from trove.sources import books, mangadex
from trove.sources import manga as manga_dl
from trove.sources import settings as source_settings

log = logging.getLogger(__name__)

_CLASSES = {"lidarr": Lidarr, "deemix": Deemix}
_MEDIA_FOR_KIND = {
    "book": MediaType.BOOK,
    "audiobook": MediaType.AUDIOBOOK,
    "manga": MediaType.COMIC,
}


async def _client(session: AsyncSession, name: str):
    cfg = await ServiceStore(session).config(name)
    return _CLASSES[name](cfg) if cfg else None


async def test(name: str, cfg: dict[str, Any]) -> str:
    if name not in _CLASSES:
        raise ServiceError(f"Unknown service {name}")
    return await _CLASSES[name](cfg).test()


async def capabilities(session: AsyncSession) -> dict[str, Any]:
    store = ServiceStore(session)
    have = {n for n in _CLASSES if await store.config(n)}
    cfg = await source_settings.load(session)
    book_sources = books.enabled_sources(cfg)
    return {
        "book": {
            # Without a download source, search still works (Open Library) so
            # people can request; requests wait until a source is set up.
            "search": ",".join(book_sources) or "openlibrary",
            "fulfil": bool(book_sources and (cfg.get("book_library_id") or cfg.get("book_folder"))),
        },
        "audiobook": {
            "search": ",".join(s for s in book_sources if s == "prowlarr") or "openlibrary",
            "fulfil": bool("prowlarr" in book_sources and (cfg.get("audiobook_library_id") or cfg.get("audiobook_folder"))),
        },
        "music": {"search": "deezer", "fulfil": bool(have), "services": sorted(have)},
        "manga": {
            "search": "mangadex",
            "fulfil": bool(await source_settings.manga_library(session, create=False)),
        },
    }


async def search(
    session: AsyncSession, kind: str, q: str, music_type: str = "album"
) -> dict[str, Any]:
    if kind in ("book", "audiobook"):
        cfg = await source_settings.load(session)
        results, errors = await books.search(cfg, kind, q)
        return {
            "source": ", ".join(books.enabled_sources(cfg, kind)) or "Open Library",
            "results": results,
            "errors": errors,
        }
    if kind == "music":
        hits = await deezer_search(q, music_type)
        return {
            "source": "deezer",
            "results": [
                {
                    "id": f"deezer:{h['type']}:{h['id']}",
                    "title": h["title"],
                    "creator": h["artist"],
                    "cover": h.get("cover"),
                    "subtitle": h.get("subtitle"),
                    "year": None,
                    "payload": h,
                }
                for h in hits
            ],
        }
    if kind == "manga":
        return await _manga_search(session, q)
    raise ServiceError(f"Unknown request kind {kind}")


async def _manga_search(session: AsyncSession, q: str) -> dict[str, Any]:
    """MangaDex plus every installed extension source, searched together."""
    import asyncio

    from trove.extensions import client as ext
    from trove.extensions.runtime import EngineUnavailable, runtime

    cfg = await source_settings.load(session)
    lang = cfg.get("manga_language") or "en"
    nsfw = bool(cfg.get("manga_nsfw"))
    errors: list[str] = []

    # A pasted link instead of a title.
    link = parse_manga_link(q)
    if link is not None:
        if link.get("mangadex_id"):
            try:
                h = await mangadex.manga(link["mangadex_id"])
            except mangadex.MangaDexError as exc:
                return {"source": "MangaDex", "results": [], "errors": [f"MangaDex: {exc}"]}
            return {"source": "MangaDex", "errors": [], "results": [{
                "id": f"mangadex:{h['id']}", "title": h["title"], "creator": ", ".join(h["authors"][:2]),
                "year": h["year"], "cover": h["cover"], "subtitle": "MangaDex · from your link",
                "payload": {"source": "mangadex", "manga_id": h["id"], "description": h["description"][:400]},
            }]}
        if not link.get("title"):
            return {"source": "link", "results": [], "errors": [link["message"]]}
        q = link["title"]
        errors.append(f'Searched for "{q}" from the link.')

    async def from_mangadex() -> list[dict[str, Any]]:
        try:
            hits = await mangadex.search(q, nsfw=nsfw)
        except mangadex.MangaDexError as exc:
            errors.append(f"MangaDex: {exc}")
            return []
        return [
            {
                "id": f"mangadex:{h['id']}",
                "title": h["title"],
                "creator": ", ".join(h["authors"][:2]),
                "year": h["year"],
                "cover": h["cover"],
                "subtitle": " · ".join(
                    x for x in ("MangaDex", h["kind"], h.get("status"),
                                None if lang in h["languages"] else f"no {lang} chapters") if x
                ),
                "payload": {"source": "mangadex", "manga_id": h["id"],
                            "description": h["description"][:400]},
            }
            for h in hits
        ]

    async def from_extensions() -> list[dict[str, Any]]:
        if not cfg.get("extensions_enabled"):
            return []
        try:
            if not runtime.running:
                from trove.extensions.runtime import ensure_running

                await ensure_running(session)
            hits, errs = await ext.search(q, [x.strip() for x in lang.split(",")], nsfw)
        except (EngineUnavailable, ext.ExtensionError) as exc:
            errors.append(f"Extensions: {exc}")
            return []
        errors.extend(errs[:5])
        return hits

    dex, exts = await asyncio.gather(from_mangadex(), from_extensions())
    results = exts + dex
    if not results and not cfg.get("extensions_enabled"):
        errors.append(
            "Nothing on MangaDex for that. Many licensed manhwa aren't there; turn on manga "
            "extensions in Settings → Sources and add a repository to search more sites."
        )
    sources = ["MangaDex"] + (["extensions"] if cfg.get("extensions_enabled") else [])
    return {"source": " + ".join(sources), "results": results, "errors": errors}


async def fulfil(session: AsyncSession, req: MediaRequest) -> None:
    """Start fulfilling an approved request. Never raises: failures become a note."""
    payload: dict[str, Any] = json.loads(req.payload) if req.payload else {}
    try:
        if req.kind in ("book", "audiobook"):
            cfg = await source_settings.load(session)
            await books.fetch(session, cfg, req, payload)
        elif req.kind == "music":
            lidarr = await _client(session, "lidarr")
            deemix = await _client(session, "deemix")
            # Single songs: deemix (Lidarr only does albums). Albums/artists:
            # Lidarr if present, since it keeps watching for upgrades.
            order = [deemix, lidarr] if payload.get("type") == "track" else [lidarr, deemix]
            service = next((s for s in order if s is not None), None)
            if service is None:
                raise ServiceNotConnected("Approved. Neither Lidarr nor deemix is connected.")
            req.note = await service.request(payload)
            req.service = service.name
            req.status = "processing"
        elif req.kind == "manga":
            cfg = await source_settings.load(session)
            library = await source_settings.manga_library(session)
            if library is None:
                raise ServiceNotConnected(
                    "Approved. Add a comics/manga library (Settings → Libraries → Quick setup)."
                )
            if not payload.get("manga_id"):
                raise ServiceError("This request has no series attached; request it from search")
            source = payload.get("source") or "mangadex"
            row = await manga_dl.follow(
                session,
                library,
                str(payload["manga_id"]),
                cfg.get("manga_language") or "en",
                req.id,
                source=source,
                title=req.title,
                download_mode=str(payload.get("mode") or "all"),
            )
            req.service = "mangadex" if source == "mangadex" else "extension"
            req.external_ref = str(row.id)
            req.status = "processing"
            req.note = "Added to the library" if payload.get("mode") == "none" else "Queued for download"
        else:
            raise ServiceError(f"Unknown request kind {req.kind}")
    except ServiceNotConnected as exc:
        req.status, req.note, req.service = "approved", str(exc), None
    except (ServiceError, books.BookSourceError, manga_dl.MangaError) as exc:
        req.status, req.note = "failed", str(exc)[:1000]
    except Exception as exc:  # noqa: BLE001
        log.exception("fulfilling request %s failed", req.id)
        req.status, req.note = "failed", f"Unexpected error: {exc}"[:1000]
    session.add(req)
    await session.commit()


def _close(a: str, b: str) -> float:
    m = SequenceMatcher(None, a.lower(), b.lower())
    # The quick one is never too low, and spares the slow one for names that are nothing alike.
    quick = m.real_quick_ratio()
    return m.ratio() if quick > 0.8 and m.quick_ratio() > 0.8 else min(quick, 0.8)


def _for_requester(user_id: int):
    """In a library the person who asked can see: not somebody else's private one."""
    libs = Library.__table__
    return Item.library_id.not_in(select(libs.c.id).where(
        libs.c.owner_id.is_not(None), libs.c.owner_id != user_id, libs.c.shared.is_(False)))


async def in_library(session: AsyncSession, req: MediaRequest) -> bool:
    """Does the person who asked already have this, as far as the titles tell?"""
    if req.kind == "music":
        return await _music_here(session, req)
    media_type = _MEDIA_FOR_KIND.get(req.kind)
    if media_type is None:
        return False
    if media_type == MediaType.COMIC:
        rows = await session.execute(
            select(Series.name)
            .join(Item, Item.series_id == Series.id)
            .where(Item.media_type == media_type, _for_requester(req.user_id))
            .distinct()
        )
        names = list(rows.scalars())
        # Thousands of series take a while to compare, so not on the event loop.
        return await asyncio.to_thread(lambda: any(_close(name, req.title) > 0.85 for name in names))
    words = [w for w in req.title.split() if len(w) > 3][:2] or [req.title[:20]]
    stmt = select(Item.title).where(Item.media_type == media_type, _for_requester(req.user_id))
    for w in words:
        stmt = stmt.where(Item.title.ilike(f"%{w}%"))
    rows = await session.execute(stmt.limit(50))
    return any(similar(t, req.title) > 0.8 for t in rows.scalars())


async def _music_here(session: AsyncSession, req: MediaRequest) -> bool:
    """An album or song by the same artist. Without an artist, or for a whole artist, it can't be told."""
    kind = (json.loads(req.payload) if req.payload else {}).get("type", "album")
    if not req.creator or kind not in ("album", "track"):
        return False
    what = Album if kind == "album" else Track
    rows = await session.execute(
        select(what.title, MusicArtist.name)
        .join(MusicArtist, MusicArtist.id == what.artist_id)
        .where(func.lower(what.title).startswith(req.title.lower()[:12], autoescape=True))
        .limit(200)
    )
    return any(similar(title, req.title) > 0.9 and similar(artist, req.creator) > 0.8 for title, artist in rows)


async def check_requests() -> None:
    """Retry approved-but-stalled requests and spot arrivals in libraries."""
    from trove.db import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(MediaRequest).where(MediaRequest.status.in_(("approved", "processing")))
        )
        only_free = books.enabled_sources(await source_settings.load(session), "book") == ["gutenberg"]
        asked = False
        for req in list(rows.scalars()):
            try:
                if req.status == "approved":
                    # Project Gutenberg asks apps to go easy: each is looked for there once, one a round.
                    if only_free and req.kind == "book" and req.service is None:
                        if asked or req.note == books.NOT_FREE:
                            continue
                        asked = True
                    # Only retry ones that were waiting for something to be set up.
                    if req.service is None and await _can_fulfil(session, req.kind):
                        await fulfil(session, req)
                    continue
                if await in_library(session, req):
                    req.status, req.note = "available", "In your library"
            except Exception:  # noqa: BLE001
                log.exception("checking request %s failed", req.id)


async def _can_fulfil(session: AsyncSession, kind: str) -> bool:
    caps = await capabilities(session)
    return bool(caps.get(kind, {}).get("fulfil"))


_IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")


def parse_manga_link(q: str) -> dict[str, str] | None:
    """Make sense of a URL pasted into the manga search.

    Returns None for ordinary text; {"mangadex_id"} for a MangaDex title page;
    {"title"} when a series name can be read from the link's path; otherwise
    {"message"} explaining why the link can't be used.
    """
    import re
    from urllib.parse import unquote, urlparse

    text = q.strip()
    if not re.match(r"^https?://", text, re.I):
        return None
    url = urlparse(text)
    host = (url.hostname or "").lower()
    path = unquote(url.path)
    m = re.search(r"/title/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", path, re.I)
    if host.endswith("mangadex.org") and m:
        return {"mangadex_id": m.group(1).lower()}
    if path.lower().endswith(_IMAGE_EXT) or "/images/" in path.lower():
        return {"message": (
            "That's a link to an image (a cover or a page), not to a series. Search by the series "
            "title, paste the series page's link, or add chapter files yourself with "
            "\"Upload chapters\" on the series page."
        )}
    # The most title-like part of the path: /en/comic/solo-leveling → "solo leveling".
    words = [
        seg for seg in path.split("/")
        if re.search(r"[a-z]{3}", seg, re.I)
        and not re.match(r"(chapter|ch|episode|ep)[-_ .]?\d", seg, re.I)
        and seg.lower() not in {
            "comic", "comics", "manga", "manhwa", "series", "title", "titles", "webtoon", "en",
            "list", "viewer", "episode", "chapter", "read", "detail", "work", "works",
        }
    ]
    if not words:
        return {"message": f"Couldn't find a series name in that {host or 'link'} link. Search by title instead."}
    title = re.sub(r"[-_+]+", " ", max(words, key=len))
    title = re.sub(r"\b(chapter|ch|episode|ep)\s*\d+.*$", "", title, flags=re.I)
    title = re.sub(r"\.\w{2,5}$", "", title).strip()
    return {"title": title} if title else {"message": "Couldn't read a series name from that link."}
