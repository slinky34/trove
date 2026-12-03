"""Audiobook tools and listening sessions."""

from __future__ import annotations

import datetime as dt
import uuid

from trove import audiotools, sessions, watcher
from trove.models import Item, Library, MediaType


def test_chapter_cleanup_and_ffmetadata():
    ch = audiotools.clean_chapters(
        [{"title": "B", "start": 600}, {"title": "A", "start": 3}, {"title": "dup", "start": 600.2},
         {"title": "past the end", "start": 99999}], duration=3600)
    assert ch == [{"title": "A", "start": 0.0}, {"title": "B", "start": 600.0}]
    meta = audiotools._ffmetadata({"title": "Dune; Part=1", "authors": "Frank Herbert"}, ch, 3600)
    assert "title=Dune\; Part\\=1" in meta and "START=600000" in meta and "END=3600000" in meta


def test_device_labels():
    assert sessions.device_label("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/17 Safari/605.1.15") == "Safari on Mac"
    assert sessions.device_label("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) AppleWebKit Mobile Safari/604.1") == "Safari on iPhone"
    assert sessions.device_label(None, "KOReader (Kobo)") == "KOReader (Kobo)"


async def test_sessions_extend_within_the_gap_and_split_after(session, tmp_path):
    lib = Library(name="A", path=str(tmp_path), media_type=MediaType.AUDIOBOOK)
    session.add(lib)
    await session.flush()
    it = Item(library_id=lib.id, media_type=MediaType.AUDIOBOOK, uuid=str(uuid.uuid4()), title="X", sort_title="X")
    session.add(it)
    from trove.models import User

    session.add(User(username="u", password_hash="x"))
    await session.flush()
    t0 = dt.datetime(2026, 12, 1, 20, 0, tzinfo=dt.UTC)
    a = await sessions.record(session, 1, it.id, "Safari on Mac", 0.0, t0)
    await session.flush()
    b = await sessions.record(session, 1, it.id, "Safari on Mac", 300.0, t0 + dt.timedelta(minutes=5))
    assert a is b and b.seconds == 300 and b.end_position == 300.0
    await session.flush()
    c = await sessions.record(session, 1, it.id, "Safari on Mac", 900.0, t0 + dt.timedelta(minutes=40))
    assert c is not a
    await session.flush()
    d = await sessions.record(session, 1, it.id, "KOReader", 10.0, t0 + dt.timedelta(minutes=41))
    assert d is not c


def test_watcher_maps_changes_to_the_right_library():
    libs = {"/library/books": 1, "/library/books/manga": 2}
    assert watcher._library_for("/library/books/manga/x/ch1.cbz", libs) == 2
    assert watcher._library_for("/library/books/Dune.epub", libs) == 1
    assert watcher._library_for("/elsewhere/a.epub", libs) is None
    assert not watcher._interesting("/library/books/a.epub.part")
    assert not watcher._interesting("/library/audio/x/.originals/01.mp3")
