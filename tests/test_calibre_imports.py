"""Reading a Calibre library, and importing from Calibre-Web and Audiobookshelf."""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import httpx

from trove.models import Item, Library, MediaFile, MediaType, ReadingProgress, ReadStatus
from trove.scanner import LibraryScanner


def _calibre(root: Path, make_epub) -> None:
    """A minimal Calibre library: metadata.db (the tables Trove reads) + one book folder."""
    folder = root / "Frank Herbert" / "Dune (1)"
    folder.mkdir(parents=True)
    make_epub("Dune - Frank Herbert.epub", title="dune draft", author="Somebody", directory=folder)
    (folder / "cover.jpg").write_bytes(b"\xff\xd8not really")
    db = sqlite3.connect(root / "metadata.db")
    db.executescript("""
    CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, sort TEXT, path TEXT, uuid TEXT, last_modified TEXT,
                        has_cover BOOL, pubdate TEXT, series_index REAL);
    CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT);
    CREATE TABLE books_authors_link (id INTEGER PRIMARY KEY, book INTEGER, author INTEGER);
    CREATE TABLE series (id INTEGER PRIMARY KEY, name TEXT);
    CREATE TABLE books_series_link (id INTEGER PRIMARY KEY, book INTEGER, series INTEGER);
    CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT);
    CREATE TABLE books_tags_link (id INTEGER PRIMARY KEY, book INTEGER, tag INTEGER);
    CREATE TABLE publishers (id INTEGER PRIMARY KEY, name TEXT);
    CREATE TABLE books_publishers_link (id INTEGER PRIMARY KEY, book INTEGER, publisher INTEGER);
    CREATE TABLE comments (id INTEGER PRIMARY KEY, book INTEGER, text TEXT);
    CREATE TABLE identifiers (id INTEGER PRIMARY KEY, book INTEGER, type TEXT, val TEXT);
    CREATE TABLE languages (id INTEGER PRIMARY KEY, lang_code TEXT);
    CREATE TABLE books_languages_link (id INTEGER PRIMARY KEY, book INTEGER, lang_code INTEGER, item_order INTEGER);
    CREATE TABLE ratings (id INTEGER PRIMARY KEY, rating INTEGER);
    CREATE TABLE books_ratings_link (id INTEGER PRIMARY KEY, book INTEGER, rating INTEGER);
    INSERT INTO books VALUES (1, 'Dune', 'Dune', 'Frank Herbert/Dune (1)', 'u1', '2026-01-01 00:00:00+00:00', 1,
                              '1965-08-01 00:00:00+00:00', 1.0);
    INSERT INTO authors VALUES (1, 'Frank Herbert');
    INSERT INTO books_authors_link VALUES (1, 1, 1);
    INSERT INTO series VALUES (1, 'Dune Chronicles');
    INSERT INTO books_series_link VALUES (1, 1, 1);
    INSERT INTO tags VALUES (1, 'Science Fiction');
    INSERT INTO books_tags_link VALUES (1, 1, 1);
    INSERT INTO publishers VALUES (1, 'Chilton');
    INSERT INTO books_publishers_link VALUES (1, 1, 1);
    INSERT INTO comments VALUES (1, 1, '<p>Desert <b>planet</b>.</p>');
    INSERT INTO identifiers VALUES (1, 1, 'isbn', '978-0-441-17271-9');
    INSERT INTO languages VALUES (1, 'eng');
    INSERT INTO books_languages_link VALUES (1, 1, 1, 0);
    CREATE TABLE custom_columns (id INTEGER PRIMARY KEY, label TEXT, name TEXT, datatype TEXT, mark_for_delete BOOL,
                                 is_multiple BOOL, normalized BOOL);
    INSERT INTO custom_columns VALUES (1, 'readin', 'Read in', 'int', 0, 0, 0);
    INSERT INTO custom_columns VALUES (2, 'shelf', 'Shelf', 'text', 0, 1, 1);
    INSERT INTO custom_columns VALUES (3, 'owned', 'Owned', 'bool', 0, 0, 0);
    INSERT INTO custom_columns VALUES (4, 'calc', 'Computed', 'composite', 0, 0, 0);
    CREATE TABLE custom_column_1 (id INTEGER PRIMARY KEY, book INTEGER, value INTEGER);
    INSERT INTO custom_column_1 VALUES (1, 1, 2019);
    CREATE TABLE custom_column_2 (id INTEGER PRIMARY KEY, value TEXT);
    CREATE TABLE books_custom_column_2_link (id INTEGER PRIMARY KEY, book INTEGER, value INTEGER);
    INSERT INTO custom_column_2 VALUES (1, 'Living room'), (2, 'Favourites');
    INSERT INTO books_custom_column_2_link VALUES (1, 1, 1), (2, 1, 2);
    CREATE TABLE custom_column_3 (id INTEGER PRIMARY KEY, book INTEGER, value BOOL);
    INSERT INTO custom_column_3 VALUES (1, 1, 1);
    """)
    db.commit()
    db.close()


async def test_a_calibre_library_takes_details_from_metadata_db(session, tmp_path, make_epub):
    root = tmp_path / "calibre"
    _calibre(root, make_epub)
    lib = Library(name="Calibre", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from trove.models import ItemCredit

    item = (await session.execute(select(Item).options(
        selectinload(Item.credits).selectinload(ItemCredit.author), selectinload(Item.series),
        selectinload(Item.tags)))).scalars().one()
    assert item.title == "Dune"
    assert [a.name for a in item.authors] == ["Frank Herbert"]
    assert item.series.name == "Dune Chronicles" and item.series_index == 1.0
    assert item.isbn13 == "9780441172719" and item.publisher == "Chilton" and item.language == "en"
    assert item.description == "Desert planet." and item.published_at.year == 1965
    assert "Science Fiction" in [t.name for t in item.tags]
    import json

    assert json.loads(item.custom_fields) == {"Read in": "2019", "Shelf": "Living room, Favourites", "Owned": "Yes"}


async def test_calibre_web_read_status_and_shelves(client, session, tmp_path, make_epub):
    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}
    root = tmp_path / "calibre"
    _calibre(root, make_epub)
    lib = Library(name="Calibre", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    app_db = tmp_path / "app.db"
    db = sqlite3.connect(app_db)
    db.executescript("""
    CREATE TABLE user (id INTEGER PRIMARY KEY, name TEXT);
    CREATE TABLE book_read_link (id INTEGER PRIMARY KEY, book_id INTEGER, user_id INTEGER, read_status INTEGER, last_modified TEXT);
    CREATE TABLE shelf (id INTEGER PRIMARY KEY, name TEXT, user_id INTEGER);
    CREATE TABLE book_shelf_link (id INTEGER PRIMARY KEY, book_id INTEGER, shelf INTEGER, "order" INTEGER);
    INSERT INTO user VALUES (1, 'admin'), (2, 'ann');
    INSERT INTO book_read_link VALUES (1, 1, 2, 1, '2025-06-01 10:00:00'), (2, 99, 2, 1, NULL);
    INSERT INTO shelf VALUES (1, 'Classics', 2);
    INSERT INTO book_shelf_link VALUES (1, 1, 1, 0);
    """)
    db.commit()
    db.close()
    body = {"fields": {"app_db": str(app_db), "username": "ann"}}
    dry = (await client.post("/api/v1/tools/import/calibre-web", headers=auth, json={**body, "dry_run": True})).json()
    assert dry["matched"] == 1 and dry["finished"] == 1 and dry["shelves"] == 1 and dry["unmatched_count"] == 1
    assert (await session.execute(ReadingProgress.__table__.select())).first() is None
    done = (await client.post("/api/v1/tools/import/calibre-web", headers=auth, json={**body, "dry_run": False})).json()
    assert done["finished"] == 1
    shelves = (await client.get("/api/v1/shelves", headers=auth)).json()
    assert [s["name"] for s in shelves] == ["Classics"]


async def test_audiobookshelf_progress_and_bookmarks(client, session, tmp_path, monkeypatch):
    from trove import imports

    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}
    lib = Library(name="Audio", path=str(tmp_path / "audio"), media_type=MediaType.AUDIOBOOK)
    session.add(lib)
    await session.flush()
    hail = Item(library_id=lib.id, media_type=MediaType.AUDIOBOOK, uuid=str(uuid.uuid4()), title="Project Hail Mary",
                sort_title="Project Hail Mary")
    session.add(hail)
    await session.flush()
    session.add(MediaFile(item_id=hail.id, path="/library/audio/Andy Weir/Project Hail Mary/01.m4b", fmt="m4b",
                          size_bytes=1, mtime=0))
    await session.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/api/me":
            return httpx.Response(200, json={
                "mediaProgress": [{"libraryItemId": "li1", "progress": 0.42, "currentTime": 5000.0, "isFinished": False,
                                   "lastUpdate": 1764000000000}],
                "bookmarks": [{"libraryItemId": "li1", "time": 1234.5, "title": "Rocky"}],
            })
        if p == "/api/libraries":
            return httpx.Response(200, json={"libraries": [{"id": "L1"}]})
        if p == "/api/libraries/L1/items":
            return httpx.Response(200, json={"results": [
                {"id": "li1", "path": "/audiobooks/Andy Weir/Project Hail Mary",
                 "media": {"metadata": {"title": "Project Hail Mary", "authorName": "Andy Weir"}}},
                {"id": "li2", "path": "/audiobooks/X/Y", "media": {"metadata": {"title": "Not here"}}},
            ]})
        if p == "/api/collections":
            return httpx.Response(200, json={"collections": [{"name": "Space", "books": [{"id": "li1"}]}]})
        return httpx.Response(404)

    real = httpx.AsyncClient

    class Fake(real):
        def __init__(self, *a, **k):
            k["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **k)

    monkeypatch.setattr(imports.httpx, "AsyncClient", Fake)
    body = {"fields": {"url": "http://abs", "token": "t", "path_map": "/audiobooks=/library/audio"}, "dry_run": False}
    out = (await client.post("/api/v1/tools/import/audiobookshelf", headers=auth, json=body)).json()
    assert out["matched"] == 1 and out["progress"] == 1 and out["bookmarks"] == 1 and out["shelves"] == 1
    assert out["unmatched"] == ["Not here"]
    p = (await session.execute(ReadingProgress.__table__.select())).first()
    assert p.status == ReadStatus.READING.value or p.status == ReadStatus.READING
    assert p.audio_position_seconds == 5000.0 and round(p.percent) == 42
