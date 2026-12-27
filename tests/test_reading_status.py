"""Reading statuses: what picking one does, and how reading changes them."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from tests.test_tracking import _setup
from trove import reading
from trove.models import MediaType, ReadingProgress, ReadStatus

THEN = dt.datetime(2026, 1, 5, tzinfo=dt.UTC)
NOW = dt.datetime(2026, 12, 27, tzinfo=dt.UTC)
S = ReadStatus


def _p(status=S.UNREAD, percent=0.0, finished=None, **kw):
    return ReadingProgress(user_id=1, item_id=1, status=status, percent=percent, finished_at=finished, **kw)


@pytest.mark.parametrize(("status", "percent", "media", "after"), [
    (S.UNREAD, 10, MediaType.BOOK, S.READING),
    (S.WANT_TO_READ, 10, MediaType.BOOK, S.READING),
    (S.ON_HOLD, 40, MediaType.BOOK, S.READING),
    (S.ABANDONED, 40, MediaType.AUDIOBOOK, S.READING),
    (S.READING, 98, MediaType.BOOK, S.FINISHED),
    (S.REREADING, 40, MediaType.BOOK, S.REREADING),
    (S.REREADING, 99, MediaType.BOOK, S.FINISHED),
    (S.FINISHED, 95, MediaType.BOOK, S.FINISHED),  # leafing back a page at the end
    (S.FINISHED, 5, MediaType.BOOK, S.REREADING),
    (S.SKIMMED, 5, MediaType.AUDIOBOOK, S.REREADING),
    (S.FINISHED, 5, MediaType.COMIC, S.READING),
])
def test_reading_changes_the_status(status, percent, media, after):
    p = _p(status, percent, THEN if status in reading.DONE else None)
    reading.moved(p, media, NOW)
    assert p.status == after


def test_a_finished_book_keeps_its_date_until_it_is_finished_again():
    p = _p(S.FINISHED, 100, THEN)
    reading.moved(p, MediaType.BOOK, NOW)
    assert p.finished_at == THEN
    p.percent = 5
    reading.moved(p, MediaType.BOOK, NOW)
    assert (p.status, p.finished_at, p.started_at) == (S.REREADING, THEN, NOW)
    p.percent = 100
    reading.moved(p, MediaType.BOOK, NOW)
    assert (p.status, p.finished_at) == (S.FINISHED, NOW)


def test_rereading_starts_over_only_after_the_end():
    p = _p(S.FINISHED, 100, THEN, locator="epubcfi(/6/40)", audio_position_seconds=99.0)
    reading.choose(p, S.REREADING, NOW)
    assert (p.percent, p.locator, p.audio_position_seconds, p.started_at, p.finished_at) == (0.0, None, None, NOW, THEN)
    p = _p(S.READING, 14, locator="epubcfi(/6/8)", started_at=THEN)
    reading.choose(p, S.REREADING, NOW)
    assert (p.percent, p.locator, p.started_at) == (14, "epubcfi(/6/8)", THEN)


async def test_over_the_api(client, session, tmp_path):
    auth, _, _, dune, *_ = await _setup(client, session, tmp_path)
    url = f"/api/v1/progress/{dune.id}"

    async def pick(status):
        assert (await client.post("/api/v1/items/status", headers=auth, json={"item_ids": [dune.id], "status": status})).status_code == 200
        return (await client.get(f"/api/v1/items/{dune.id}", headers=auth)).json()["progress"]

    async def listed(status):
        page = (await client.get(f"/api/v1/items?statuses={status}", headers=auth)).json()
        return dune.id in [i["id"] for i in page["items"]]

    async def going():
        return dune.id in [i["id"] for i in (await client.get("/api/v1/dashboard/continue", headers=auth)).json()]

    # The ebook reader says "reading" on every page, also the last.
    read = {"percent": 40, "status": "reading", "locator": "epubcfi(/6/8)"}
    assert (await client.put(url, headers=auth, json=read)).json()["status"] == "reading"
    done = (await client.put(url, headers=auth, json={**read, "percent": 99})).json()
    assert done["status"] == "finished" and done["finished_at"] and done["started_at"]

    for status in ("on_hold", "skimmed", "abandoned", "want_to_read", "finished"):
        assert (await pick(status))["status"] == status
        assert await listed(status) and not await going()
    again = await pick("rereading")
    assert again["percent"] == 0 and again["finished_at"]
    assert await listed("rereading") and await listed("reading") and await going()
    assert (await client.put(url, headers=auth, json=read)).json()["status"] == "rereading"
    fresh = await pick("unread")
    assert fresh["started_at"] is None and fresh["finished_at"] is None
    row = await session.scalar(select(ReadingProgress).where(ReadingProgress.item_id == dune.id))
    assert row.status == S.UNREAD


async def test_picking_a_status_tells_the_trackers(client, session, tmp_path, monkeypatch):
    from trove import tracking

    told = []

    async def note(user_id, item_id):
        told.append(item_id)

    monkeypatch.setattr(tracking, "sync_in_background", note)
    auth, _, _, dune, *_ = await _setup(client, session, tmp_path)
    await client.post("/api/v1/items/status", headers=auth, json={"item_ids": [dune.id], "rating": 4})
    assert told == []
    await client.post("/api/v1/items/status", headers=auth, json={"item_ids": [dune.id], "status": "finished"})
    assert told == [dune.id]
