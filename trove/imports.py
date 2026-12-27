"""Moving in from another app: Calibre-Web, Audiobookshelf, Kavita.

Each importer reads the other app's data (never changes it), matches its books to
Trove items, and brings over one user's reading state: status and progress,
finished dates, ratings, audio bookmarks and shelves/collections. A dry run
reports what would match without writing anything.

Matching, best first: the file's path (same files on the same disk), then ISBN /
ASIN, then title + author (or series + chapter number for comics).
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import sqlite3
import uuid as uuidlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import __version__
from trove.models import (
    Bookmark,
    Collection,
    CollectionEntry,
    Item,
    ItemCredit,
    Library,
    MediaFile,
    MediaType,
    ReadingProgress,
    ReadStatus,
)
from trove.reading import FINISHED_ONCE

log = logging.getLogger(__name__)
UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"


class ImportError_(Exception):
    pass


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@dataclass
class Report:
    source: str
    dry_run: bool
    books_seen: int = 0
    matched: int = 0
    progress: int = 0
    finished: int = 0
    bookmarks: int = 0
    shelves: int = 0
    ratings: int = 0
    unmatched: list[str] = field(default_factory=list)

    def out(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["unmatched_count"] = len(self.unmatched)
        d["unmatched"] = self.unmatched[:25]
        return d


class Matcher:
    """Finds the Trove item for a book described by another app."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.by_path: dict[str, int] = {}
        self.by_dir: dict[str, int] = {}
        self.by_isbn: dict[str, int] = {}
        self.by_asin: dict[str, int] = {}
        self.by_title: dict[tuple[str, str], int] = {}
        self.by_title_only: dict[str, list[int]] = {}
        self.chapters: dict[tuple[str, float], int] = {}

    async def load(self) -> Matcher:
        for path, item_id in (await self.session.execute(select(MediaFile.path, MediaFile.item_id))).all():
            self.by_path[path] = item_id
            self.by_dir.setdefault(str(Path(path).parent), item_id)
        rows = await self.session.execute(
            select(Item).options(selectinload(Item.credits).selectinload(ItemCredit.author), selectinload(Item.series))
        )
        for it in rows.scalars():
            if it.isbn13:
                self.by_isbn[it.isbn13] = it.id
            if it.asin:
                self.by_asin[it.asin.upper()] = it.id
            authors = [a.name for a in it.authors]
            for a in authors or [""]:
                self.by_title.setdefault((_norm(it.title), _norm(a)), it.id)
            self.by_title_only.setdefault(_norm(it.title), []).append(it.id)
            if it.series is not None and it.series_index is not None:
                self.chapters[(_norm(it.series.name), float(it.series_index))] = it.id
        return self

    def find(self, *, paths: list[str] = (), isbn: str | None = None, asin: str | None = None,
             title: str | None = None, authors: list[str] = ()) -> int | None:
        for p in paths:
            if p in self.by_path:
                return self.by_path[p]
            if p in self.by_dir:
                return self.by_dir[p]
        if isbn and re.sub(r"[^0-9X]", "", isbn.upper()) in self.by_isbn:
            return self.by_isbn[re.sub(r"[^0-9X]", "", isbn.upper())]
        if asin and asin.upper() in self.by_asin:
            return self.by_asin[asin.upper()]
        t = _norm(title)
        for a in authors:
            hit = self.by_title.get((t, _norm(a)))
            if hit:
                return hit
        only = self.by_title_only.get(t) or []
        return only[0] if len(only) == 1 else None

    def chapter(self, series: str, number: float) -> int | None:
        return self.chapters.get((_norm(series), float(number)))


async def _progress(session: AsyncSession, user_id: int, item_id: int) -> ReadingProgress:
    row = await session.scalar(
        select(ReadingProgress).where(ReadingProgress.user_id == user_id, ReadingProgress.item_id == item_id)
    )
    if row is None:
        row = ReadingProgress(user_id=user_id, item_id=item_id)
        session.add(row)
    return row


def _apply(row: ReadingProgress, *, finished: bool, percent: float | None, when: dt.datetime | None,
           audio_seconds: float | None = None, source: str) -> bool:
    """Take the other app's state unless Trove's own is further along."""
    if row.status in FINISHED_ONCE and not finished:
        return False
    if not finished and percent is not None and (row.percent or 0) >= percent:
        return False
    if finished:
        row.status, row.percent = ReadStatus.FINISHED, 100.0
        row.finished_at = row.finished_at or when
    else:
        row.status = ReadStatus.READING
        row.percent = round(percent or 0, 2)
    if audio_seconds is not None:
        row.audio_position_seconds = audio_seconds
    row.started_at = row.started_at or when
    row.last_read_at = when or row.last_read_at
    row.source = source
    return True


async def _shelf(session: AsyncSession, user_id: int, name: str, item_ids: list[int]) -> bool:
    if not item_ids:
        return False
    shelf = await session.scalar(select(Collection).where(Collection.user_id == user_id, Collection.name == name))
    if shelf is None:
        shelf = Collection(user_id=user_id, name=name[:255], uuid=str(uuidlib.uuid4()))
        session.add(shelf)
        await session.flush()
    have = set((await session.execute(
        select(CollectionEntry.item_id).where(CollectionEntry.collection_id == shelf.id))).scalars())
    pos = len(have)
    for item_id in item_ids:
        if item_id not in have:
            session.add(CollectionEntry(collection_id=shelf.id, item_id=item_id, position=pos))
            have.add(item_id)
            pos += 1
    return True


def _ts(value: Any) -> dt.datetime | None:
    if value in (None, "", 0):
        return None
    try:
        if isinstance(value, (int, float)):
            return dt.datetime.fromtimestamp(value / 1000 if value > 1e11 else value, dt.UTC)
        d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.UTC)
    except (ValueError, OSError):
        return None


# -- Calibre-Web --------------------------------------------------------------------------


async def calibre_web(session: AsyncSession, user_id: int, fields: dict[str, str], dry_run: bool) -> Report:
    """Calibre-Web's app.db: read/unread per book and shelves, for one of its users."""
    from trove import calibre

    report = Report("calibre-web", dry_run)
    app_db = Path(fields.get("app_db") or "")
    if not app_db.is_file():
        raise ImportError_(f"No app.db at {app_db}. Mount Calibre-Web's config folder and give the path to app.db.")
    # Calibre book ids → Trove items, through the Trove library that reads the same Calibre library.
    libs = (await session.execute(select(Library).where(
        Library.media_type == MediaType.BOOK, Library.owner_id.is_(None)))).scalars().all()
    by_calibre_id: dict[int, int] = {}
    matcher = await Matcher(session).load()
    for lib in libs:
        root = Path(lib.path)
        if not calibre.is_calibre_library(root):
            continue
        cal = calibre.CalibreLibrary.load(root)
        for book in cal.by_id.values():
            folder = str(root / book.path)
            item_id = matcher.by_dir.get(folder)
            if item_id:
                by_calibre_id[book.id] = item_id
    if not by_calibre_id:
        raise ImportError_("No Trove library reads a Calibre library yet. Add the Calibre library folder as a "
                           "Books library and scan it first.")
    db = sqlite3.connect(f"file:{app_db}?mode=ro", uri=True)
    try:
        who = (fields.get("username") or "").strip()
        row = db.execute("SELECT id FROM user WHERE name = ?", (who,)).fetchone() if who else None
        if who and row is None:
            raise ImportError_(f"Calibre-Web has no user called {who}")
        cw_user = row[0] if row else db.execute("SELECT id FROM user ORDER BY id LIMIT 1").fetchone()[0]
        reads = db.execute("SELECT book_id, read_status, last_modified FROM book_read_link WHERE user_id = ?",
                           (cw_user,)).fetchall()
        shelves = db.execute("SELECT id, name FROM shelf WHERE user_id = ?", (cw_user,)).fetchall()
        links = db.execute("SELECT shelf, book_id FROM book_shelf_link ORDER BY \"order\"").fetchall()
    finally:
        db.close()
    for book_id, status, modified in reads:
        report.books_seen += 1
        item_id = by_calibre_id.get(book_id)
        if item_id is None:
            report.unmatched.append(f"Calibre book {book_id}")
            continue
        report.matched += 1
        if status not in (1, 2):
            continue
        if not dry_run:
            row = await _progress(session, user_id, item_id)
            if _apply(row, finished=status == 1, percent=1.0 if status == 2 else None, when=_ts(modified),
                      source="calibre-web"):
                report.finished += status == 1
                report.progress += status == 2
        else:
            report.finished += status == 1
            report.progress += status == 2
    for shelf_id, name in shelves:
        ids = [by_calibre_id[b] for s, b in links if s == shelf_id and b in by_calibre_id]
        if ids and (dry_run or await _shelf(session, user_id, name, ids)):
            report.shelves += 1
    if not dry_run:
        await session.commit()
    return report


# -- Audiobookshelf -----------------------------------------------------------------------


async def audiobookshelf(session: AsyncSession, user_id: int, fields: dict[str, str], dry_run: bool) -> Report:
    """Audiobookshelf's API (its server URL and an API token from Settings → Users → your
    account): listening progress, finished books, bookmarks and collections."""
    report = Report("audiobookshelf", dry_run)
    base = (fields.get("url") or "").rstrip("/")
    token = (fields.get("token") or "").strip()
    if not base or not token:
        raise ImportError_("Audiobookshelf needs its address and an API token")
    path_map = _path_map(fields.get("path_map"))
    matcher = await Matcher(session).load()
    async with httpx.AsyncClient(timeout=60, headers={"Authorization": f"Bearer {token}", "User-Agent": UA}) as c:
        me = await c.get(f"{base}/api/me")
        if me.status_code != 200:
            raise ImportError_(f"Audiobookshelf said {me.status_code}; check the address and token")
        me = me.json()
        libraries = (await c.get(f"{base}/api/libraries")).json().get("libraries") or []
        items: dict[str, int | None] = {}
        for lib in libraries:
            page = (await c.get(f"{base}/api/libraries/{lib['id']}/items", params={"limit": 0})).json()
            for li in page.get("results") or []:
                md = ((li.get("media") or {}).get("metadata")) or {}
                path = _mapped(li.get("path") or "", path_map)
                authors = [a.strip() for a in (md.get("authorName") or "").split(",") if a.strip()]
                items[li["id"]] = matcher.find(paths=[path], isbn=md.get("isbn"), asin=md.get("asin"),
                                               title=md.get("title"), authors=authors)
                if items[li["id"]] is None:
                    report.unmatched.append(md.get("title") or li.get("relPath") or li["id"])
        report.books_seen = len(items)
        report.matched = sum(1 for v in items.values() if v)
        for mp in me.get("mediaProgress") or []:
            item_id = items.get(mp.get("libraryItemId"))
            if not item_id or mp.get("episodeId"):
                continue
            finished = bool(mp.get("isFinished"))
            if dry_run:
                report.finished += finished
                report.progress += not finished
                continue
            row = await _progress(session, user_id, item_id)
            if _apply(row, finished=finished, percent=(mp.get("progress") or 0) * 100,
                      when=_ts(mp.get("lastUpdate")), audio_seconds=mp.get("currentTime"), source="audiobookshelf"):
                report.finished += finished
                report.progress += not finished
        for bm in me.get("bookmarks") or []:
            item_id = items.get(bm.get("libraryItemId"))
            if not item_id:
                continue
            report.bookmarks += 1
            if not dry_run:
                locator = f"audio:{float(bm.get('time') or 0):.1f}"
                exists = await session.scalar(select(Bookmark.id).where(
                    Bookmark.user_id == user_id, Bookmark.item_id == item_id, Bookmark.locator == locator))
                if exists is None:
                    session.add(Bookmark(user_id=user_id, item_id=item_id, locator=locator, title=bm.get("title")))
        cols = await c.get(f"{base}/api/collections")
        for col in (cols.json().get("collections") if cols.status_code == 200 else []) or []:
            ids = [items[b["id"]] for b in col.get("books") or [] if items.get(b.get("id"))]
            if ids and (dry_run or await _shelf(session, user_id, col.get("name") or "Audiobookshelf", ids)):
                report.shelves += 1
    if not dry_run:
        await session.commit()
    return report


def _path_map(spec: str | None) -> list[tuple[str, str]]:
    """"/audiobooks=/library/audiobooks" lines: where the other app's paths are in Trove."""
    out = []
    for line in (spec or "").splitlines():
        if "=" in line:
            a, b = line.split("=", 1)
            if a.strip() and b.strip():
                out.append((a.strip().rstrip("/"), b.strip().rstrip("/")))
    return out


def _mapped(path: str, path_map: list[tuple[str, str]]) -> str:
    for a, b in path_map:
        if path == a or path.startswith(a + "/"):
            return b + path[len(a):]
    return path


# -- Kavita --------------------------------------------------------------------------------


async def kavita(session: AsyncSession, user_id: int, fields: dict[str, str], dry_run: bool) -> Report:
    """Kavita's API with your API key (User settings → 3rd Party Clients): chapters read
    per series, want to read, ratings and collections."""
    report = Report("kavita", dry_run)
    base = (fields.get("url") or "").rstrip("/")
    key = (fields.get("api_key") or "").strip()
    if not base or not key:
        raise ImportError_("Kavita needs its address and your API key")
    matcher = await Matcher(session).load()
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": UA}) as c:
        auth = await c.post(f"{base}/api/Plugin/authenticate", params={"apiKey": key, "pluginName": "Trove"})
        if auth.status_code != 200 or not auth.json().get("token"):
            raise ImportError_(f"Kavita said {auth.status_code}; check the address and API key")
        c.headers["Authorization"] = f"Bearer {auth.json()['token']}"
        series = (await c.post(f"{base}/api/Series/all-v2", params={"PageNumber": 1, "PageSize": 0}, json={})).json()
        series_ids: dict[int, int] = {}
        for s in series or []:
            report.books_seen += 1
            detail = await c.get(f"{base}/api/Series/series-detail", params={"seriesId": s["id"]})
            if detail.status_code != 200:
                continue
            d = detail.json()
            chapters = [*d.get("chapters", []), *d.get("specials", []),
                        *[ch for v in d.get("volumes", []) for ch in v.get("chapters", [])]]
            hit = False
            for ch in chapters:
                try:
                    number = float(ch.get("minNumber") if ch.get("minNumber") is not None else ch.get("number") or "x")
                except (TypeError, ValueError):
                    continue
                item_id = matcher.chapter(s.get("name") or "", number)
                if item_id is None:
                    continue
                hit = True
                series_ids[s["id"]] = item_id
                pages, read = ch.get("pages") or 0, ch.get("pagesRead") or 0
                if not read:
                    continue
                finished = pages and read >= pages
                if dry_run:
                    report.finished += bool(finished)
                    report.progress += not finished
                    continue
                row = await _progress(session, user_id, item_id)
                if _apply(row, finished=bool(finished), percent=(read / pages * 100) if pages else None,
                          when=_ts(ch.get("lastReadingProgressUtc") or ch.get("lastModifiedUtc")),
                          source="kavita"):
                    row.page = max(0, read - 1)
                    report.finished += bool(finished)
                    report.progress += not finished
            if hit:
                report.matched += 1
                if s.get("userRating") and not dry_run:
                    first = series_ids[s["id"]]
                    row = await _progress(session, user_id, first)
                    row.rating = row.rating or float(s["userRating"])
                    report.ratings += 1
            else:
                report.unmatched.append(s.get("name") or str(s["id"]))
        want = await c.post(f"{base}/api/want-to-read/v2", params={"PageNumber": 1, "PageSize": 0}, json={})
        wanted = [series_ids[s["id"]] for s in (want.json() if want.status_code == 200 else []) or []
                  if s.get("id") in series_ids]
        if wanted and (dry_run or await _shelf(session, user_id, "Want to read (Kavita)", wanted)):
            report.shelves += 1
        cols = await c.get(f"{base}/api/Collection")
        for col in (cols.json() if cols.status_code == 200 else []) or []:
            got = await c.get(f"{base}/api/Series/series-by-collection",
                              params={"collectionId": col["id"], "PageNumber": 1, "PageSize": 0})
            ids = [series_ids[s["id"]] for s in (got.json() if got.status_code == 200 else []) or []
                   if s.get("id") in series_ids]
            if ids and (dry_run or await _shelf(session, user_id, col.get("title") or "Kavita", ids)):
                report.shelves += 1
    if not dry_run:
        await session.commit()
    return report


IMPORTERS = {"calibre-web": calibre_web, "audiobookshelf": audiobookshelf, "kavita": kavita}

