"""Catalog browsing, item detail, cover and file delivery."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.api.deps import Pagination, current_user, current_user_or_query_token
from trove.covers import cover_path
from trove.db import get_session
from trove.models import (
    Author,
    Item,
    ItemCredit,
    MediaType,
    ReadingProgress,
    Series,
    User,
)
from trove.schemas import (
    ItemDetail,
    ItemOut,
    ItemPage,
    ItemUpdate,
    MediaFileOut,
    ProgressOut,
    SeriesOut,
    SeriesPage,
)

router = APIRouter(tags=["catalog"])

_DETAIL_LOADERS = (
    selectinload(Item.credits).selectinload(ItemCredit.author),
    selectinload(Item.files),
    selectinload(Item.series),
    selectinload(Item.tags),
)

SORT_COLUMNS = {
    "title": Item.sort_title,
    "added": Item.added_at,
    "published": Item.published_at,
    "series": Item.series_index,
}


@router.get("/items", response_model=ItemPage)
async def list_items(
    pagination: Pagination = Depends(),
    library_id: int | None = None,
    series_id: int | None = None,
    media_type: MediaType | None = None,
    q: str | None = Query(default=None, description="Free-text title/author search"),
    sort: str = Query(default="title", pattern="^(title|added|published|series)$"),
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
    unread_only: bool = False,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ItemPage:
    stmt = select(Item).options(*_DETAIL_LOADERS)
    count_stmt = select(func.count(Item.id))

    filters = []
    if library_id is not None:
        filters.append(Item.library_id == library_id)
    if series_id is not None:
        filters.append(Item.series_id == series_id)
    if media_type is not None:
        filters.append(Item.media_type == media_type)
    if q:
        pattern = f"%{q.strip()}%"
        # Author search goes through a subquery rather than a join so an item with
        # three authors is not returned three times.
        author_match = select(ItemCredit.item_id).join(Author).where(Author.name.ilike(pattern))
        filters.append(
            or_(
                Item.title.ilike(pattern),
                Item.subtitle.ilike(pattern),
                Item.id.in_(author_match),
            )
        )
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    column = SORT_COLUMNS[sort]
    stmt = stmt.order_by(column.desc() if order == "desc" else column.asc(), Item.id)

    total = await session.scalar(count_stmt) or 0
    rows = await session.execute(stmt.limit(pagination.limit).offset(pagination.offset))
    items = list(rows.scalars())

    progress = await _progress_map(session, user.id, [i.id for i in items])
    if unread_only:
        items = [i for i in items if i.id not in progress or progress[i.id].percent < 99.0]

    return ItemPage(
        total=total,
        offset=pagination.offset,
        limit=pagination.limit,
        items=[_to_out(i, progress.get(i.id)) for i in items],
    )


@router.get("/items/{item_id}", response_model=ItemDetail)
async def get_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ItemDetail:
    item = await session.get(Item, item_id, options=list(_DETAIL_LOADERS))
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    progress = await _progress_map(session, user.id, [item.id])
    base = _to_out(item, progress.get(item.id))
    return ItemDetail(
        **base.model_dump(),
        description=item.description,
        publisher=item.publisher,
        published_at=item.published_at,
        language=item.language,
        isbn13=item.isbn13,
        hardcover_id=item.hardcover_id,
        mangaupdates_id=item.mangaupdates_id,
        metadata_locked=item.metadata_locked,
        tags=[t.name for t in item.tags],
        files=[MediaFileOut.model_validate(f) for f in item.files],
    )


@router.patch("/items/{item_id}", response_model=ItemDetail)
async def update_item(
    item_id: int,
    payload: ItemUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ItemDetail:
    item = await session.get(Item, item_id, options=list(_DETAIL_LOADERS))
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(item, field, value)
    # A manual edit implies the user wants it kept; otherwise the next scan would
    # helpfully undo their correction.
    if changes and "metadata_locked" not in changes:
        item.metadata_locked = True
    session.add(item)
    await session.commit()
    return await get_item(item_id, session, user)


@router.get("/items/{item_id}/cover")
async def get_cover(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user_or_query_token),
) -> Response:
    item = await session.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    path = cover_path(item.cover_path)
    if path is None:
        raise HTTPException(status_code=404, detail="No cover for this item")
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={
            # Covers are immutable for a given item+mtime; the UI busts the cache
            # with a query string when a cover changes.
            "Cache-Control": "private, max-age=86400",
        },
    )


@router.get("/items/{item_id}/file")
async def download_file(
    item_id: int,
    request: Request,
    fmt: str | None = Query(default=None, description="epub, pdf, cbz, m4b..."),
    sequence: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user_or_query_token),
) -> Response:
    """Serve the underlying file.

    Used both by the download button and by the in-browser reader, which streams
    the EPUB directly. FileResponse handles Range requests, which audio playback
    and large PDFs both depend on.
    """
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")

    candidates = [f for f in item.files if not f.missing]
    if fmt:
        candidates = [f for f in candidates if f.fmt == fmt.lower().lstrip(".")]
    else:
        candidates = [f for f in candidates if f.sequence == sequence] or candidates
    if not candidates:
        raise HTTPException(
            status_code=404,
            detail=f"No available file for item {item_id}" + (f" in format {fmt}" if fmt else ""),
        )

    media_file = candidates[0]
    path = Path(media_file.path)
    if not path.is_file():
        # The DB says it exists but the mount has gone away; say so plainly rather
        # than returning a confusing 500.
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="The file is no longer present on disk. Rescan the library.",
        )

    filename = f"{_safe_filename(item.title)}.{media_file.fmt}"
    return FileResponse(
        path,
        media_type=MEDIA_TYPES.get(media_file.fmt, "application/octet-stream"),
        filename=filename,
        headers={"Accept-Ranges": "bytes"},
    )


@router.get("/series", response_model=SeriesPage)
async def list_series(
    pagination: Pagination = Depends(),
    library_id: int | None = None,
    q: str | None = None,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_user),
) -> SeriesPage:
    stmt = select(Series)
    count_stmt = select(func.count(Series.id))
    filters = []
    if library_id is not None:
        filters.append(Series.library_id == library_id)
    if q:
        filters.append(Series.name.ilike(f"%{q.strip()}%"))
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    total = await session.scalar(count_stmt) or 0
    rows = await session.execute(
        stmt.order_by(Series.sort_name, Series.name)
        .limit(pagination.limit)
        .offset(pagination.offset)
    )
    series_list = list(rows.scalars())
    counts = dict(
        (
            await session.execute(
                select(Item.series_id, func.count(Item.id))
                .where(Item.series_id.in_([s.id for s in series_list] or [-1]))
                .group_by(Item.series_id)
            )
        ).all()
    )
    return SeriesPage(
        total=total,
        offset=pagination.offset,
        limit=pagination.limit,
        items=[
            SeriesOut.model_validate(s).model_copy(
                update={"item_count": counts.get(s.id, 0), "has_cover": bool(s.cover_path)}
            )
            for s in series_list
        ],
    )


# -- helpers ---------------------------------------------------------------

MEDIA_TYPES = {
    "epub": "application/epub+zip",
    "kepub": "application/epub+zip",
    "pdf": "application/pdf",
    "cbz": "application/vnd.comicbook+zip",
    "cbr": "application/vnd.comicbook-rar",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.ebook",
    "m4b": "audio/mp4",
    "m4a": "audio/mp4",
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
}


async def _progress_map(
    session: AsyncSession, user_id: int, item_ids: list[int]
) -> dict[int, ReadingProgress]:
    if not item_ids:
        return {}
    rows = await session.execute(
        select(ReadingProgress).where(
            ReadingProgress.user_id == user_id, ReadingProgress.item_id.in_(item_ids)
        )
    )
    return {p.item_id: p for p in rows.scalars()}


def _to_out(item: Item, progress: ReadingProgress | None) -> ItemOut:
    return ItemOut(
        id=item.id,
        uuid=item.uuid,
        library_id=item.library_id,
        media_type=item.media_type,
        title=item.title,
        subtitle=item.subtitle,
        series_id=item.series_id,
        series_name=item.series.name if item.series else None,
        series_index=item.series_index,
        authors=[a.name for a in item.authors],
        narrators=[a.name for a in item.narrators],
        page_count=item.page_count,
        duration_seconds=item.duration_seconds,
        has_cover=bool(item.cover_path),
        added_at=item.added_at,
        formats=sorted({f.fmt for f in item.files if not f.missing}),
        progress=ProgressOut.model_validate(progress) if progress else None,
    )


def _safe_filename(title: str) -> str:
    keep = [c if c.isalnum() or c in " -_.," else "_" for c in title]
    return "".join(keep).strip()[:120] or "download"
