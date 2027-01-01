"""Bookmarks made in the web app (audio positions, comic pages, ebook CFIs).

KOReader highlights live in the same table (colour "koreader*") and are listed
by /items/{id}/highlights; these endpoints only touch the user's own rows.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_user
from trove.db import get_session
from trove.highlights import (
    color_of,
    export,
    list_highlights,
    push_readwise,
    push_readwise_background,
    source_of,
)
from trove.homelibs import left_off
from trove.models import Bookmark, Item, User

router = APIRouter(tags=["bookmarks"])


class BookmarkIn(BaseModel):
    # "audio:<seconds>", "page:<n>" or an EPUB CFI
    locator: str = Field(min_length=1, max_length=4000)
    title: str | None = Field(default=None, max_length=512)
    note: str | None = Field(default=None, max_length=10000)
    percent: float | None = Field(default=None, ge=0, le=100)


def _out(b: Bookmark) -> dict[str, Any]:
    return {
        "id": b.id,
        "item_id": b.item_id,
        "locator": b.locator,
        "title": b.title,
        "note": b.note,
        "percent": b.percent,
        "created_at": b.created_at,
    }


@router.get("/items/{item_id}/bookmarks")
async def list_bookmarks(
    item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[dict[str, Any]]:
    rows = await session.execute(
        select(Bookmark)
        .where(Bookmark.user_id == user.id, Bookmark.item_id == item_id, Bookmark.highlight_text.is_(None))
        .order_by(Bookmark.percent.asc().nulls_last(), Bookmark.created_at)
    )
    return [_out(b) for b in rows.scalars()]


@router.get("/series/{series_id}/bookmarks")
async def series_bookmarks(
    series_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[dict[str, Any]]:
    """Your bookmarks in every chapter / volume of a series, in reading order."""
    from trove.api.access import library_condition

    stmt = (
        select(Bookmark, Item.title, Item.series_index)
        .join(Item, Item.id == Bookmark.item_id)
        .where(Bookmark.user_id == user.id, Item.series_id == series_id, Bookmark.highlight_text.is_(None))
        .order_by(Item.series_index.asc().nulls_last(), Item.id, Bookmark.percent.asc().nulls_last(), Bookmark.created_at)
    )
    if (limit_libs := library_condition(user)) is not None:
        stmt = stmt.where(limit_libs)
    rows = await session.execute(stmt)
    return [{**_out(b), "item_title": title, "series_index": index} for b, title, index in rows.all()]


@router.post("/items/{item_id}/bookmarks", status_code=201)
async def add_bookmark(
    item_id: int, payload: BookmarkIn,
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user),
) -> dict[str, Any]:
    from trove.api.access import check_item_async

    await check_item_async(session, user, await session.get(Item, item_id))
    b = Bookmark(user_id=user.id, item_id=item_id, locator=payload.locator, title=payload.title,
                 note=payload.note, percent=payload.percent, color="web")
    session.add(b)
    await session.commit()
    await session.refresh(b)
    return _out(b)


@router.patch("/bookmarks/{bookmark_id}")
async def edit_bookmark(
    bookmark_id: int, payload: dict[str, Any],
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user),
) -> dict[str, Any]:
    b = await session.get(Bookmark, bookmark_id)
    if b is None or b.user_id != user.id:
        raise HTTPException(404, "No such bookmark")
    if payload.get("color") and b.highlight_text is not None and source_of(b) == "web":
        color = str(payload["color"])
        if color in COLORS:
            b.color = f"web:{color}"
    for field in ("title", "note"):
        if field in payload:
            value = payload[field]
            setattr(b, field, str(value)[:10000] if value is not None else None)
    await session.commit()
    return _out(b)


@router.delete("/bookmarks/{bookmark_id}", status_code=204)
async def delete_bookmark(
    bookmark_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> None:
    b = await session.get(Bookmark, bookmark_id)
    if b is None or b.user_id != user.id:
        raise HTTPException(404, "No such bookmark")
    await session.delete(b)
    await session.commit()


# -- highlights -------------------------------------------------------------------------------

COLORS = ("yellow", "green", "blue", "pink", "purple", "orange")


class HighlightIn(BaseModel):
    locator: str = Field(min_length=1, max_length=4000)  # EPUB CFI range
    text: str = Field(min_length=1, max_length=20000)
    note: str | None = Field(default=None, max_length=10000)
    chapter: str | None = Field(default=None, max_length=512)
    color: str = "yellow"
    percent: float | None = Field(default=None, ge=0, le=100)


def _hl(b: Bookmark) -> dict[str, Any]:
    return {"id": b.id, "item_id": b.item_id, "text": b.highlight_text, "note": b.note, "chapter": b.title,
            "locator": b.locator, "percent": b.percent, "color": color_of(b), "source": source_of(b),
            "created_at": b.created_at}


@router.post("/items/{item_id}/highlights", status_code=201)
async def add_highlight(
    item_id: int, payload: HighlightIn, background: BackgroundTasks,
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user),
) -> dict[str, Any]:
    from trove.api.access import check_item_async

    await check_item_async(session, user, await session.get(Item, item_id))
    color = payload.color if payload.color in COLORS else "yellow"
    b = Bookmark(user_id=user.id, item_id=item_id, locator=payload.locator, title=payload.chapter,
                 note=payload.note, percent=payload.percent, highlight_text=payload.text, color=f"web:{color}")
    session.add(b)
    await session.commit()
    await session.refresh(b)
    background.add_task(push_readwise_background, user.id, [b.id])
    return _hl(b)


@router.get("/highlights")
async def all_highlights(
    q: str | None = None, source: str | None = None, color: str | None = None, item_id: int | None = None,
    home: bool = Query(default=False, description="For the home screen: leave out the libraries kept off it"),
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user),
) -> list[dict[str, Any]]:
    """Every highlight and note this user made, in any reader, newest first."""
    off = await left_off(session, user) if home else None
    return await list_highlights(session, user.id, item_id=item_id, q=q, source=source, color=color,
                                 without_libraries=off)


@router.get("/highlights/export")
async def export_highlights(
    format: str = Query("markdown", pattern="^(markdown|csv|json)$"),
    q: str | None = None, source: str | None = None, color: str | None = None, item_id: int | None = None,
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user),
) -> Response:
    rows = await list_highlights(session, user.id, item_id=item_id, q=q, source=source, color=color)
    body, media = export(rows, format)
    ext = {"markdown": "md", "csv": "csv", "json": "json"}[format]
    return Response(body, media_type=f"{media}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="trove-highlights.{ext}"'})


@router.post("/highlights/readwise")
async def send_all_to_readwise(
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user),
) -> dict[str, int]:
    """Send every highlight to Readwise now (it de-duplicates on its side)."""
    rows = await list_highlights(session, user.id)
    sent = 0
    ids = [r["id"] for r in rows]
    for i in range(0, len(ids), 200):
        sent += await push_readwise(session, user.id, ids[i:i + 200])
    if ids and not sent:
        raise HTTPException(400, "Connect Readwise in Settings → Tracking first (and keep sync on)")
    return {"sent": sent}
