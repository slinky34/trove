"""The reading log: what someone read, when, and what they made of it.

Every change to a book's `ReadingProgress`, whoever makes it (the readers, a Kobo, KOReader, an
import), is copied into its `LogBook` by the listeners below, in the same transaction. That's
also where the separate times through a book (`LogRead`) come from. Page turns change neither
status nor dates, so they cost nothing here.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Any

from sqlalchemy import delete, event, insert, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import (
    Author,
    Item,
    ItemCredit,
    LogBook,
    LogRead,
    MediaFile,
    MediaType,
    ReadingProgress,
    ReadStatus,
    Series,
    Tag,
    item_tags,
)
from trove.reading import DONE, FINISHED_ONCE, IN_PROGRESS

log = logging.getLogger(__name__)

LOGGED = (MediaType.BOOK, MediaType.AUDIOBOOK)
MIRRORED = ("status", "rating", "review", "started_at", "finished_at")

MOODS = ("adventurous", "challenging", "dark", "emotional", "funny", "hopeful", "informative", "inspiring",
         "lighthearted", "mysterious", "reflective", "relaxing", "sad", "tense")
PACES = ("slow", "medium", "fast")
DRIVEN = ("plot", "mix", "character")
TRAITS = {"development": "Strong character development", "loveable": "Loveable characters",
          "diverse": "Diverse cast", "flaws": "Characters' flaws are a main focus"}
TRAIT_ANSWERS = ("yes", "complicated", "no")
WARNINGS = (
    "Abandonment", "Ableism", "Addiction", "Adult/minor relationship", "Alcohol", "Animal cruelty", "Animal death",
    "Blood", "Body horror", "Bullying", "Cancer", "Child abuse", "Child death", "Chronic illness", "Confinement",
    "Cursing", "Death", "Death of parent", "Dementia", "Domestic abuse", "Drug use", "Eating disorder",
    "Emotional abuse", "Fatphobia", "Fire/Fire injury", "Genocide", "Gore", "Grief", "Gun violence", "Homophobia",
    "Infertility", "Infidelity", "Injury/Injury detail", "Kidnapping", "Medical content", "Mental illness",
    "Miscarriage", "Misogyny", "Murder", "Panic attacks/disorders", "Physical abuse", "Pregnancy", "Racism", "Rape",
    "Religious bigotry", "Self harm", "Sexism", "Sexual assault", "Sexual content", "Slavery", "Stalking",
    "Suicidal thoughts", "Suicide", "Torture", "Toxic relationship", "Transphobia", "Violence", "War",
    "Xenophobia",
)
WARNING_LEVELS = ("graphic", "moderate", "minor")
FORMATS = ("paper", "ebook", "audiobook")


def loads(text: str | None, empty: Any) -> Any:
    try:
        data = json.loads(text) if text else empty
    except (TypeError, json.JSONDecodeError):
        return empty
    return data if isinstance(data, type(empty)) else empty


def day(at: dt.datetime | None) -> dt.date | None:
    """The day it was, where the server is. SQLite gives back UTC without saying so."""
    if at is None:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=dt.UTC)).astimezone().date()


def noon(on: dt.date) -> dt.datetime:
    """A time on that day, for a date someone typed."""
    return dt.datetime.combine(on, dt.time(12)).astimezone().astimezone(dt.UTC)


def quarter(rating: float | None) -> float | None:
    """Ratings go in quarter stars. None and 0 both mean no rating."""
    return round(rating * 4) / 4 or None if rating is not None else None


def name_key(text: str | None) -> str:
    """A title or a name without its subtitle, punctuation and leading article, to compare."""
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", text or "").split(":")[0].lower()
    t = re.sub(r"[^\w\s]", "", t)
    return re.sub(r"^(the|a|an)\s+", "", re.sub(r"\s+", " ", t).strip())


def same_book(title: str, authors: list[str], other_title: str, other_authors: list[str]) -> bool:
    if not name_key(title) or name_key(title) != name_key(other_title):
        return False
    a, b = {name_key(x) for x in authors}, {name_key(x) for x in other_authors}
    return not a or not b or bool(a & b)


# -- following ReadingProgress -------------------------------------------------------------

_items, _files, _credits = Item.__table__, MediaFile.__table__, ItemCredit.__table__
_books, _reads = LogBook.__table__, LogRead.__table__


def real_pages(conn, item_id: int, pages: int | None) -> int | None:
    """An EPUB has no pages of its own: a scan counts its sections, which isn't what anyone means."""
    if not pages:
        return None
    sections = conn.scalar(select(_files.c.id).where(
        _files.c.item_id == item_id, _files.c.fmt.in_(("epub", "kepub")), _files.c.page_count == pages).limit(1))
    return None if sections else pages


def snapshot(conn, item_id: int) -> dict[str, Any] | None:
    """What to remember of a library's book, for when it's gone. None for what isn't logged."""
    it = conn.execute(select(_items).where(_items.c.id == item_id)).mappings().first()
    if it is None or it["media_type"] not in LOGGED:
        return None
    authors = conn.execute(
        select(Author.__table__.c.name).join(_credits, _credits.c.author_id == Author.__table__.c.id)
        .where(_credits.c.item_id == item_id, _credits.c.role.in_(("author", "writer")))
        .order_by(_credits.c.position)).scalars().all()
    genres = conn.execute(
        select(Tag.__table__.c.name).join(item_tags, item_tags.c.tag_id == Tag.__table__.c.id)
        .where(item_tags.c.item_id == item_id, Tag.__table__.c.kind == "genre")).scalars().all()
    series = conn.scalar(select(Series.__table__.c.name).where(Series.__table__.c.id == it["series_id"])) \
        if it["series_id"] else None
    return {
        "title": it["title"], "authors": json.dumps(list(dict.fromkeys(authors))), "isbn13": it["isbn13"],
        "format": "audiobook" if it["media_type"] == MediaType.AUDIOBOOK else "ebook",
        "duration_seconds": it["duration_seconds"],
        "published_year": it["published_at"].year if it["published_at"] else None,
        "series_name": series, "series_index": it["series_index"], "genres": json.dumps(genres),
    }


def _adopt(conn, user_id: int, item_id: int, snap: dict[str, Any]) -> int | None:
    """A book they already logged, before Trove had it (or before it was deleted and added again)."""
    rows = conn.execute(select(_books.c.id, _books.c.title, _books.c.authors, _books.c.isbn13).where(
        _books.c.user_id == user_id, _books.c.item_id.is_(None),
        (_books.c.format == "audiobook") == (snap["format"] == "audiobook"))).all()
    authors = loads(snap["authors"], [])
    for r in rows:
        if (r.isbn13 and r.isbn13 == snap["isbn13"]) or same_book(r.title, loads(r.authors, []), snap["title"], authors):
            conn.execute(update(_books).where(_books.c.id == r.id).values(item_id=item_id))
            return r.id
    return None


def follow_reads(conn, book_id: int, old: tuple[ReadStatus | None, dt.datetime | None],
                 status: ReadStatus, started: dt.datetime | None, finished: dt.datetime | None) -> None:
    """Keep the times through a book in step with its status."""
    was, was_finished = old
    mine = _reads.c.book_id == book_id
    going = conn.execute(select(_reads).where(mine, _reads.c.outcome == "reading")
                         .order_by(_reads.c.id.desc())).mappings().first()
    drop_going = delete(_reads).where(mine, _reads.c.outcome == "reading")

    if status in DONE and finished is not None:
        on = day(finished)
        if conn.scalar(select(_reads.c.id).where(mine, _reads.c.outcome == "finished", _reads.c.ended_on == on).limit(1)):
            conn.execute(drop_going)
            return
        began = day(started) or (going and going["started_on"])
        values = {"started_on": min(began, on) if began else None, "ended_on": on, "outcome": "finished"}
        if was in DONE and was_finished is not None and day(was_finished) != on:
            # The same time through, with its date put right.
            row = conn.scalar(select(_reads.c.id).where(
                mine, _reads.c.outcome == "finished", _reads.c.ended_on == day(was_finished)).limit(1))
            if row:
                conn.execute(update(_reads).where(_reads.c.id == row).values(**values))
                return
        if going:
            conn.execute(update(_reads).where(_reads.c.id == going["id"]).values(**values))
        else:
            conn.execute(insert(_reads).values(book_id=book_id, **values))
    elif status in IN_PROGRESS:
        if was in DONE and status == ReadStatus.READING and was_finished is not None:
            # "Finished" was a mistake: that time through is still going.
            row = conn.scalar(select(_reads.c.id).where(
                mine, _reads.c.outcome == "finished", _reads.c.ended_on == day(was_finished)).limit(1))
            if row:
                conn.execute(update(_reads).where(_reads.c.id == row).values(outcome="reading", ended_on=None))
                return
        if going is None:
            conn.execute(insert(_reads).values(book_id=book_id, started_on=day(started), ended_on=None, outcome="reading"))
    elif status == ReadStatus.ABANDONED:
        if going:
            conn.execute(update(_reads).where(_reads.c.id == going["id"]).values(
                outcome="abandoned", ended_on=dt.date.today()))
    elif status == ReadStatus.UNREAD:
        conn.execute(drop_going)
        if was in FINISHED_ONCE and was_finished is not None:
            conn.execute(delete(_reads).where(mine, _reads.c.outcome == "finished", _reads.c.ended_on == day(was_finished)))


def _was(state, name: str):
    history = state.attrs[name].history
    return history.deleted[0] if history.deleted else (None if history.added else getattr(state.object, name))


def _mirror(conn, p: ReadingProgress, old: tuple) -> None:
    row = conn.scalar(select(_books.c.id).where(_books.c.user_id == p.user_id, _books.c.item_id == p.item_id))
    status = p.status or ReadStatus.UNREAD
    if row is None and status == ReadStatus.UNREAD and p.rating is None and not p.review:
        return
    snap = snapshot(conn, p.item_id)
    if snap is None:
        return
    values = {**snap, "status": status, "percent": p.percent or 0.0, "page": p.page, "rating": p.rating,
              "review": p.review, "started_at": p.started_at, "finished_at": p.finished_at}
    if status not in (ReadStatus.UNREAD, ReadStatus.WANT_TO_READ):
        values["queue"] = None
    if row is None and (row := _adopt(conn, p.user_id, p.item_id, snap)) is not None:
        # What they had said about it before counts, unless they've said something since.
        before = conn.execute(select(_books.c.rating, _books.c.review).where(_books.c.id == row)).one()
        values["rating"], values["review"] = p.rating or before.rating, p.review or before.review
        conn.execute(update(ReadingProgress.__table__).where(ReadingProgress.__table__.c.id == p.id).values(
            rating=values["rating"], review=values["review"]))
    now = dt.datetime.now(dt.UTC)
    if row is None:
        row = conn.execute(insert(_books).values(
            user_id=p.user_id, item_id=p.item_id, created_at=now, updated_at=now, **values)).inserted_primary_key[0]
    else:
        conn.execute(update(_books).where(_books.c.id == row).values(updated_at=now, **values))
    follow_reads(conn, row, old, status, p.started_at, p.finished_at)


@event.listens_for(ReadingProgress, "after_insert")
def _progress_made(_mapper, conn, p: ReadingProgress) -> None:
    _mirror(conn, p, (None, None))


@event.listens_for(ReadingProgress, "after_update")
def _progress_changed(_mapper, conn, p: ReadingProgress) -> None:
    state = inspect(p)
    if any(state.attrs[a].history.has_changes() for a in MIRRORED):
        _mirror(conn, p, (_was(state, "status"), _was(state, "finished_at")))


# -- books leaving Trove -------------------------------------------------------------------


async def before_delete(session: AsyncSession, which) -> None:
    """Call before deleting the items matching the condition `which`: the log keeps their covers and details after the files are gone."""
    from trove.covers import cover_path, store_cover

    rows = (await session.execute(select(LogBook.id, LogBook.item_id, Item.cover_path).join(
        Item, Item.id == LogBook.item_id).where(which))).all()
    conn = await session.connection()
    for book_id, item_id, cover in rows:
        values = await conn.run_sync(snapshot, item_id) or {}
        pages = await session.scalar(select(Item.page_count).where(Item.id == item_id))
        pages = await conn.run_sync(real_pages, item_id, pages)
        mine = await session.scalar(select(LogBook.page_count).where(LogBook.id == book_id))
        values["page_count"] = mine or pages
        path = cover_path(cover)
        if path is not None:
            values["cover_path"] = store_cover(f"log-{book_id}", path.read_bytes())
        await session.execute(update(_books).where(_books.c.id == book_id).values(**values))


async def move(session: AsyncSession, from_item: int, to_item: int) -> None:
    """Two items became one. Anyone who logged both keeps one book with all its reads."""
    from trove.models import LogEntry

    for b in (await session.execute(select(LogBook.id, LogBook.user_id).where(LogBook.item_id == from_item))).all():
        kept = await session.scalar(select(LogBook.id).where(LogBook.user_id == b.user_id, LogBook.item_id == to_item))
        if kept is None:
            await session.execute(update(_books).where(_books.c.id == b.id).values(item_id=to_item))
            continue
        for table in (LogRead.__table__, LogEntry.__table__):
            await session.execute(update(table).where(table.c.book_id == b.id).values(book_id=kept))
        await session.execute(delete(_books).where(_books.c.id == b.id))
