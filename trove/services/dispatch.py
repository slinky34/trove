"""Routes a request to whatever fulfils it, and follows it to completion.

* book / audiobook -> Trove's built-in book sources (trove/sources/books.py)
* manga            -> Trove's built-in MangaDex downloader (trove/sources/manga.py)

Lifecycle: pending -> approved -> processing -> available
                                   \\-> failed (with a note; admin can retry)
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trove import activity
from trove.models import Item, Library, MediaRequest, MediaType, Series, SourceFollow
from trove.services.errors import ServiceError, ServiceNotConnected
from trove.sources import books, mangadex
from trove.sources import manga as manga_dl
from trove.sources import settings as source_settings

log = logging.getLogger(__name__)

_MEDIA_FOR_KIND = {
    "book": MediaType.BOOK,
    "audiobook": MediaType.AUDIOBOOK,
    "manga": MediaType.COMIC,
}


async def capabilities(session: AsyncSession) -> dict[str, Any]:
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
        "manga": {
            "search": "mangadex",
            "fulfil": bool(await source_settings.manga_library(session, create=False)),
        },
    }


async def search(session: AsyncSession, kind: str, q: str) -> dict[str, Any]:
    if kind in ("book", "audiobook"):
        cfg = await source_settings.load(session)
        results, errors = await books.search(cfg, kind, q)
        return {
            "source": ", ".join(books.enabled_sources(cfg, kind)) or "Open Library",
            "results": results,
            "errors": errors,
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
    request_id = req.id
    if books.is_busy(request_id):
        return
    with books.busy(request_id) as entry:
        try:
            await _fulfil(session, req, entry)
        except Exception as exc:  # noqa: BLE001
            if not entry.get("cancelled"):
                raise
            if not isinstance(exc, activity.Cancelled):
                log.warning("request %s failed while it was being canceled: %s", request_id, exc)
        if entry.get("cancelled"):
            await session.rollback()
            await session.execute(update(MediaRequest).where(MediaRequest.id == request_id, MediaRequest.status != "declined")
                                  .values(status="canceled", note="Canceled"))
            await session.commit()
            if entry.get("client"):  # it took it just as it was canceled: take it out again
                try:
                    await books.remove_from_client(await source_settings.load(session), *entry["client"])
                except books.BookSourceError as exc:
                    log.warning("couldn't take request %s out again: %s", request_id, exc)


# Download clients Trove hands a request to, and then waits for.
CLIENTS = ("qbittorrent", "sabnzbd")


async def cancel(session: AsyncSession, req: MediaRequest, status: str = "canceled", note: str = "Canceled") -> bool:
    """Stop a request wherever it is. False when its files are in the library already:
    then it only stops being followed."""
    running = books.stop(req.id)
    if running == "saved" or (
            req.status == "processing" and running is None
            and ("(imported)" in (req.service or "") or (req.note or "").startswith("Saved "))):
        req.status = "available"
        req.note = "It had finished downloading before it was canceled. You can delete it from its own page."
        await session.commit()
        return False
    service, ref, request_id = req.service, req.external_ref, req.id
    waiting = req.status == "processing" and service in CLIENTS and running is None
    if req.kind == "manga":
        # Only what this request started, not a series that was followed before it.
        for row in list(await session.scalars(select(SourceFollow).where(
                SourceFollow.request_id == request_id, SourceFollow.created_at >= req.created_at))):
            await manga_dl.remove_virtual(session, row)
            await session.delete(row)
    req.status, req.note = status, note
    if not waiting:
        await session.commit()
        return True
    # Nothing may import it while the client is asked to drop it.
    with books.busy(request_id, cancelled=True):
        await session.commit()
        try:
            await books.remove_from_client(await source_settings.load(session), service, ref)
        except books.BookSourceError as exc:
            log.warning("couldn't take request %s out of %s: %s", request_id, service, exc)
            req.note = f"{note}. {service} couldn't be reached, so remove it there too."
            await session.commit()
    return True


async def _fulfil(session: AsyncSession, req: MediaRequest, entry: dict[str, Any]) -> None:
    payload: dict[str, Any] = json.loads(req.payload) if req.payload else {}
    try:
        if req.kind in ("book", "audiobook"):
            cfg = await source_settings.load(session)
            await books.fetch(session, cfg, req, payload, entry)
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
            activity.check(entry)  # nothing is committed yet, so the series isn't added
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
    except activity.Cancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        if entry.get("cancelled"):
            raise
        log.exception("fulfilling request %s failed", req.id)
        req.status, req.note = "failed", f"Unexpected error: {exc}"[:1000]
    session.add(req)
    await session.commit()


def _norm(s: str) -> str:
    s = re.sub(r"\s*[\(\[].*?[\)\]]", "", (s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, _norm(a), _norm(b)).ratio()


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


async def check_requests() -> None:
    """Retry approved-but-stalled requests and spot arrivals in libraries."""
    from trove.db import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(MediaRequest.id).where(MediaRequest.status.in_(("approved", "processing")))
        )
        only_free = books.enabled_sources(await source_settings.load(session), "book") == ["gutenberg"]
        asked = False
        for request_id in list(rows.scalars()):
            try:
                # Read afresh: a slow one before it leaves time to cancel or delete this one.
                req = await session.get(MediaRequest, request_id, populate_existing=True)
                if req is None or req.status not in ("approved", "processing"):
                    continue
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
                log.exception("checking request %s failed", request_id)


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
