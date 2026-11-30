"""Bookmarks made in the web app (audio positions, comic pages, ebook CFIs).

KOReader highlights live in the same table (colour "koreader*") and are listed
by /items/{id}/highlights; these endpoints only touch the user's own rows.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_user
from trove.db import get_session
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
