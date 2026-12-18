"""Per-user trackers: who gets what, and the opt-outs."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from trove import tracking
from trove.models import (
    Item,
    Library,
    MediaType,
    ReadingProgress,
    ReadStatus,
    Series,
    UserIntegration,
)


async def _setup(client, session, tmp_path):
    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    token = r.json()["access_token"]
    books = Library(name="Books", path=str(tmp_path / "b"), media_type=MediaType.BOOK)
    more = Library(name="Other books", path=str(tmp_path / "o"), media_type=MediaType.BOOK)
    manga = Library(name="Manga", path=str(tmp_path / "m"), media_type=MediaType.COMIC)
    session.add_all([books, more, manga])
    await session.flush()
    s = Series(library_id=manga.id, name="Heat Stroke")
    session.add(s)
    await session.flush()

    def item(lib, title, mt=MediaType.BOOK, series=None, idx=None):
        return Item(library_id=lib.id, media_type=mt, uuid=str(uuid.uuid4()), title=title, sort_title=title,
                    series_id=series, series_index=idx)

    dune, other, ch = item(books, "Dune"), item(more, "Other"), item(manga, "Ch 1", MediaType.COMIC, s.id, 1.0)
    session.add_all([dune, other, ch])
    await session.flush()
    for it in (dune, other, ch):
        session.add(ReadingProgress(user_id=1, item_id=it.id, status=ReadStatus.READING, percent=40.0))
    for name in ("hardcover", "storygraph", "anilist", "mangaupdates"):
        session.add(UserIntegration(user_id=1, provider=name, access_token="x", remote_user_id="1"))
    await session.commit()
    return {"Authorization": f"Bearer {token}"}, books, more, dune, other, ch, s


async def test_each_tracker_gets_only_its_kind_libraries_and_not_opted_out(client, session, tmp_path, monkeypatch):
    from trove.tracking import providers

    sent = []

    async def fake(session, integration, item):
        sent.append((integration.provider, item.title))
        return True

    monkeypatch.setattr(providers, "PUSH", {k: fake for k in providers.PUSH})
    tracking._sent.clear()
    auth, books, more, dune, other, ch, s = await _setup(client, session, tmp_path)

    await tracking.sync_item(session, 1, dune.id)
    await tracking.sync_item(session, 1, ch.id)
    assert sorted(sent) == [("anilist", "Ch 1"), ("hardcover", "Dune"), ("mangaupdates", "Ch 1"), ("storygraph", "Dune")]

    # Same state again: nothing re-sent (page turns don't spam trackers).
    sent.clear()
    await tracking.sync_item(session, 1, dune.id)
    assert sent == []

    # Hardcover only for "Books"; the other library is left out.
    r = await client.patch("/api/v1/tracking/hardcover", headers=auth, json={"library_ids": [books.id]})
    assert r.json()["library_ids"] == [books.id]
    await tracking.sync_item(session, 1, other.id)
    assert sent == [("storygraph", "Other")]

    # A book kept out of tracking, and a whole series.
    sent.clear()
    tracking._sent.clear()
    assert (await client.put(f"/api/v1/items/{dune.id}/tracking", headers=auth, json={"excluded": True})).json() == {"excluded": True}
    assert (await client.put(f"/api/v1/series/{s.id}/tracking", headers=auth, json={"excluded": True})).status_code == 200
    await tracking.sync_item(session, 1, dune.id)
    await tracking.sync_item(session, 1, ch.id)
    assert sent == []
    state = (await client.get(f"/api/v1/items/{ch.id}/tracking", headers=auth)).json()
    assert state == {"excluded": True, "by_series": True}

    # Turning sync off for a tracker.
    await client.put(f"/api/v1/items/{dune.id}/tracking", headers=auth, json={"excluded": False})
    await client.patch("/api/v1/tracking/storygraph", headers=auth, json={"sync": False})
    await tracking.sync_item(session, 1, dune.id)
    assert sent == [("hardcover", "Dune")]

    listed = {t["provider"]: t for t in (await client.get("/api/v1/tracking", headers=auth)).json()}
    assert listed["storygraph"]["experimental"] and not listed["storygraph"]["sync"]
    assert listed["mangaupdates"]["media"] == ["comic"]


async def test_a_failing_tracker_records_its_error_and_others_still_run(client, session, tmp_path, monkeypatch):
    from trove.tracking import providers

    async def ok(session, integration, item):
        return True

    async def boom(session, integration, item):
        raise providers.TrackerError("StoryGraph signed Trove out")

    monkeypatch.setattr(providers, "PUSH", {**{k: ok for k in providers.PUSH}, "storygraph": boom})
    tracking._sent.clear()
    auth, _, _, dune, *_ = await _setup(client, session, tmp_path)
    result = await tracking.sync_item(session, 1, dune.id)
    assert result["hardcover"] == "sent" and "signed Trove out" in result["storygraph"]
    listed = {t["provider"]: t for t in (await client.get("/api/v1/tracking", headers=auth)).json()}
    assert "signed Trove out" in listed["storygraph"]["last_error"]
    assert listed["hardcover"]["last_error"] is None


def test_storygraph_page_parsing():
    from trove.tracking.providers import _csrf, _first_book

    page = '<meta name="csrf-token" content="abc&amp;123" /><div class="book-title-author-and-series"><h3><a href="/books/9f2c-77?x=1">Dune</a>'
    assert _csrf(page) == "abc&123"
    assert _first_book(page) == "9f2c-77"
    assert _first_book("<p>no results</p>") is None


async def test_authors_of_an_item_already_in_the_session(session, tmp_path):
    """Regression: syncing failed with MissingGreenlet when the item was already loaded."""
    from trove.models import Author, ItemCredit
    from trove.tracking.providers import _authors

    lib = Library(name="Books", path=str(tmp_path / "b"), media_type=MediaType.BOOK)
    session.add(lib)
    await session.flush()
    book = Item(library_id=lib.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title="Dune", sort_title="Dune")
    herbert, artist = Author(name="Frank Herbert"), Author(name="Some Artist")
    session.add_all([book, herbert, artist])
    await session.flush()
    session.add_all([ItemCredit(item_id=book.id, author_id=herbert.id, role="author", position=0),
                     ItemCredit(item_id=book.id, author_id=artist.id, role="artist", position=1)])
    await session.commit()
    # `book` stays in the session with its credits never loaded, as during a sync.
    assert await _authors(session, book) == ["Frank Herbert"]


async def test_sync_now_resends_to_one_tracker_and_clears_an_old_error(client, session, tmp_path, monkeypatch):
    from trove.tracking import providers

    calls: list[tuple[str, int]] = []

    async def ok(session, integration, item):
        calls.append((integration.provider, item.id))
        return True

    monkeypatch.setattr(providers, "PUSH", {k: ok for k in providers.PUSH})
    tracking._sent.clear()
    auth, _, _, dune, *_ = await _setup(client, session, tmp_path)
    row = await session.scalar(select(UserIntegration).where(UserIntegration.provider == "hardcover"))
    row.last_error = "old failure"
    await session.commit()

    r = await client.post("/api/v1/tracking/hardcover/sync", headers=auth)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["failed"] == 0 and body["sent"] >= 1
    assert body["tracker"]["last_error"] is None and body["tracker"]["last_sync_at"]
    assert calls and {p for p, _ in calls} == {"hardcover"}  # only the one asked for

    assert (await client.post("/api/v1/tracking/nope/sync", headers=auth)).status_code == 404
