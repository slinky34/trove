"""Author pages: everyone credited in the library, with bio and photo."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_admin, current_user, current_user_or_query_token
from trove.api.v1.items import _DETAIL_LOADERS, _progress_map, _to_out
from trove.covers import cover_path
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
    stmt = select(Author, count).join(ItemCredit, ItemCredit.author_id == Author.id).join(
        Item, Item.id == ItemCredit.item_id).group_by(Author.id)
    if q:
        stmt = stmt.where(Author.name.ilike(f"%{q.strip()}%"))
    if role:
        stmt = stmt.where(ItemCredit.role == role)
    rows = (await session.execute(stmt.order_by(func.coalesce(Author.sort_name, Author.name)))).all()
    page = rows[offset : offset + limit]
    return {
        "total": len(rows),
        "items": [
            {"id": a.id, "name": a.name, "count": n, "has_image": bool(a.image_path), "image_v": _v(a)}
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
    by_role: dict[str, list[int]] = {}
    for i, r in pairs:
        ids = by_role.setdefault(ROLES.get(r, r), [])
        if i.id not in ids:
            ids.append(i.id)
    return {
        "id": a.id, "name": a.name, "biography": a.biography, "has_image": bool(a.image_path),
        "image_v": _v(a), "roles": roles, "by_role": by_role,
        "items": [_to_out(i, progress.get(i.id)).model_dump() for i in items],
    }


def _v(a: Author) -> str:
    """Changes when the photo does, so browsers fetch the new one."""
    import hashlib

    return hashlib.md5((a.image_path or "").encode()).hexdigest()[:8]  # noqa: S324 - cache key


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


class LookupIn(BaseModel):
    author_ids: list[int] | None = None
    missing: bool = False  # everyone without a photo or a biography


@router.post("/lookup", status_code=202)
async def lookup_authors(body: LookupIn, background: BackgroundTasks,
                         session: AsyncSession = Depends(get_session),
                         user: User = Depends(current_admin)) -> dict[str, int]:
    """Force a photo and biography lookup for these people (or everyone missing
    one), in the background."""
    from sqlalchemy import or_

    from trove import people

    if body.missing:
        ids = list((await session.execute(
            select(Author.id).where(or_(Author.image_path.is_(None), Author.biography.is_(None)))
            .order_by(Author.id))).scalars())
    else:
        ids = list(dict.fromkeys(body.author_ids or []))[:2000]
    if not ids:
        raise HTTPException(400, "Pick at least one person")
    background.add_task(people.lookup_many, ids)
    return {"queued": len(ids)}


@router.post("/{author_id}/fetch")
async def fetch_author(author_id: int, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> dict[str, Any]:
    """Look this person up (Audible, AniList, Wikipedia, Open Library) for a photo
    and biography, replacing what's there."""
    from trove import people

    a = await session.get(Author, author_id)
    if a is None:
        raise HTTPException(404)
    used = await people.enrich_person(session, a, force=True)
    if not used:
        await session.commit()
        raise HTTPException(404, f"Couldn't find a photo or biography for {a.name}")
    await session.commit()
    return await author_detail(author_id, session, user)
