"""The reading log: it follows what's read in Trove, and holds what's read elsewhere."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.conftest import own_password
from tests.test_tracking import _setup
from trove import booklog, logfiles
from trove.models import Item, LogBook, ReadingProgress, ReadStatus

TODAY = dt.date.today()
THIS = TODAY.year
GOODREADS = '''Book Id,Title,Author,Additional Authors,ISBN,ISBN13,My Rating,Binding,Number of Pages,Date Read,Date Added,Bookshelves,Exclusive Shelf,My Review,Private Notes,Read Count
1,"The Way of Kings (The Stormlight Archive, #1)",Brandon Sanderson,,"=""0765326353""","=""9780765326355""",5,Hardcover,1007,2024/03/02,2023/12/01,,read,"Long.<br/>Good.",gift from Sam,2
2,Dune,Frank Herbert,,"=""""","=""""",4,Kindle Edition,612,,2024/01/01,,to-read,,,0
3,Piranesi,Susanna Clarke,,,,0,Audiobook,272,,2025/01/01,,currently-reading,,,1
'''
STORYGRAPH = '''Title,Authors,ISBN/UID,Format,Read Status,Date Added,Last Date Read,Dates Read,Read Count,Moods,Pace,Character- or Plot-Driven?,Strong Character Development?,Star Rating,Review,Content Warnings
Piranesi,Susanna Clarke,9781635575637,paperback,read,2022/01/01,2023/05/04,"2022/01/01-2022/01/09, 2023/05/04",2,"mysterious, reflective",medium,A mix,It's complicated,4.75,,"Graphic: Confinement; Minor: Death"
'''


@pytest.fixture
async def ann(client, session, tmp_path, monkeypatch):
    async def nothing(*_a, **_k):
        return None

    monkeypatch.setattr(logfiles, "find_covers", nothing)
    monkeypatch.setattr("trove.tracking.sync_in_background", nothing)
    auth, _, _, dune, other, ch, _ = await _setup(client, session, tmp_path)

    async def call(method, path, want=(200, 201), **kw):
        r = await client.request(method, f"/api/v1{path}", headers=auth, **kw)
        assert r.status_code in (want if isinstance(want, tuple) else (want,)), r.text
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else r

    call.dune, call.other, call.chapter = dune.id, other.id, ch.id
    return call


async def test_reading_in_trove_fills_the_log(ann):
    log = await ann("GET", f"/items/{ann.dune}/log")
    assert log["status"] == "reading" and [r["outcome"] for r in log["reads"]] == ["reading"]
    await ann("PUT", f"/progress/{ann.dune}", json={"percent": 99, "status": "reading"})
    log = await ann("GET", f"/items/{ann.dune}/log")
    assert log["reads"] == [{"id": log["reads"][0]["id"], "started_on": TODAY.isoformat(), "ended_on": TODAY.isoformat(),
                             "outcome": "finished"}] or log["reads"][0]["ended_on"] == TODAY.isoformat()
    assert (await ann("GET", "/log/goals", want=(405, 422))) and (await ann("PATCH", "/log/goals", json={"books": 5}))["books"] == {"target": 5, "done": 1}
    # Taken back: it was never finished.
    await ann("POST", "/items/status", json={"item_ids": [ann.dune], "status": "unread"})
    log = await ann("GET", f"/items/{ann.dune}/log")
    assert log["reads"] == [] and ann.dune not in [b["item_id"] for b in (await ann("GET", "/log"))["items"]]
    # A chapter isn't a book.
    await ann("GET", f"/items/{ann.chapter}/log", want=400)
    assert {b["title"] for b in (await ann("GET", "/log"))["items"]} == {"Other"}


async def test_each_time_through_counts(ann):
    url = f"/items/{ann.dune}/log"
    log = await ann("PATCH", url, json={"status": "finished", "started_on": f"{THIS - 1}-02-01", "finished_on": f"{THIS - 1}-02-10"})
    assert (log["finished_on"], log["started_on"]) == (f"{THIS - 1}-02-10", f"{THIS - 1}-02-01") and len(log["reads"]) == 1
    await ann("PATCH", url, json={"status": "rereading"})
    log = await ann("PATCH", url, json={"status": "finished"})
    assert [r["ended_on"] for r in log["reads"]] == [TODAY.isoformat(), f"{THIS - 1}-02-10"]
    # A date put right moves that read, and doesn't make another.
    log = await ann("PATCH", url, json={"status": "finished", "finished_on": f"{THIS}-01-01"})
    assert [r["ended_on"] for r in log["reads"]] == [f"{THIS}-01-01", f"{THIS - 1}-02-10"]
    log = await ann("POST", f"/log/{log['id']}/reads", json={"ended_on": "2010-06-01"})
    assert len(log["reads"]) == 3 and log["finished_on"] == f"{THIS}-01-01"
    latest = log["reads"][0]["id"]
    log = await ann("PATCH", f"/log/{log['id']}/reads/{latest}", json={"ended_on": f"{THIS - 1}-12-31", "started_on": f"{THIS - 1}-12-01"})
    assert log["finished_on"] == f"{THIS - 1}-12-31" and len(log["reads"]) == 3
    await ann("PATCH", f"/log/{log['id']}/reads/{latest}", want=400, json={"started_on": f"{THIS}-01-01"})
    assert (await ann("GET", f"/log/stats?year={THIS - 1}"))["finished"] == 2
    review = await ann("GET", f"/stats/year/{THIS - 1}")
    assert review["books_finished"] == 2 and review["first"]["id"] == ann.dune
    log = await ann("DELETE", f"/log/{log['id']}/reads/{latest}")
    assert log["finished_on"] == f"{THIS - 1}-02-10"
    progress = await ann("GET", f"/progress/{ann.dune}")
    assert progress["finished_at"].startswith(f"{THIS - 1}-02-10") and progress["status"] == "finished"


async def test_finished_by_mistake_and_abandoned(ann):
    url = f"/items/{ann.dune}/log"
    await ann("PATCH", url, json={"status": "finished"})
    log = await ann("PATCH", url, json={"status": "reading"})
    assert [(r["outcome"], r["ended_on"]) for r in log["reads"]] == [("reading", None)]
    log = await ann("PATCH", url, json={"status": "abandoned"})
    assert log["reads"][0]["outcome"] == "abandoned" and (await ann("GET", "/log?shelf=stopped"))["total"] == 1


async def test_what_you_made_of_it(ann, session):
    url = f"/items/{ann.other}/log"
    body = {"rating": 4.25, "review": "Nice", "notes": "Lent by Jo", "moods": ["tense", "made up", "dark"], "pace": "fast",
            "driven": "plot", "traits": {"flaws": "yes", "x": "yes"}, "warnings": {"Death": "minor", "Own words": "graphic"}}
    log = await ann("PATCH", url, json=body)
    assert (log["rating"], log["moods"], log["traits"]) == (4.25, ["dark", "tense"], {"flaws": "yes"})
    assert log["warnings"] == {"Death": "minor", "Own words": "graphic"} and log["status"] == "reading"
    assert (await ann("GET", f"/items/{ann.other}/review"))["rating"] == 4.25
    log = await ann("PATCH", url, json={"moods": None, "pace": None, "rating": None})
    assert (log["moods"], log["pace"], log["rating"], log["review"]) == ([], None, None, "Nice")
    await ann("PATCH", url, want=422, json={"pace": "warp"})
    await ann("PATCH", url, want=422, json={"finished_on": f"{THIS + 2}-01-01", "status": "finished"})
    await ann("PATCH", url, want=409, json={"page": 12})


async def test_a_paper_book(ann):
    book = await ann("POST", "/log", json={"title": "Piranesi", "authors": ["Susanna Clarke"], "page_count": 272})
    assert book["status"] == "want_to_read" and book["item_id"] is None and book["format"] == "paper"
    await ann("POST", "/log", want=409, json={"title": "piranesi", "authors": ["Susanna Clarke"]})
    url = f"/log/{book['id']}"
    book = await ann("POST", f"{url}/journal", json={"page": 136, "note": "The tides!"})
    assert (book["status"], book["percent"], book["page"]) == ("reading", 50, 136)
    assert [(e["page"], e["percent"], e["note"]) for e in book["journal"]] == [(136, 50, "The tides!")]
    assert (await ann("GET", "/log?shelf=reading&q=clarke"))["total"] == 1
    book = await ann("POST", f"{url}/journal", json={"page": 272})
    assert book["status"] == "finished" and [r["outcome"] for r in book["reads"]] == ["finished"]
    book = await ann("PATCH", f"{url}/journal/{book['journal'][0]['id']}", json={"note": " Done "})
    assert book["journal"][0]["note"] == "Done"
    stats = await ann("GET", f"/log/stats?year={THIS}")
    assert (stats["finished"], stats["pages"], stats["goals"]["pages"]["done"]) == (1, 272, 272)
    assert (await ann("GET", "/stats"))["goal"]["done"] == 1
    await ann("DELETE", url, want=204)
    await ann("GET", url, want=404)


async def test_up_next_keeps_its_order(ann):
    made = [(await ann("POST", "/log", json={"title": t, "next": True}))["id"] for t in ("A", "B", "C")]
    await ann("PUT", "/log/next", json={"ids": [made[2], made[0]]})
    assert [b["title"] for b in (await ann("GET", "/log?shelf=next"))["items"]] == ["C", "A", "B"]
    await ann("PATCH", f"/log/{made[2]}", json={"status": "reading"})
    assert [b["title"] for b in (await ann("GET", "/log?shelf=next"))["items"]] == ["A", "B"]


async def test_the_log_outlives_the_file(ann, session):
    from trove.covers import store_cover
    from trove.models import MediaFile

    item = await session.get(Item, ann.dune)
    item.cover_path = store_cover("dune-cover", Path(__file__).read_bytes()) or None
    session.add(MediaFile(item_id=item.id, path="/nowhere/dune.pdf", fmt="pdf", page_count=412))
    item.page_count = 412
    await session.commit()
    log = await ann("PATCH", f"/items/{ann.dune}/log", json={"status": "finished", "rating": 5, "notes": "mine"})
    await booklog.before_delete(session, Item.id == ann.dune)
    await session.execute(Item.__table__.delete().where(Item.id == ann.dune))
    await session.commit()
    session.expunge_all()
    left = await ann("GET", f"/log/{log['id']}")
    assert (left["item_id"], left["title"], left["rating"], left["page_count"], left["status"], left["notes"]) == (
        None, "Dune", 5, 412, "finished", "mine")
    # Back again, and read: the same page of the log, with the rating it had.
    again = Item(library_id=item.library_id, media_type=item.media_type, uuid="again", title="Dune", sort_title="Dune")
    session.add(again)
    await session.commit()
    assert [c["item_id"] for c in (await ann("GET", f"/log/{log['id']}"))["in_library"]] == [again.id]
    await ann("PUT", f"/progress/{again.id}", json={"percent": 5, "status": "reading"})
    back = await ann("GET", f"/items/{again.id}/log")
    assert (back["id"], back["rating"], len(back["reads"])) == (log["id"], 5, 2)


async def test_linking_by_hand(ann, session):
    book = await ann("POST", "/log", json={"title": "Dune Messiah", "status": "finished", "finished_on": "2020-01-02", "rating": 3.75})
    item = Item(library_id=1, media_type="book", uuid="dm", title="Dune Messiah", sort_title="Dune Messiah")
    session.add(item)
    await session.commit()
    linked = await ann("POST", f"/log/{book['id']}/link", json={"item_id": item.id})
    assert (linked["item_id"], linked["rating"], linked["finished_on"], len(linked["reads"])) == (item.id, 3.75, "2020-01-02", 1)
    assert (await ann("GET", f"/progress/{item.id}"))["status"] == "finished"


async def test_nobody_else_sees_it(ann, client):
    book = await ann("POST", "/log", json={"title": "Secret", "notes": "shh"})
    await ann("POST", "/users", json={"username": "ben", "password": "given-by-ann-1"})
    auth = {"Authorization": f"Bearer {await own_password(client, 'ben', 'given-by-ann-1')}"}
    for method, path in (("GET", ""), ("PATCH", ""), ("DELETE", ""), ("POST", "/reads"), ("POST", "/journal"), ("GET", "/cover")):
        r = await client.request(method, f"/api/v1/log/{book['id']}{path}", headers=auth, json={"note": "x"} if method != "GET" else None)
        assert r.status_code == 404, (method, path, r.text)
    assert (await client.get("/api/v1/log", headers=auth)).json()["total"] == 0


async def test_goodreads_and_storygraph_files(ann, session):
    assert (await ann("POST", "/log/import", content=GOODREADS))["in_library"] == 1
    assert (await ann("GET", "/log"))["total"] == 2  # a dry run writes nothing
    report = await ann("POST", "/log/import?dry_run=false", content=GOODREADS)
    assert (report["books"], report["in_library"], report["elsewhere"], report["ratings"]) == (3, 1, 2, 2)
    # Dune is being read here already, so only the missing rating comes over.
    dune = await ann("GET", f"/items/{ann.dune}/log")
    assert (dune["status"], dune["rating"], dune["page_count"]) == ("reading", 4, 612)
    books = {b["title"]: b for b in (await ann("GET", "/log"))["items"]}
    kings = await ann("GET", f"/log/{books['The Way of Kings']['id']}")
    assert (kings["isbn13"], kings["review"], kings["notes"], kings["page_count"]) == ("9780765326355", "Long.\nGood.", "gift from Sam", 1007)
    assert [r["ended_on"] for r in kings["reads"]] == ["2024-03-02", None]
    await ann("POST", "/log/import?dry_run=false", content=STORYGRAPH)
    before = (await ann("GET", "/log"))["total"]
    for text in (GOODREADS, STORYGRAPH):
        assert (await ann("POST", "/log/import?dry_run=false", content=text))["elsewhere"] == 0
    assert (await ann("GET", "/log"))["total"] == before == 4
    piranesi = await ann("GET", f"/log/{books['Piranesi']['id']}")
    assert (piranesi["moods"], piranesi["pace"], piranesi["driven"], piranesi["rating"]) == (["mysterious", "reflective"], "medium", "mix", 4.75)
    assert piranesi["traits"] == {"development": "complicated"} and piranesi["warnings"] == {"Confinement": "graphic", "Death": "minor"}
    assert [r["ended_on"] for r in piranesi["reads"]] == [None, "2023-05-04", "2022-01-09"]  # still reading it, here
    await ann("POST", "/log/import", want=400, content=b"\x89PNG not a list")
    await ann("POST", "/log/import", want=400, content="Name,Price\nx,1\n")


async def test_out_and_back_in(ann, session):
    book = await ann("POST", "/log", json={"title": "=Odd, \"title\"", "authors": ["A B", "C D"], "status": "finished",
                                           "started_on": "2024-01-01", "finished_on": "2024-01-05", "rating": 2.25, "moods": ["sad"],
                                           "driven": "mix", "traits": {"flaws": "complicated"}, "warnings": {"War": "graphic"}, "review": "a\nb"})
    await ann("POST", f"/log/{book['id']}/reads", json={})
    text = (await ann("GET", "/log/export.csv")).text
    row = next(r for r in logfiles.read_csv(text.encode()) if "Odd" in r.title)
    assert (row.authors, row.rating, row.moods, row.driven, row.traits, row.warnings, row.review) == (
        ["A B", "C D"], 2.25, ["sad"], "mix", {"flaws": "complicated"}, {"War": "graphic"}, "a\nb")
    assert row.times == [(None, None), (dt.date(2024, 1, 1), dt.date(2024, 1, 5))]
    await ann("DELETE", f"/log/{book['id']}", want=204)
    await ann("POST", "/log/import?dry_run=false", content=text)
    back = next(b for b in (await ann("GET", "/log?shelf=finished"))["items"] if "Odd" in b["title"])
    assert len((await ann("GET", f"/log/{back['id']}"))["reads"]) == 2 and back["finished_on"] == "2024-01-05"


async def test_removing_a_library_book_from_the_log(ann, session):
    log = await ann("PATCH", f"/items/{ann.dune}/log", json={"status": "finished", "rating": 4})
    await ann("DELETE", f"/log/{log['id']}", want=204)
    session.expunge_all()
    p = await session.scalar(select(ReadingProgress).where(ReadingProgress.item_id == ann.dune))
    assert (p.status, p.rating) == (ReadStatus.UNREAD, None)
    assert await session.scalar(select(LogBook.id).where(LogBook.item_id == ann.dune)) is None


@pytest.mark.parametrize(("text", "isbn"), [('="0765326353"', "9780765326355"), ("978-0-7653-2635-5", "9780765326355"), ('=""', None)])
def test_isbns(text, isbn):
    assert logfiles._isbn(text) == isbn


def test_migration_brings_over_what_was_read(tmp_path, monkeypatch):
    import sqlite3

    from alembic.config import Config

    from alembic import command
    from trove.config import get_settings

    db = tmp_path / "m.db"
    monkeypatch.setenv("TROVE_DATABASE_URL", f"sqlite+aiosqlite:///{db}")
    get_settings.cache_clear()
    root = Path(__file__).parent.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "0034_home_libraries")
    con = sqlite3.connect(db)

    def add(table, **values):
        needed = {r[1]: "" if "CHAR" in r[2] or r[2] == "TEXT" else 0 for r in con.execute(f"PRAGMA table_info({table})")
                  if r[3] and r[4] is None and not r[5]}
        row = {**needed, **values}
        con.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))

    add("users", id=1, username="ann", password_hash="x")
    add("libraries", id=1, name="B", path="/b", media_type="BOOK")
    add("authors", id=1, name="Frank Herbert")
    for n, (kind, status) in enumerate((("BOOK", "FINISHED"), ("BOOK", "REREADING"), ("AUDIOBOOK", "READING"),
                                        ("COMIC", "FINISHED"), ("BOOK", "UNREAD")), 1):
        add("items", id=n, library_id=1, media_type=kind, title=f"T{n}", sort_title=f"T{n}", uuid=str(n), added_at="2026-01-01 00:00:00")
        done = "2026-02-03 12:00:00" if status in ("FINISHED", "REREADING") else None
        add("reading_progress", user_id=1, item_id=n, status=status, percent=50, started_at="2026-01-05 12:00:00", finished_at=done)
    add("item_credits", item_id=1, author_id=1, role="author")
    con.commit()
    con.close()
    command.upgrade(cfg, "head")
    con = sqlite3.connect(db)
    assert con.execute("SELECT title, format, status, authors FROM log_books ORDER BY id").fetchall() == [
        ("T1", "ebook", "FINISHED", '["Frank Herbert"]'), ("T2", "ebook", "REREADING", "[]"), ("T3", "audiobook", "READING", "[]")]
    assert con.execute("SELECT book_id, started_on, ended_on, outcome FROM log_reads ORDER BY id").fetchall() == [
        (1, "2026-01-05", "2026-02-03", "finished"), (2, None, "2026-02-03", "finished"), (2, "2026-01-05", None, "reading"),
        (3, "2026-01-05", None, "reading")]
    con.close()
    command.downgrade(cfg, "0034_home_libraries")
