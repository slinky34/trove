"""Catalog browsing, item detail, cover and file delivery."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from trove import booklog
from trove.api.deps import (
    Pagination,
    current_user,
    current_user_or_query_token,
    item_editor,
)
from trove.covers import cover_path
from trove.db import get_session
from trove.homelibs import left_off
from trove.models import (
    Author,
    Item,
    ItemCredit,
    Library,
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
)

router = APIRouter(tags=["catalog"])
log = logging.getLogger(__name__)

_DETAIL_LOADERS = (
    selectinload(Item.credits).selectinload(ItemCredit.author),
    selectinload(Item.files),
    selectinload(Item.series),
    selectinload(Item.tags),
)

SORT_COLUMNS = {
    "title": Item.sort_title,
    "added": Item.added_at,
    # Recently updated: a comic series by its newest chapter, anything else by when it was added.
    "updated": Item.added_at,
    "published": Item.published_at,
    "series": Item.series_index,
    "random": func.random(),
}


def collapse_condition(*conds):
    """Keep one representative row (the lowest matching id) per comic series.

    `conds` are the other filters: the representative must be chosen among the
    rows that match them, or a filtered series could vanish."""
    in_series = (Item.media_type == MediaType.COMIC) & Item.series_id.is_not(None)
    reps = (
        select(func.min(Item.id))
        .where(Item.media_type == MediaType.COMIC, Item.series_id.is_not(None), *conds)
        .group_by(Item.series_id)
    )
    return or_(~in_series, Item.id.in_(reps))


async def annotate_series_counts(session: AsyncSession, out: list[ItemOut]) -> None:
    """Mark representative comic rows as series cards, with their chapter count."""
    sids = [o.series_id for o in out if o.media_type == MediaType.COMIC and o.series_id]
    if not sids:
        return
    counts = dict(
        (
            await session.execute(
                select(Item.series_id, func.count(Item.id))
                .where(Item.series_id.in_(sids))
                .group_by(Item.series_id)
            )
        ).all()
    )
    for o in out:
        if o.media_type == MediaType.COMIC and o.series_id in counts:
            o.series_item_count = counts[o.series_id]


@router.get("/items", response_model=ItemPage)
async def list_items(
    pagination: Pagination = Depends(),
    library_id: int | None = None,
    series_id: int | None = None,
    media_type: MediaType | None = None,
    media_types: str | None = Query(default=None, description="Comma-separated, e.g. book,comic"),
    q: str | None = Query(default=None, description="Free-text title/author search"),
    sort: str = Query(default="title", pattern="^(title|added|updated|published|series|random)$"),
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
    unread_only: bool = False,
    collapse_series: bool = Query(
        default=False, description="Show each comic series once instead of every chapter"
    ),
    tags: str | None = Query(default=None, description="Comma-separated genres/tags"),
    authors: str | None = None,
    author_id: int | None = None,
    statuses: str | None = Query(default=None, description="unread,want_to_read,reading,rereading,on_hold,finished,skimmed,abandoned"),
    formats: str | None = None,
    min_rating: float | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    added_within_days: int | None = None,
    publishers: str | None = None,
    languages: str | None = None,
    letters: bool = Query(default=False, description="On a title sort, also say where each letter starts"),
    home: bool = Query(default=False, description="For the home screen: leave out the libraries kept off it"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ItemPage:
    stmt = select(Item).options(*_DETAIL_LOADERS)
    count_stmt = select(func.count(Item.id))

    filters = []
    from trove.api.access import library_condition

    if (limit_libs := library_condition(user)) is not None:
        filters.append(limit_libs)
    if library_id is not None:
        filters.append(Item.library_id == library_id)
    elif home and (off := await left_off(session, user)):
        filters.append(Item.library_id.not_in(off))
    if series_id is not None:
        filters.append(Item.series_id == series_id)
    if media_type is not None:
        filters.append(Item.media_type == media_type)
    if media_types:
        wanted = [MediaType(m.strip().lower()) for m in media_types.split(",")
                  if m.strip().lower() in {t.value for t in MediaType}]
        filters.append(Item.media_type.in_(wanted))
    if q:
        pattern = f"%{q.strip()}%"
        # Author search goes through a subquery rather than a join so an item with
        # three authors is not returned three times.
        author_match = select(ItemCredit.item_id).join(Author).where(Author.name.ilike(pattern))
        series_match = select(Series.id).where(Series.name.ilike(pattern))
        filters.append(
            or_(
                Item.title.ilike(pattern),
                Item.subtitle.ilike(pattern),
                Item.id.in_(author_match),
                Item.series_id.in_(series_match),
            )
        )
    from trove.api.v1.filters import conditions

    filters.extend(conditions(user.id, {
        "tags": tags, "authors": authors, "author_id": author_id, "statuses": statuses,
        "formats": formats, "min_rating": min_rating, "year_from": year_from, "year_to": year_to,
        "added_within_days": added_within_days, "publishers": publishers, "languages": languages,
    }))
    is_comic_in_series = (Item.media_type == MediaType.COMIC) & Item.series_id.is_not(None)
    if collapse_series and series_id is None:
        filters.append(collapse_condition(*filters))
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)

    column = SORT_COLUMNS[sort]
    if collapse_series and sort == "title":
        # A series card sorts by the series name, not its first chapter's title.
        stmt = stmt.outerjoin(Series, Series.id == Item.series_id)
        column = case(
            (is_comic_in_series, func.coalesce(Series.sort_name, Series.name)),
            else_=Item.sort_title,
        )
    if sort == "updated":
        chapter = aliased(Item)
        newest = (
            select(func.max(chapter.added_at)).where(chapter.series_id == Item.series_id).scalar_subquery()
        )
        column = case((is_comic_in_series, newest), else_=Item.added_at)
    if sort == "published":
        # An episode with no release date goes by when it was added.
        column = case(
            (Item.media_type == MediaType.PODCAST, func.coalesce(Item.published_at, Item.added_at)),
            else_=Item.published_at,
        )
    stmt = stmt.order_by(column.desc() if order == "desc" else column.asc(), Item.id)

    total = await session.scalar(count_stmt) or 0
    rows = await session.execute(stmt.limit(pagination.limit).offset(pagination.offset))
    items = list(rows.scalars())

    progress = await _progress_map(session, user.id, [i.id for i in items])
    if unread_only:
        items = [i for i in items if i.id not in progress or progress[i.id].percent < 99.0]

    out = [_to_out(i, progress.get(i.id)) for i in items]
    if collapse_series and series_id is None:
        await annotate_series_counts(session, out)
    starts = None
    if letters and sort == "title":
        starts = await _letter_offsets(session, column, filters, collapse_series, order == "desc")
    return ItemPage(total=total, offset=pagination.offset, limit=pagination.limit, items=out,
                    letters=starts)


async def _letter_offsets(session: AsyncSession, column, filters, joined: bool, desc: bool) -> list[dict]:
    """Where each first letter starts in a title-sorted list, for an A–Z jump
    bar. Anything that isn't A–Z counts as "#"."""
    first = func.upper(func.substr(column, 1, 1))
    stmt = select(first, func.count(Item.id))
    if joined:
        stmt = stmt.outerjoin(Series, Series.id == Item.series_id)
    if filters:
        stmt = stmt.where(*filters)
    counts: dict[str, int] = {}
    for ch, n in (await session.execute(stmt.group_by(first))).all():
        key = ch if ch and "A" <= ch <= "Z" and len(ch) == 1 else "#"
        counts[key] = counts.get(key, 0) + n
    keys = sorted(counts, key=lambda k: "" if k == "#" else k, reverse=desc)
    out, offset = [], 0
    for k in keys:
        out.append({"letter": k, "offset": offset})
        offset += counts[k]
    return out


@router.get("/items/{item_id}", response_model=ItemDetail)
async def get_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ItemDetail:
    item = await session.get(Item, item_id, options=list(_DETAIL_LOADERS), populate_existing=True)
    from trove.api.access import check_item_async, owns_library

    await check_item_async(session, user, item)
    progress = await _progress_map(session, user.id, [item.id])
    base = _to_out(item, progress.get(item.id))
    mine = owns_library(user, item.library_id)
    files = [MediaFileOut.model_validate(f) for f in item.files]
    if user.is_admin or mine:
        for out, f in zip(files, item.files, strict=True):
            out.location = f.path
    return ItemDetail(
        **base.model_dump(),
        description=item.description,
        isbn13=item.isbn13,
        hardcover_id=item.hardcover_id,
        mangaupdates_id=item.mangaupdates_id,
        metadata_locked=item.metadata_locked,
        tags=[t.name for t in item.tags],
        files=files,
        chapters=_chapters(item),
        enclosure_url=item.enclosure_url,
        chapter_kind=item.chapter_kind,
        volume_number=item.volume_number,
        editions=await _editions(session, user, item),
        custom_fields=_custom(item),
        mine=mine,
        can_delete=mine or (user.is_admin and bool(files) and item.media_type != MediaType.PODCAST),
    )


@router.delete("/items/{item_id}", status_code=204)
async def delete_item(
    item_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> None:
    """Delete a book, audiobook or comic and its files from the server. For admins; everyone
    else can do it in a library of their own (`/my/items`)."""
    from trove import userlibs
    from trove.api.access import check_item_async

    if not user.is_admin:
        raise HTTPException(403, "Administrator access required")
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    await check_item_async(session, user, item)
    if item.media_type == MediaType.PODCAST or not item.files:
        raise HTTPException(409, "There's no file of its own to delete. Remove it from the podcast or series instead.")
    library = await session.get(Library, item.library_id)
    try:
        await asyncio.to_thread(userlibs.delete_files, library, [f.path for f in item.files])
    except userlibs.CantDelete as exc:
        raise HTTPException(409, str(exc)) from exc
    await booklog.before_delete(session, Item.id == item_id)
    await session.execute(Item.__table__.delete().where(Item.id == item_id))
    await session.commit()


@router.get("/items/{item_id}/similar", response_model=list[ItemOut])
async def similar_items(
    item_id: int,
    limit: int = Query(default=12, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[ItemOut]:
    """Books like this one: the same kind of item sharing the most genres/tags,
    leaving out the item itself and the rest of its series."""
    item = await session.get(Item, item_id, options=list(_DETAIL_LOADERS))
    from trove.api.access import check_item_async, library_condition
    from trove.models import item_tags

    await check_item_async(session, user, item)
    tag_ids = [t.id for t in item.tags]
    if not tag_ids:
        return []
    shared = func.count(item_tags.c.tag_id).label("shared")
    stmt = (
        select(item_tags.c.item_id, shared)
        .join(Item, Item.id == item_tags.c.item_id)
        .where(item_tags.c.tag_id.in_(tag_ids), Item.id != item.id, Item.media_type == item.media_type)
        .group_by(item_tags.c.item_id)
        .order_by(shared.desc(), func.random())
        .limit(limit)
    )
    if item.series_id is not None:
        stmt = stmt.where(or_(Item.series_id.is_(None), Item.series_id != item.series_id))
    if (limit_libs := library_condition(user)) is not None:
        stmt = stmt.where(limit_libs)
    ids = [row[0] for row in (await session.execute(stmt)).all()]
    if not ids:
        return []
    rows = await session.execute(select(Item).options(*_DETAIL_LOADERS).where(Item.id.in_(ids)))
    by_id = {i.id: i for i in rows.scalars()}
    progress = await _progress_map(session, user.id, ids)
    return [_to_out(by_id[i], progress.get(i)) for i in ids if i in by_id]


def _custom(item: Item) -> dict[str, str]:
    import json

    try:
        data = json.loads(item.custom_fields) if item.custom_fields else {}
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


_EDITION_NOISE = re.compile(
    r"\s*[\(\[](?:un)?abridged[^\)\]]*[\)\]]"          # (Unabridged), [Abridged Edition]
    r"|\s*[\(\[][^\)\]]*(?:book|volume|vol\.?|#|series|novel|edition|audiobook)[^\)\]]*[\)\]]"
    r"|\s*[:\u2013\u2014-]\s*(?:a novel|a memoir|an? [a-z]+ novel|unabridged|audiobook)\s*$",
    re.IGNORECASE)


def edition_key(title: str | None) -> str:
    """A title as it compares across ebook and audiobook: "The Bone King and
    the Starling (Unabridged)", "… : A Novel" and "…, Book 1" all match the
    plain title. Lower case, no punctuation, no leading "the/a/an"."""
    t = _EDITION_NOISE.sub("", title or "")
    t = re.sub(r"[^\w\s]", " ", t.lower())
    t = re.sub(r"^(the|a|an)\s+", "", re.sub(r"\s+", " ", t).strip())
    return t


async def _editions(session: AsyncSession, user: User, item: Item) -> list[dict]:
    """The same book in another form (ebook ↔ audiobook): a shared author and
    the same title once "(Unabridged)", "A Novel", "(Book 1)" and the like are
    set aside. Shown on the book's page so one can switch between reading and
    listening."""
    if item.media_type not in (MediaType.BOOK, MediaType.AUDIOBOOK):
        return []
    from trove.api.access import library_condition

    key = edition_key(item.title)
    if not key:
        return []
    mine_ids = [a.id for a in item.authors]
    title_match = or_(func.lower(Item.title) == item.title.lower(),
                      func.lower(Item.sort_title) == (item.sort_title or "").lower())
    if mine_ids:
        # Anything by the same author: titles are compared here, loosely.
        by_author = select(ItemCredit.item_id).where(ItemCredit.author_id.in_(mine_ids))
        where = or_(title_match, Item.id.in_(by_author))
    else:
        where = title_match
    stmt = (select(Item).options(*_DETAIL_LOADERS)
            .where(Item.id != item.id, Item.media_type.in_((MediaType.BOOK, MediaType.AUDIOBOOK)), where))
    if (cond := library_condition(user)) is not None:
        stmt = stmt.where(cond)
    mine = {a.name.lower() for a in item.authors}
    out = []
    for other in (await session.execute(stmt.limit(400))).scalars():
        if edition_key(other.title) != key:
            continue
        theirs = {a.name.lower() for a in other.authors}
        if mine and theirs and not (mine & theirs):
            continue
        out.append({"id": other.id, "media_type": other.media_type.value, "title": other.title,
                    "formats": sorted({f.fmt for f in other.files if not f.missing}),
                    "narrators": [a.name for a in other.narrators]})
        if len(out) >= 10:
            break
    return out


def _chapters(item: Item) -> list[dict]:
    import json

    try:
        return json.loads(item.chapters) if item.chapters else []
    except json.JSONDecodeError:
        return []


@router.patch("/items/{item_id}", response_model=ItemDetail)
async def update_item(
    item_id: int,
    payload: ItemUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(item_editor),
) -> ItemDetail:
    item = await session.get(Item, item_id, options=list(_DETAIL_LOADERS), populate_existing=True)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    changes = payload.model_dump(exclude_unset=True)
    people = {k: changes.pop(k) for k in ("authors", "narrators") if k in changes}
    series_name = changes.pop("series_name", None) if "series_name" in changes else ...
    tags = changes.pop("tags", None)
    year = changes.pop("published_year", None) if "published_year" in changes else ...
    if "custom_fields" in changes:
        import json

        fields = {str(k).strip()[:80]: str(v).strip()[:2000]
                  for k, v in (changes.pop("custom_fields") or {}).items() if str(k).strip() and str(v).strip()}
        item.custom_fields = json.dumps(fields) if fields else None
    for field, value in changes.items():
        setattr(item, field, value)
    if changes.get("title") and not changes.get("sort_title"):
        # Keep A–Z order in step with the new title.
        from trove.scanner.parsers.base import sort_title_for

        item.sort_title = sort_title_for(item.title)
    if people:
        await _set_people(session, item, people)
    if series_name is not ...:
        await _set_series(session, item, series_name)
    if tags is not None:
        await _set_tags(session, item, tags)
    if year is not ...:
        import datetime as dt

        item.published_at = dt.datetime(int(year), 1, 1, tzinfo=dt.UTC) if year else None
    # A manual edit implies the user wants it kept; otherwise the next scan would
    # helpfully undo their correction.
    if changes and "metadata_locked" not in changes:
        item.metadata_locked = True
    session.add(item)
    await session.commit()
    return await get_item(item_id, session, user)


async def _set_people(session: AsyncSession, item: Item, people: dict[str, list[str]]) -> None:
    from trove.models import Author

    roles = {"authors": ("author", "writer"), "narrators": ("narrator",)}
    for key, names in people.items():
        role_set = roles[key]
        for credit in [c for c in item.credits if c.role in role_set]:
            await session.delete(credit)
            item.credits.remove(credit)
        await session.flush()
        for position, raw in enumerate(n.strip() for n in names):
            if not raw:
                continue
            author = await session.scalar(select(Author).where(Author.name == raw[:255]))
            if author is None:
                author = Author(name=raw[:255])
                session.add(author)
                await session.flush()
            if any(c.author_id == author.id and c.role == role_set[0] for c in item.credits):
                continue
            credit = ItemCredit(item_id=item.id, author_id=author.id, role=role_set[0], position=position)
            session.add(credit)
            item.credits.append(credit)


async def _set_series(session: AsyncSession, item: Item, name: str | None) -> None:
    name = (name or "").strip()[:512]
    if not name:
        item.series_id = None
        return
    series = await session.scalar(
        select(Series).where(Series.library_id == item.library_id, Series.name == name)
    )
    if series is None:
        from trove.scanner.parsers.base import sort_title_for

        series = Series(library_id=item.library_id, name=name, sort_name=sort_title_for(name))
        session.add(series)
        await session.flush()
    item.series_id = series.id


async def _set_tags(session: AsyncSession, item: Item, names: list[str]) -> None:
    from trove.models import Tag

    item.tags.clear()
    for raw in dict.fromkeys(n.strip()[:128] for n in names if n.strip()):
        tag = await session.scalar(select(Tag).where(Tag.kind == "genre", Tag.name == raw))
        if tag is None:
            tag = Tag(name=raw, kind="genre")
            session.add(tag)
            await session.flush()
        item.tags.append(tag)


@router.post("/items/{item_id}/cover")
async def set_cover(
    item_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(item_editor),
) -> dict:
    """Replace the cover: an uploaded image (raw body) or {"url": "..."}."""
    from trove.covers import store_cover
    from trove.metadata.service import fetch_image

    item = await session.get(Item, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("application/json"):
        url = str((await request.json()).get("url") or "")
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Give an http(s) image URL")
        data = await fetch_image(url)
    else:
        data = await request.body()
    if not data or len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="That isn't a usable image (max 15 MB)")
    path = store_cover(f"{item.uuid}-{len(data)}", data, ".jpg")
    if path is None:
        raise HTTPException(status_code=400, detail="That isn't a valid image")
    item.cover_path = path
    item.metadata_locked = True
    await session.commit()
    return {"ok": True}


@router.get("/items/{item_id}/cover")
async def get_cover(
    item_id: int,
    w: int | None = Query(default=None, ge=64, le=2000, description="Largest width wanted (e-readers)"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user_or_query_token),
) -> Response:
    item = await session.get(Item, item_id)
    from trove.api.access import check_item_async

    await check_item_async(session, user, item)
    path = cover_path(item.cover_path)
    if path is None:
        raise HTTPException(status_code=404, detail="No cover for this item")
    if w:
        from trove.covers import resized

        path = await asyncio.to_thread(resized, path, w)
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
    download: bool = Query(default=False, description="True for a real download (vs. reading)"),
    eink_width: int | None = Query(default=None, ge=200, le=4000,
                                   description="Comics: shrink pages to this screen width"),
    eink_color: bool = Query(default=False, description="Keep colour (colour e-readers); grayscale otherwise"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user_or_query_token),
) -> Response:
    """Serve the underlying file.

    Used both by the download button and by the in-browser reader, which streams
    the EPUB directly. FileResponse handles Range requests, which audio playback
    and large PDFs both depend on.
    """
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    from trove.api.access import check_item_async, require

    await check_item_async(session, user, item)
    if download:
        require(user, "download")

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
    if eink_width and media_file.fmt in ("cbz", "zip"):
        from trove import eink

        width = eink.pick_width(eink_width)
        target = eink.cached_path(item.id, path, width, eink_color)
        if not target.is_file():
            try:
                await eink.build_once(path, target, width, eink_color)
            except Exception:  # noqa: BLE001 - fall back to the original file
                log.warning("couldn't make an e-ink copy of %s", path, exc_info=True)
                target = None
        if target is not None:
            path = target
            filename = f"{_safe_filename(item.title)}.cbz"
            await _remember_copy(session, item.id, target)
    return FileResponse(
        path,
        media_type=MEDIA_TYPES.get(media_file.fmt, "application/octet-stream"),
        filename=filename,
        headers={"Accept-Ranges": "bytes"},
    )


# -- helpers ---------------------------------------------------------------


async def _remember_copy(session: AsyncSession, item_id: int, copy: Path) -> None:
    """Note the KOReader hash of a screen-sized copy, so progress, status and
    highlights KOReader sends for it are matched to this item."""
    import asyncio

    from trove.models import KoreaderAlias
    from trove.scanner.service import koreader_hash

    try:
        digest = await asyncio.to_thread(koreader_hash, copy)
        if await session.get(KoreaderAlias, digest) is None:
            session.add(KoreaderAlias(hash=digest, item_id=item_id))
            await session.commit()
    except Exception:  # noqa: BLE001 - never fail the download over this
        log.warning("couldn't record the KOReader hash of %s", copy, exc_info=True)
        await session.rollback()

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
        published_at=item.published_at,
        formats=sorted({f.fmt for f in item.files if not f.missing}),
        progress=ProgressOut.model_validate(progress) if progress else None,
        publisher=item.publisher,
        language=item.language,
        year=item.published_at.year if item.published_at else None,
    )


def _safe_filename(title: str) -> str:
    keep = [c if c.isalnum() or c in " -_.," else "_" for c in title]
    return "".join(keep).strip()[:120] or "download"
