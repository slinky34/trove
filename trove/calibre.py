"""Reading an existing Calibre library (Calibre-Web style).

A Trove library pointed at a Calibre library folder (the one holding
`metadata.db`) takes each book's details from Calibre's database instead of
guessing them from the files: title and sort, authors, series and number, tags,
publisher, date, description, ISBN and other identifiers, language, rating and
Calibre's cover. Calibre's folder layout (Author/Title (id)/Title - Author.epub)
is matched by path. The database is only ever opened read-only.
"""

from __future__ import annotations

import datetime as dt
import html
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class CalibreBook:
    id: int
    title: str
    sort: str | None
    path: str
    uuid: str | None
    last_modified: dt.datetime | None
    has_cover: bool
    authors: list[str] = field(default_factory=list)
    series: str | None = None
    series_index: float | None = None
    tags: list[str] = field(default_factory=list)
    publisher: str | None = None
    pubdate: dt.datetime | None = None
    comments: str | None = None
    identifiers: dict[str, str] = field(default_factory=dict)
    languages: list[str] = field(default_factory=list)
    rating: float | None = None  # 0-5 stars
    custom: dict[str, str] = field(default_factory=dict)  # custom columns, by display name


def _date(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    # Calibre stores "unknown" as year 101.
    if d.year < 1000:
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.UTC)


def _text(comments: str | None) -> str | None:
    if not comments:
        return None
    text = re.sub(r"<(br|/p|/div|/li)\s*/?>", "\n", comments, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"\n{3,}", "\n\n", text).strip() or None


def _custom_value(datatype: str, raw) -> str | None:
    if raw is None or raw == "":
        return None
    if datatype == "bool":
        return "Yes" if raw else "No"
    if datatype == "rating":
        stars = (float(raw) or 0) / 2
        return f"{stars:g}★" if stars else None
    if datatype == "datetime":
        d = _date(str(raw))
        return d.date().isoformat() if d else None
    if datatype == "comments":
        return _text(str(raw))
    if datatype == "float":
        return f"{float(raw):g}"
    return str(raw).strip() or None


def is_calibre_library(root: Path) -> bool:
    return (root / "metadata.db").is_file()


class CalibreLibrary:
    """All books of one Calibre library, by their folder (relative to the root)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.by_path: dict[str, CalibreBook] = {}
        self.by_id: dict[int, CalibreBook] = {}

    @classmethod
    def load(cls, root: Path) -> CalibreLibrary:
        lib = cls(root)
        db = sqlite3.connect(f"file:{root / 'metadata.db'}?mode=ro", uri=True)
        try:
            lib._read(db)
        finally:
            db.close()
        log.info("Calibre library at %s: %d books", root, len(lib.by_id))
        return lib

    def _read(self, db: sqlite3.Connection) -> None:
        q = db.execute
        for bid, title, sort, path, uuid, modified, has_cover, pubdate, series_index in q(
            "SELECT id, title, sort, path, uuid, last_modified, has_cover, pubdate, series_index FROM books"
        ):
            book = CalibreBook(
                id=bid, title=title, sort=sort, path=path, uuid=uuid, last_modified=_date(modified),
                has_cover=bool(has_cover), pubdate=_date(pubdate), series_index=series_index,
            )
            self.by_id[bid] = book
            self.by_path[path.strip("/")] = book

        def each(sql: str):
            for row in q(sql):
                book = self.by_id.get(row[0])
                if book is not None:
                    yield book, row[1:]

        for book, (name,) in each(
            "SELECT l.book, a.name FROM books_authors_link l JOIN authors a ON a.id = l.author ORDER BY l.id"
        ):
            book.authors.append(name.replace("|", ","))
        for book, (name,) in each("SELECT l.book, s.name FROM books_series_link l JOIN series s ON s.id = l.series"):
            book.series = name
        for book, (name,) in each("SELECT l.book, t.name FROM books_tags_link l JOIN tags t ON t.id = l.tag"):
            book.tags.append(name)
        for book, (name,) in each(
            "SELECT l.book, p.name FROM books_publishers_link l JOIN publishers p ON p.id = l.publisher"
        ):
            book.publisher = name
        for book, (text,) in each("SELECT book, text FROM comments"):
            book.comments = _text(text)
        for book, (kind, val) in each("SELECT book, type, val FROM identifiers"):
            book.identifiers[kind.lower()] = val
        for book, (code,) in each(
            "SELECT l.book, g.lang_code FROM books_languages_link l JOIN languages g ON g.id = l.lang_code "
            "ORDER BY l.item_order"
        ):
            book.languages.append(code)
        for book, (rating,) in each(
            "SELECT l.book, r.rating FROM books_ratings_link l JOIN ratings r ON r.id = l.rating"
        ):
            book.rating = (rating or 0) / 2 or None  # Calibre stores half-stars 0-10
        self._read_custom(db)

    def _read_custom(self, db: sqlite3.Connection) -> None:
        """Calibre's custom columns ("Read in", "Shelf", "My rating", ...)."""
        try:
            cols = db.execute(
                "SELECT id, name, datatype, normalized FROM custom_columns WHERE mark_for_delete = 0"
            ).fetchall()
        except sqlite3.Error:
            return
        for cid, name, datatype, normalized in cols:
            if datatype == "composite" or not isinstance(cid, int):
                continue  # computed from templates; nothing stored
            if normalized:
                sql = (f"SELECT l.book, v.value FROM books_custom_column_{cid}_link l "
                       f"JOIN custom_column_{cid} v ON v.id = l.value ORDER BY l.id")
            else:
                sql = f"SELECT book, value FROM custom_column_{cid}"
            try:
                rows = db.execute(sql).fetchall()
            except sqlite3.Error:
                continue
            values: dict[int, list[str]] = {}
            for bid, raw in rows:
                text = _custom_value(datatype, raw)
                if text:
                    values.setdefault(bid, []).append(text)
            for bid, vals in values.items():
                book = self.by_id.get(bid)
                if book is not None:
                    book.custom[str(name)[:80]] = ", ".join(vals)[:2000]

    def book_for(self, file_path: Path) -> CalibreBook | None:
        """The Calibre book a file belongs to (its folder is the book's path)."""
        try:
            rel = file_path.parent.relative_to(self.root).as_posix()
        except ValueError:
            return None
        return self.by_path.get(rel)


_ISO639 = {"eng": "en", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de", "spa": "es", "ita": "it",
           "jpn": "ja", "kor": "ko", "zho": "zh", "chi": "zh", "por": "pt", "rus": "ru", "nld": "nl", "dut": "nl"}


def overlay(book: CalibreBook, parsed, folder: Path) -> None:
    """Calibre's details win over what was read from the file."""
    from trove.scanner.parsers.base import Credit

    parsed.title = book.title or parsed.title
    if book.sort:
        parsed.sort_title = book.sort
    if book.authors:
        others = [c for c in parsed.credits if c.role not in ("author", "writer")]
        parsed.credits = [Credit(name=a, role="author") for a in book.authors] + others
    if book.series:
        parsed.series_name = book.series
        parsed.series_index = book.series_index
    if book.tags:
        parsed.tags = list(dict.fromkeys([*book.tags, *parsed.tags]))
    parsed.publisher = book.publisher or parsed.publisher
    parsed.published_at = book.pubdate or parsed.published_at
    parsed.description = book.comments or parsed.description
    isbn = re.sub(r"[^0-9Xx]", "", book.identifiers.get("isbn", ""))
    if len(isbn) == 13:
        parsed.isbn13 = isbn
    if book.identifiers.get("amazon"):
        parsed.asin = book.identifiers["amazon"]
    parsed.identifiers.update({f"calibre:{k}": v for k, v in book.identifiers.items()})
    parsed.identifiers["calibre_id"] = str(book.id)
    if book.custom:
        parsed.custom_fields.update(book.custom)
    if book.languages:
        code = book.languages[0]
        parsed.language = _ISO639.get(code, code[:2])
    cover = folder / "cover.jpg"
    if book.has_cover and cover.is_file():
        try:
            parsed.cover_bytes = cover.read_bytes()
            parsed.cover_ext = ".jpg"
        except OSError:
            pass
