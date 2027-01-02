"""The reading log: books you read here and elsewhere, each time through them, what you made
of them, a journal, goals, charts, and moving it in and out as a CSV file."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from collections import Counter
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import booklog, reading
from trove.api.access import allowed_libraries, check_item_async, library_condition
from trove.api.deps import current_user, current_user_or_query_token
from trove.covers import cover_path, delete_cover, resized, store_cover
from trove.db import get_session
from trove.models import (
    Item,
    ItemCredit,
    LogBook,
    LogEntry,
    LogRead,
    MediaType,
    ReadingDay,
    ReadingProgress,
    ReadStatus,
    User,
)

router = APIRouter(tags=["reading log"])

ON_SHELF = {
    "reading": LogBook.status.in_(reading.IN_PROGRESS),
    "next": LogBook.queue.is_not(None),
    "want": LogBook.status == ReadStatus.WANT_TO_READ,
    "finished": LogBook.status.in_(reading.FINISHED_ONCE),
    "stopped": LogBook.status.in_((ReadStatus.ON_HOLD, ReadStatus.ABANDONED)),
}
# A row can be left over from a status since taken back. It isn't shown.
KEPT = or_(LogBook.status != ReadStatus.UNREAD, LogBook.rating.is_not(None), LogBook.review.is_not(None),
           LogBook.notes.is_not(None), LogBook.queue.is_not(None), LogBook.item_id.is_(None))


# -- finding books -------------------------------------------------------------------------


def _mine(user: User) -> list:
    conds = [LogBook.user_id == user.id]
    if getattr(user, "_key_libraries", None) is not None:  # an API key kept to some libraries
        conds.append(LogBook.item_id.in_(select(Item.id).where(Item.library_id.in_(allowed_libraries(user) or [-1]))))
    return conds


async def _get(session: AsyncSession, user: User, book_id: int) -> LogBook:
    book = await session.scalar(
        select(LogBook).where(LogBook.id == book_id, *_mine(user))
        .options(selectinload(LogBook.reads), selectinload(LogBook.entries))
        .execution_options(populate_existing=True))
    if book is None:
        raise HTTPException(404, "That book isn't in your reading log")
    return book


async def _for_item(session: AsyncSession, user: User, item_id: int) -> LogBook:
    """The log's own row for a library book, made now if there isn't one."""
    item = await check_item_async(session, user, await session.get(Item, item_id))
    found = await session.scalar(select(LogBook.id).where(LogBook.user_id == user.id, LogBook.item_id == item_id))
    if found is None:
        conn = await session.connection()
        snap = await conn.run_sync(booklog.snapshot, item.id)
        if snap is None:
            raise HTTPException(400, "Only books and audiobooks go in the reading log")
        book = LogBook(user_id=user.id, item_id=item.id, **snap)
        session.add(book)
        await session.commit()
        found = book.id
    return await _get(session, user, found)


async def _progress(session: AsyncSession, book: LogBook, make: bool = False) -> ReadingProgress | None:
    """Where a library book's status really lives."""
    if book.item_id is None:
        return None
    p = await session.scalar(select(ReadingProgress).where(
        ReadingProgress.user_id == book.user_id, ReadingProgress.item_id == book.item_id))
    if p is None and make:
        p = ReadingProgress(user_id=book.user_id, item_id=book.item_id, status=ReadStatus.UNREAD, percent=0.0)
        session.add(p)
    return p


async def _out(session: AsyncSession, user: User, books: list[LogBook]) -> list[dict[str, Any]]:
    ids = [b.item_id for b in books if b.item_id]
    items: dict[int, Item] = {}
    progress: dict[int, ReadingProgress] = {}
    if ids:
        items = {i.id: i for i in (await session.execute(
            select(Item).where(Item.id.in_(ids), library_condition(user)).options(
                selectinload(Item.credits).selectinload(ItemCredit.author), selectinload(Item.series),
                selectinload(Item.tags), selectinload(Item.files)))).scalars().unique()}
        progress = {p.item_id: p for p in (await session.execute(select(ReadingProgress).where(
            ReadingProgress.user_id == user.id, ReadingProgress.item_id.in_(ids)))).scalars()}
    return [_one(b, items.get(b.item_id or 0), progress.get(b.item_id or 0)) for b in books]


def pages_of(book: LogBook, item: Item | None) -> int | None:
    if book.page_count or item is None:
        return book.page_count
    sections = any(f.page_count == item.page_count and f.fmt in ("epub", "kepub") for f in item.files)
    return None if sections else item.page_count


def _one(b: LogBook, item: Item | None, p: ReadingProgress | None) -> dict[str, Any]:
    cover = None
    if item is not None and item.cover_path:
        cover = f"/items/{item.id}/cover"
    elif item is None and b.cover_path:
        cover = f"/log/{b.id}/cover"
    return {
        "id": b.id,
        # Null for a book Trove doesn't have (or not any more, or not for you).
        "item_id": item.id if item else None,
        "format": b.format,
        "title": item.title if item else b.title,
        "authors": [a.name for a in item.authors] if item else booklog.loads(b.authors, []),
        "series_name": (item.series.name if item.series else None) if item else b.series_name,
        "series_index": item.series_index if item else b.series_index,
        "genres": [t.name for t in item.tags if t.kind == "genre"] if item else booklog.loads(b.genres, []),
        "isbn13": item.isbn13 if item else b.isbn13,
        "published_year": (item.published_at.year if item.published_at else None) if item else b.published_year,
        "page_count": pages_of(b, item),
        "duration_seconds": item.duration_seconds if item else b.duration_seconds,
        "cover": cover,
        "status": b.status.value,
        "percent": round((p.percent if p else b.percent) or 0, 1),
        "page": b.page if item is None else None,
        "rating": b.rating,
        "review": b.review,
        "notes": b.notes,
        "moods": booklog.loads(b.moods, []),
        "pace": b.pace,
        "driven": b.driven,
        "traits": booklog.loads(b.traits, {}),
        "warnings": booklog.loads(b.warnings, {}),
        "next": b.queue is not None,
        "started_on": booklog.day(b.started_at),
        "finished_on": booklog.day(b.finished_at),
        "added_at": b.created_at,
    }


async def _full(session: AsyncSession, user: User, book_id: int) -> dict[str, Any]:
    b = await _get(session, user, book_id)
    out = (await _out(session, user, [b]))[0]
    order = sorted(b.reads, key=lambda r: (r.outcome != "reading", -(r.ended_on or dt.date.min).toordinal(), -r.id))
    out["reads"] = [{"id": r.id, "started_on": r.started_on, "ended_on": r.ended_on, "outcome": r.outcome} for r in order]
    out["journal"] = [{"id": e.id, "at": e.at if e.at.tzinfo else e.at.replace(tzinfo=dt.UTC), "percent": e.percent,
                       "page": e.page, "note": e.note} for e in b.entries]
    # Trove has it after all: offered, so the log can carry on with the copy here.
    out["in_library"] = [] if b.item_id else await _copies(session, user, b.title, out["authors"], b.isbn13)
    return out


async def _copies(session: AsyncSession, user: User, title: str, authors: list[str], isbn: str | None) -> list[dict]:
    word = max(booklog.name_key(title).split() or [""], key=len)
    same = Item.title.ilike(f"%{word}%") if word else Item.id == -1
    rows = (await session.execute(select(Item).where(
        Item.media_type.in_(booklog.LOGGED), library_condition(user), or_(same, Item.isbn13 == isbn) if isbn else same)
        .options(selectinload(Item.credits).selectinload(ItemCredit.author)).limit(300))).scalars().unique()
    return [{"item_id": i.id, "title": i.title, "authors": [a.name for a in i.authors], "media_type": i.media_type.value}
            for i in rows if (isbn and i.isbn13 == isbn)
            or booklog.same_book(title, authors, i.title, [a.name for a in i.authors])][:5]


@router.get("/log/options")
async def options(_: User = Depends(current_user)) -> dict[str, Any]:
    """What there is to choose from, so every app offers the same."""
    return {"moods": booklog.MOODS, "paces": booklog.PACES, "driven": booklog.DRIVEN,
            "traits": [{"key": k, "label": v} for k, v in booklog.TRAITS.items()], "answers": booklog.TRAIT_ANSWERS,
            "warnings": booklog.WARNINGS, "warning_levels": booklog.WARNING_LEVELS, "formats": booklog.FORMATS}


@router.get("/log")
async def my_books(
    shelf: Literal["all", "reading", "next", "want", "finished", "stopped"] = "all",
    q: str | None = Query(default=None, max_length=200),
    year: int | None = Query(default=None, description="Finished in this year"),
    sort: Literal["recent", "finished", "title", "rating", "added"] = "recent",
    limit: int = Query(default=60, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    mine = [*_mine(user), KEPT]
    conds = [*mine]
    if shelf != "all":
        conds.append(ON_SHELF[shelf])
    if q:
        conds.extend(or_(LogBook.title.ilike(f"%{w}%"), LogBook.authors.ilike(f"%{json.dumps(w)[1:-1]}%"),
                         LogBook.series_name.ilike(f"%{w}%")) for w in q.split())
    if year:
        conds.append(LogBook.id.in_(select(LogRead.book_id).where(
            LogRead.outcome == "finished", LogRead.ended_on >= dt.date(year, 1, 1), LogRead.ended_on <= dt.date(year, 12, 31))))
    title = func.lower(LogBook.title)
    order = {
        "recent": (LogBook.updated_at.desc(),), "finished": (LogBook.finished_at.desc().nulls_last(),),
        "title": (title,), "rating": (LogBook.rating.desc().nulls_last(), title), "added": (LogBook.created_at.desc(),),
    }[sort]
    if shelf == "next":
        order = (LogBook.queue,)
    total = await session.scalar(select(func.count(LogBook.id)).where(*conds)) or 0
    books = list((await session.execute(
        select(LogBook).where(*conds).order_by(*order, LogBook.id.desc()).offset(offset).limit(limit))).scalars())
    counts = {"all": await session.scalar(select(func.count(LogBook.id)).where(*mine)) or 0}
    for name, cond in ON_SHELF.items():
        counts[name] = await session.scalar(select(func.count(LogBook.id)).where(*mine, cond)) or 0
    return {"total": total, "offset": offset, "limit": limit, "counts": counts, "years": await _years(session, user),
            "items": await _out(session, user, books)}


async def _years(session: AsyncSession, user: User) -> list[int]:
    days = (await session.execute(select(LogRead.ended_on).join(LogBook, LogBook.id == LogRead.book_id).where(
        *_mine(user), LogRead.outcome == "finished", LogRead.ended_on.is_not(None)).distinct())).scalars()
    return sorted({d.year for d in days}, reverse=True)


@router.get("/log/search")
async def search(
    q: str = Query(min_length=2, max_length=300),
    author: str | None = Query(default=None, max_length=200),
    audiobook: bool = False,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    """A book to log: first the ones in your libraries, then what the connected book sites know."""
    from trove.metadata import EnrichmentService
    from trove.metadata.providers import ProviderNotConnected

    here = select(Item).where(Item.media_type.in_(booklog.LOGGED), library_condition(user),
                              *(Item.title.ilike(f"%{w}%") for w in q.split())).order_by(Item.sort_title).limit(8)
    items = (await session.execute(here.options(selectinload(Item.credits).selectinload(ItemCredit.author)))).scalars().unique()
    library = [{"item_id": i.id, "title": i.title, "authors": [a.name for a in i.authors],
                "media_type": i.media_type.value, "cover": f"/items/{i.id}/cover" if i.cover_path else None} for i in items]
    digits = q.replace("-", "").replace(" ", "")
    problem, found = None, []
    try:
        found = await EnrichmentService(session).search(
            MediaType.AUDIOBOOK if audiobook else MediaType.BOOK, q, author, 8, user_id=user.id,
            isbn=digits if digits.isdigit() and len(digits) == 13 else None)
        await session.commit()
    except ProviderNotConnected:
        problem = "No book site is connected on this server, so only your own libraries were searched. You can still type a book in yourself."
    matches, seen = [], set()
    for m in found:
        key = (booklog.name_key(m.title), tuple(booklog.name_key(a) for a in m.authors[:1]))
        if key in seen:
            continue
        seen.add(key)
        matches.append({
            "title": m.title, "authors": m.authors, "isbn13": m.isbn13, "page_count": m.page_count,
            "duration_seconds": m.duration_seconds, "published_year": m.published_at.year if m.published_at else None,
            "series_name": m.series_name, "series_index": m.series_index, "genres": m.tags[:8], "cover_url": m.cover_url})
    return {"library": library, "matches": matches[:20], "problem": problem}


# -- adding and changing -------------------------------------------------------------------


class Opinion(BaseModel):
    """What can be said about any book. Only what's sent is changed; null takes it back."""

    status: ReadStatus | None = None
    # With a status: when, if it wasn't just now.
    started_on: dt.date | None = None
    finished_on: dt.date | None = None
    rating: float | None = Field(default=None, ge=0, le=5)
    review: str | None = Field(default=None, max_length=20000)
    notes: str | None = Field(default=None, max_length=20000)
    moods: list[str] | None = None
    pace: str | None = None
    driven: str | None = None
    traits: dict[str, str] | None = None
    warnings: dict[str, str] | None = None
    next: bool | None = None
    page_count: int | None = Field(default=None, ge=1, le=100000)
    # Books Trove doesn't have only: how far you are.
    page: int | None = Field(default=None, ge=0, le=100000)
    percent: float | None = Field(default=None, ge=0, le=100)

    @field_validator("moods")
    @classmethod
    def _moods(cls, v):
        return [m for m in booklog.MOODS if m in v] if v else None

    @field_validator("pace")
    @classmethod
    def _pace(cls, v):
        return _one_of(v, booklog.PACES)

    @field_validator("driven")
    @classmethod
    def _driven(cls, v):
        return _one_of(v, booklog.DRIVEN)

    @field_validator("traits")
    @classmethod
    def _traits(cls, v):
        return {k: a for k, a in (v or {}).items() if k in booklog.TRAITS and a in booklog.TRAIT_ANSWERS} or None

    @field_validator("warnings")
    @classmethod
    def _warnings(cls, v):
        return {k.strip()[:80]: a for k, a in list((v or {}).items())[:60] if k.strip() and a in booklog.WARNING_LEVELS} or None

    @field_validator("started_on", "finished_on")
    @classmethod
    def _past(cls, v):
        return _not_later(v)


def _one_of(v: str | None, allowed: tuple[str, ...]) -> str | None:
    if v is not None and v not in allowed:
        raise ValueError(f"Choose one of: {', '.join(allowed)}")
    return v


def _not_later(v: dt.date | None) -> dt.date | None:
    # A day's grace: the phone may be a time zone ahead of the server.
    if v is not None and not dt.date(1900, 1, 1) <= v <= dt.date.today() + dt.timedelta(days=1):
        raise ValueError("That date is in the future" if v.year >= 1900 else "That date is too long ago")
    return v


class Details(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=1000)
    authors: list[str] | None = None
    isbn13: str | None = Field(default=None, max_length=20)
    format: Literal["paper", "ebook", "audiobook"] | None = None
    duration_seconds: float | None = Field(default=None, ge=0)
    published_year: int | None = Field(default=None, ge=-3000, le=2200)
    series_name: str | None = Field(default=None, max_length=500)
    series_index: float | None = None
    genres: list[str] | None = None
    cover_url: str | None = Field(default=None, max_length=2000)


class BookIn(Opinion, Details):
    item_id: int | None = None


class BookPatch(Opinion, Details):
    pass


DETAILS = [f for f in Details.model_fields if f != "cover_url"]


async def _set_details(session: AsyncSession, book: LogBook, body: Details) -> None:
    for name in DETAILS:
        if name not in body.model_fields_set:
            continue
        value = getattr(body, name)
        if name in ("authors", "genres"):
            value = json.dumps([x.strip()[:255] for x in value or [] if x.strip()][:20])
        if value is None and name in ("title", "format"):
            continue
        setattr(book, name, value)
    if body.cover_url:
        from trove.metadata.service import fetch_image

        data = await fetch_image(body.cover_url)
        if data:
            book.cover_path = await asyncio.to_thread(store_cover, f"log-{book.id}", data) or book.cover_path


async def _give(session: AsyncSession, user: User, book: LogBook, body: Opinion) -> bool:
    """Apply an opinion. True when the status changed, which the trackers want to know."""
    sent, now = body.model_fields_set, dt.datetime.now(dt.UTC)
    for name in ("pace", "driven", "page_count"):
        if name in sent:
            setattr(book, name, getattr(body, name))
    for name in ("moods", "traits", "warnings"):
        if name in sent:
            value = getattr(body, name)
            setattr(book, name, json.dumps(value) if value else None)
    if "notes" in sent:
        book.notes = (body.notes or "").strip() or None
    target = await _progress(session, book, make=bool(sent & {"status", "rating", "review", "next"})) or book
    old = (target.status, target.finished_at)
    if "rating" in sent:
        target.rating = booklog.quarter(body.rating)
    if "review" in sent:
        target.review = (body.review or "").strip() or None
    if body.next:
        reading_now = (body.status or target.status) in (ReadStatus.READING, ReadStatus.REREADING)
        if book.queue is None and not reading_now:
            last = await session.scalar(select(func.max(LogBook.queue)).where(LogBook.user_id == user.id))
            book.queue = (last or 0) + 1
        if target.status == ReadStatus.UNREAD and body.status is None:
            target.status = ReadStatus.WANT_TO_READ
    elif "next" in sent:
        book.queue = None
    if body.status is not None:
        reading.choose(target, body.status, now)
        if body.status in reading.DONE and body.finished_on:
            target.finished_at = booklog.noon(body.finished_on)
        if body.status not in (ReadStatus.UNREAD, ReadStatus.WANT_TO_READ):
            if body.started_on:
                target.started_at = booklog.noon(body.started_on)
            elif body.finished_on and target.started_at and booklog.day(target.started_at) > body.finished_on:
                target.started_at = None  # it was read before today: nobody said since when
            book.queue = None
        if target is not book:
            if body.status not in (ReadStatus.WANT_TO_READ, ReadStatus.UNREAD) and not body.finished_on:
                target.last_read_at = now
            target.source = "web"
    if body.page is not None or body.percent is not None:
        if target is not book:
            raise HTTPException(409, "Trove keeps your place in this one itself, as you read it")
        _move(book, body.page, body.percent, now)
    await _save(session, book, old)
    return body.status is not None and target is not book


def _move(book: LogBook, page: int | None, percent: float | None, now: dt.datetime) -> None:
    if percent is None and book.page_count:
        percent = min(100.0, page / book.page_count * 100)
    if page is None and book.page_count:
        page = round(percent / 100 * book.page_count)
    book.page, book.percent = page, percent if percent is not None else book.percent
    if (percent or 0) >= 100:
        reading.finish(book, now)
    elif page or percent:
        reading.read_on(book, MediaType.BOOK, now)
        book.queue = None


async def _save(session: AsyncSession, book: LogBook, old: tuple) -> None:
    """Write it down. Library books follow their progress by themselves; the others are done here."""
    await session.flush()
    if book.item_id is None and (book.status, book.finished_at) != old:
        conn = await session.connection()
        await conn.run_sync(booklog.follow_reads, book.id, old, book.status, book.started_at, book.finished_at)
    await session.commit()


def _tell(background: BackgroundTasks, user: User, book: LogBook) -> None:
    from trove import tracking

    background.add_task(tracking.sync_in_background, user.id, book.item_id)


@router.post("/log", status_code=201)
async def add(body: BookIn, background: BackgroundTasks, session: AsyncSession = Depends(get_session),
              user: User = Depends(current_user)) -> dict[str, Any]:
    """A library's book by `item_id`, or any other by its title. Want to read, unless you say otherwise."""
    if body.item_id is not None:
        book = await _for_item(session, user, body.item_id)
    else:
        if not body.title or not body.title.strip():
            raise HTTPException(400, "Give the book's title")
        authors = [a.strip() for a in body.authors or [] if a.strip()]
        kind = body.format or "paper"
        for b in (await session.execute(select(LogBook).where(LogBook.user_id == user.id, LogBook.item_id.is_(None)))).scalars():
            if b.format == kind and booklog.same_book(body.title, authors, b.title, booklog.loads(b.authors, [])):
                raise HTTPException(409, f"“{b.title}” is already in your reading log")
        book = LogBook(user_id=user.id, title=body.title.strip(), format=kind, status=ReadStatus.UNREAD, percent=0.0)
        session.add(book)
        await session.flush()
        await _set_details(session, book, body)
    if body.status is None and book.status == ReadStatus.UNREAD:
        body.status = ReadStatus.WANT_TO_READ
    if await _give(session, user, book, body):
        _tell(background, user, book)
    return await _full(session, user, book.id)


@router.get("/items/{item_id}/log")
async def item_log(item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    """A library book's page of the log. Blank, with no id, before there is one."""
    item = await check_item_async(session, user, await session.get(Item, item_id))
    found = await session.scalar(select(LogBook.id).where(LogBook.user_id == user.id, LogBook.item_id == item_id))
    if found is not None:
        return await _full(session, user, found)
    snap = await (await session.connection()).run_sync(booklog.snapshot, item.id)
    if snap is None:
        raise HTTPException(400, "Only books and audiobooks go in the reading log")
    blank = LogBook(user_id=user.id, item_id=item.id, status=ReadStatus.UNREAD, percent=0.0, **snap)
    return {**(await _out(session, user, [blank]))[0], "reads": [], "journal": [], "in_library": []}


@router.patch("/items/{item_id}/log")
async def change_item(item_id: int, body: Opinion, background: BackgroundTasks, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict[str, Any]:
    book = await _for_item(session, user, item_id)
    if await _give(session, user, book, body):
        _tell(background, user, book)
    return await _full(session, user, book.id)


class Order(BaseModel):
    ids: list[int]


@router.put("/log/next")
async def reorder(body: Order, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, int]:
    """Up next, in this order. Anything in it that isn't listed stays after the rest."""
    rows = list((await session.execute(select(LogBook).where(*_mine(user), LogBook.queue.is_not(None))
                                       .order_by(LogBook.queue))).scalars())
    place = {book_id: n for n, book_id in enumerate(body.ids)}
    rows.sort(key=lambda b: place.get(b.id, len(place)))
    for n, b in enumerate(rows, 1):
        await session.execute(update(LogBook.__table__).where(LogBook.__table__.c.id == b.id).values(queue=n))
    await session.commit()
    return {"ordered": len(rows)}


# -- goals and charts ----------------------------------------------------------------------


GOALS = {"books": "reading_goal", "pages": "reading_goal_pages", "hours": "reading_goal_hours"}


def _goals(user: User) -> dict[str, int]:
    prefs = booklog.loads(user.preferences, {})
    out = {}
    for name, key in GOALS.items():
        try:
            out[name] = max(0, int(prefs.get(key) or 0))
        except (TypeError, ValueError):
            out[name] = 0
    return out


class GoalsIn(BaseModel):
    books: int | None = Field(default=None, ge=0, le=10000)
    pages: int | None = Field(default=None, ge=0, le=10_000_000)
    hours: int | None = Field(default=None, ge=0, le=8784)


@router.patch("/log/goals")
async def set_goals(body: GoalsIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    """This year's goals. 0 takes one away."""
    row = await session.get(User, user.id)
    prefs = booklog.loads(row.preferences, {})
    for name in body.model_fields_set:
        if (value := getattr(body, name)) is not None:
            prefs[GOALS[name]] = value
    row.preferences = json.dumps(prefs)
    await session.commit()
    return await goals_now(session, row)


async def goals_now(session: AsyncSession, user: User) -> dict[str, Any]:
    from trove.api.v1.stats import goal_finishes

    year = dt.date.today().year
    first, last = dt.date(year, 1, 1), dt.date(year, 12, 31)
    done = await finished_reads(session, user, first, last)
    seconds = await session.scalar(select(func.sum(ReadingDay.seconds)).join(Item, Item.id == ReadingDay.item_id).where(
        ReadingDay.user_id == user.id, ReadingDay.day >= first, ReadingDay.day <= last,
        Item.media_type != MediaType.PODCAST)) or 0
    target = _goals(user)
    return {"year": year,
            "books": {"target": target["books"], "done": sum(1 for d in await goal_finishes(session, user.id) if d.year == year)},
            "pages": {"target": target["pages"], "done": sum(b["page_count"] or 0 for _, b in done if b["format"] != "audiobook")},
            "hours": {"target": target["hours"], "done": round(seconds / 3600, 1)}}


async def finished_reads(session: AsyncSession, user: User, first: dt.date | None = None,
                         last: dt.date | None = None) -> list[tuple[LogRead, dict[str, Any]]]:
    """Every time through a book that ended in this stretch, with the book, oldest first."""
    conds = [*_mine(user), LogRead.outcome == "finished"]
    if first and last:
        conds += [LogRead.ended_on >= first, LogRead.ended_on <= last]
    rows = (await session.execute(select(LogRead, LogBook).join(LogBook, LogBook.id == LogRead.book_id).where(*conds)
                                  .order_by(LogRead.ended_on.nulls_first(), LogRead.id))).all()
    books = list({b.id: b for _, b in rows}.values())
    out: dict[int, dict[str, Any]] = {}
    for at in range(0, len(books), 500):
        out.update({b["id"]: b for b in await _out(session, user, books[at:at + 500])})
    return [(r, out[b.id]) for r, b in rows]


@router.get("/log/stats")
async def charts(year: int | None = Query(default=None, ge=1900, le=2200, description="One year, or everything"),
                 session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    span = (dt.date(year, 1, 1), dt.date(year, 12, 31)) if year else (None, None)
    done = await finished_reads(session, user, *span)
    books = list({b["id"]: b for _, b in done}.values())
    by_month = {m: {"books": 0, "pages": 0} for m in range(1, 13)}
    by_year: Counter[int] = Counter()
    for r, b in done:
        if r.ended_on:
            by_year[r.ended_on.year] += 1
            by_month[r.ended_on.month]["books"] += 1
            if b["format"] != "audiobook":
                by_month[r.ended_on.month]["pages"] += b["page_count"] or 0

    def tally(values, top: int | None = None) -> list[dict[str, Any]]:
        return [{"name": n, "count": c} for n, c in Counter(values).most_common(top)]

    lengths = [b["page_count"] for b in books if b["page_count"] and b["format"] != "audiobook"]
    ratings = [b["rating"] for b in books if b["rating"]]
    days = [(r.ended_on - r.started_on).days + 1 for r, _ in done if r.started_on and r.ended_on]
    stopped = select(func.count(LogRead.id)).join(LogBook, LogBook.id == LogRead.book_id).where(
        *_mine(user), LogRead.outcome == "abandoned")
    if year:
        stopped = stopped.where(LogRead.ended_on >= span[0], LogRead.ended_on <= span[1])
    return {
        "year": year,
        "years": await _years(session, user),
        "finished": len(done),
        "rereads": len(done) - len(books),
        "abandoned": await session.scalar(stopped) or 0,
        "pages": sum(b["page_count"] or 0 for _, b in done if b["format"] != "audiobook"),
        "listened_hours": round(sum(b["duration_seconds"] or 0 for _, b in done if b["format"] == "audiobook") / 3600),
        "average_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "average_pages": round(sum(lengths) / len(lengths)) if lengths else None,
        "average_days": round(sum(days) / len(days)) if days else None,
        "by_month": [{"month": m, **v} for m, v in by_month.items()] if year else [],
        "by_year": [{"year": y, "count": c} for y, c in sorted(by_year.items())],
        "moods": tally(m for b in books for m in b["moods"]),
        "pace": [{"name": p, "count": n} for p in booklog.PACES if (n := sum(b["pace"] == p for b in books))],
        "driven": [{"name": p, "count": n} for p in booklog.DRIVEN if (n := sum(b["driven"] == p for b in books))],
        "formats": tally(b["format"] for b in books),
        "lengths": [{"name": n, "count": sum(lo <= p < hi for p in lengths)} for n, lo, hi in (
            ("Under 300 pages", 0, 300), ("300 to 499", 300, 500), ("500 or more", 500, 10**9))] if lengths else [],
        "ratings": [{"rating": r, "count": c} for r, c in sorted(Counter(ratings).items())],
        "genres": tally((g for b in books for g in b["genres"]), 10),
        "authors": tally((a for b in books for a in b["authors"]), 10),
        "goals": await goals_now(session, user),
    }


# -- in and out ----------------------------------------------------------------------------


@router.get("/log/export.csv")
async def export(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> Response:
    """Everything in the log, with Goodreads' column names so other sites can read it."""
    from trove import logfiles

    books = list((await session.execute(select(LogBook).where(*_mine(user), KEPT).options(
        selectinload(LogBook.reads)).order_by(LogBook.id).execution_options(populate_existing=True))).scalars())
    rows = []
    for at in range(0, len(books), 500):
        part = books[at:at + 500]
        rows += zip(part, await _out(session, user, part), strict=True)
    return Response(logfiles.to_csv(rows), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="trove-reading-log-{dt.date.today()}.csv"'})


@router.post("/log/import")
async def bring_in(request: Request, background: BackgroundTasks, dry_run: bool = True,
                   session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    """Body: the .csv that Goodreads, StoryGraph, Hardcover or Trove exported. A dry run says what it would do."""
    from trove import logfiles

    data = await request.body()
    if len(data) > 30_000_000:
        raise HTTPException(413, "That file is too big to be a reading log")
    try:
        rows = logfiles.read_csv(data)
    except logfiles.NotALog as exc:
        raise HTTPException(400, str(exc)) from exc
    report = await logfiles.bring_in(session, user, rows, dry_run)
    if not dry_run and report["elsewhere"]:
        background.add_task(logfiles.find_covers, user.id)
    return report


# -- one book ------------------------------------------------------------------------------


@router.get("/log/{book_id}")
async def one_book(book_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    return await _full(session, user, book_id)


@router.patch("/log/{book_id}")
async def change(book_id: int, body: BookPatch, background: BackgroundTasks, session: AsyncSession = Depends(get_session),
                 user: User = Depends(current_user)) -> dict[str, Any]:
    book = await _get(session, user, book_id)
    if book.item_id is None:
        await _set_details(session, book, body)
    elif body.model_fields_set & set(Details.model_fields):
        raise HTTPException(409, "This book's details come from your library. Change them on the book's own page.")
    if await _give(session, user, book, body):
        _tell(background, user, book)
    return await _full(session, user, book.id)


@router.delete("/log/{book_id}", status_code=204)
async def remove(book_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> None:
    """Forget a book altogether: its dates, rating, review and journal. A library's own file stays."""
    book = await _get(session, user, book_id)
    p = await _progress(session, book)
    if p is not None:
        reading.choose(p, ReadStatus.UNREAD, dt.datetime.now(dt.UTC))
        p.rating = p.review = None
        await session.flush()
    cover = book.cover_path
    await session.execute(LogBook.__table__.delete().where(LogBook.__table__.c.id == book_id))
    await session.commit()
    delete_cover(cover)


@router.get("/log/{book_id}/cover")
async def cover(book_id: int, w: int | None = Query(default=None, ge=64, le=2000), session: AsyncSession = Depends(get_session),
                user: User = Depends(current_user_or_query_token)) -> FileResponse:
    path = cover_path(await session.scalar(select(LogBook.cover_path).where(LogBook.id == book_id, *_mine(user))))
    if path is None:
        raise HTTPException(404, "No cover for this book")
    if w:
        path = await asyncio.to_thread(resized, path, w)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


class LinkIn(BaseModel):
    item_id: int


@router.post("/log/{book_id}/link")
async def link(book_id: int, body: LinkIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    """Trove has this book now: carry on with the copy in the library, keeping everything said about it."""
    book = await _get(session, user, book_id)
    item = await check_item_async(session, user, await session.get(Item, body.item_id))
    if book.item_id is not None:
        raise HTTPException(409, "This book is already in your library")
    if item.media_type not in booklog.LOGGED:
        raise HTTPException(400, "Only books and audiobooks go in the reading log")
    if await session.scalar(select(LogBook.id).where(LogBook.user_id == user.id, LogBook.item_id == item.id)):
        raise HTTPException(409, "The copy in your library has its own page in your log already")
    old = book.cover_path
    book.item_id, book.cover_path = item.id, None
    await session.flush()
    p = await _progress(session, book, make=True)
    p.status, p.percent, p.rating, p.review = book.status, book.percent, book.rating, book.review
    p.started_at, p.finished_at = book.started_at, book.finished_at
    await session.commit()
    delete_cover(old)
    return await _full(session, user, book_id)


# -- each time through ---------------------------------------------------------------------


class ReadIn(BaseModel):
    started_on: dt.date | None = None
    ended_on: dt.date | None = None
    outcome: Literal["finished", "abandoned"] | None = None

    @field_validator("started_on", "ended_on")
    @classmethod
    def _past(cls, v):
        return _not_later(v)


async def _settle(session: AsyncSession, user: User, book_id: int) -> dict[str, Any]:
    """After the reads were changed by hand, the book's own dates follow them."""
    await session.flush()
    book = await _get(session, user, book_id)
    target = await _progress(session, book, make=True) or book
    old = (target.status, target.finished_at)
    done = [r for r in book.reads if r.outcome == "finished"]
    going = next((r for r in book.reads if r.outcome == "reading"), None)
    last = max((r for r in done if r.ended_on), key=lambda r: (r.ended_on, r.id), default=None)
    if done and target.status in (ReadStatus.UNREAD, ReadStatus.WANT_TO_READ):
        target.status, target.percent = ReadStatus.FINISHED, 100.0
    if (last.ended_on if last else None) != booklog.day(target.finished_at):
        target.finished_at = booklog.noon(last.ended_on) if last else None
    now = going or last
    if now and now.started_on != booklog.day(target.started_at):
        target.started_at = booklog.noon(now.started_on) if now.started_on else None
    await _save(session, book, old)
    return await _full(session, user, book_id)


def _check(r: LogRead) -> None:
    if r.started_on and r.ended_on and r.started_on > r.ended_on:
        raise HTTPException(400, "It can't be finished before it was started")


@router.post("/log/{book_id}/reads", status_code=201)
async def add_read(book_id: int, body: ReadIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    """An earlier time through. With no dates it just counts as read, in no year."""
    await _get(session, user, book_id)
    row = LogRead(book_id=book_id, started_on=body.started_on, ended_on=body.ended_on, outcome=body.outcome or "finished")
    _check(row)
    session.add(row)
    return await _settle(session, user, book_id)


async def _read(session: AsyncSession, user: User, book_id: int, read_id: int) -> LogRead:
    row = next((r for r in (await _get(session, user, book_id)).reads if r.id == read_id), None)
    if row is None:
        raise HTTPException(404, "That isn't there any more")
    return row


@router.patch("/log/{book_id}/reads/{read_id}")
async def change_read(book_id: int, read_id: int, body: ReadIn, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict[str, Any]:
    row = await _read(session, user, book_id, read_id)
    if "started_on" in body.model_fields_set:
        row.started_on = body.started_on
    if row.outcome == "reading":
        if body.outcome or body.ended_on:
            raise HTTPException(400, "You're still reading it. Change the book's status to finish it.")
    else:
        if "ended_on" in body.model_fields_set:
            row.ended_on = body.ended_on
        row.outcome = body.outcome or row.outcome
    _check(row)
    return await _settle(session, user, book_id)


@router.delete("/log/{book_id}/reads/{read_id}")
async def remove_read(book_id: int, read_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    await session.delete(await _read(session, user, book_id, read_id))
    return await _settle(session, user, book_id)


# -- the journal ---------------------------------------------------------------------------


class EntryIn(BaseModel):
    note: str | None = Field(default=None, max_length=20000)
    page: int | None = Field(default=None, ge=0, le=100000)
    percent: float | None = Field(default=None, ge=0, le=100)
    at: dt.datetime | None = None


@router.post("/log/{book_id}/journal", status_code=201)
async def write(book_id: int, body: EntryIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    """A note, or how far you are, or both. For a book Trove doesn't have, it moves your place along."""
    book = await _get(session, user, book_id)
    note = (body.note or "").strip() or None
    if note is None and body.page is None and body.percent is None:
        raise HTTPException(400, "Write something, or say how far you are")
    now = dt.datetime.now(dt.UTC)
    p = await _progress(session, book)
    old = (book.status, book.finished_at)
    page, percent = body.page, body.percent
    if book.item_id is None and (page is not None or percent is not None):
        _move(book, page, percent, now)
        page, percent = book.page, book.percent
    elif page is None and percent is None:
        page, percent = (None, p.percent) if p else (book.page, book.percent)
    session.add(LogEntry(book_id=book.id, at=body.at or now, note=note, page=page or None, percent=percent or None))
    await _save(session, book, old)
    return await _full(session, user, book_id)


async def _entry(session: AsyncSession, user: User, book_id: int, entry_id: int) -> LogEntry:
    row = next((e for e in (await _get(session, user, book_id)).entries if e.id == entry_id), None)
    if row is None:
        raise HTTPException(404, "That isn't there any more")
    return row


@router.patch("/log/{book_id}/journal/{entry_id}")
async def rewrite(book_id: int, entry_id: int, body: EntryIn, session: AsyncSession = Depends(get_session),
                  user: User = Depends(current_user)) -> dict[str, Any]:
    row = await _entry(session, user, book_id, entry_id)
    for name in body.model_fields_set:
        value = getattr(body, name)
        if name == "at" and value is None:
            continue
        setattr(row, name, (value.strip() or None) if isinstance(value, str) else value)
    await session.commit()
    return await _full(session, user, book_id)


@router.delete("/log/{book_id}/journal/{entry_id}")
async def tear_out(book_id: int, entry_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    await session.delete(await _entry(session, user, book_id, entry_id))
    await session.commit()
    return await _full(session, user, book_id)
