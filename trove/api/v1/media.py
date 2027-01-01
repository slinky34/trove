"""Reader/player support: comic pages, audio tracks and chapters, dashboard shelves."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import comics
from trove.api.deps import current_user, current_user_or_query_token
from trove.api.v1.items import _progress_map, _to_out
from trove.db import get_session
from trove.homelibs import left_off
from trove.models import (
    Item,
    ItemCredit,
    Library,
    MediaRequest,
    MediaType,
    ReadingProgress,
    User,
)
from trove.reading import DONE, IN_PROGRESS
from trove.safety import UNTRUSTED_MEDIA_HEADERS, image_type
from trove.schemas import ItemOut

router = APIRouter(tags=["media"])

_LIST_LOAD = (
    selectinload(Item.credits).selectinload(ItemCredit.author),
    selectinload(Item.files),
    selectinload(Item.series),
)
ARCHIVE_FMTS = {"cbz", "zip", "cbr", "rar", "cb7", "7z"}


async def _item(session: AsyncSession, item_id: int, user: User | None = None) -> Item:
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    if item is None:
        raise HTTPException(404, "Item not found")
    if user is not None:
        from trove.api.access import check_item_async

        await check_item_async(session, user, item)
    return item


def _archive(item: Item) -> Path:
    f = next((f for f in item.files if not f.missing and f.fmt in ARCHIVE_FMTS), None)
    if f is None:
        raise HTTPException(404, "This item has no comic archive")
    path = Path(f.path)
    if not path.is_file():
        raise HTTPException(410, "The file is no longer present on disk. Rescan the library.")
    return path


def _ext_chapter(item: Item) -> int | None:
    """Chapter id for a library-only (streamed) chapter, if this is one."""
    if (item.guid or "").startswith("ext:") and not any(not f.missing for f in item.files):
        try:
            return int(item.guid.split(":", 1)[1])
        except ValueError:
            return None
    return None


async def _ext_pages(chapter_id: int, wait: float | None = None) -> list[str]:
    from trove.extensions import client
    from trove.extensions.runtime import EngineUnavailable

    try:
        return await client.chapter_pages(chapter_id, wait)
    except TimeoutError as exc:
        raise HTTPException(504, "The source is slow to send this chapter's pages. It keeps trying; try again in a moment.") from exc
    except EngineUnavailable as exc:
        raise HTTPException(503, f"{exc}. Turn manga extensions on to read this chapter.") from exc
    except client.ExtensionError as exc:
        raise HTTPException(502, f"The source couldn't provide this chapter: {exc}") from exc


@router.get("/items/{item_id}/pages")
async def page_count(
    item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> dict:
    item = await _item(session, item_id, user)
    chapter = _ext_chapter(item)
    if chapter is not None:
        pages = await _ext_pages(chapter, wait=40)
        if not pages:
            raise HTTPException(502, "The source sent no pages for this chapter.")
        return {"count": len(pages), "streamed": True}
    path = _archive(item)
    try:
        names = await asyncio.to_thread(comics.pages, path)
    except comics.ArchiveError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"count": len(names)}


@router.get("/items/{item_id}/pages/{index}")
async def page_image(
    item_id: int,
    index: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user_or_query_token),
) -> Response:
    item = await _item(session, item_id, user)
    chapter = _ext_chapter(item)
    if chapter is not None:
        from trove.extensions import client

        await _ext_pages(chapter)
        try:
            data, mime = await client.page_image(chapter, index)
        except IndexError:
            raise HTTPException(404, "No such page") from None
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, str(exc)) from exc
        return Response(data, media_type=image_type(mime, data), headers={"Cache-Control": "private, max-age=86400", **UNTRUSTED_MEDIA_HEADERS})
    path = _archive(item)
    try:
        data, mime = await asyncio.to_thread(comics.page, path, index)
    except IndexError:
        raise HTTPException(404, "No such page") from None
    except comics.ArchiveError as exc:
        raise HTTPException(422, str(exc)) from exc
    return Response(data, media_type=image_type(mime, data), headers={"Cache-Control": "private, max-age=86400", **UNTRUSTED_MEDIA_HEADERS})


_PROBED: set[int] = set()


async def _probe_files(files) -> list[dict]:
    from trove.audiotools import probe_chapters

    found, offset = [], 0.0
    for f in files:
        part = await asyncio.to_thread(probe_chapters, Path(f.path))
        if part:
            found += [{"title": c["title"], "start": offset + c["start"]} for c in part]
        elif len(files) > 1:
            found.append({"title": Path(f.path).stem, "start": offset})
        offset += f.duration_seconds or 0.0
    return found


@router.get("/items/{item_id}/audio")
async def audio(
    item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> dict:
    """What the player needs: ordered tracks with offsets, and chapters."""
    item = await _item(session, item_id, user)
    files = sorted((f for f in item.files if not f.missing), key=lambda f: f.sequence)
    tracks, offset = [], 0.0
    for f in files:
        duration = f.duration_seconds or 0.0
        tracks.append({"sequence": f.sequence, "fmt": f.fmt, "start": offset, "duration": duration})
        offset += duration
    chapters = []
    if item.chapters:
        try:
            chapters = json.loads(item.chapters)
        except json.JSONDecodeError:
            chapters = []
    if len(chapters) <= 1 and files and not item.metadata_locked and item.id not in _PROBED:
        # Scanned before Trove could read chapter tracks: look once, and keep them.
        _PROBED.add(item.id)
        found = await _probe_files(files)
        if len(found) > 1:
            chapters = found
            item.chapters = json.dumps(found)
            await session.commit()
    return {
        "item_id": item.id,
        "duration": item.duration_seconds or offset,
        "tracks": tracks,
        "chapters": chapters,
        # A podcast episode not downloaded yet streams from the publisher.
        "remote_url": item.enclosure_url if not tracks else None,
    }


@router.get("/dashboard/continue", response_model=list[ItemOut])
async def continue_items(
    media_type: MediaType | None = None,
    library_id: int | None = None,
    limit: int = Query(20, ge=1, le=200),
    everywhere: bool = Query(default=False, description="Also from libraries kept off the home screen"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[ItemOut]:
    stmt = (
        select(Item)
        .join(ReadingProgress, ReadingProgress.item_id == Item.id)
        .where(ReadingProgress.user_id == user.id, ReadingProgress.status.in_(IN_PROGRESS))
        .order_by(ReadingProgress.last_read_at.desc())
        .limit(limit)
        .options(*_LIST_LOAD)
    )
    if media_type:
        stmt = stmt.where(Item.media_type == media_type)
    if library_id:
        stmt = stmt.where(Item.library_id == library_id)
    elif not everywhere:
        stmt = stmt.where(Item.library_id.not_in(await left_off(session, user)))
    from trove.api.access import library_condition

    if (limit_libs := library_condition(user)) is not None:
        stmt = stmt.where(limit_libs)
    items = list((await session.execute(stmt)).scalars().unique())
    progress = await _progress_map(session, user.id, [i.id for i in items])
    return [_to_out(i, progress.get(i.id)) for i in items]


@router.get("/dashboard/recent-finished", response_model=list[ItemOut])
async def recent_finished(
    limit: int = Query(5, ge=1, le=50),
    everywhere: bool = Query(default=False, description="Also from libraries kept off the home screen"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[ItemOut]:
    """What you finished most recently, newest first (the Kobo Home's "Book
    finished!" card)."""
    stmt = (
        select(Item)
        .join(ReadingProgress, ReadingProgress.item_id == Item.id)
        .where(ReadingProgress.user_id == user.id, ReadingProgress.status.in_(DONE))
        .order_by(ReadingProgress.finished_at.desc().nulls_last(), ReadingProgress.last_read_at.desc().nulls_last())
        .limit(limit)
        .options(*_LIST_LOAD)
    )
    if not everywhere:
        stmt = stmt.where(Item.library_id.not_in(await left_off(session, user)))
    from trove.api.access import library_condition

    if (limit_libs := library_condition(user)) is not None:
        stmt = stmt.where(limit_libs)
    items = list((await session.execute(stmt)).scalars().unique())
    progress = await _progress_map(session, user.id, [i.id for i in items])
    return [_to_out(i, progress.get(i.id)) for i in items]


@router.get("/dashboard/new-chapters", response_model=list[ItemOut])
async def new_chapters(
    library_id: int | None = None,
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(24, ge=1, le=60),
    everywhere: bool = Query(default=False, description="Also from libraries kept off the home screen"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[ItemOut]:
    """Comic chapters released in the last `days`, newest release first, one
    card per series (its newest chapter). `series_item_count` on each card is
    how many chapters of that series came out in the window."""
    import datetime as dt

    from trove.api.access import library_condition

    now = dt.datetime.now(dt.UTC)
    since = now - dt.timedelta(days=days)
    stmt = (
        select(Item)
        .where(
            Item.media_type == MediaType.COMIC,
            Item.published_at >= since,
            # A date in the future is a scheduled release, not a new one.
            Item.published_at <= now + dt.timedelta(days=1),
        )
        .order_by(Item.published_at.desc(), Item.series_index.desc().nulls_last())
        .limit(600)
        .options(*_LIST_LOAD)
    )
    if library_id:
        stmt = stmt.where(Item.library_id == library_id)
    elif not everywhere:
        stmt = stmt.where(Item.library_id.not_in(await left_off(session, user)))
    if (limit_libs := library_condition(user)) is not None:
        stmt = stmt.where(limit_libs)
    rows = list((await session.execute(stmt)).scalars().unique())
    picked: list[Item] = []
    counts: dict[int | str, int] = {}
    for item in rows:
        key = item.series_id or f"item-{item.id}"
        if key not in counts:
            if len(picked) < limit:
                picked.append(item)
            counts[key] = 0
        counts[key] += 1
    progress = await _progress_map(session, user.id, [i.id for i in picked])
    out = []
    for item in picked:
        o = _to_out(item, progress.get(item.id))
        o.series_item_count = counts[item.series_id or f"item-{item.id}"]
        o.released_at = item.published_at
        out.append(o)
    return out


@router.get("/dashboard/stats")
async def stats(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> dict:
    by_type = dict(
        (
            await session.execute(
                select(Item.media_type, func.count(Item.id)).group_by(Item.media_type)
            )
        ).all()
    )
    finished = await session.scalar(
        select(func.count())
        .select_from(ReadingProgress)
        .where(ReadingProgress.user_id == user.id, ReadingProgress.status.in_(DONE))
    )
    in_progress = await session.scalar(
        select(func.count())
        .select_from(ReadingProgress)
        .where(ReadingProgress.user_id == user.id, ReadingProgress.status.in_(IN_PROGRESS))
    )
    listened = await session.scalar(
        select(func.coalesce(func.sum(ReadingProgress.audio_position_seconds), 0)).where(
            ReadingProgress.user_id == user.id
        )
    )
    req = await _request_counts(session, user)
    libraries = await session.scalar(select(func.count()).select_from(Library))
    return {
        "items": {k.value if hasattr(k, "value") else k: v for k, v in by_type.items()},
        "libraries": libraries,
        "finished": finished or 0,
        "in_progress": in_progress or 0,
        "listened_seconds": float(listened or 0),
        "requests": req,
    }


async def _request_counts(session: AsyncSession, user: User) -> dict:
    stmt = select(MediaRequest.status, func.count(MediaRequest.id)).group_by(MediaRequest.status)
    if not user.is_admin:
        stmt = stmt.where(MediaRequest.user_id == user.id)
    return dict((await session.execute(stmt)).all())
