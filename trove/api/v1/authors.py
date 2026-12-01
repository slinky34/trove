"""Author pages: everyone credited in the library, with bio and photo."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_admin, current_user, current_user_or_query_token
from trove.api.v1.items import _DETAIL_LOADERS, _progress_map, _to_out
from trove.covers import cover_path, store_cover
from trove.db import get_session
from trove.models import Author, Item, ItemCredit, User

router = APIRouter(prefix="/authors", tags=["authors"])
ROLES = {"author": "Author", "writer": "Writer", "artist": "Artist", "narrator": "Narrator",
         "translator": "Translator", "illustrator": "Illustrator"}


@router.get("")
async def list_authors(
    q: str | None = Query(default=None, max_length=200),
    role: str | None = Query(default=None, pattern="^(author|writer|artist|narrator|translator|illustrator)$"),
    limit: int = Query(120, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_user),
) -> dict[str, Any]:
    count = func.count(func.distinct(ItemCredit.item_id)).label("n")
    stmt = select(Author, count).join(ItemCredit, ItemCredit.author_id == Author.id).group_by(Author.id)
    if q:
        stmt = stmt.where(Author.name.ilike(f"%{q.strip()}%"))
    if role:
        stmt = stmt.where(ItemCredit.role == role)
    rows = (await session.execute(stmt.order_by(func.coalesce(Author.sort_name, Author.name)))).all()
    page = rows[offset : offset + limit]
    return {
        "total": len(rows),
        "items": [
            {"id": a.id, "name": a.name, "count": n, "has_image": bool(a.image_path)}
            for a, n in page
        ],
    }


@router.get("/{author_id}")
async def author_detail(author_id: int, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_user)) -> dict[str, Any]:
    a = await session.get(Author, author_id)
    if a is None:
        raise HTTPException(404, "Author not found")
    rows = await session.execute(
        select(Item, ItemCredit.role)
        .join(ItemCredit, ItemCredit.item_id == Item.id)
        .where(ItemCredit.author_id == author_id)
        .options(*_DETAIL_LOADERS)
        .order_by(Item.series_id.is_(None), Item.series_id, Item.series_index, Item.sort_title)
    )
    pairs = rows.all()
    from trove.api.access import allowed_libraries

    allowed = allowed_libraries(user)
    pairs = [(i, r) for i, r in pairs if allowed is None or i.library_id in allowed]
    from trove.api.access import blocked_tags, library_condition

    if blocked_tags(user) and pairs:
        ok = set((await session.execute(
            select(Item.id).where(Item.id.in_([i.id for i, _ in pairs]), library_condition(user))
        )).scalars())
        pairs = [(i, r) for i, r in pairs if i.id in ok]
    items = list(dict.fromkeys(i for i, _ in pairs))
    roles = sorted({ROLES.get(r, r) for _, r in pairs})
    progress = await _progress_map(session, user.id, [i.id for i in items])
    return {
        "id": a.id, "name": a.name, "biography": a.biography, "has_image": bool(a.image_path),
        "roles": roles, "items": [_to_out(i, progress.get(i.id)).model_dump() for i in items],
    }


@router.get("/{author_id}/image")
async def author_image(author_id: int, session: AsyncSession = Depends(get_session),
                       _: User = Depends(current_user_or_query_token)) -> FileResponse:
    a = await session.get(Author, author_id)
    path = cover_path(a.image_path) if a else None
    if path is None:
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class AuthorPatch(BaseModel):
    name: str | None = None
    biography: str | None = None


@router.patch("/{author_id}")
async def update_author(author_id: int, body: AuthorPatch, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_admin)) -> dict[str, Any]:
    a = await session.get(Author, author_id)
    if a is None:
        raise HTTPException(404)
    if body.name and body.name.strip() != a.name:
        clash = await session.scalar(select(Author).where(Author.name == body.name.strip()))
        if clash is not None:
            # Renaming onto an existing author merges the two. Plain SQL, so the
            # ORM's cascade on Author.credits can't delete the moved credits.
            from sqlalchemy import and_, delete, exists, update
            from sqlalchemy.orm import aliased

            old_id, new_id = a.id, clash.id
            other = aliased(ItemCredit)
            duplicate = exists().where(
                and_(other.item_id == ItemCredit.item_id, other.author_id == new_id,
                     other.role == ItemCredit.role)
            )
            await session.execute(delete(ItemCredit).where(ItemCredit.author_id == old_id, duplicate))
            await session.execute(
                update(ItemCredit).where(ItemCredit.author_id == old_id).values(author_id=new_id)
            )
            await session.execute(delete(Author).where(Author.id == old_id))
            await session.commit()
            session.expunge_all()
            return await author_detail(new_id, session, user)
        a.name = body.name.strip()
    if body.biography is not None:
        a.biography = body.biography.strip() or None
    await session.commit()
    return await author_detail(author_id, session, user)


@router.post("/{author_id}/fetch")
async def fetch_author(author_id: int, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> dict[str, Any]:
    """Look the author up on Open Library for a biography and photo."""
    a = await session.get(Author, author_id)
    if a is None:
        raise HTTPException(404)
    try:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "Trove/0.3"}, follow_redirects=True) as c:
            r = await c.get("https://openlibrary.org/search/authors.json", params={"q": a.name, "limit": 1})
            docs = r.json().get("docs") or []
            if not docs:
                raise HTTPException(404, "Open Library doesn't know this author")
            key = docs[0]["key"]
            detail = (await c.get(f"https://openlibrary.org/authors/{key}.json")).json()
            bio = detail.get("bio")
            if isinstance(bio, dict):
                bio = bio.get("value")
            if bio and not a.biography:
                a.biography = str(bio)[:8000]
            photos = [p for p in detail.get("photos") or [] if isinstance(p, int) and p > 0]
            if photos and not a.image_path:
                img = await c.get(f"https://covers.openlibrary.org/a/id/{photos[0]}-L.jpg")
                if img.status_code == 200 and len(img.content) > 1000:
                    a.image_path = store_cover(f"author-{a.id}", img.content, ".jpg")
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Open Library: {exc}") from exc
    await session.commit()
    return await author_detail(author_id, session, user)
