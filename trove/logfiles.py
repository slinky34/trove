"""The reading log as a CSV file: out to other sites, and in from Goodreads, StoryGraph,
Hardcover or another Trove.

The sites change their columns now and then, so each is looked for under every name it has had.
"""

from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import booklog
from trove.models import (
    Item,
    ItemCredit,
    LogBook,
    LogRead,
    MediaType,
    ReadingProgress,
    ReadStatus,
    User,
)

log = logging.getLogger(__name__)
MOST_ROWS = 20000


class NotALog(Exception):
    """Says why, for the person who chose the file."""


COLUMNS = {
    "title": ("title", "book title"),
    "authors": ("author", "authors", "author s", "primary author"),
    "more_authors": ("additional authors",),
    "isbn13": ("isbn13", "isbn 13", "isbn uid", "isbn", "isbn 10", "isbn10"),
    "rating": ("my rating", "star rating", "rating"),
    "status": ("exclusive shelf", "read status", "status", "reading status"),
    "finished": ("date read", "last date read", "date finished", "finished", "finished on", "end date"),
    "started": ("date started", "started", "started on", "start date"),
    "times": ("dates read",),
    "count": ("read count",),
    "added": ("date added", "added"),
    "review": ("my review", "review"),
    "notes": ("private notes", "notes"),
    "format": ("binding", "format", "reading format"),
    "pages": ("number of pages", "pages", "page count"),
    "year": ("original publication year", "year published", "publication year", "release year"),
    "moods": ("moods",),
    "pace": ("pace",),
    "driven": ("character or plot driven",),
    "development": ("strong character development",),
    "loveable": ("loveable characters", "lovable characters"),
    "diverse": ("diverse characters",),
    "flaws": ("flawed characters",),
    "warnings": ("content warnings",),
}
STATUSES = {
    "read": ReadStatus.FINISHED, "finished": ReadStatus.FINISHED, "completed": ReadStatus.FINISHED,
    "skimmed": ReadStatus.SKIMMED,
    "currently reading": ReadStatus.READING, "reading": ReadStatus.READING, "rereading": ReadStatus.READING,
    "to read": ReadStatus.WANT_TO_READ, "want to read": ReadStatus.WANT_TO_READ, "tbr": ReadStatus.WANT_TO_READ,
    "did not finish": ReadStatus.ABANDONED, "dnf": ReadStatus.ABANDONED, "abandoned": ReadStatus.ABANDONED,
    "paused": ReadStatus.ON_HOLD, "on hold": ReadStatus.ON_HOLD,
}


@dataclass
class Row:
    title: str
    authors: list[str]
    status: ReadStatus
    isbn13: str | None = None
    format: str = "paper"
    rating: float | None = None
    review: str | None = None
    notes: str | None = None
    pages: int | None = None
    year: int | None = None
    added: dt.date | None = None
    # (started, ended), oldest first. Both can be unknown.
    times: list[tuple[dt.date | None, dt.date | None]] = field(default_factory=list)
    started: dt.date | None = None
    moods: list[str] = field(default_factory=list)
    pace: str | None = None
    driven: str | None = None
    traits: dict[str, str] = field(default_factory=dict)
    warnings: dict[str, str] = field(default_factory=dict)


def _head(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _date(text: str) -> dt.date | None:
    text = text.strip()
    for form in ("%Y/%m/%d", "%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y", "%Y/%m", "%Y-%m", "%Y"):
        try:
            d = dt.datetime.strptime(text[:10] if form in ("%Y/%m/%d", "%Y-%m-%d") else text, form).date()
        except ValueError:
            continue
        return d if dt.date(1900, 1, 1) <= d <= dt.date.today() + dt.timedelta(days=1) else None
    return None


def _times(text: str) -> list[tuple[dt.date | None, dt.date | None]]:
    """StoryGraph's "2021/01/02-2021/01/10, 2023/05/01"."""
    out = []
    for part in re.split(r"[,;]", text):
        days = [_date(d) for d in re.findall(r"\d{4}[/-]\d{1,2}(?:[/-]\d{1,2})?", part)]
        if len(days) >= 2:
            out.append((days[0], days[1]))
        elif days:
            out.append((None, days[0]))
    return [(a if a and b and a <= b else None, b) for a, b in out if b]


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def _isbn(text: str) -> str | None:
    """Goodreads writes ="9780…" so that spreadsheets leave it alone. An ISBN-10 becomes its 13."""
    s = re.sub(r"[^0-9X]", "", text.upper())
    if len(s) == 10:
        s = "978" + s[:9]
        s += str(-sum(int(c) * (3 if n % 2 else 1) for n, c in enumerate(s)) % 10)
    return s if len(s) == 13 and s.isdigit() else None


def _plain(text: str) -> str:
    text = re.sub(r"<br\s*/?>|</p>", "\n", text)
    return re.sub(r"</?(?:b|i|em|strong|p|div|span|a|u|s|blockquote)\b[^>]*>", "", text).strip()[:20000]


def read_csv(data: bytes) -> list[Row]:
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(encoding)
        except UnicodeError:
            continue
        if "\x00" not in text and "itle" in text[:4000]:
            break
    else:
        raise NotALog("That doesn't look like a reading log. Choose the .csv file that Goodreads, StoryGraph or Hardcover gave you.")
    first = text.split("\n", 1)[0]
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=max(",;\t", key=first.count))
    out: list[Row] = []
    try:
        heads = [_head(h) for h in next(reader, [])]
        at = {name: [heads.index(h) for h in names if h in heads] for name, names in COLUMNS.items()}
        if not at["title"] or not (at["authors"] or at["status"]):
            raise NotALog("That file has no Title and Author columns, so it isn't an export from Goodreads, StoryGraph or Hardcover.")
        for cells in reader:
            def get(name: str, cells=cells) -> str:
                return next((c for i in at[name] if i < len(cells) and (c := cells[i].strip())), "")

            if row := _row(get, [cells[i] for i in at["isbn13"] if i < len(cells)]):
                out.append(row)
            if len(out) > MOST_ROWS:
                raise NotALog(f"That file has more than {MOST_ROWS} books in it")
    except csv.Error as exc:
        raise NotALog(f"That file couldn't be read: {exc}") from exc
    if not out:
        raise NotALog("There are no books in that file")
    return out


def _row(get, isbns: list[str]) -> Row | None:
    title = get("title")
    if not title:
        return None
    # "The Way of Kings (The Stormlight Archive, #1)" is how Goodreads says the series.
    title = re.sub(r"\s*\([^()]*#\s*[\d.\-–]+[^()]*\)\s*$", "", title) or title
    authors = [re.sub(r"\s+", " ", a).strip() for a in f"{get('authors')},{get('more_authors')}".split(",") if a.strip()]
    status = STATUSES.get(_head(get("status")))
    times = _times(get("times"))
    finished, started = _date(get("finished")), _date(get("started"))
    if not times and finished:
        times = [(started if started and started <= finished else None, finished)]
    if status is None:
        status = ReadStatus.FINISHED if times or get("finished") else ReadStatus.WANT_TO_READ
    count = int(_number(get("count")) or 0)
    if status in (ReadStatus.FINISHED, ReadStatus.SKIMMED):
        times += [(None, None)] * (max(1, min(count, 50)) - len(times))
    if status == ReadStatus.WANT_TO_READ:
        times = [t for t in times if t[1]]
    kind = _head(get("format"))
    driven = _head(get("driven"))
    traits = {}
    for key in booklog.TRAITS:
        answer = _head(get(key))
        if answer in ("yes", "no") or "complicated" in answer:
            traits[key] = "complicated" if "complicated" in answer else answer
    rating = _number(get("rating"))
    pages, year = _number(get("pages")), _number(get("year"))
    return Row(
        title=title[:1000], authors=list(dict.fromkeys(authors))[:10], status=status,
        isbn13=next((i for c in isbns if (i := _isbn(c))), None),
        format="audiobook" if "audi" in kind else "ebook" if re.search(r"kindle|e ?book|digital|nook", kind) else "paper",
        rating=booklog.quarter(rating) if rating and 0 < rating <= 5 else None,
        review=_plain(get("review")) or None, notes=_plain(get("notes")) or None,
        pages=int(pages) if pages and 0 < pages < 100000 else None,
        year=int(year) if year and -3000 < year < 2200 else None,
        added=_date(get("added")), started=started,
        times=sorted(times, key=lambda t: t[1] or dt.date.min),
        moods=[m for m in booklog.MOODS if m in [_head(x) for x in get("moods").split(",")]],
        pace=p if (p := _head(get("pace"))) in booklog.PACES else None,
        driven="mix" if "mix" in driven else driven if driven in booklog.DRIVEN else None,
        traits=traits, warnings=_warnings(get("warnings")),
    )


def _warnings(text: str) -> dict[str, str]:
    """"Graphic: Death, Grief; Minor: War" here and, as far as known, on StoryGraph."""
    out, level = {}, "moderate"
    known = {w.lower(): w for w in booklog.WARNINGS}
    for part in re.split(r"[;,\n]", text):
        if ":" in part:
            head, part = part.split(":", 1)
            level = next((lv for lv in booklog.WARNING_LEVELS if lv in head.lower()), "moderate")
        if name := part.strip()[:80]:
            out[known.get(name.lower(), name)] = level
    return dict(list(out.items())[:60])


# -- in ------------------------------------------------------------------------------------


class Shelves:
    """What's in the libraries this person may see, and in their log, to find a row's book in."""

    def __init__(self) -> None:
        self.by_isbn: dict[str, list[tuple]] = defaultdict(list)
        self.by_title: dict[str, list[tuple]] = defaultdict(list)

    def put(self, ref, title: str, authors: list[str], isbn: str | None, audio: bool) -> None:
        entry = (ref, title, authors, audio)
        if isbn:
            self.by_isbn[isbn].append(entry)
        self.by_title[booklog.name_key(title)].append(entry)

    def find(self, row: Row):
        audio = row.format == "audiobook"
        hits = list(self.by_isbn.get(row.isbn13 or "", [])) + [
            e for e in self.by_title.get(booklog.name_key(row.title), [])
            if booklog.same_book(row.title, row.authors, e[1], e[2])]
        # The same form of it when there's a choice.
        return min(hits, key=lambda e: e[3] != audio)[0] if hits else None


async def bring_in(session: AsyncSession, user: User, rows: list[Row], dry_run: bool) -> dict[str, Any]:
    """Adds what's missing and never takes anything back: what you've said in Trove wins over the
    file, and bringing the same file in twice changes nothing."""
    from trove.api.access import library_condition

    library, logged = Shelves(), Shelves()
    for i in (await session.execute(select(Item).where(Item.media_type.in_(booklog.LOGGED), library_condition(user)).options(
            selectinload(Item.credits).selectinload(ItemCredit.author)))).scalars().unique():
        library.put(i.id, i.title, [a.name for a in i.authors], i.isbn13, i.media_type == MediaType.AUDIOBOOK)
    for b in (await session.execute(select(LogBook).where(LogBook.user_id == user.id, LogBook.item_id.is_(None)))).scalars():
        logged.put(b.id, b.title, booklog.loads(b.authors, []), b.isbn13, b.format == "audiobook")

    report: dict[str, Any] = {"dry_run": dry_run, "books": len(rows), "in_library": 0, "elsewhere": 0, "already": 0,
                              "finished": 0, "want": 0, "ratings": 0, "reviews": 0, "examples": []}
    for n, row in enumerate(rows, 1):
        item_id = library.find(row)
        book_id = None if item_id else logged.find(row)
        report["in_library" if item_id else "already" if book_id else "elsewhere"] += 1
        report["finished"] += row.status in (ReadStatus.FINISHED, ReadStatus.SKIMMED)
        report["want"] += row.status == ReadStatus.WANT_TO_READ
        report["ratings"] += row.rating is not None
        report["reviews"] += row.review is not None
        if not item_id and not book_id and len(report["examples"]) < 8:
            report["examples"].append(row.title)
        if dry_run:
            continue
        made = await _write(session, user, row, item_id, book_id)
        if not item_id and not book_id:
            logged.put(made, row.title, row.authors, row.isbn13, row.format == "audiobook")
        if n % 100 == 0:
            await session.commit()  # SQLite has one writer: let the others in
            session.expunge_all()
    if not dry_run:
        await session.commit()
        session.expunge_all()
    return report


async def _write(session: AsyncSession, user: User, row: Row, item_id: int | None, book_id: int | None) -> int:
    ended = [t for t in row.times if t[1]]
    last = ended[-1] if ended else None

    def fill(target) -> None:
        if target.status in (None, ReadStatus.UNREAD):
            target.status = row.status
            if row.status in (ReadStatus.FINISHED, ReadStatus.SKIMMED):
                target.percent = 100.0
                target.finished_at = booklog.noon(last[1]) if last else None
                target.started_at = booklog.noon(last[0]) if last and last[0] else None
            elif row.status != ReadStatus.WANT_TO_READ and row.started:
                target.started_at = booklog.noon(row.started)
        target.rating = target.rating or row.rating
        target.review = target.review or row.review

    if item_id:
        p = await session.scalar(select(ReadingProgress).where(
            ReadingProgress.user_id == user.id, ReadingProgress.item_id == item_id))
        if p is None:
            p = ReadingProgress(user_id=user.id, item_id=item_id, percent=0.0, source="import")
            session.add(p)
        fill(p)
        await session.flush()  # its log row follows
        book = await session.scalar(select(LogBook).where(LogBook.user_id == user.id, LogBook.item_id == item_id)
                                    .execution_options(populate_existing=True))
        if book is None:  # "read" taken back, and nothing in the file to say
            return 0
    else:
        book = await session.get(LogBook, book_id) if book_id else None
        if book is None:
            book = LogBook(user_id=user.id, title=row.title, authors=json.dumps(row.authors), isbn13=row.isbn13,
                           format=row.format, published_year=row.year, status=ReadStatus.UNREAD, percent=0.0)
            if row.added:
                book.created_at = booklog.noon(row.added)
            session.add(book)
        old = (book.status, book.finished_at)
        fill(book)
        await session.flush()
        if (book.status, book.finished_at) != old:
            conn = await session.connection()
            await conn.run_sync(booklog.follow_reads, book.id, old, book.status, book.started_at, book.finished_at)
    book.page_count = book.page_count or row.pages
    book.notes = book.notes or row.notes
    book.pace, book.driven = book.pace or row.pace, book.driven or row.driven
    for name in ("moods", "traits", "warnings"):
        if not getattr(book, name) and getattr(row, name):
            setattr(book, name, json.dumps(getattr(row, name)))
    have = list((await session.execute(select(LogRead).where(LogRead.book_id == book.id)
                                       .execution_options(populate_existing=True))).scalars())
    days = {r.ended_on for r in have if r.outcome == "finished"}
    for started, on in row.times:
        if on and on not in days:
            session.add(LogRead(book_id=book.id, started_on=started, ended_on=on, outcome="finished"))
            days.add(on)
    # "Read 3 times" with fewer dates than that: the rest were some time or other.
    known = sum(r.outcome == "finished" for r in have) + sum(1 for o in session.new if isinstance(o, LogRead) and o.book_id == book.id)
    for _ in range(len(row.times) - known):
        session.add(LogRead(book_id=book.id, outcome="finished"))
    await session.flush()
    return book.id


async def find_covers(user_id: int, most: int = 500) -> None:
    """After an import: covers and page counts for the books that came with neither, a few at a time."""
    from trove import activity
    from trove.covers import store_cover
    from trove.db import session_scope
    from trove.metadata import EnrichmentService
    from trove.metadata.providers import ProviderNotConnected
    from trove.metadata.service import fetch_image

    async with session_scope() as session:
        ids = list((await session.execute(select(LogBook.id).where(
            LogBook.user_id == user_id, LogBook.item_id.is_(None), LogBook.cover_path.is_(None))
            .order_by(LogBook.updated_at.desc()).limit(most))).scalars())
    with activity.task("covers", "Finding covers for a reading log") as task:
        for n, book_id in enumerate(ids, 1):
            task["progress"] = (n, len(ids))
            try:
                async with session_scope() as session:
                    book = await session.get(LogBook, book_id)
                    if book is None or book.item_id is not None:
                        continue
                    authors = booklog.loads(book.authors, [])
                    found = await EnrichmentService(session).search(
                        MediaType.AUDIOBOOK if book.format == "audiobook" else MediaType.BOOK, book.title,
                        authors[0] if authors else None, 3, user_id=user_id, isbn=book.isbn13)
                    match = next((m for m in found if m.cover_url and (
                        (book.isbn13 and m.isbn13 == book.isbn13)
                        or booklog.same_book(book.title, authors, m.title, m.authors))), None)
                    if match is None:
                        continue
                    data = await fetch_image(match.cover_url)
                    if data:
                        book.cover_path = await asyncio.to_thread(store_cover, f"log-{book.id}", data)
                    book.page_count = book.page_count or match.page_count
                    book.published_year = book.published_year or (match.published_at.year if match.published_at else None)
                    if not booklog.loads(book.genres, []):
                        book.genres = json.dumps(match.tags[:8])
            except ProviderNotConnected:
                return
            except Exception:  # noqa: BLE001 - one book never stops the rest
                log.info("no cover for logged book %s", book_id, exc_info=True)
            await asyncio.sleep(2)  # the book sites ask for patience


# -- out -----------------------------------------------------------------------------------


OUT = {ReadStatus.FINISHED: "read", ReadStatus.SKIMMED: "read", ReadStatus.READING: "currently-reading",
       ReadStatus.REREADING: "currently-reading", ReadStatus.ABANDONED: "did-not-finish", ReadStatus.ON_HOLD: "paused"}


def to_csv(books: list[tuple[LogBook, dict[str, Any]]]) -> str:
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(["Title", "Author", "Additional Authors", "ISBN13", "My Rating", "Binding", "Number of Pages",
                "Year Published", "Date Read", "Date Added", "Exclusive Shelf", "My Review", "Private Notes",
                "Read Count", "Dates Read", "Moods", "Pace", "Character- or Plot-Driven?",
                "Strong Character Development?", "Loveable Characters?", "Diverse Characters?", "Flawed Characters?",
                "Content Warnings"])
    for b, o in books:
        done = [r for r in b.reads if r.outcome == "finished"]
        times = [f"{r.started_on:%Y/%m/%d}-{r.ended_on:%Y/%m/%d}" if r.started_on else f"{r.ended_on:%Y/%m/%d}"
                 for r in sorted((r for r in done if r.ended_on), key=lambda r: r.ended_on)]
        by_level = [f"{lv.title()}: {', '.join(n for n, x in o['warnings'].items() if x == lv)}"
                    for lv in booklog.WARNING_LEVELS if lv in o["warnings"].values()]
        last = max((r.ended_on for r in done if r.ended_on), default=None)
        w.writerow([o["title"], (o["authors"] or [""])[0], ", ".join(o["authors"][1:]), o["isbn13"] or "",
                    f"{o['rating']:g}" if o["rating"] else 0, {"paper": "Paperback", "ebook": "ebook", "audiobook": "Audiobook"}[b.format],
                    o["page_count"] or "", o["published_year"] or "", f"{last:%Y/%m/%d}" if last else "",
                    f"{b.created_at:%Y/%m/%d}", OUT.get(b.status, "to-read"), o["review"] or "", o["notes"] or "",
                    len(done), ", ".join(times), ", ".join(o["moods"]), o["pace"] or "",
                    {"mix": "A mix"}.get(o["driven"], (o["driven"] or "").title()),
                    *({"complicated": "It's complicated"}.get(a := o["traits"].get(k, ""), a.title()) for k in booklog.TRAITS),
                    "; ".join(by_level)])
    return f.getvalue()
