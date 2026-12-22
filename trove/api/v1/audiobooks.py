"""Audiobook tools: chapters (edit, look up from Audible), write tags, merge to M4B."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import audiotools
from trove.api.deps import current_admin
from trove.covers import cover_path
from trove.db import get_session
from trove.models import Item, ItemCredit, MediaFile, MediaType, User

log = logging.getLogger(__name__)
router = APIRouter(tags=["audiobooks"])


async def _audiobook(session: AsyncSession, item_id: int) -> Item:
    item = await session.get(Item, item_id, options=[
        selectinload(Item.files), selectinload(Item.credits).selectinload(ItemCredit.author),
        selectinload(Item.series), selectinload(Item.tags)], populate_existing=True)
    if item is None:
        raise HTTPException(404, "Item not found")
    if item.media_type != MediaType.AUDIOBOOK:
        raise HTTPException(400, "Only for audiobooks")
    return item


def _meta(item: Item) -> dict:
    return {
        "title": item.title,
        "authors": ", ".join(a.name for a in item.authors) or "Unknown",
        "narrators": ", ".join(c.author.name for c in item.credits if c.role == "narrator" and c.author),
        "year": item.published_at.year if item.published_at else None,
        "genre": ", ".join(t.name for t in item.tags[:3]) if item.tags else None,
        "description": item.description,
    }


def _cover(item: Item) -> bytes | None:
    path = cover_path(item.cover_path)
    try:
        return path.read_bytes() if path else None
    except OSError:
        return None


def _parts(item: Item) -> list[Path]:
    return [Path(f.path) for f in sorted(item.files, key=lambda f: f.sequence) if not f.missing]


@router.get("/items/{item_id}/chapters/lookup")
async def lookup(item_id: int, asin: str | None = None, region: str = "us",
                 session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)) -> dict:
    """Audible's chapters for this book (by its ASIN, or one you give)."""
    item = await _audiobook(session, item_id)
    asin = (asin or item.asin or "").strip().upper()
    if not asin:
        raise HTTPException(400, "This audiobook has no ASIN yet: find Audible metadata first, or enter one")
    try:
        found = await audiotools.lookup_chapters(asin, region)
    except audiotools.AudioToolError as exc:
        raise HTTPException(404, str(exc)) from exc
    found["asin"] = asin
    found["duration"] = item.duration_seconds
    # A runtime more than a minute off the files usually means a different edition.
    found["mismatch"] = bool(item.duration_seconds and found["runtime"]
                             and abs(item.duration_seconds - found["runtime"]) > 60)
    return found


class Chapter(BaseModel):
    title: str
    start: float


@router.put("/items/{item_id}/chapters")
async def save_chapters(item_id: int, body: list[Chapter], session: AsyncSession = Depends(get_session),
                        _: User = Depends(current_admin)) -> dict:
    item = await _audiobook(session, item_id)
    chapters = audiotools.clean_chapters([c.model_dump() for c in body], item.duration_seconds)
    item.chapters = json.dumps(chapters)
    item.metadata_locked = True  # a rescan won't put the file's chapters back
    await session.commit()
    return {"chapters": chapters}


@router.post("/items/{item_id}/write-tags")
async def write_tags(item_id: int, session: AsyncSession = Depends(get_session),
                     _: User = Depends(current_admin)) -> dict:
    """Write Trove's details (title, author, narrator, year, description, cover) into
    the audio files themselves, so other players show them too."""
    import asyncio

    item = await _audiobook(session, item_id)
    parts = _parts(item)
    try:
        written = await asyncio.to_thread(audiotools.write_tags, parts, _meta(item), _cover(item))
    except Exception as exc:  # noqa: BLE001 - permission errors and odd files reach the user
        raise HTTPException(400, f"Couldn't write the tags: {exc}") from exc
    # The files changed: remember their new size and time so a scan doesn't re-read them.
    for f in item.files:
        try:
            st = Path(f.path).stat()
            f.size_bytes, f.mtime = st.st_size, st.st_mtime
        except OSError:
            pass
    await session.commit()
    return {"written": written}


@router.post("/items/{item_id}/merge")
async def merge(item_id: int, background: BackgroundTasks, session: AsyncSession = Depends(get_session),
                _: User = Depends(current_admin)) -> dict:
    """Merge a multi-file audiobook into one M4B with chapters (in the background)."""
    item = await _audiobook(session, item_id)
    parts = _parts(item)
    if len(parts) < 2:
        raise HTTPException(400, "This audiobook is already a single file")
    if not audiotools.ffmpeg_available():
        raise HTTPException(409, "ffmpeg isn't available in this container")
    background.add_task(_merge, item.id)
    return {"queued": True, "parts": len(parts)}


async def _merge(item_id: int) -> None:
    from trove import activity
    from trove.db import session_scope

    async with session_scope() as session:
        item = await _audiobook(session, item_id)
        parts = _parts(item)
        chapters = json.loads(item.chapters) if item.chapters else []
        if not chapters:  # one chapter per part
            start, chapters = 0.0, []
            for i, f in enumerate(sorted(item.files, key=lambda f: f.sequence)):
                chapters.append({"title": f"Part {i + 1}", "start": start})
                start += f.duration_seconds or 0
        duration = item.duration_seconds or sum(f.duration_seconds or 0 for f in item.files)
        with activity.task("audio", "Merging into M4B",
                           await activity.label(session, item.library_id, item.title)):
            try:
                target = await audiotools.merge_to_m4b(parts, _meta(item), chapters, duration, _cover(item))
            except audiotools.AudioToolError as exc:
                log.warning("merge of %s failed: %s", item.title, exc)
                raise
        # Same book, same timeline: point the item at the one file, keeping progress.
        for f in list(item.files):
            await session.delete(f)
        st = target.stat()
        session.add(MediaFile(item_id=item.id, path=str(target), fmt="m4b", size_bytes=st.st_size,
                              mtime=st.st_mtime, sequence=0, duration_seconds=duration))
        item.chapters = json.dumps(chapters)
        await session.commit()
