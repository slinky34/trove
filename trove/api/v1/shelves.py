"""Shelves (manual and smart), reading status, ratings and reviews."""

from __future__ import annotations

import datetime as dt
import json
import uuid as uuidlib
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import booklog, reading
from trove.api.deps import current_user
from trove.api.v1.filters import FILTER_KEYS, conditions
from trove.api.v1.items import (
    _DETAIL_LOADERS,
    _progress_map,
    _to_out,
    annotate_series_counts,
    collapse_condition,
)
from trove.db import get_session
from trove.homelibs import left_off
from trove.models import (
    Collection,
    CollectionEntry,
    Item,
    ReadingProgress,
    ReadStatus,
    User,
)
from trove.schemas import ItemOut

router = APIRouter(tags=["shelves"])


def _conds(user: User, rules: dict[str, Any]) -> list:
    from trove.api.access import library_condition

    out = conditions(user.id, rules)
    if (limit_libs := library_condition(user)) is not None:
        out.append(limit_libs)
    return out


class ShelfIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    icon: str | None = Field(default=None, max_length=32)
    rules: dict[str, Any] | None = None  # present = smart shelf
    shared: bool = False
    pinned: bool = True


def _rules(c: Collection) -> dict[str, Any] | None:
    if not c.rules:
        return None
    try:
        data = json.loads(c.rules)
    except json.JSONDecodeError:
        return None
    return {k: v for k, v in data.items() if k in FILTER_KEYS or k in ("sort", "order", "limit")}


async def _visible(session: AsyncSession, user: User, shelf_id: int, write: bool = False) -> Collection:
    c = await session.get(Collection, shelf_id)
    if c is None or (c.user_id != user.id and not (c.shared and not write)):
        raise HTTPException(404, "Shelf not found")
    return c


async def _count(session: AsyncSession, user: User, c: Collection) -> int:
    rules = _rules(c)
    if rules is not None:
        return await session.scalar(
            select(func.count(Item.id)).where(
                *_conds(user, rules), collapse_condition(*_conds(user, rules))
            )
        ) or 0
    return await session.scalar(
        select(func.count()).select_from(CollectionEntry).where(CollectionEntry.collection_id == c.id)
    ) or 0


def _out(c: Collection, count: int, user: User) -> dict[str, Any]:
    return {
        "id": c.id, "name": c.name, "description": c.description, "icon": c.icon,
        "smart": c.rules is not None, "rules": _rules(c), "shared": c.shared, "pinned": c.pinned,
        "mine": c.user_id == user.id, "count": count,
    }


@router.get("/shelves")
async def list_shelves(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)):
    rows = await session.execute(
        select(Collection)
        .where(or_(Collection.user_id == user.id, Collection.shared.is_(True)))
        .order_by(Collection.name)
    )
    return [_out(c, await _count(session, user, c), user) for c in rows.scalars()]


@router.post("/shelves", status_code=201)
async def create_shelf(body: ShelfIn, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)):
    c = Collection(
        user_id=user.id, name=body.name, description=body.description, icon=body.icon,
        uuid=str(uuidlib.uuid4()), rules=json.dumps(body.rules) if body.rules is not None else None,
        shared=body.shared and user.is_admin, pinned=body.pinned,
    )
    session.add(c)
    await session.commit()
    return _out(c, await _count(session, user, c), user)


@router.patch("/shelves/{shelf_id}")
async def update_shelf(shelf_id: int, body: ShelfIn, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)):
    c = await _visible(session, user, shelf_id, write=True)
    c.name, c.description, c.icon, c.pinned = body.name, body.description, body.icon, body.pinned
    c.shared = body.shared and user.is_admin
    if body.rules is not None:
        c.rules = json.dumps(body.rules)
    await session.commit()
    return _out(c, await _count(session, user, c), user)


@router.delete("/shelves/{shelf_id}", status_code=204)
async def delete_shelf(shelf_id: int, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> None:
    c = await _visible(session, user, shelf_id, write=True)
    await session.delete(c)
    await session.commit()


@router.get("/shelves/{shelf_id}/items")
async def shelf_items(
    shelf_id: int,
    home: bool = Query(default=False, description="For the home screen: leave out the libraries kept off it"),
    limit: int = Query(60, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    c = await _visible(session, user, shelf_id)
    rules = _rules(c)
    if rules is not None:
        stmt = (
            select(Item)
            .where(*_conds(user, rules), collapse_condition(*_conds(user, rules)))
            .options(*_DETAIL_LOADERS)
        )
        order = rules.get("sort") or "added"
        column = {"title": Item.sort_title, "added": Item.added_at, "published": Item.published_at}.get(
            order, Item.added_at)
        desc = (rules.get("order") or ("asc" if order == "title" else "desc")) == "desc"
        stmt = stmt.order_by(column.desc() if desc else column.asc(), Item.id)
    else:
        stmt = (
            select(Item)
            .join(CollectionEntry, CollectionEntry.item_id == Item.id)
            .where(CollectionEntry.collection_id == c.id, *_conds(user, {}))
            .order_by(CollectionEntry.position, CollectionEntry.id)
            .options(*_DETAIL_LOADERS)
        )
    if home:
        stmt = stmt.where(Item.library_id.not_in(await left_off(session, user)))
    total = await _count(session, user, c)
    items = list((await session.execute(stmt.offset(offset).limit(limit))).scalars().unique())
    progress = await _progress_map(session, user.id, [i.id for i in items])
    out = [_to_out(i, progress.get(i.id)) for i in items]
    if rules is not None:
        await annotate_series_counts(session, out)
    return {"total": total, "offset": offset, "limit": limit, "shelf": _out(c, total, user),
            "items": [o.model_dump() for o in out]}


class ShelfItemsIn(BaseModel):
    item_ids: list[int]


@router.post("/shelves/{shelf_id}/items")
async def add_to_shelf(shelf_id: int, body: ShelfItemsIn, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> dict:
    c = await _visible(session, user, shelf_id, write=True)
    if c.rules is not None:
        raise HTTPException(400, "Smart shelves fill themselves from their rules")
    have = set((await session.execute(
        select(CollectionEntry.item_id).where(CollectionEntry.collection_id == c.id)
    )).scalars())
    pos = await session.scalar(
        select(func.coalesce(func.max(CollectionEntry.position), 0)).where(CollectionEntry.collection_id == c.id)
    ) or 0
    added = 0
    for iid in dict.fromkeys(body.item_ids):
        if iid in have or await session.get(Item, iid) is None:
            continue
        pos += 1
        session.add(CollectionEntry(collection_id=c.id, item_id=iid, position=pos))
        added += 1
    await session.commit()
    return {"added": added}


@router.put("/shelves/{shelf_id}/order")
async def reorder_shelf(shelf_id: int, body: ShelfItemsIn, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_user)) -> dict:
    """Set the manual order (Kavita reading lists): `item_ids` first, in that
    order; anything not listed keeps its relative order after them."""
    c = await _visible(session, user, shelf_id, write=True)
    if c.rules is not None:
        raise HTTPException(400, "Smart shelves are ordered by their rules")
    entries = list((await session.execute(
        select(CollectionEntry).where(CollectionEntry.collection_id == c.id)
        .order_by(CollectionEntry.position, CollectionEntry.id)
    )).scalars())
    rank = {iid: n for n, iid in enumerate(dict.fromkeys(body.item_ids))}
    entries.sort(key=lambda e: rank.get(e.item_id, len(rank)))  # stable: unlisted keep order
    for n, e in enumerate(entries, start=1):
        e.position = n
    await session.commit()
    return {"ordered": len(entries)}


@router.delete("/shelves/{shelf_id}/items")
async def remove_from_shelf(shelf_id: int, body: ShelfItemsIn, session: AsyncSession = Depends(get_session),
                            user: User = Depends(current_user)) -> dict:
    c = await _visible(session, user, shelf_id, write=True)
    result = await session.execute(
        delete(CollectionEntry).where(
            CollectionEntry.collection_id == c.id, CollectionEntry.item_id.in_(body.item_ids)
        )
    )
    await session.commit()
    return {"removed": result.rowcount}


@router.get("/items/{item_id}/shelves")
async def item_shelves(item_id: int, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> list[int]:
    rows = await session.execute(
        select(CollectionEntry.collection_id)
        .join(Collection, Collection.id == CollectionEntry.collection_id)
        .where(CollectionEntry.item_id == item_id, Collection.user_id == user.id)
    )
    return list(rows.scalars())


# -- status, rating, review (bulk-capable) --------------------------------------------


STATUS_SYNC_LIMIT = 10


class StatusIn(BaseModel):
    item_ids: list[int]
    status: ReadStatus | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    review: str | None = Field(default=None, max_length=20000)
    clear_rating: bool = False


@router.post("/items/status")
async def set_status(body: StatusIn, background: BackgroundTasks, session: AsyncSession = Depends(get_session),
                     user: User = Depends(current_user)) -> dict:
    """Set reading status (any ReadStatus),
    a star rating and/or a review on one or many items."""
    now = dt.datetime.now(dt.UTC)
    existing = await _progress_map(session, user.id, body.item_ids)
    valid = set((await session.execute(select(Item.id).where(Item.id.in_(body.item_ids)))).scalars())
    for iid in body.item_ids:
        if iid not in valid:
            continue
        p = existing.get(iid)
        if p is None:
            p = ReadingProgress(user_id=user.id, item_id=iid)
            session.add(p)
        if body.status is not None:
            reading.choose(p, body.status, now)
            p.last_read_at = now if body.status != ReadStatus.WANT_TO_READ else p.last_read_at
            p.source = "web"
        if body.rating is not None:
            p.rating = booklog.quarter(body.rating)
        if body.clear_rating:
            p.rating = None
        if body.review is not None:
            p.review = body.review.strip() or None
    await session.commit()
    if body.status is not None:
        from trove import tracking

        # Each is a call to the tracker, so marking a whole shelf only sends the first few.
        for iid in [i for i in body.item_ids if i in valid][:STATUS_SYNC_LIMIT]:
            background.add_task(tracking.sync_in_background, user.id, iid)
    return {"updated": len(valid)}


@router.get("/items/{item_id}/review")
async def my_review(item_id: int, session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict:
    from trove.api.access import check_item_async

    await check_item_async(session, user, await session.get(Item, item_id))
    p = (await _progress_map(session, user.id, [item_id])).get(item_id)
    reviews = await session.execute(
        select(ReadingProgress, User)
        .join(User, User.id == ReadingProgress.user_id)
        .where(ReadingProgress.item_id == item_id, ReadingProgress.rating.is_not(None)
               | ReadingProgress.review.is_not(None))
    )
    others = [
        {"user": u.display_name or u.username, "rating": r.rating, "review": r.review,
         "date": r.updated_at}
        for r, u in reviews.all() if u.id != user.id
    ]
    ratings = [o["rating"] for o in others if o["rating"]] + ([p.rating] if p and p.rating else [])
    return {
        "status": p.status.value if p else "unread",
        "rating": p.rating if p else None,
        "review": p.review if p else None,
        "average": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "count": len(ratings),
        "others": others,
    }


@router.get("/want-to-read", response_model=list[ItemOut])
async def want_to_read(
    home: bool = Query(default=False, description="For the home screen: leave out the libraries kept off it"),
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user),
):
    off = await left_off(session, user) if home else []
    rows = await session.execute(
        select(Item)
        .join(ReadingProgress, ReadingProgress.item_id == Item.id)
        .where(ReadingProgress.user_id == user.id, ReadingProgress.status == ReadStatus.WANT_TO_READ,
               Item.library_id.not_in(off), *_conds(user, {}))
        .order_by(ReadingProgress.updated_at.desc())
        .options(selectinload(Item.credits), *_DETAIL_LOADERS)
        .limit(200)
    )
    items = list(rows.scalars().unique())
    progress = await _progress_map(session, user.id, [i.id for i in items])
    return [_to_out(i, progress.get(i.id)) for i in items]


@router.get("/facets")
async def facets(library_id: int | None = None, session: AsyncSession = Depends(get_session),
                 _: User = Depends(current_user)) -> dict[str, Any]:
    """Values for the library filter bar: genres, formats, years."""
    from trove.models import MediaFile, Tag, item_tags

    tag_q = (
        select(Tag.name, func.count(item_tags.c.item_id))
        .join(item_tags, item_tags.c.tag_id == Tag.id)
        .join(Item, Item.id == item_tags.c.item_id)
        .group_by(Tag.name)
        .order_by(func.count(item_tags.c.item_id).desc())
        .limit(80)
    )
    fmt_q = select(MediaFile.fmt).join(Item, Item.id == MediaFile.item_id).distinct()
    year_q = select(func.min(Item.published_at), func.max(Item.published_at))
    pub_q = (select(Item.publisher).where(Item.publisher.is_not(None), Item.publisher != "")
             .group_by(Item.publisher).order_by(func.count(Item.id).desc()).limit(150))
    lang_q = (select(func.lower(Item.language)).where(Item.language.is_not(None), Item.language != "")
              .group_by(func.lower(Item.language)).order_by(func.count(Item.id).desc()).limit(60))
    if library_id is not None:
        pub_q = pub_q.where(Item.library_id == library_id)
        lang_q = lang_q.where(Item.library_id == library_id)
        tag_q = tag_q.where(Item.library_id == library_id)
        fmt_q = fmt_q.where(Item.library_id == library_id)
        year_q = year_q.where(Item.library_id == library_id)
    lo, hi = (await session.execute(year_q)).one()
    return {
        "tags": [t for t, _ in (await session.execute(tag_q)).all()],
        "formats": sorted((await session.execute(fmt_q)).scalars()),
        "year_min": lo.year if lo else None,
        "year_max": hi.year if hi else None,
        "publishers": sorted((await session.execute(pub_q)).scalars(), key=str.lower),
        "languages": list((await session.execute(lang_q)).scalars()),
    }


@router.post("/shelves/import-cbl", status_code=201)
async def import_reading_list(request: Request, session: AsyncSession = Depends(get_session),
                              user: User = Depends(current_user)) -> dict:
    """Body: the raw .cbl file. Makes an ordered shelf of the issues found."""
    from trove.api.access import allowed_libraries
    from trove.readinglists import ReadingListError, import_cbl

    data = await request.body()
    if len(data) > 5_000_000:
        raise HTTPException(413, "That reading list is too big")
    try:
        return await import_cbl(session, user.id, data, allowed_libraries(user))
    except ReadingListError as e:
        raise HTTPException(400, str(e)) from e
