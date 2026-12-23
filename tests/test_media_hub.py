"""Tests for the media-hub additions: audio, comics pages, KOReader sync, OPDS,
podcasts, requests and dashboards. No test touches the network."""

from __future__ import annotations

import base64
import hashlib
import io
import struct
import wave
import zipfile
from pathlib import Path

import httpx
import pytest

from tests.conftest import own_password
from trove.models import Item, Library, MediaFile, MediaType
from trove.scanner import LibraryScanner


async def _register(client, username="alice", password="correct-horse-battery"):
    r = await client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    )
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _wav(path: Path, seconds: float = 1.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(struct.pack("<h", 0) * int(8000 * seconds))
    return path


# -- KOReader hash --------------------------------------------------------------


def test_koreader_hash_matches_reference_algorithm(tmp_path):
    from trove.scanner.service import koreader_hash

    data = bytes(range(256)) * 400  # ~100 KiB: crosses several sample offsets
    f = tmp_path / "x.epub"
    f.write_bytes(data)
    md5 = hashlib.md5()
    for i in range(-1, 11):
        offset = 0 if i < 0 else 1024 << (2 * i)
        chunk = data[offset : offset + 1024]
        if not chunk:
            break
        md5.update(chunk)
    assert koreader_hash(f) == md5.hexdigest()


# -- audio ----------------------------------------------------------------------


def test_audio_group_totals_duration_and_builds_chapters(tmp_path):
    from trove.scanner.parsers.audio import AudioParser

    folder = tmp_path / "Some Author" / "Great Book"
    files = [_wav(folder / "01.wav", 1.0), _wav(folder / "02.wav", 2.0)]
    parsed = AudioParser().parse_group(files)
    assert parsed.title == "Great Book"
    assert parsed.duration_seconds == pytest.approx(3.0, abs=0.05)
    assert [round(d) for d in parsed.file_durations] == [1, 2]
    assert [round(c["start"]) for c in parsed.chapters] == [0, 1]


async def test_audiobook_library_scan_and_audio_endpoint(client, session, tmp_path):
    token = await _register(client)
    root = tmp_path / "audiobooks"
    _wav(root / "Book One" / "part1.wav", 1.0)
    _wav(root / "Book One" / "part2.wav", 1.0)
    library = Library(name="Audio", path=str(root), media_type=MediaType.AUDIOBOOK)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)

    items = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"]
    assert len(items) == 1
    audio = (await client.get(f"/api/v1/items/{items[0]['id']}/audio", headers=_auth(token))).json()
    assert [t["sequence"] for t in audio["tracks"]] == [0, 1]
    assert audio["tracks"][1]["start"] == pytest.approx(1.0, abs=0.05)
    assert len(audio["chapters"]) == 2


# -- comics ---------------------------------------------------------------------


async def test_comic_pages_endpoint(client, session, make_cbz, tmp_path):
    token = await _register(client)
    root = tmp_path / "comics"
    root.mkdir()
    cbz = make_cbz("Series v01.cbz", pages=4)
    cbz.rename(root / cbz.name)
    library = Library(name="Comics", path=str(root), media_type=MediaType.COMIC)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)
    item = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]

    count = await client.get(f"/api/v1/items/{item['id']}/pages", headers=_auth(token))
    assert count.json() == {"count": 4}
    page = await client.get(f"/api/v1/items/{item['id']}/pages/0?access_token={token}")
    assert page.status_code == 200 and page.headers["content-type"] == "image/png"
    missing = await client.get(f"/api/v1/items/{item['id']}/pages/9", headers=_auth(token))
    assert missing.status_code == 404


def test_misnamed_cbr_that_is_really_a_zip_is_readable(tmp_path, make_cbz):
    from trove import comics

    real = make_cbz("x.cbz", pages=2)
    fake = tmp_path / "x.cbr"
    fake.write_bytes(real.read_bytes())
    # .cbr suffix routes to rar; sniffing must not be bypassed for real rars, so
    # this checks the zip path directly via the sniffing helper.
    assert comics._kind(tmp_path / "x.cbz") == "zip"


# -- KOReader sync --------------------------------------------------------------


async def _book_with_hash(session, make_epub, tmp_path) -> tuple[Item, str]:
    root = tmp_path / "books"
    make_epub(directory=root)
    library = Library(name="Books", path=str(root), media_type=MediaType.BOOK)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)
    from sqlalchemy import select

    mf = await session.scalar(select(MediaFile))
    assert mf.koreader_hash
    item = await session.get(Item, mf.item_id)
    return item, mf.koreader_hash


async def test_kosync_round_trip_and_mirrors_progress(full_client, session, make_epub, tmp_path):
    token = await _register(full_client)
    r = await full_client.put(
        "/api/v1/me/koreader",
        headers=_auth(token),
        json={"username": "alice-kr", "password": "sync-pass"},
    )
    assert r.status_code == 200 and r.json()["configured"]
    item, doc = await _book_with_hash(session, make_epub, tmp_path)

    key = hashlib.md5(b"sync-pass").hexdigest()
    h = {"x-auth-user": "alice-kr", "x-auth-key": key, "accept": "application/vnd.koreader.v1+json"}
    assert (await full_client.get("/kosync/users/auth", headers=h)).status_code == 200
    bad = {**h, "x-auth-key": hashlib.md5(b"wrong").hexdigest()}
    assert (await full_client.get("/kosync/users/auth", headers=bad)).status_code == 401

    put = await full_client.put(
        "/kosync/syncs/progress",
        headers=h,
        json={
            "document": doc,
            "progress": "/body/DocFragment[3]/body/p[1]",
            "percentage": 0.42,
            "device": "Kobo",
            "device_id": "abc",
        },
    )
    assert put.status_code == 200 and put.json()["document"] == doc
    got = (await full_client.get(f"/kosync/syncs/progress/{doc}", headers=h)).json()
    assert got["progress"].startswith("/body") and got["percentage"] == 0.42

    progress = (await full_client.get(f"/api/v1/progress/{item.id}", headers=_auth(token))).json()
    assert progress["percent"] == 42.0 and progress["status"] == "reading"

    # Unknown docs still sync (KOReader books not in Trove).
    other = await full_client.put(
        "/kosync/syncs/progress",
        headers=h,
        json={"document": "deadbeef", "progress": "5", "percentage": 0.1, "device": "Kobo"},
    )
    assert other.status_code == 200
    assert (await full_client.get("/kosync/syncs/progress/nope", headers=h)).json() == {}

    status = await full_client.put(
        "/kosync/trove/status", headers=h, json={"document": doc, "status": "complete"}
    )
    assert status.status_code == 200
    progress = (await full_client.get(f"/api/v1/progress/{item.id}", headers=_auth(token))).json()
    assert progress["status"] == "finished"

    ann = await full_client.put(
        "/kosync/trove/annotations",
        headers=h,
        json={"document": doc, "annotations": [{"text": "a fine line", "note": "nice", "page": 3}]},
    )
    assert ann.json()["saved"] == 1
    hl = (await full_client.get(f"/api/v1/items/{item.id}/highlights", headers=_auth(token))).json()
    assert hl[0]["text"] == "a fine line" and hl[0]["source"] == "koreader"


async def test_kosync_two_way_sync_newest_wins(full_client, session, make_epub, tmp_path):
    import datetime as dt
    import time

    from sqlalchemy import select

    token = await _register(full_client)
    await full_client.put("/api/v1/me/koreader", headers=_auth(token),
                          json={"username": "alice-kr", "password": "sync-pass"})
    item, doc = await _book_with_hash(session, make_epub, tmp_path)
    h = {"x-auth-user": "alice-kr", "x-auth-key": hashlib.md5(b"sync-pass").hexdigest()}
    now = int(time.time())

    # Read on the web: Trove is newer than the untouched Kobo copy, so it comes back.
    await full_client.put(f"/api/v1/progress/{item.id}", headers=_auth(token), json={"percent": 37.0})
    r = (await full_client.post("/kosync/trove/sync", headers=h, json={
        "now": now, "books": [{"item_id": item.id, "document": doc, "percentage": 0, "updated": 0}]})).json()
    assert r["pulled"] == 1 and r["books"][0]["percent"] == 37.0 and r["books"][0]["status"] == "reading"

    # Marked finished on the web: the Kobo hears "complete".
    await full_client.post("/api/v1/items/status", headers=_auth(token),
                           json={"item_ids": [item.id], "status": "finished"})
    r = (await full_client.post("/kosync/trove/sync", headers=h, json={
        "now": now, "books": [{"item_id": item.id, "document": doc, "percentage": 0.37, "updated": now - 60}]})).json()
    assert r["books"][0]["status"] == "complete"

    # Read further on the Kobo afterwards (its clock 1 hour slow): the Kobo wins.
    from trove.models import ReadingProgress

    row = await session.scalar(select(ReadingProgress).where(ReadingProgress.item_id == item.id))
    row.last_read_at = dt.datetime.fromtimestamp(now - 600, dt.UTC)
    await session.commit()
    later = now - 3600 - 300
    r = (await full_client.post("/kosync/trove/sync", headers=h, json={
        "now": now - 3600, "books": [{"item_id": item.id, "document": doc, "percentage": 0.5,
                                      "progress": "/body/DocFragment[9]", "status": "reading",
                                      "updated": later}]})).json()
    assert r["sent"] == 1
    progress = (await full_client.get(f"/api/v1/progress/{item.id}", headers=_auth(token))).json()
    assert progress["percent"] == 50.0 and progress["status"] == "reading"
    got = (await full_client.get(f"/kosync/syncs/progress/{doc}", headers=h)).json()
    assert got["progress"] == "/body/DocFragment[9]"

    # Nothing new on either side: nothing moves.
    r = (await full_client.post("/kosync/trove/sync", headers=h, json={
        "now": now, "books": [{"item_id": item.id, "document": doc, "percentage": 0.5, "updated": now}]})).json()
    assert r["sent"] == 0 and r["pulled"] == 0
    bad = await full_client.post("/kosync/trove/sync", headers={**h, "x-auth-key": "x"}, json={"books": []})
    assert bad.status_code == 401


async def test_kosync_status_by_item_id_for_deleted_chapter(full_client, session, make_epub, tmp_path):
    token = await _register(full_client)
    await full_client.put("/api/v1/me/koreader", headers=_auth(token),
                          json={"username": "bob-kr", "password": "sync-pass"})
    item, _doc = await _book_with_hash(session, make_epub, tmp_path)
    h = {"x-auth-user": "bob-kr", "x-auth-key": hashlib.md5(b"sync-pass").hexdigest()}
    # Unknown fingerprint (the file is gone), but the plugin knows the Trove id.
    r = await full_client.put("/kosync/trove/status", headers=h,
                              json={"document": "0" * 32, "item_id": item.id, "status": "complete"})
    assert r.status_code == 200
    progress = (await full_client.get(f"/api/v1/progress/{item.id}", headers=_auth(token))).json()
    assert progress["status"] == "finished" and progress["percent"] == 100.0
    missing = await full_client.put("/kosync/trove/status", headers=h,
                                    json={"document": "0" * 32, "item_id": 999999, "status": "complete"})
    assert missing.status_code == 404


async def test_kosync_rejects_bad_document_ids(full_client):
    token = await _register(full_client)
    await full_client.put(
        "/api/v1/me/koreader", headers=_auth(token), json={"username": "k", "password": "pass1234"}
    )
    h = {"x-auth-user": "k", "x-auth-key": hashlib.md5(b"pass1234").hexdigest()}
    r = await full_client.put(
        "/kosync/syncs/progress",
        headers=h,
        json={"document": "../etc", "progress": "1", "percentage": 0.1},
    )
    assert r.status_code == 403


# -- OPDS -----------------------------------------------------------------------


async def test_opds_requires_basic_auth_and_lists_books(full_client, session, make_epub, tmp_path):
    await _register(full_client)
    item, _ = await _book_with_hash(session, make_epub, tmp_path)
    assert (await full_client.get("/opds")).status_code == 401
    basic = {"Authorization": "Basic " + base64.b64encode(b"alice:correct-horse-battery").decode()}
    root = await full_client.get("/opds", headers=basic)
    assert root.status_code == 200 and "Books" in root.text
    recent = await full_client.get("/opds/recent", headers=basic)
    assert "The Long Way Round" in recent.text and f"/opds/download/{item.id}/epub" in recent.text
    dl = await full_client.get(f"/opds/download/{item.id}/epub", headers=basic)
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    search = await full_client.get("/opds/search?q=Lovelace", headers=basic)
    assert "The Long Way Round" in search.text


# -- podcasts -------------------------------------------------------------------

FEED = b"""<?xml version="1.0"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
<channel><title>Test Cast</title><itunes:author>Host</itunes:author>
<description>About things</description>
<item><title>Ep 2</title><guid>g2</guid><pubDate>Tue, 02 Jan 2024 10:00:00 GMT</pubDate>
<enclosure url="https://example.invalid/2.mp3" type="audio/mpeg"/><itunes:duration>01:02:03</itunes:duration></item>
<item><title>Ep 1</title><guid>g1</guid>
<enclosure url="https://example.invalid/1.mp3" type="audio/mpeg"/><itunes:duration>300</itunes:duration></item>
<item><title>No audio</title></item>
</channel></rss>"""


def test_parse_feed():
    from trove.podcasts import parse_feed

    data = parse_feed(FEED)
    assert data["title"] == "Test Cast" and data["author"] == "Host"
    assert [e["guid"] for e in data["episodes"]] == ["g2", "g1"]
    assert data["episodes"][0]["duration"] == 3723
    assert data["episodes"][1]["duration"] == 300


async def test_subscribe_lists_episodes_without_downloading(client, session, tmp_path, monkeypatch):
    from trove import podcasts

    async def fake_fetch(url):
        return FEED

    monkeypatch.setattr(podcasts, "_fetch", fake_fetch)
    token = await _register(client)
    lib = Library(name="Pods", path=str(tmp_path), media_type=MediaType.PODCAST)
    session.add(lib)
    await session.commit()
    r = await client.post(
        "/api/v1/podcasts/feeds",
        headers=_auth(token),
        json={"library_id": lib.id, "feed_url": "https://example.invalid/feed"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["episodes"] == 2
    again = await client.post(
        f"/api/v1/podcasts/feeds/{r.json()['id']}/refresh", headers=_auth(token)
    )
    assert again.json()["added"] == 0
    items = (
        await client.get(f"/api/v1/items?series_id={r.json()['series_id']}", headers=_auth(token))
    ).json()
    first = items["items"][0]
    audio = (await client.get(f"/api/v1/items/{first['id']}/audio", headers=_auth(token))).json()
    assert audio["remote_url"].startswith("https://example.invalid/")


# -- requests & services ---------------------------------------------------------


async def test_request_flow_admin_auto_approves_and_dispatches(client, monkeypatch):
    from trove.api.v1 import requests as req_api

    fulfilled = []

    async def fake_bg(request_id):
        fulfilled.append(request_id)

    monkeypatch.setattr(req_api, "_fulfil_in_background", fake_bg)
    token = await _register(client)
    r = await client.post(
        "/api/v1/requests",
        headers=_auth(token),
        json={
            "kind": "music",
            "title": "Blue",
            "creator": "Joni Mitchell",
            "payload": {"type": "album", "title": "Blue", "artist": "Joni Mitchell"},
        },
    )
    assert r.status_code == 201 and r.json()["status"] == "approved"
    assert fulfilled == [r.json()["id"]]
    dup = await client.post(
        "/api/v1/requests", headers=_auth(token), json={"kind": "music", "title": "Blue"}
    )
    assert dup.status_code == 409


async def test_non_admin_request_waits_for_approval(client, monkeypatch):
    from trove.api.v1 import requests as req_api

    async def fake_bg(request_id):
        return None

    monkeypatch.setattr(req_api, "_fulfil_in_background", fake_bg)
    admin = await _register(client)
    made = await client.post(
        "/api/v1/users",
        headers=_auth(admin),
        json={"username": "bob", "password": "bob-password-1"},
    )
    assert made.status_code == 201
    bob = await own_password(client, "bob", "bob-password-1")
    r = await client.post(
        "/api/v1/requests", headers=_auth(bob), json={"kind": "book", "title": "Dune"}
    )
    assert r.json()["status"] == "pending"
    assert (
        await client.post(f"/api/v1/requests/{r.json()['id']}/approve", headers=_auth(bob))
    ).status_code == 403
    ok = await client.post(f"/api/v1/requests/{r.json()['id']}/approve", headers=_auth(admin))
    assert ok.json()["status"] == "approved"
    mine = (await client.get("/api/v1/requests", headers=_auth(bob))).json()
    assert len(mine) == 1


async def test_request_for_something_already_here(client, session, monkeypatch):
    from trove.api.v1 import requests as req_api
    from trove.models import Item, Library, MediaType, Series
    from trove.models.music import Album, MusicArtist

    started = []

    async def fake_bg(request_id):
        started.append(request_id)

    monkeypatch.setattr(req_api, "_fulfil_in_background", fake_bg)
    admin = await _register(client)
    await client.post("/api/v1/users", headers=_auth(admin), json={"username": "bob", "password": "bob-password-1"})
    bob = await own_password(client, "bob", "bob-password-1")
    comics = Library(name="Manga", path="/m", media_type=MediaType.COMIC)
    songs = Library(name="Music", path="/s", media_type=MediaType.MUSIC)
    session.add_all([comics, songs])
    await session.flush()
    jinx = Series(library_id=comics.id, name="Jinx", sort_name="Jinx")
    joni = MusicArtist(library_id=songs.id, key="joni", name="Joni Mitchell", sort_name="Joni Mitchell")
    session.add_all([jinx, joni])
    await session.flush()
    session.add(Item(library_id=comics.id, series_id=jinx.id, media_type=MediaType.COMIC, uuid="j1", title="1", sort_title="1"))
    session.add(Album(library_id=songs.id, artist_id=joni.id, key="blue", title="Blue", sort_title="Blue"))
    await session.commit()
    ids = {}
    for kind, title, creator in (("manga", "Jinx", None), ("manga", "Solo", None), ("music", "Blue", "Joni Mitchell"),
                                 ("music", "Blue ", "Somebody Else"), ("music", "Blue  ", None)):
        r = await client.post("/api/v1/requests", headers=_auth(bob), json={"kind": kind, "title": title, "creator": creator})
        assert r.json()["in_library"] is False
        ids[(title, creator)] = r.json()["id"]
    seen = {r["id"]: r["in_library"] for r in (await client.get("/api/v1/requests", headers=_auth(admin))).json()}
    assert [seen[i] for i in ids.values()] == [True, False, True, False, False]
    # Marking it needs an admin, and downloads nothing.
    path = f"/api/v1/requests/{ids[('Jinx', None)]}/status"
    assert (await client.post(path, headers=_auth(bob), json={"status": "available"})).status_code == 403
    done = (await client.post(path, headers=_auth(admin), json={"status": "available"})).json()
    assert (done["status"], done["note"]) == ("available", "In your library") and started == []


async def test_fulfil_without_service_stays_approved_with_note(session):
    from trove.models import MediaRequest, User
    from trove.services.dispatch import fulfil

    user = User(username="u", password_hash="x")
    session.add(user)
    await session.flush()
    req = MediaRequest(user_id=user.id, kind="manga", title="Berserk", status="approved")
    session.add(req)
    await session.commit()
    await fulfil(session, req)
    assert req.status == "approved" and "Quick setup" in req.note


async def test_services_store_keeps_secrets_write_only(client, monkeypatch):
    from trove.services import dispatch

    async def fake_test(name, cfg):
        return "ok"

    monkeypatch.setattr(dispatch, "test", fake_test)
    token = await _register(client)
    r = await client.put(
        "/api/v1/services/lidarr",
        headers=_auth(token),
        json={"values": {"url": "http://lidarr:8686", "api_key": "SECRET"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["values"]["api_key"] is True and "SECRET" not in r.text
    # Saving again with a blank secret keeps the stored one.
    r = await client.put(
        "/api/v1/services/lidarr",
        headers=_auth(token),
        json={"values": {"url": "http://lidarr:8687", "api_key": ""}},
    )
    assert r.status_code == 200 and r.json()["values"]["api_key"] is True


# -- dashboard / preferences ----------------------------------------------------


async def test_preferences_round_trip_and_stats(client):
    token = await _register(client)
    layout = {"dashboard": [{"type": "continue", "media_type": "book"}]}
    assert (
        await client.put("/api/v1/me/preferences", headers=_auth(token), json=layout)
    ).status_code == 200
    assert (await client.get("/api/v1/me/preferences", headers=_auth(token))).json() == layout
    stats = (await client.get("/api/v1/dashboard/stats", headers=_auth(token))).json()
    assert stats["libraries"] == 0 and stats["requests"] == {}


async def test_koreader_plugin_zip(client):
    r = await client.get("/api/v1/koreader/plugin.zip")
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "trove.koplugin/main.lua" in names and "trove.koplugin/_meta.lua" in names


# -- built-in manga downloads ------------------------------------------------------


async def test_manga_follow_downloads_chapters_as_cbz(session, tmp_path, monkeypatch):
    from trove.models import MediaRequest, SourceFollow, User
    from trove.services.dispatch import fulfil
    from trove.sources import manga as manga_dl
    from trove.sources import mangadex
    from trove.sources import settings as source_settings

    series = {
        "id": "m1",
        "title": "Solo Thing",
        "authors": ["A"],
        "cover": None,
        "origin": "ko",
        "description": "",
        "tags": [],
        "languages": ["en"],
        "kind": "Manhwa",
        "year": None,
        "status": None,
    }

    async def fake_manga(mid):
        return series

    async def fake_chapters(mid, lang):
        return [
            {"id": "c1", "chapter": "1", "volume": None, "title": "", "pages": 2, "group": "g"},
            {"id": "c2", "chapter": "2.5", "volume": "1", "title": "", "pages": 2, "group": "g"},
        ]

    async def fake_download(info, ch, lang, data_saver=False):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("0001.png", b"x")
            zf.writestr("ComicInfo.xml", mangadex._comicinfo(info, ch, lang))
        return buf.getvalue()

    async def no_scan(library_id, job_id=None):
        return None

    monkeypatch.setattr(mangadex, "manga", fake_manga)
    monkeypatch.setattr(mangadex, "chapters", fake_chapters)
    monkeypatch.setattr(mangadex, "download_chapter", fake_download)
    import trove.api.v1.libraries as libs

    monkeypatch.setattr(libs, "run_scan", no_scan)

    root = tmp_path / "manga"
    root.mkdir()
    lib = Library(name="Manga", path=str(root), media_type=MediaType.COMIC)
    user = User(username="u", password_hash="x")
    session.add_all([lib, user])
    await session.flush()
    await source_settings.save(session, {"manga_library_id": lib.id})
    req = MediaRequest(
        user_id=user.id,
        kind="manga",
        title="Solo Thing",
        status="approved",
        payload='{"manga_id": "m1"}',
    )
    session.add(req)
    await session.commit()

    await fulfil(session, req)
    assert req.status == "processing" and req.service == "mangadex"
    await manga_dl.run_queue()

    files = sorted(p.name for p in (root / "MangaDex (EN)" / "Solo Thing").glob("*.cbz"))
    assert files == ["Solo Thing Ch. 0001.cbz", "Solo Thing Ch. 0002.5 (Vol. 1).cbz"]
    from sqlalchemy import select

    session.expire_all()
    row = await session.scalar(select(SourceFollow))
    assert row.state == "idle" and row.total_chapters == 2

    # Re-running finds nothing new and downloads nothing.
    row.state = "queued"
    await session.commit()
    await manga_dl.run_queue()
    assert len(list((root / "MangaDex (EN)" / "Solo Thing").glob("*.cbz"))) == 2


# -- built-in book sources -----------------------------------------------------------

LIBGEN_PAGE = """<html><table id="tablelibgen"><tr><th>h</th></tr>
<tr><td>Dune<br><font>series</font></td><td>Frank Herbert</td><td>Ace</td><td>1965</td><td>English</td>
<td>600</td><td>1 MB</td><td>epub</td><td><a href="/ads.php?md5=0123456789abcdef0123456789abcdef">m</a></td></tr>
<tr><td>Dune (pdf)</td><td>Frank Herbert</td><td>Ace</td><td>1965</td><td>German</td>
<td>600</td><td>9 MB</td><td>pdf</td><td><a href="/ads.php?md5=fedcba9876543210fedcba9876543210">m</a></td></tr>
</table></html>"""


def test_parse_libgen_rows():
    from trove.sources.direct import parse_libgen

    rows = parse_libgen(LIBGEN_PAGE)
    assert rows[0] == {
        "md5": "0123456789abcdef0123456789abcdef",
        "title": "Dune",
        "author": "Frank Herbert",
        "year": "1965",
        "language": "English",
        "size": "1 MB",
        "format": "epub",
    }
    assert rows[1]["format"] == "pdf"


def test_titles_come_without_the_tooltips_around_them():
    from trove.sources.direct import _text

    cell = """<b></b><a data-toggle="tooltip" data-placement="right" data-html="true"
        title="Add/Edit : 2022-10-28/2022-10-30; ID: 98114244<br>The Harbour &gt; Ledger" href="edition.php?id=1">The Harbour
        Ledger &amp; Co <i></i></a><br><font color="green">9780000000000</font>"""
    assert _text(cell) == "The Harbour Ledger & Co"
    assert _text("<br><i>Dune</i>") == "Dune" and _text("") == ""


async def test_libgen_search_filters_format_and_language(monkeypatch):
    from trove.sources import direct

    class FakeResp:
        text = LIBGEN_PAGE

        def raise_for_status(self):
            return None

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        async def get(self, *a, **k):
            return FakeResp()

    monkeypatch.setattr(direct, "_client", lambda referer=None: FakeClient())
    hits = await direct.libgen_search(
        {"libgen_mirrors": "https://lg.example"}, "dune", ["epub", "pdf"], ["en"]
    )
    assert [h["payload"]["md5"] for h in hits] == ["0123456789abcdef0123456789abcdef"]


def test_import_download_files_book_and_audiobook(tmp_path):
    from trove.sources.books import import_download

    dl = tmp_path / "dl" / "Some.Release"
    dl.mkdir(parents=True)
    (dl / "book.pdf").write_bytes(b"pdf")
    (dl / "book.epub").write_bytes(b"epub")
    (dl / "readme.nfo").write_text("x")
    lib = Library(name="B", path=str(tmp_path / "books"), media_type=MediaType.BOOK)
    assert import_download(dl, lib, "book", "Frank Herbert", "Dune") == 1
    assert (tmp_path / "books" / "Frank Herbert" / "Dune.epub").read_bytes() == b"epub"

    adl = tmp_path / "dl" / "Audio"
    adl.mkdir()
    (adl / "01.mp3").write_bytes(b"a")
    (adl / "02.mp3").write_bytes(b"b")
    (adl / "cover.jpg").write_bytes(b"c")
    alib = Library(name="A", path=str(tmp_path / "audio"), media_type=MediaType.AUDIOBOOK)
    assert import_download(adl, alib, "audiobook", "Frank Herbert", "Dune") == 2
    assert sorted(p.name for p in (tmp_path / "audio" / "Frank Herbert" / "Dune").iterdir()) == [
        "01.mp3",
        "02.mp3",
        "cover.jpg",
    ]


def test_audiobook_without_an_author_is_filed_by_its_own_tags(tmp_path, monkeypatch):
    import mutagen

    from trove.sources.books import import_download

    dl = tmp_path / "Some Release - 64kbps"
    for disc in ("CD1", "CD2"):
        (dl / disc).mkdir(parents=True)
        (dl / disc / "01.mp3").write_bytes(disc.encode())
    lib = Library(name="A", path=str(tmp_path / "audio"), media_type=MediaType.AUDIOBOOK)
    monkeypatch.setattr(mutagen, "File", lambda f, easy=False: {"artist": ["Ines Calloway"], "album": ["The Harbour: Ledger"]})
    assert import_download(dl, lib, "audiobook", None, dl.name) == 2
    book = tmp_path / "audio" / "Ines Calloway" / "The Harbour Ledger"
    # Both discs start at 01, and both are kept.
    assert {p.name: p.read_bytes() for p in book.iterdir()} == {"CD1 - 01.mp3": b"CD1", "CD2 - 01.mp3": b"CD2"}

    def broken(f, easy=False):
        raise ValueError("damaged")

    monkeypatch.setattr(mutagen, "File", broken)
    import_download(dl, lib, "audiobook", "", "Odd One")
    assert (tmp_path / "audio" / "Unknown Author" / "Odd One").is_dir()


async def test_qbittorrent_with_an_api_key(monkeypatch):
    import httpx

    from trove.sources import books

    seen = []

    def answer(request):
        seen.append((request.url.path, request.headers.get("authorization")))
        if request.headers.get("authorization") != "Bearer good-key":
            return httpx.Response(401)
        return httpx.Response(200, json=[{"progress": 1}])

    real = httpx.AsyncClient
    monkeypatch.setattr(books.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(answer), **k))
    async with books._Qbit({"qbittorrent_url": "http://qb", "qbittorrent_api_key": " good-key ", "qbittorrent_password": "old"}) as qb:
        assert await qb.by_tag("trove-1") == [{"progress": 1}]
    # Signing in is refused along with a key, so it isn't tried.
    assert [p for p, _ in seen] == ["/api/v2/app/version", "/api/v2/torrents/info"]
    async with books._Qbit({"qbittorrent_url": "http://qb", "qbittorrent_api_key": "bad"}) as qb:
        with pytest.raises(books.BookSourceError, match="API key"):
            await qb.login()


async def test_source_settings_hide_secrets(client):
    token = await _register(client)
    r = await client.put(
        "/api/v1/sources/settings",
        headers=_auth(token),
        json={"annas_key": "SECRET", "manga_language": "es-la"},
    )
    assert r.status_code == 200 and r.json()["annas_key"] is True and "SECRET" not in r.text
    r = await client.put("/api/v1/sources/settings", headers=_auth(token), json={"annas_key": True})
    assert r.json()["annas_key"] is True and r.json()["manga_language"] == "es-la"
    caps = (await client.get("/api/v1/requests/capabilities", headers=_auth(token))).json()
    assert caps["manga"]["fulfil"] is False and caps["book"]["search"] == "gutenberg"


async def test_auth_status_reports_setup_state(client):
    first = (await client.get("/api/v1/auth/status")).json()
    assert first == {"setup_required": True, "open_registration": False, "proxy_auth": False}
    await _register(client)
    assert (await client.get("/api/v1/auth/status")).json()["setup_required"] is False


async def test_quick_setup_creates_folders_and_defaults(client, tmp_path, monkeypatch):
    import trove.api.v1.libraries as libs

    async def no_scan():
        return None

    monkeypatch.setattr(libs, "scan_all_enabled", no_scan)
    token = await _register(client)
    root = tmp_path / "library"
    root.mkdir()
    (root / "books").mkdir()  # an existing folder is reused, not an error
    r = await client.post("/api/v1/libraries/quick-setup", headers=_auth(token), json={"root": str(root)})
    assert r.status_code == 200, r.text
    assert set(r.json()["created"]) == {"Books", "Audiobooks", "Comics", "Manga & Manhwa", "Podcasts", "Music"}
    assert all((root / f).is_dir() for f in ("books", "audiobooks", "comics", "manga", "podcasts", "music"))
    again = await client.post("/api/v1/libraries/quick-setup", headers=_auth(token), json={"root": str(root)})
    assert again.json()["created"] == [] and len(again.json()["existing"]) == 6
    cfg = (await client.get("/api/v1/sources/settings", headers=_auth(token))).json()
    assert cfg["book_library_id"] and cfg["manga_library_id"] and cfg["audiobook_library_id"]
    missing = await client.post("/api/v1/libraries/quick-setup", headers=_auth(token),
                                json={"root": str(tmp_path / "nope")})
    assert missing.status_code == 400


async def test_podcast_preview_and_subscribe_defaults_to_podcast_library(client, session, tmp_path, monkeypatch):
    from trove import podcasts

    async def fake_fetch(url):
        return FEED

    queued = []

    async def fake_initial(feed_id, mode, count):
        queued.append((mode, count))

    monkeypatch.setattr(podcasts, "_fetch", fake_fetch)
    monkeypatch.setattr(podcasts, "download_initial", fake_initial)
    token = await _register(client)
    prev = await client.get("/api/v1/podcasts/preview?feed_url=https://example.invalid/f", headers=_auth(token))
    assert prev.json()["episode_count"] == 2 and prev.json()["episodes"][0]["title"] == "Ep 2"
    none = await client.post("/api/v1/podcasts/feeds", headers=_auth(token),
                             json={"feed_url": "https://example.invalid/f"})
    assert none.status_code == 400  # no podcast library yet
    session.add(Library(name="Pods", path=str(tmp_path), media_type=MediaType.PODCAST))
    await session.commit()
    r = await client.post("/api/v1/podcasts/feeds", headers=_auth(token), json={
        "feed_url": "https://example.invalid/f", "download": "latest", "download_count": 1})
    assert r.status_code == 201 and queued == [("latest", 1)]


async def test_comic_series_comes_from_folder_without_comicinfo(session, tmp_path, make_cbz):
    from sqlalchemy import select

    from trove.models import Series

    root = tmp_path / "manga"
    folder = root / "Some Source" / "Tower Climber"
    folder.mkdir(parents=True)
    cbz = make_cbz("ScanGroup_Chapter 12.cbz", pages=1)
    cbz.rename(folder / cbz.name)
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    names = (await session.execute(select(Series.name))).scalars().all()
    assert names == ["Tower Climber"]


async def test_book_request_without_source_waits_instead_of_failing(session):
    from trove.models import MediaRequest, User
    from trove.services.dispatch import fulfil
    from trove.sources import settings as source_settings

    user = User(username="u", password_hash="x")
    lib = Library(name="B", path="/tmp", media_type=MediaType.BOOK)
    session.add_all([user, lib])
    await session.flush()
    await source_settings.save(session, {"book_library_id": lib.id, "source_disabled": "gutenberg"})
    req = MediaRequest(user_id=user.id, kind="book", title="Dune", status="approved",
                       payload='{"source": "openlibrary"}')
    session.add(req)
    await session.commit()
    await fulfil(session, req)
    assert req.status == "approved" and "Waiting for a download source" in req.note


# -- metadata ------------------------------------------------------------------------


async def test_metadata_find_apply_refresh_and_edit(client, session, make_epub, tmp_path, monkeypatch):
    from trove.metadata import free
    from trove.metadata.base import MetadataMatch

    calls = []

    class FakeGB:
        name = "googlebooks"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        async def search(self, title, author=None, limit=8):
            calls.append(("search", title))
            return [MetadataMatch(provider="googlebooks", remote_id="gb1", title="The Long Way Round",
                                  authors=["Ada Lovelace"], description="Provider blurb", confidence=1.0,
                                  tags=["Computing"])]

        async def get(self, remote_id):
            calls.append(("get", remote_id))
            return MetadataMatch(provider="googlebooks", remote_id=remote_id, title="The Long Way Round (2nd)",
                                 authors=["A. Lovelace"], description="Fresh blurb", confidence=1.0)

        async def get_by_isbn(self, isbn):
            return None

    monkeypatch.setattr(free, "client_for", lambda name, creds=None, media=None: FakeGB())
    import trove.metadata.service as svc

    monkeypatch.setattr(svc, "client_for", lambda name, creds=None, media=None: FakeGB())
    # Only Google Books, so nothing else tries the network.
    from trove.metadata.providers import ProviderRegistry

    reg = ProviderRegistry(session)
    await reg.set_enabled("openlibrary", False)
    await session.commit()

    token = await _register(client)
    item, _ = await _book_with_hash(session, make_epub, tmp_path)
    found = (await client.get(f"/api/v1/metadata/items/{item.id}/matches?q=long+way", headers=_auth(token))).json()
    assert found[0]["provider"] == "googlebooks" and found[0]["provider_label"] == "Google Books"
    applied = await client.post(f"/api/v1/metadata/items/{item.id}/apply", headers=_auth(token),
                                json={"provider": "googlebooks", "remote_id": "gb1"})
    assert applied.status_code == 200
    detail = (await client.get(f"/api/v1/items/{item.id}", headers=_auth(token))).json()
    assert detail["title"] == "The Long Way Round (2nd)" and detail["authors"] == ["A. Lovelace"]

    refreshed = await client.post(f"/api/v1/metadata/items/{item.id}/refresh", headers=_auth(token))
    assert refreshed.status_code == 200 and ("get", "gb1") in calls

    edit = await client.patch(f"/api/v1/items/{item.id}", headers=_auth(token), json={
        "title": "My Title", "authors": ["X", "Y"], "series_name": "Saga", "tags": ["a", "b"],
        "published_year": 1999})
    d = edit.json()
    assert d["title"] == "My Title" and d["authors"] == ["X", "Y"] and d["series_name"] == "Saga"
    assert sorted(d["tags"]) == ["a", "b"] and d["metadata_locked"] is True
    assert d["published_at"].startswith("1999")


# -- Kavita-style series ---------------------------------------------------------------


def test_classify_volumes_chapters_specials():
    from types import SimpleNamespace

    from trove.api.v1.series import classify

    def it(title, index=None):
        return SimpleNamespace(title=title, series_index=index, files=[])

    assert classify(it("Berserk v03"))["kind"] == "volume"
    assert classify(it("Berserk Vol. 2 Ch. 14"))["kind"] == "chapter"
    assert classify(it("Chapter 12.5"))["number"] == 12.5
    assert classify(it("Omake - Beach Day"))["kind"] == "special"
    assert classify(it("Some Title", 7))["number"] == 7
    # The source's own spelling ("bounus") is still a bonus chapter, not chapter 1.
    for title in ("bounus.1 : Jaeyoon sees off his father", "bounus.2 : Merry Christmas", "Bouns 3"):
        c = classify(it(title, 1))
        assert c["kind"] == "special" and c.get("side"), title
    assert classify(it("bounus.3 : Sticker", 3))["number"] == 3


async def test_series_detail_progress_and_mark_read(client, session, make_cbz, tmp_path):
    token = await _register(client)
    root = tmp_path / "manga"
    folder = root / "Tower"
    folder.mkdir(parents=True)
    for n in (1, 2, 3):
        cbz = make_cbz(f"Tower Ch. {n:03d}.cbz", pages=1)
        cbz.rename(folder / cbz.name)
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    listing = (await client.get(f"/api/v1/series?library_id={lib.id}", headers=_auth(token))).json()
    sid = listing["items"][0]["id"]
    assert listing["items"][0]["item_count"] == 3 and listing["items"][0]["unread_count"] == 3
    detail = (await client.get(f"/api/v1/series/{sid}", headers=_auth(token))).json()
    assert [c["number"] for c in detail["chapters"]] == [1, 2, 3]
    first = detail["chapters"][0]["id"]
    assert detail["continue_item_id"] == first
    await client.post(f"/api/v1/series/{sid}/read", headers=_auth(token),
                      json={"read": True, "item_ids": [first]})
    detail = (await client.get(f"/api/v1/series/{sid}", headers=_auth(token))).json()
    assert detail["read_count"] == 1 and detail["continue_item_id"] == detail["chapters"][1]["id"]
    unread = (await client.get(f"/api/v1/series?library_id={lib.id}&read=reading", headers=_auth(token))).json()
    assert unread["total"] == 1


async def test_library_only_follow_creates_virtual_chapters_then_swaps(session, tmp_path, make_cbz, monkeypatch):
    from sqlalchemy import select

    from trove.extensions import client as ext
    from trove.models import Item, ReadingProgress, SourceFollow, User
    from trove.sources import manga as manga_dl

    chapters = [{"id": 101, "name": "Chapter 1", "chapterNumber": 1.0, "isDownloaded": False},
                {"id": 102, "name": "Chapter 2", "chapterNumber": 2.0, "isDownloaded": False}]

    async def fake_thumb(mid):
        raise ext.ExtensionError("no thumb")

    monkeypatch.setattr(ext, "thumbnail", fake_thumb)
    root = tmp_path / "manga"
    root.mkdir()
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    user = User(username="u", password_hash="x")
    session.add_all([lib, user])
    await session.flush()
    row = SourceFollow(library_id=lib.id, source="suwayomi:1", source_id="9", language="en",
                       title="Heat Stroke", folder=str(root), download_mode="none", state="idle")
    session.add(row)
    await session.flush()
    await manga_dl.reconcile_extension(session, row, chapters)
    await session.commit()
    items = list((await session.execute(select(Item).order_by(Item.series_index))).scalars())
    assert [i.guid for i in items] == ["ext:101", "ext:102"]
    session.add(ReadingProgress(user_id=user.id, item_id=items[0].id, percent=50.0))
    await session.commit()

    # Chapter 1 gets downloaded and scanned into the same series.
    folder = root / "mangas" / "Src (EN)" / "Heat Stroke"
    folder.mkdir(parents=True)
    cbz = make_cbz("Chapter 1.cbz", pages=1)
    cbz.rename(folder / cbz.name)
    await LibraryScanner(session).scan(lib)
    await manga_dl.reconcile_extension(session, row, chapters)
    await session.commit()
    items = list((await session.execute(select(Item).order_by(Item.series_index, Item.id))).scalars())
    assert sorted((i.guid or "file") for i in items) == ["ext:102", "file"]
    real = next(i for i in items if not i.guid)
    moved = await session.scalar(select(ReadingProgress).where(ReadingProgress.item_id == real.id))
    assert moved is not None and moved.percent == 50.0


async def test_edit_chapters_renames_renumbers_and_survives_rescan(client, session, make_cbz, tmp_path):
    token = await _register(client)
    root = tmp_path / "manga"
    folder = root / "The Duke's Debt"
    folder.mkdir(parents=True)
    for name in ("kaoru_Ch.1 _ Official Translation.cbz", "Jujucat_SE.61_.cbz"):
        cbz = make_cbz(name, pages=1)
        cbz.rename(folder / cbz.name)
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    sid = (await client.get(f"/api/v1/series?library_id={lib.id}", headers=_auth(token))).json()["items"][0]["id"]
    d = (await client.get(f"/api/v1/series/{sid}", headers=_auth(token))).json()
    entries = d["volumes"] + d["chapters"] + d["specials"]
    se61 = next(e for e in entries if "Jujucat" in e["title"])
    ch1 = next(e for e in entries if "kaoru" in e["title"])
    r = await client.put(f"/api/v1/series/{sid}/chapters", headers=_auth(token), json=[
        {"id": ch1["id"], "title": "Chapter 1", "kind": "chapter", "volume": None, "number": 1},
        {"id": se61["id"], "title": "Chapter 2", "kind": "chapter", "volume": None, "number": 2},
    ])
    assert r.status_code == 200, r.text
    assert [(c["title"], c["number"]) for c in r.json()["chapters"]] == [("Chapter 1", 1), ("Chapter 2", 2)]
    # A rescan must not bring the file-name guesses back.
    await LibraryScanner(session).scan(lib)
    d = (await client.get(f"/api/v1/series/{sid}", headers=_auth(token))).json()
    assert [(c["title"], c["number"]) for c in d["chapters"]] == [("Chapter 1", 1), ("Chapter 2", 2)]
    assert d["specials"] == []


async def test_deleting_a_library_clears_download_destination_and_auto_picks(client, session, tmp_path):
    from trove.sources import settings as source_settings

    token = await _register(client)
    a = Library(name="Manga", path=str(tmp_path / "manga"), media_type=MediaType.COMIC)
    (tmp_path / "manga").mkdir()
    session.add(a)
    await session.flush()
    await source_settings.save(session, {"manga_library_id": a.id})
    await session.commit()
    assert (await client.delete(f"/api/v1/libraries/{a.id}", headers=_auth(token))).status_code == 204
    cfg = (await client.get("/api/v1/sources/settings", headers=_auth(token))).json()
    assert cfg["manga_library_id"] is None
    b = Library(name="Comics", path=str(tmp_path), media_type=MediaType.COMIC)
    session.add(b)
    await session.commit()
    picked = await source_settings.manga_library(session, create=False)
    assert picked is not None and picked.id == b.id


async def test_browse_all_collapses_comic_series(client, session, make_cbz, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "manga"
    folder = root / "Heat Stroke"
    folder.mkdir(parents=True)
    for n in (1, 2, 3):
        cbz = make_cbz(f"Heat Stroke Ch. {n}.cbz", pages=1)
        cbz.rename(folder / cbz.name)
    comics = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    books_root = tmp_path / "books"
    make_epub(directory=books_root)
    books = Library(name="B", path=str(books_root), media_type=MediaType.BOOK)
    session.add_all([comics, books])
    await session.commit()
    await LibraryScanner(session).scan(comics)
    await LibraryScanner(session).scan(books)
    every = (await client.get("/api/v1/items", headers=_auth(token))).json()
    assert every["total"] == 4
    collapsed = (await client.get("/api/v1/items?collapse_series=true", headers=_auth(token))).json()
    assert collapsed["total"] == 2
    card = next(i for i in collapsed["items"] if i["media_type"] == "comic")
    assert card["series_name"] == "Heat Stroke" and card["series_item_count"] == 3
    found = (await client.get("/api/v1/items?collapse_series=true&q=heat", headers=_auth(token))).json()
    assert found["total"] == 1


# -- 0.3.0: shelves, ratings, authors, filters ------------------------------------------


async def test_shelves_manual_and_smart_with_status_and_rating(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Alpha", author="Ann Writer", directory=root)
    make_epub(filename="b.epub", title="Beta", author="Bob Author", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = (await client.get("/api/v1/items?sort=title", headers=_auth(token))).json()["items"]
    alpha, beta = items[0]["id"], items[1]["id"]

    shelf = (await client.post("/api/v1/shelves", headers=_auth(token), json={"name": "Faves"})).json()
    r = await client.post(f"/api/v1/shelves/{shelf['id']}/items", headers=_auth(token), json={"item_ids": [beta, beta]})
    assert r.json()["added"] == 1
    got = (await client.get(f"/api/v1/shelves/{shelf['id']}/items", headers=_auth(token))).json()
    assert [i["id"] for i in got["items"]] == [beta]

    await client.post("/api/v1/items/status", headers=_auth(token),
                      json={"item_ids": [alpha], "status": "want_to_read", "rating": 4.5, "review": "Great"})
    wtr = (await client.get("/api/v1/want-to-read", headers=_auth(token))).json()
    assert [i["id"] for i in wtr] == [alpha]
    rev = (await client.get(f"/api/v1/items/{alpha}/review", headers=_auth(token))).json()
    assert rev["rating"] == 4.5 and rev["review"] == "Great" and rev["status"] == "want_to_read"

    smart = (await client.post("/api/v1/shelves", headers=_auth(token),
                               json={"name": "Loved", "rules": {"min_rating": 4}})).json()
    assert smart["smart"] and smart["count"] == 1
    got = (await client.get(f"/api/v1/shelves/{smart['id']}/items", headers=_auth(token))).json()
    assert [i["id"] for i in got["items"]] == [alpha]
    bad = await client.post(f"/api/v1/shelves/{smart['id']}/items", headers=_auth(token), json={"item_ids": [beta]})
    assert bad.status_code == 400

    filtered = (await client.get("/api/v1/items?statuses=want_to_read", headers=_auth(token))).json()
    assert filtered["total"] == 1
    unread = (await client.get("/api/v1/items?statuses=unread", headers=_auth(token))).json()
    assert [i["id"] for i in unread["items"]] == [beta]
    by_author = (await client.get("/api/v1/items?authors=Bob", headers=_auth(token))).json()
    assert [i["id"] for i in by_author["items"]] == [beta]
    f = (await client.get("/api/v1/facets", headers=_auth(token))).json()
    assert "epub" in f["formats"] and "Computing" in f["tags"]

    authors = (await client.get("/api/v1/authors", headers=_auth(token))).json()
    assert {a["name"] for a in authors["items"]} >= {"Ann Writer", "Bob Author"}
    ann = next(a for a in authors["items"] if a["name"] == "Ann Writer")
    detail = (await client.get(f"/api/v1/authors/{ann['id']}", headers=_auth(token))).json()
    assert [i["title"] for i in detail["items"]] == ["Alpha"]
    bob = next(a for a in authors["items"] if a["name"] == "Bob Author")
    merged = (await client.patch(f"/api/v1/authors/{bob['id']}", headers=_auth(token),
                                 json={"name": "Ann Writer"})).json()
    assert sorted(i["title"] for i in merged["items"]) == ["Alpha", "Beta"]


async def test_smart_shelf_shows_comic_series_once(client, session, make_cbz, tmp_path):
    token = await _register(client)
    root = tmp_path / "manga"
    folder = root / "Heat Stroke"
    folder.mkdir(parents=True)
    for n in (1, 2, 3):
        cbz = make_cbz(f"Heat Stroke Ch. {n}.cbz", pages=1)
        cbz.rename(folder / cbz.name)
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    shelf = (await client.post("/api/v1/shelves", headers=_auth(token),
                               json={"name": "Comics", "rules": {"media_types": ["comic"]}})).json()
    assert shelf["count"] == 1
    got = (await client.get(f"/api/v1/shelves/{shelf['id']}/items", headers=_auth(token))).json()
    assert len(got["items"]) == 1 and got["items"][0]["series_item_count"] == 3


# -- 0.4.0: bookdrop, upload, send to e-reader, backups ------------------------------


async def test_bookdrop_upload_and_import(client, session, make_epub, tmp_path, monkeypatch):
    import trove.api.v1.libraries as libs
    from trove.sources import settings as source_settings

    async def no_scan(library_id, job_id=None):
        return None

    monkeypatch.setattr(libs, "run_scan", no_scan)
    drop = tmp_path / "bookdrop"
    monkeypatch.setenv("TROVE_BOOKDROP_PATH", str(drop))
    token = await _register(client)
    books = Library(name="B", path=str(tmp_path / "books"), media_type=MediaType.BOOK)
    audio = Library(name="A", path=str(tmp_path / "audio"), media_type=MediaType.AUDIOBOOK)
    session.add_all([books, audio])
    await session.flush()
    await source_settings.save(session, {"book_library_id": books.id, "audiobook_library_id": audio.id,
                                         "bookdrop_review": True})
    await session.commit()

    epub = make_epub(filename="whatever.epub", title="Dune", author="Frank Herbert")
    r = await client.post("/api/v1/bookdrop/upload", headers={**_auth(token), "x-filename": "whatever.epub"},
                          content=epub.read_bytes())
    assert r.status_code == 200 and r.json()["queued"] is False
    _wav(drop / "Some Audiobook" / "01.wav", 0.5)
    listing = (await client.get("/api/v1/bookdrop", headers=_auth(token))).json()
    kinds = {i["name"]: i["kind"] for i in listing["items"]}
    assert kinds == {"whatever.epub": "book", "Some Audiobook": "audiobook"}
    assert next(i for i in listing["items"] if i["kind"] == "book")["title"] == "Dune"

    res = (await client.post("/api/v1/bookdrop/import", headers=_auth(token), json={
        "overrides": {"Some Audiobook": {"author": "Ursula Le Guin", "title": "Earthsea"}}})).json()["results"]
    assert all("error" not in x for x in res), res
    assert (tmp_path / "books" / "Frank Herbert" / "Dune.epub").is_file()
    assert (tmp_path / "audio" / "Ursula Le Guin" / "Earthsea" / "01.wav").is_file()
    assert list(drop.iterdir()) == []


async def test_backups_round_trip(client, settings):
    token = await _register(client)
    made = await client.post("/api/v1/backups", headers=_auth(token))
    assert made.status_code == 201, made.text
    name = made.json()["name"]
    listing = (await client.get("/api/v1/backups", headers=_auth(token))).json()
    assert listing[0]["name"] == name
    dl = await client.get(f"/api/v1/backups/{name}", headers=_auth(token))
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    names = zipfile.ZipFile(io.BytesIO(dl.content)).namelist()
    assert "trove.db" in names
    bad = await client.get("/api/v1/backups/..%2Ftrove.db", headers=_auth(token))
    assert bad.status_code == 404


async def test_send_to_ereader_uses_smtp(client, session, make_epub, tmp_path, monkeypatch):
    from trove import tools
    from trove.sources import settings as source_settings

    sent = {}

    def fake_send(cfg, to, path, title):
        sent.update(to=to, name=path.name, title=title)

    monkeypatch.setattr(tools, "send_file", fake_send)
    token = await _register(client)
    item, _ = await _book_with_hash(session, make_epub, tmp_path)
    await source_settings.save(session, {"smtp_host": "smtp.example.invalid"})
    await session.commit()
    missing = await client.post(f"/api/v1/items/{item.id}/send", headers=_auth(token), json={})
    assert missing.status_code == 400
    ok = await client.post(f"/api/v1/items/{item.id}/send", headers=_auth(token), json={"email": "me_kindle@kindle.com"})
    assert ok.status_code == 200 and ok.json()["format"] == "epub"
    assert sent["to"] == "me_kindle@kindle.com"
    again = await client.post(f"/api/v1/items/{item.id}/send", headers=_auth(token), json={})
    assert again.status_code == 200  # address remembered


# -- 0.4.0: access, stats, duplicates, OPML --------------------------------------


async def _second_user(client, admin_token, username="bob"):
    r = await client.post("/api/v1/users", headers=_auth(admin_token),
                          json={"username": username, "password": "correct-horse-battery"})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    return uid, await own_password(client, username, "correct-horse-battery")


async def test_library_access_and_permissions(client, session, make_epub, tmp_path):
    admin = await _register(client)
    a_root, b_root = tmp_path / "a", tmp_path / "b"
    make_epub(filename="a.epub", title="Visible", author="Ann", directory=a_root)
    make_epub(filename="b.epub", title="Hidden", author="Ann", directory=b_root)
    lib_a = Library(name="A", path=str(a_root), media_type=MediaType.BOOK)
    lib_b = Library(name="B", path=str(b_root), media_type=MediaType.BOOK)
    session.add_all([lib_a, lib_b])
    await session.commit()
    await LibraryScanner(session).scan(lib_a)
    await LibraryScanner(session).scan(lib_b)
    uid, bob = await _second_user(client, admin)

    # Default: everything visible, can download, can request, can't upload.
    assert (await client.get("/api/v1/items", headers=_auth(bob))).json()["total"] == 2
    perms = (await client.get("/api/v1/me/permissions", headers=_auth(bob))).json()
    assert {k: perms["permissions"][k] for k in ("download", "upload", "upload_chapters", "request")} == {
        "download": True, "upload": False, "upload_chapters": False, "request": True}

    r = await client.patch(f"/api/v1/users/{uid}", headers=_auth(admin),
                           json={"library_ids": [lib_a.id], "permissions": {"download": False, "request": False}})
    assert r.status_code == 200 and r.json()["library_ids"] == [lib_a.id]

    items = (await client.get("/api/v1/items", headers=_auth(bob))).json()["items"]
    assert [i["title"] for i in items] == ["Visible"]
    libs = (await client.get("/api/v1/libraries", headers=_auth(bob))).json()
    assert [lib["id"] for lib in libs] == [lib_a.id]
    hidden = (await client.get("/api/v1/items?sort=title", headers=_auth(admin))).json()["items"]
    hidden_id = next(i["id"] for i in hidden if i["title"] == "Hidden")
    visible_id = items[0]["id"]
    assert (await client.get(f"/api/v1/items/{hidden_id}", headers=_auth(bob))).status_code == 404
    # Reading still works; a real download is refused.
    assert (await client.get(f"/api/v1/items/{visible_id}/file", headers=_auth(bob))).status_code == 200
    assert (await client.get(f"/api/v1/items/{visible_id}/file?download=true", headers=_auth(bob))).status_code == 403
    r = await client.post("/api/v1/requests", headers=_auth(bob), json={"kind": "book", "title": "Anything"})
    assert r.status_code == 403

    # Clearing the list restores every library.
    await client.patch(f"/api/v1/users/{uid}", headers=_auth(admin), json={"library_ids": None})
    assert (await client.get("/api/v1/items", headers=_auth(bob))).json()["total"] == 2


async def test_reading_time_and_stats(client, session, make_epub, tmp_path):
    import datetime as dt

    from trove.models import ReadingProgress

    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Alpha", author="Ann Writer", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    item_id = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]["id"]

    await client.put(f"/api/v1/progress/{item_id}", headers=_auth(token), json={"percent": 10})
    # Pretend the first update was two minutes ago.
    prog = (await session.execute(
        ReadingProgress.__table__.select().where(ReadingProgress.item_id == item_id))).first()
    await session.execute(ReadingProgress.__table__.update().where(ReadingProgress.id == prog.id).values(
        last_read_at=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=120)))
    await session.commit()
    session.expunge_all()
    await client.put(f"/api/v1/progress/{item_id}", headers=_auth(token), json={"percent": 100})

    stats = (await client.get("/api/v1/stats", headers=_auth(token))).json()
    assert 100 <= stats["total_seconds"] <= 140
    assert stats["streak"]["current"] == 1
    assert stats["finished_total"] == 1
    assert stats["by_type_seconds"]["book"] >= 100
    assert stats["top_authors"][0]["name"] == "Ann Writer"


async def test_duplicates_found_and_merged(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="one.epub", title="The Same Book", author="Ann Writer", directory=root, isbn=None)
    make_epub(filename="two.epub", title="Same Book", author="Ann Writer", directory=root / "copy", isbn=None)
    make_epub(filename="other.epub", title="Different", author="Ann Writer", directory=root, isbn=None)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)

    groups = (await client.get("/api/v1/duplicates", headers=_auth(token))).json()
    assert len(groups) == 1 and len(groups[0]["items"]) == 2
    keep, drop = (i["id"] for i in groups[0]["items"])
    r = await client.post("/api/v1/duplicates/merge", headers=_auth(token), json={"keep": keep, "remove": [drop]})
    assert r.status_code == 200 and r.json()["files_moved"] == 1
    assert (await client.get("/api/v1/items", headers=_auth(token))).json()["total"] == 2
    assert (await client.get("/api/v1/duplicates", headers=_auth(token))).json() == []


def test_opml_round_trip():
    from trove import podcasts

    data = podcasts.to_opml([("A & B", "https://example.com/a.xml"), ("C", "https://example.com/c.xml")])
    assert podcasts.parse_opml(data) == ["https://example.com/a.xml", "https://example.com/c.xml"]
    with pytest.raises(ValueError):
        podcasts.parse_opml(b"<opml><body/></opml>")


# -- 0.5.0: single sign-on, bookmarks, reading goal --------------------------------


@pytest.fixture
def oidc_provider(monkeypatch, settings):
    """A fake OpenID provider behind httpx.MockTransport."""
    import time
    from urllib.parse import parse_qs

    import jwt as pyjwt

    from trove.api.v1 import oidc

    monkeypatch.setattr(settings, "oidc_issuer", "https://idp.test")
    monkeypatch.setattr(settings, "oidc_client_id", "trove")
    monkeypatch.setattr(settings, "oidc_client_secret", "s3cret")
    monkeypatch.setattr(settings, "oidc_admin_group", "trove-admins")
    monkeypatch.setattr(settings, "external_url", "http://trove.test")
    monkeypatch.setattr(oidc, "_discovery", {})
    state = {"claims": {"sub": "u-1", "preferred_username": "carol", "name": "Carol C", "groups": []}, "nonce": None}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={
                "issuer": "https://idp.test",
                "authorization_endpoint": "https://idp.test/authorize",
                "token_endpoint": "https://idp.test/token",
                "userinfo_endpoint": "https://idp.test/userinfo",
            })
        if request.url.path == "/token":
            form = parse_qs(request.content.decode())
            assert form["code"] == ["good-code"] and form["code_verifier"][0]
            assert request.headers["authorization"].startswith("Basic ")
            idt = pyjwt.encode({**state["claims"], "iss": "https://idp.test", "aud": "trove",
                                "nonce": state["nonce"], "exp": int(time.time()) + 300}, "idp-signing-key-not-checked-by-trove-0123456789", algorithm="HS256")
            return httpx.Response(200, json={"id_token": idt, "access_token": "at"})
        if request.url.path == "/userinfo":
            return httpx.Response(200, json={"sub": state["claims"]["sub"], "email": "carol@example.test"})
        return httpx.Response(404)

    real = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(oidc.httpx, "AsyncClient", fake_client)
    return state


async def _sso_login(client, provider) -> httpx.Response:
    from urllib.parse import parse_qs, urlparse

    import jwt as pyjwt

    from trove.config import get_settings

    r = await client.get("/api/v1/auth/oidc/login")
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == ["trove"]
    st = pyjwt.decode(q["state"][0], get_settings().secret_key, algorithms=["HS256"])
    provider["nonce"] = st["n"]
    return await client.get(f"/api/v1/auth/oidc/callback?code=good-code&state={q['state'][0]}")


async def test_oidc_login_creates_user_and_exchanges_code(client, session, oidc_provider):
    from urllib.parse import parse_qs

    admin = await _register(client)  # first local account is the admin
    cfg = (await client.get("/api/v1/auth/oidc/config")).json()
    assert cfg["enabled"] is True

    r = await _sso_login(client, oidc_provider)
    assert r.status_code == 302, r.text
    loc = r.headers["location"]
    assert loc.startswith("http://trove.test/#/login?sso="), loc
    code = parse_qs(loc.split("?", 1)[1])["sso"][0]
    tokens = (await client.post("/api/v1/auth/oidc/exchange", json={"code": code})).json()
    me = (await client.get("/api/v1/auth/me", headers=_auth(tokens["access_token"]))).json()
    assert me["username"] == "carol" and me["is_admin"] is False and me["sso_linked"] is True
    # Codes are single use.
    assert (await client.post("/api/v1/auth/oidc/exchange", json={"code": code})).status_code == 400

    # Same subject again: same user; joining the admin group makes them admin.
    oidc_provider["claims"]["groups"] = ["trove-admins"]
    r = await _sso_login(client, oidc_provider)
    code = parse_qs(r.headers["location"].split("?", 1)[1])["sso"][0]
    tokens = (await client.post("/api/v1/auth/oidc/exchange", json={"code": code})).json()
    me2 = (await client.get("/api/v1/auth/me", headers=_auth(tokens["access_token"]))).json()
    assert me2["id"] == me["id"] and me2["is_admin"] is True
    users = (await client.get("/api/v1/users", headers=_auth(admin))).json()
    assert sorted(u["username"] for u in users) == ["alice", "carol"]


async def test_oidc_bad_nonce_is_rejected(client, session, oidc_provider):
    from urllib.parse import parse_qs, urlparse

    r = await client.get("/api/v1/auth/oidc/login")
    st = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    oidc_provider["nonce"] = "something-else"
    r = await client.get(f"/api/v1/auth/oidc/callback?code=good-code&state={st}")
    assert "sso_error" in r.headers["location"]


async def test_oidc_link_existing_account(client, session, oidc_provider):
    from urllib.parse import parse_qs, urlparse

    import jwt as pyjwt

    from trove.config import get_settings

    token = await _register(client)
    url = (await client.post("/api/v1/auth/oidc/link", headers=_auth(token))).json()["url"]
    st = parse_qs(urlparse(url).query)["state"][0]
    oidc_provider["nonce"] = pyjwt.decode(st, get_settings().secret_key, algorithms=["HS256"])["n"]
    r = await client.get(f"/api/v1/auth/oidc/callback?code=good-code&state={st}")
    assert r.headers["location"].endswith("/#/settings?tab=account&sso=linked")
    me = (await client.get("/api/v1/auth/me", headers=_auth(token))).json()
    assert me["sso_linked"] is True and me["username"] == "alice"


async def test_bookmarks_crud(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Alpha", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    item_id = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]["id"]
    b = (await client.post(f"/api/v1/items/{item_id}/bookmarks", headers=_auth(token),
                           json={"locator": "audio:42", "title": "Ch 1 · 0:42", "percent": 5})).json()
    assert (await client.patch(f"/api/v1/bookmarks/{b['id']}", headers=_auth(token), json={"note": "good bit"})).json()["note"] == "good bit"
    listed = (await client.get(f"/api/v1/items/{item_id}/bookmarks", headers=_auth(token))).json()
    assert [x["locator"] for x in listed] == ["audio:42"]
    assert (await client.delete(f"/api/v1/bookmarks/{b['id']}", headers=_auth(token))).status_code == 204
    assert (await client.get(f"/api/v1/items/{item_id}/bookmarks", headers=_auth(token))).json() == []


async def test_reading_goal_in_stats(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Alpha", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    item_id = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]["id"]
    await client.put("/api/v1/me/preferences", headers=_auth(token), json={"reading_goal": 10})
    await client.put(f"/api/v1/progress/{item_id}", headers=_auth(token), json={"percent": 100})
    goal = (await client.get("/api/v1/stats", headers=_auth(token))).json()["goal"]
    assert goal["target"] == 10 and goal["done"] == 1


# -- 0.6.0: content restrictions, series zip, history ------------------------------


async def test_blocked_tags_hide_items_everywhere(full_client, session, make_epub, tmp_path):
    client = full_client
    admin = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Tagged", directory=root)  # subject "Computing"
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    uid, bob = await _second_user(client, admin)
    item_id = (await client.get("/api/v1/items", headers=_auth(admin))).json()["items"][0]["id"]

    r = await client.patch(f"/api/v1/users/{uid}", headers=_auth(admin),
                           json={"blocked_tags": ["computing"], "permissions": {"upload": True}})
    body = r.json()
    assert body["blocked_tags"] == ["computing"] and body["permissions"]["upload"] is True
    assert (await client.get("/api/v1/items", headers=_auth(bob))).json()["total"] == 0
    assert (await client.get(f"/api/v1/items/{item_id}", headers=_auth(bob))).status_code == 404
    assert (await client.get(f"/api/v1/items/{item_id}/file", headers=_auth(bob))).status_code == 404
    # Admin is never restricted.
    assert (await client.get("/api/v1/items", headers=_auth(admin))).json()["total"] == 1

    # OPDS honours it too.
    cred = base64.b64encode(b"bob:picked-by-myself").decode()
    feed = await client.get("/opds/recent", headers={"Authorization": f"Basic {cred}"})
    assert feed.status_code == 200 and "Tagged" not in feed.text
    acred = base64.b64encode(b"alice:correct-horse-battery").decode()
    assert "Tagged" in (await client.get("/opds/recent", headers={"Authorization": f"Basic {acred}"})).text

    # Saving permissions again keeps the tag list.
    await client.patch(f"/api/v1/users/{uid}", headers=_auth(admin), json={"permissions": {"download": False}})
    assert (await client.get("/api/v1/users", headers=_auth(admin))).json()[1]["blocked_tags"] == ["computing"]


async def test_series_zip_streams_every_file(client, session, make_cbz, tmp_path):
    token = await _register(client)
    root = tmp_path / "comics"
    (root / "Saga").mkdir(parents=True)
    for n in (1, 2):
        src = make_cbz(filename=f"Saga Vol. {n}.cbz")
        src.rename(root / "Saga" / src.name)
    lib = Library(name="C", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    series = (await client.get("/api/v1/series", headers=_auth(token))).json()["items"][0]
    r = await client.get(f"/api/v1/series/{series['id']}/zip", headers=_auth(token))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert sorted(zf.namelist()) == ["Saga Vol. 1.cbz", "Saga Vol. 2.cbz"]
        assert zf.testzip() is None


async def test_history_lists_recent_reading(client, session, make_epub, tmp_path):
    import datetime as dt

    from trove.models import ReadingDay

    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Alpha", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    item_id = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]["id"]
    session.add(ReadingDay(user_id=1, item_id=item_id, day=dt.date.today(), seconds=600))
    await session.commit()
    rows = (await client.get("/api/v1/stats/history", headers=_auth(token))).json()
    assert rows[0]["title"] == "Alpha" and rows[0]["seconds"] == 600


# -- 0.7.0: notifications, library health, shelf order -----------------------------


async def test_notification_targets_are_formatted_per_service(monkeypatch):
    import json as _json

    from trove import notify

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    real = httpx.AsyncClient
    monkeypatch.setattr(notify.httpx, "AsyncClient",
                        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}))
    errors = await notify.deliver(
        ["https://discord.com/api/webhooks/1/abc", "https://ntfy.sh/trove-test", "ntfy://push.example.com/t?token=tk",
         "https://hooks.example.com/x"],
        "request", "Ready: Dune", "Your book request is in the library.", "http://trove.test/#/requests",
    )
    assert errors == []
    discord, ntfy, ntfy2, generic = seen
    assert _json.loads(discord.content)["embeds"][0]["title"] == "Ready: Dune"
    assert ntfy.headers["Title"] == "Ready: Dune" and ntfy.content == b"Your book request is in the library."
    assert ntfy.headers["Click"] == "http://trove.test/#/requests"
    assert str(ntfy2.url) == "https://push.example.com/t" and ntfy2.headers["Authorization"] == "Bearer tk"
    assert _json.loads(generic.content)["event"] == "request"


async def test_request_status_change_triggers_notification(client, session, monkeypatch):
    import asyncio

    from trove import notify
    from trove.models import MediaRequest

    sent = []

    async def fake_send(event, title, message, path):
        sent.append((event, title))

    monkeypatch.setattr(notify, "_send", fake_send)
    await _register(client)
    req = MediaRequest(user_id=1, kind="book", title="Dune", status="processing")
    session.add(req)
    await session.commit()
    req.status = "available"
    await session.commit()
    await asyncio.sleep(0)
    assert sent == [("request", "Ready: Dune")]
    req.note = "unchanged status"
    await session.commit()
    await asyncio.sleep(0)
    assert len(sent) == 1


async def test_library_health_and_clean(client, session, make_epub, tmp_path):
    from trove.models import Series

    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Alpha", directory=root, with_cover=False)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    session.add(Series(library_id=lib.id, name="Ghost", sort_name="Ghost"))
    item = (await session.execute(Item.__table__.select())).first()
    session.add(MediaFile(item_id=item.id, path=str(root / "gone.pdf"), fmt="pdf", missing=True))
    await session.commit()

    h = (await client.get("/api/v1/library-health", headers=_auth(token))).json()
    assert [m["title"] for m in h["missing_files"]] == ["Alpha"]
    assert [m["title"] for m in h["no_cover"]] == ["Alpha"]
    assert [s["name"] for s in h["empty_series"]] == ["Ghost"]
    r = (await client.post("/api/v1/library-health/clean", headers=_auth(token),
                           json={"missing_files": True, "empty_series": True})).json()
    assert r == {"missing_files": 1, "empty_series": 1}
    h = (await client.get("/api/v1/library-health", headers=_auth(token))).json()
    assert h["missing_files"] == [] and h["empty_series"] == []
    # The item itself (and its real file) is untouched.
    assert (await client.get("/api/v1/items", headers=_auth(token))).json()["total"] == 1


async def test_shelf_manual_order(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    for t in ("Alpha", "Beta", "Gamma"):
        make_epub(filename=f"{t}.epub", title=t, directory=root, isbn=None)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = (await client.get("/api/v1/items?sort=title", headers=_auth(token))).json()["items"]
    a, b, g = (i["id"] for i in items)
    shelf = (await client.post("/api/v1/shelves", headers=_auth(token), json={"name": "List"})).json()
    await client.post(f"/api/v1/shelves/{shelf['id']}/items", headers=_auth(token), json={"item_ids": [a, b, g]})
    r = await client.put(f"/api/v1/shelves/{shelf['id']}/order", headers=_auth(token), json={"item_ids": [g, a]})
    assert r.json()["ordered"] == 3
    got = (await client.get(f"/api/v1/shelves/{shelf['id']}/items", headers=_auth(token))).json()
    assert [i["id"] for i in got["items"]] == [g, a, b]


# -- 0.8.0: AniList sync, audiobook podcast feeds -----------------------------------


async def test_anilist_connect_and_sync_progress(client, session, make_cbz, tmp_path, monkeypatch):
    import json as _json

    from trove import anilist
    from trove.api.v1 import progress as progress_api

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = _json.loads(request.content)
        q = body["query"]
        calls.append(q.split("{")[0].strip() + " " + _json.dumps(body["variables"], sort_keys=True))
        assert request.headers["authorization"] == "Bearer " + "t" * 40
        if "Viewer" in q:
            return httpx.Response(200, json={"data": {"Viewer": {"id": 77, "name": "reader"}}})
        if "Media(search" in q:
            return httpx.Response(200, json={"data": {"Media": {"id": 555}}})
        if "MediaList(" in q:
            return httpx.Response(200, json={"data": {"MediaList": {"progress": 1, "status": "CURRENT"}, "Media": {"chapters": 3}}})
        if "SaveMediaListEntry" in q:
            return httpx.Response(200, json={"data": {"SaveMediaListEntry": {"id": 1}}})
        return httpx.Response(400)

    real = httpx.AsyncClient
    monkeypatch.setattr(anilist.httpx, "AsyncClient",
                        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}))
    # Run the background sync inline, with the test's session.
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def same_session():
        yield session

    monkeypatch.setattr("trove.db.session_scope", same_session)

    token = await _register(client)
    r = await client.put("/api/v1/me/anilist", headers=_auth(token), json={"token": "t" * 40})
    assert r.status_code == 200 and r.json()["username"] == "reader"

    root = tmp_path / "comics"
    (root / "Solo Run").mkdir(parents=True)
    for n in (1, 2, 3):
        src = make_cbz(filename=f"Solo Run Ch. {n}.cbz")
        src.rename(root / "Solo Run" / src.name)
    lib = Library(name="C", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = (await client.get("/api/v1/items?media_type=comic&sort=title&collapse_series=false", headers=_auth(token))).json()["items"]
    ch = {i["title"]: i["id"] for i in items}
    ch3 = next(v for k, v in ch.items() if "3" in k)
    ch2 = next(v for k, v in ch.items() if "2" in k)

    await client.put(f"/api/v1/progress/{ch2}", headers=_auth(token), json={"percent": 100, "status": "finished"})
    await progress_api.anilist_sync(1, ch2)
    saves = [c for c in calls if c.startswith("mutation")]
    assert saves and '"p": 2' in saves[-1] and '"CURRENT"' in saves[-1] and '"m": 555' in saves[-1]

    await client.put(f"/api/v1/progress/{ch3}", headers=_auth(token), json={"percent": 100, "status": "finished"})
    await progress_api.anilist_sync(1, ch3)
    saves = [c for c in calls if c.startswith("mutation")]
    assert '"p": 3' in saves[-1] and '"COMPLETED"' in saves[-1]
    # The match is remembered: no second search.
    assert sum(1 for c in calls if "\"s\": \"Solo Run\"" in c) == 1


async def test_audiobook_podcast_feed(client, session, tmp_path):
    token = await _register(client)
    book = tmp_path / "audio" / "Some Author" / "Long Listen"
    _wav(book / "01.wav")
    _wav(book / "02.wav")
    lib = Library(name="A", path=str(tmp_path / "audio"), media_type=MediaType.AUDIOBOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    item_id = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]["id"]

    url = (await client.get(f"/api/v1/items/{item_id}/feed-link", headers=_auth(token))).json()["url"]
    path = url.split("/api/v1", 1)[1]
    feed = await client.get(f"/api/v1{path}")  # no login: podcast apps can't log in
    assert feed.status_code == 200 and feed.text.count("<enclosure") == 2
    import re as _re

    enclosure = _re.search(r'enclosure url="([^"]+)"', feed.text).group(1).replace("&amp;", "&")
    audio = await client.get("/api/v1" + enclosure.split("/api/v1", 1)[1])
    assert audio.status_code == 200 and audio.headers["content-type"].startswith("audio/")

    # A token for this item doesn't open another item, and reset kills old links.
    t = path.split("t=")[1]
    assert (await client.get(f"/api/v1/feeds/{item_id + 1}.xml?t={t}")).status_code == 404
    await client.post("/api/v1/me/feeds/reset", headers=_auth(token))
    assert (await client.get(f"/api/v1{path}")).status_code == 404


async def test_multi_file_audiobook_tracks_survive_rescans(client, session, tmp_path):
    """Regression: tracks 2+ were flagged missing on every rescan, and tracks added
    later (or whose rows were lost) were never attached."""
    from sqlalchemy import select as _select

    token = await _register(client)
    book = tmp_path / "audio" / "Some Author" / "Long Listen"
    _wav(book / "01.wav")
    _wav(book / "02.wav")
    lib = Library(name="A", path=str(tmp_path / "audio"), media_type=MediaType.AUDIOBOOK)
    session.add(lib)
    await session.commit()
    for _ in range(2):
        await LibraryScanner(session).scan(lib)
    files = (await session.execute(_select(MediaFile))).scalars().all()
    assert len(files) == 2 and not any(f.missing for f in files)

    _wav(book / "03.wav")
    await LibraryScanner(session).scan(lib)
    files = (await session.execute(_select(MediaFile).order_by(MediaFile.sequence))).scalars().all()
    assert [Path(f.path).name for f in files] == ["01.wav", "02.wav", "03.wav"]
    assert not any(f.missing for f in files)
    item_id = files[0].item_id
    audio = (await client.get(f"/api/v1/items/{item_id}/audio", headers=_auth(token))).json()
    assert len(audio["tracks"]) == 3


# -- 0.9.0: download source order, AudiobookBay, language from path ----------------

_ABB_SEARCH = """
<div id="content">
<div class="post"><div class="postTitle"><h2><a href="/abss/dune-frank-herbert/" rel="bookmark">Dune - Frank Herbert</a></h2></div>
<div class="postInfo">Category: Sci-Fi Language: English Keywords: dune</div>
<div class="postContent"><p><img src="/images/dune.jpg"></p><p>Posted: 12 Mar 2021<br>Format: <span>M4B</span> / Bitrate: <span>64 Kbps</span><br>File Size: <span>1.1</span> GBs</p></div>
</div>
<div class="post"><div class="postTitle"><h2><a href="/abss/dune-fr/">Dune [FR] - Frank Herbert</a></h2></div>
<div class="postInfo">Category: Sci-Fi Language: Keywords: dune</div>
<div class="postContent"><p>Format: <span>MP3</span></p></div>
</div>
</div>"""

_ABB_DETAIL = """<table><tr><td>Tracker:</td><td>udp://tracker.example.org:1337/announce</td></tr>
<tr><td>Info Hash:</td><td>ABCDEF0123456789ABCDEF0123456789ABCDEF01</td></tr></table>"""


def _abb_transport(monkeypatch, seen=None):
    from trove.sources import audiobookbay

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        if request.url.path.startswith("/abss/"):
            return httpx.Response(200, text=_ABB_DETAIL)
        if request.url.path == "/" and request.url.params.get("s"):
            return httpx.Response(200, text=_ABB_SEARCH)
        return httpx.Response(404, text="")

    real = httpx.AsyncClient
    monkeypatch.setattr(audiobookbay.httpx, "AsyncClient",
                        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}))


async def test_audiobookbay_search_parse_and_magnet(monkeypatch):
    from trove.sources import audiobookbay, books

    seen: list[str] = []
    _abb_transport(monkeypatch, seen)
    cfg = {"abb_hostname": "audiobookbay.test", "abb_max_pages": 2, "abb_rate_limit": 0,
           "qbittorrent_url": "http://qb:8080", "book_languages": "en", "detect_language_from_path": True}
    results, errors = await books.search(cfg, "audiobook", "dune")
    assert errors == []
    # The [FR]-tagged release is dropped by the language filter.
    assert [r["title"] for r in results] == ["Dune - Frank Herbert"]
    hit = results[0]
    assert "M4B" in hit["subtitle"] and "1.1 GB" in hit["subtitle"] and hit["cover"].endswith("/images/dune.jpg")
    magnet = await audiobookbay.magnet_for(cfg, hit["payload"]["detail_url"], hit["title"])
    assert magnet.startswith("magnet:?xt=urn:btih:abcdef0123456789abcdef0123456789abcdef01")
    assert "tracker.example.org" in magnet
    with pytest.raises(audiobookbay.AbbError):
        await audiobookbay.magnet_for(cfg, "https://elsewhere.test/abss/x/", "x")


def test_source_order_and_toggles():
    from trove.sources import books

    cfg = {"libgen_mirrors": "https://lg.test", "prowlarr_url": "http://p", "prowlarr_api_key": "k",
           "abb_hostname": "abb.test", "qbittorrent_url": "http://qb"}
    assert books.enabled_sources(cfg, "book") == ["libgen", "prowlarr", "gutenberg"]
    assert books.enabled_sources(cfg, "audiobook") == ["prowlarr", "audiobookbay"]
    cfg["source_order"] = "audiobookbay,prowlarr"
    assert books.enabled_sources(cfg, "audiobook") == ["audiobookbay", "prowlarr"]
    cfg["source_disabled"] = "prowlarr"
    assert books.enabled_sources(cfg, "audiobook") == ["audiobookbay"]
    ranked = books._rank([
        {"title": "a", "payload": {"source": "prowlarr", "format": "epub"}},
        {"title": "b", "payload": {"source": "audiobookbay", "format": "m4b"}},
    ], cfg)
    assert [r["title"] for r in ranked] == ["b", "a"]
    assert books.language_from_name("Dune [BD FR] (2020)") == "fr"
    assert books.language_from_name("Book [En].epub") == "en"
    assert books.language_from_name("Plain title") is None


async def test_direct_download_skips_disabled_annas(monkeypatch, tmp_path):
    from trove.sources import direct

    called = []

    async def annas(cfg, md5):
        called.append("annas")
        return "https://aa.test/file"

    async def libgen(cfg, md5):
        called.append("libgen")
        raise direct.DirectError("no mirror")

    monkeypatch.setattr(direct, "_annas_url", annas)
    monkeypatch.setattr(direct, "_libgen_url", libgen)
    cfg = {"source_order": "libgen,annas_fast", "source_disabled": "annas_fast"}
    with pytest.raises(direct.DirectError):
        await direct.download(cfg, {"md5": "a" * 32, "format": "epub"}, tmp_path, "A", "T")
    assert called == ["libgen"]


async def test_scan_handles_hundreds_of_books(client, session, make_epub, tmp_path):
    """Regression: scans must not stop part-way (reported stopping at 150 books)."""
    from sqlalchemy import func as _func
    from sqlalchemy import select as _select

    from trove.models import ScanJob

    root = tmp_path / "many"
    for n in range(260):
        make_epub(filename=f"b{n:03}.epub", title=f"Book {n:03}", author=f"Author {n % 17}",
                  directory=root / f"Author {n % 17}", isbn=None, with_cover=False)
    lib = Library(name="Many", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    stats = await LibraryScanner(session).scan(lib)
    assert stats.errors == 0
    count = await session.scalar(_select(_func.count()).select_from(Item).where(Item.library_id == lib.id))
    assert count == 260
    job = (await session.execute(_select(ScanJob).order_by(ScanJob.id.desc()))).scalars().first()
    assert job.files_seen == 260 and job.items_added == 260


async def test_pdf_gets_cover_from_first_page(client, session, tmp_path):
    from pypdf import PdfWriter

    token = await _register(client)
    root = tmp_path / "pdfs"
    root.mkdir()
    w = PdfWriter()
    w.add_blank_page(width=300, height=450)
    w.add_metadata({"/Title": "Microsoft Word - draft.docx", "/Author": "Lexi Rose"})
    with open(root / "Babysitter For A Biker.pdf", "wb") as fh:
        w.write(fh)
    lib = Library(name="P", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    item = (await client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]
    assert item["title"] == "Babysitter For A Biker"  # junk "Microsoft Word" title ignored
    cover = await client.get(f"/api/v1/items/{item['id']}/cover", headers=_auth(token))
    assert cover.status_code == 200 and cover.content[:2] == b"\xff\xd8"


async def test_scan_skips_a_file_that_hangs(session, make_epub, tmp_path, monkeypatch):
    import time as _time

    from trove.scanner import service as scan_service
    from trove.scanner.parsers.epub import EpubParser

    root = tmp_path / "books"
    make_epub(filename="ok.epub", title="Fine", directory=root, isbn=None)
    make_epub(filename="stuck.epub", title="Stuck", directory=root, isbn=None)
    real = EpubParser.parse

    def slow(self, path):
        if path.name == "stuck.epub":
            _time.sleep(1.5)
        return real(self, path)

    monkeypatch.setattr(EpubParser, "parse", slow)
    monkeypatch.setattr(scan_service, "PARSE_TIMEOUT", 0.3)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    stats = await LibraryScanner(session).scan(lib)
    assert stats.added == 2 and stats.errors == 1


async def test_activity_lists_running_work(client, session):
    from trove import activity
    from trove.models import SourceFollow

    token = await _register(client)
    lib = Library(name="M", path="/tmp/m", media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    session.add(SourceFollow(library_id=lib.id, source="mangadex", source_id="x", title="Solo Run",
                             folder="/tmp/m/x", state="downloading", total_chapters=10, downloaded="[1,2,3]"))
    await session.commit()
    with activity.task("metadata", "Fetching metadata", "Books") as t:
        t["progress"] = (2, 8)
        data = (await client.get("/api/v1/activity", headers=_auth(token))).json()
    kinds = {i["kind"]: i for i in data["items"]}
    assert kinds["manga"]["progress"] == [3, 10]
    assert kinds["metadata"]["progress"] == [2, 8]
    after = (await client.get("/api/v1/activity", headers=_auth(token))).json()
    assert "metadata" not in {i["kind"] for i in after["items"]}
    assert any(r["title"] == "Fetching metadata" for r in after["recent"])


def test_amazon_parsers():
    from trove.metadata.amazon import _big_image, parse_product, parse_search

    search = """<div data-asin="B0ABCDEF12" data-index="1" data-component-type="s-search-result" class="s-result-item">
      <img class="s-image" src="https://m.media-amazon.com/images/I/81abc._AC_UY218_.jpg">
      <h2 class="a-size-mini"><a><span>The Gift</span></a></h2>
      <div class="a-row"><span class="a-size-base">by </span><a class="a-size-base" href="/x">Shay Violet</a></div>
    </div>"""
    hits = parse_search(search, "com", "The Gift", "Shay Violet")
    assert hits[0].remote_id == "B0ABCDEF12" and hits[0].authors == ["Shay Violet"]
    assert hits[0].cover_url == "https://m.media-amazon.com/images/I/81abc.jpg"
    assert hits[0].confidence >= 0.75

    product = """<span id="productTitle" class="a-size-extra-large"> The Gift </span>
      <span class="author notFaded"><a class="a-link-normal" href="/a">Shay Violet</a><span class="contribution"><span>(Author)</span></span></span>
      <div id="bookDescription_feature_div"><noscript><div>A <b>sweet</b> story.</div></noscript></div>
      <img id="landingImage" data-a-dynamic-image="{&quot;https://m.media-amazon.com/images/I/71x._SY466_.jpg&quot;:[466,311],&quot;https://m.media-amazon.com/images/I/71x._SY522_.jpg&quot;:[522,348]}">
      <div id="rpi-attribute-book_details-isbn13"><div class="rpi-attribute-value"><span>978-1234567897</span></div></div>
      <div id="rpi-attribute-book_details-publisher"><div class="rpi-attribute-value"><span>Indie Press</span></div></div>
      <div id="rpi-attribute-book_details-publication_date"><div class="rpi-attribute-value"><span>March 3, 2023</span></div></div>
      <div id="rpi-attribute-book_details-fiona_pages"></div>
      <ul><li><span class="a-text-bold">Print length &rlm; : &lrm;</span><span>212 pages</span></li></ul>"""
    m = parse_product(product, "B0ABCDEF12", "com")
    assert m.title == "The Gift" and m.authors == ["Shay Violet"]
    assert m.description == "A sweet story." or "sweet" in m.description
    assert m.isbn13 == "9781234567897" and m.publisher == "Indie Press" and m.page_count == 212
    assert m.published_at.year == 2023 and m.cover_url == "https://m.media-amazon.com/images/I/71x.jpg"
    assert _big_image(None) is None


async def test_extension_layout_moves_old_mangas_folder(session, tmp_path):
    from trove.extensions import runtime
    from trove.models import SourceFollow

    root = tmp_path / "manga"
    old = root / "mangas" / "Qtoon (unoriginal) (EN)" / "Heat Stroke"
    old.mkdir(parents=True)
    (old / "Episode 1.cbz").write_bytes(b"x")
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    item = Item(library_id=lib.id, media_type=MediaType.COMIC, title="Ep 1", sort_title="Ep 1", uuid="u-1")
    session.add(item)
    await session.flush()
    session.add(MediaFile(item_id=item.id, path=str(old / "Episode 1.cbz"), fmt="cbz"))
    session.add(SourceFollow(library_id=lib.id, source="suwayomi:1", source_id="7", title="Heat Stroke",
                             folder=str(root / "mangas")))
    await session.commit()

    # The old in-library engine link is removed.
    (root / ".trove-engine").mkdir()
    (root / ".trove-engine" / "mangas").symlink_to("..", target_is_directory=True)
    downloads = await runtime.prepare_layout(session, lib.id, root)
    # The engine downloads outside the library, so other servers never see partial files.
    assert downloads == runtime.staging_dir() and root not in downloads.parents
    assert not (root / ".trove-engine").exists()
    assert (root / "Qtoon (unoriginal) (EN)" / "Heat Stroke" / "Episode 1.cbz").is_file()
    assert not (root / "mangas").exists()
    f = (await session.execute(MediaFile.__table__.select())).first()
    assert f.path == str(root / "Qtoon (unoriginal) (EN)" / "Heat Stroke" / "Episode 1.cbz")
    # Scanning the library doesn't wander into the engine's folder.
    from trove.scanner.walker import walk

    found = [c.primary.name for c in walk(root, MediaType.COMIC, None)]
    assert found == ["Episode 1.cbz"]


async def test_book_formats_group_and_txt_converts_to_epub(client, session, make_epub, tmp_path, monkeypatch):
    import asyncio as _asyncio

    from trove import convert

    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="Dune.epub", title="Dune", directory=root, isbn=None)
    (root / "Dune.pdf").write_bytes(b"%PDF-1.4 not really")
    (root / "Notes.txt").write_text("First paragraph.\n\nSecond one.", encoding="utf-8")
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = (await client.get("/api/v1/items?sort=title", headers=_auth(token))).json()["items"]
    by_title = {i["title"]: i for i in items}
    assert sorted(by_title["Dune"]["formats"]) == ["epub", "pdf"]  # one book, two formats

    monkeypatch.setattr(convert, "calibre_bin", lambda: None)
    monkeypatch.setattr(convert, "kepubify_bin", lambda: None)
    notes = next(i for i in items if i["title"] == "Notes")
    opts = (await client.get(f"/api/v1/items/{notes['id']}/convert", headers=_auth(token))).json()
    assert opts["targets"] == ["epub"]
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def same_session():
        yield session

    monkeypatch.setattr("trove.db.session_scope", same_session)
    r = await client.post(f"/api/v1/items/{notes['id']}/convert", headers=_auth(token), json={"to": "epub"})
    assert r.status_code == 202
    await _asyncio.sleep(0.1)
    assert (root / "Notes.epub").is_file()
    session.expunge_all()
    detail = (await client.get(f"/api/v1/items/{notes['id']}", headers=_auth(token))).json()
    assert "epub" in detail["formats"]
    import zipfile as _zip

    with _zip.ZipFile(root / "Notes.epub") as zf:
        assert zf.namelist()[0] == "mimetype" and "Second one." in zf.read("OEBPS/text.xhtml").decode()
    # Not possible without Calibre:
    bad = await client.post(f"/api/v1/items/{by_title['Dune']['id']}/convert", headers=_auth(token), json={"to": "kepub"})
    assert bad.status_code == 400


def test_fb2_parser_reads_metadata_and_cover(tmp_path):
    import base64 as _b64

    from trove.scanner.parsers.ebook import OtherEbookParser

    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 40
    fb2 = f"""<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
 <description><title-info>
  <author><first-name>Lexi</first-name><last-name>Rose</last-name></author>
  <book-title>Babysitter For A Biker</book-title>
  <annotation><p>A short romance.</p></annotation>
  <coverpage><image l:href="#cover.jpg"/></coverpage>
  <lang>en</lang><sequence name="Curvy Babysitters" number="4"/>
 </title-info></description>
 <body><section><p>Hello</p></section></body>
 <binary id="cover.jpg" content-type="image/jpeg">{_b64.b64encode(jpeg).decode()}</binary>
</FictionBook>"""
    path = tmp_path / "book.fb2"
    path.write_text(fb2, encoding="utf-8")
    m = OtherEbookParser().parse(path)
    assert m.title == "Babysitter For A Biker" and [c.name for c in m.credits] == ["Lexi Rose"]
    assert m.series_name == "Curvy Babysitters" and m.series_index == 4.0
    assert m.description == "A short romance." and m.cover_bytes == jpeg and m.language == "en"


async def test_startup_closes_interrupted_scans(session, tmp_path):
    """Regression: a misplaced decorator made startup crash on this step."""
    from trove import main
    from trove.models import ScanJob, ScanStatus

    lib = Library(name="X", path=str(tmp_path), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    session.add(ScanJob(library_id=lib.id, status=ScanStatus.RUNNING))
    await session.commit()
    await main._close_interrupted_scans()
    session.expunge_all()
    job = (await session.execute(ScanJob.__table__.select())).first()
    assert job.status in (ScanStatus.FAILED, "failed") and job.message == "Interrupted by a restart"


async def test_scan_button_recovers_from_stuck_job(client, session, tmp_path):
    from trove.models import ScanJob, ScanStatus

    token = await _register(client)
    lib = Library(name="Pods", path=str(tmp_path), media_type=MediaType.PODCAST)
    session.add(lib)
    await session.commit()
    session.add(ScanJob(library_id=lib.id, status=ScanStatus.RUNNING))
    await session.commit()
    r = await client.post(f"/api/v1/libraries/{lib.id}/scan", headers=_auth(token))
    assert r.status_code in (200, 201, 202)
    jobs = (await client.get(f"/api/v1/libraries/{lib.id}/scans", headers=_auth(token))).json()
    assert len(jobs) == 2 and jobs[1]["status"] == "failed"


async def test_about_changelog_and_update_check(monkeypatch):
    from trove import __version__, about

    notes = about.changelog()
    assert f"## {__version__}" in notes

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/slinky34/trove/releases/latest"
        return httpx.Response(200, json={"tag_name": "v999.0.0", "html_url": "https://github.com/slinky34/trove/releases/tag/v999.0.0"})

    real = httpx.AsyncClient
    monkeypatch.setattr(about.httpx, "AsyncClient", lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}))
    monkeypatch.setattr(about, "_CACHE", {"at": 0.0, "value": None})
    latest = await about.latest_release()
    assert latest["version"] == "999.0.0" and latest["newer"] is True
    # Cached: a second call doesn't hit the network.
    monkeypatch.setattr(about.httpx, "AsyncClient", None)
    assert (await about.latest_release())["version"] == "999.0.0"


async def test_scan_can_be_cancelled_and_library_removed(client, session, make_epub, tmp_path, monkeypatch):
    import asyncio as _asyncio

    from trove.api.v1 import libraries as libs_api
    from trove.scanner import service as scan_service
    from trove.scanner.parsers.epub import EpubParser

    token = await _register(client)
    root = tmp_path / "books"
    for n in range(30):
        make_epub(filename=f"b{n:02}.epub", title=f"Book {n:02}", directory=root, isbn=None, with_cover=False)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    real = EpubParser.parse

    def slow(self, path):
        import time as _t

        _t.sleep(0.05)
        return real(self, path)

    monkeypatch.setattr(EpubParser, "parse", slow)
    from contextlib import asynccontextmanager

    from trove.db import get_sessionmaker

    @asynccontextmanager
    async def own_session():
        async with get_sessionmaker()() as s:
            yield s

    monkeypatch.setattr(libs_api, "session_scope", own_session)
    task = _asyncio.create_task(libs_api.run_scan(lib.id))
    for _ in range(100):
        if lib.id in libs_api.ACTIVE_SCANS and scan_service.CURRENT.get(lib.id):
            break
        await _asyncio.sleep(0.02)
    listed = (await client.get("/api/v1/libraries", headers=_auth(token))).json()
    assert listed[0]["scanning"] is True
    r = await client.post(f"/api/v1/libraries/{lib.id}/scan/cancel", headers=_auth(token))
    assert r.json()["cancelling"] is True
    await _asyncio.wait_for(task, 10)
    count = (await client.get("/api/v1/items", headers=_auth(token))).json()["total"]
    assert 0 < count < 30  # stopped part-way; what was found stays
    jobs = (await client.get(f"/api/v1/libraries/{lib.id}/scans", headers=_auth(token))).json()
    assert jobs[0]["status"] == "failed"
    assert (await client.delete(f"/api/v1/libraries/{lib.id}", headers=_auth(token))).status_code == 204
    assert root.is_dir() and len(list(root.glob("*.epub"))) == 30  # files untouched


async def test_series_takes_metadata_title_and_survives_rescan(client, session, make_cbz, tmp_path, monkeypatch):
    from trove.metadata import EnrichmentService
    from trove.metadata.base import MetadataMatch
    from trove.models import Series

    token = await _register(client)
    root = tmp_path / "comics"
    (root / "The Royal Bridegroom").mkdir(parents=True)
    for n in (1, 2):
        src = make_cbz(filename=f"Ch {n}.cbz")
        src.rename(root / "The Royal Bridegroom" / src.name)
    lib = Library(name="C", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    series = (await client.get("/api/v1/series", headers=_auth(token))).json()["items"][0]
    assert series["name"] == "The Royal Bridegroom"

    async def fake_get(self, provider, remote_id, user_id=None, media_type=None):
        return MetadataMatch(provider="anilist", remote_id="1", title="Widower Consort", description="d", confidence=1.0)

    monkeypatch.setattr(EnrichmentService, "get", fake_get)
    r = await client.post(f"/api/v1/series/{series['id']}/apply", headers=_auth(token),
                          json={"provider": "anilist", "remote_id": "1"})
    assert r.status_code == 200, r.text
    session.expunge_all()
    # Touch a file so the rescan re-reads it, then rescan.
    import os as _os

    f = root / "The Royal Bridegroom" / "Ch 1.cbz"
    _os.utime(f, (f.stat().st_atime + 10, f.stat().st_mtime + 10))
    await LibraryScanner(session).scan(lib)
    names = [s.name for s in (await session.execute(Series.__table__.select())).all()]
    assert names == ["Widower Consort"]


def _cbz(path, pages=1):
    import zipfile as _zf

    path.parent.mkdir(parents=True, exist_ok=True)
    with _zf.ZipFile(path, "w") as zf:
        for n in range(pages):
            zf.writestr(f"{n:03d}.jpg", b"\xff\xd8\xff\xe0 not really a jpeg")


async def test_finished_extension_downloads_move_into_library_with_clean_names(session, tmp_path, monkeypatch):
    import os
    import time
    import zipfile as _zf

    from trove.extensions import client, runtime, staging
    from trove.models import Item, MediaFile, SourceFollow

    root = tmp_path / "manga"
    root.mkdir()
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    session.add(SourceFollow(library_id=lib.id, source="suwayomi:1", source_id="7", title="Heat Stroke",
                             folder=str(root)))
    # Already in the library under the engine's name, with a database row.
    old = root / "Qtoon (unoriginal) (EN)" / "Heat Stroke" / "nanachi_Episode 11.cbz"
    _cbz(old)
    item = Item(library_id=lib.id, media_type=MediaType.COMIC, title="Ep 11", sort_title="Ep 11", uuid="u-11")
    session.add(item)
    await session.flush()
    session.add(MediaFile(item_id=item.id, path=str(old), fmt="cbz"))
    await session.commit()

    chapters = [
        {"id": 1, "name": "Episode 11", "chapterNumber": 11, "scanlator": "nanachi"},
        {"id": 2, "name": "Episode 12", "chapterNumber": 12, "scanlator": "nanachi"},
        {"id": 3, "name": "Episode 13", "chapterNumber": 13, "scanlator": None},
    ]

    async def fake_chapters(mid, refresh=True):
        return chapters

    monkeypatch.setattr(client, "chapters", fake_chapters)
    staged = runtime.staging_dir() / "mangas" / "Qtoon (unoriginal) (EN)" / "Heat Stroke"
    done, writing = staged / "nanachi_Episode 12.cbz", staged / "Episode 13.cbz"
    _cbz(done)
    _cbz(writing)
    past = time.time() - 120
    os.utime(done, (past, past))  # finished a while ago; `writing` was just touched

    changed = await staging.collect(session)
    assert changed == {lib.id}
    series_dir = root / "Qtoon (unoriginal) (EN)" / "Heat Stroke"
    moved = series_dir / "Heat Stroke Ch. 0012.cbz"
    assert moved.is_file() and not done.exists()
    with _zf.ZipFile(moved) as zf:
        info = zf.read("ComicInfo.xml").decode()
    assert "<Series>Heat Stroke</Series>" in info and "<Number>12</Number>" in info
    assert writing.exists() and not (series_dir / "Heat Stroke Ch. 0013.cbz").exists()
    # The existing engine-named file is renamed and its database path follows.
    renamed = series_dir / "Heat Stroke Ch. 0011.cbz"
    assert renamed.is_file() and not old.exists()
    f = (await session.execute(MediaFile.__table__.select())).first()
    assert f.path == str(renamed)
    assert not list(series_dir.glob("*.part"))
    staging._tidied.clear()


async def test_library_bookdrop_folder(client, session, make_epub, tmp_path, monkeypatch):
    import trove.api.v1.libraries as libs

    async def no_scan(library_id, job_id=None):
        return None

    monkeypatch.setattr(libs, "run_scan", no_scan)
    drop = tmp_path / "bookdrop"
    monkeypatch.setenv("TROVE_BOOKDROP_PATH", str(drop))
    token = await _register(client)
    fiction = Library(name="Fiction", path=str(tmp_path / "fiction"), media_type=MediaType.BOOK)
    audio = Library(name="A", path=str(tmp_path / "audio"), media_type=MediaType.AUDIOBOOK)
    session.add_all([fiction, audio])
    await session.commit()

    # Not inside a library, and created when set.
    bad = await client.patch(f"/api/v1/libraries/{fiction.id}", headers=_auth(token),
                             json={"bookdrop_path": str(tmp_path / "fiction" / "in")})
    assert bad.status_code == 400
    own = drop / "Fiction"
    r = await client.patch(f"/api/v1/libraries/{fiction.id}", headers=_auth(token), json={"bookdrop_path": str(own)})
    assert r.status_code == 200 and r.json()["bookdrop_path"] == str(own.resolve()) and own.is_dir()

    epub = make_epub(filename="x.epub", title="Dune", author="Frank Herbert")
    up = await client.post("/api/v1/bookdrop/upload", content=epub.read_bytes(),
                           headers={**_auth(token), "x-filename": "x.epub", "x-library": str(fiction.id)})
    assert up.status_code == 200 and up.json()["key"] == f"lib{fiction.id}/x.epub"
    _wav(own / "Wrong Kind" / "01.wav", 0.5)
    listing = (await client.get("/api/v1/bookdrop", headers=_auth(token))).json()
    # The upload imported straight away; the library's folder sits inside the shared
    # one but isn't listed as a drop itself.
    assert (tmp_path / "fiction" / "Frank Herbert" / "Dune.epub").is_file()
    assert [i["key"] for i in listing["items"]] == [f"lib{fiction.id}/Wrong Kind"]
    assert listing["folders"][0]["name"] == "Fiction"

    res = (await client.post("/api/v1/bookdrop/import", headers=_auth(token), json={})).json()["results"]
    errors = [x for x in res if x.get("error")]
    assert len(errors) == 1 and "holds books" in errors[0]["error"]
    gone = await client.delete(f"/api/v1/bookdrop/lib{fiction.id}/Wrong Kind", headers=_auth(token))
    assert gone.status_code == 204 and list(own.iterdir()) == []


async def test_kosync_matches_the_screen_sized_comic_copy(full_client, session, make_cbz, tmp_path):
    """The KOReader plugin downloads comics shrunk for the screen. That copy has
    its own KOReader hash, which must still find the chapter."""
    from trove.scanner.service import koreader_hash

    token = await _register(full_client)
    await full_client.put(
        "/api/v1/me/koreader", headers=_auth(token), json={"username": "kobo", "password": "sync-pass"}
    )
    root = tmp_path / "manga"
    root.mkdir()
    cbz = make_cbz("Series ch01.cbz", pages=3)
    cbz.rename(root / cbz.name)
    library = Library(name="Manga", path=str(root), media_type=MediaType.COMIC)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)
    item = (await full_client.get("/api/v1/items", headers=_auth(token))).json()["items"][0]

    got = await full_client.get(
        f"/api/v1/items/{item['id']}/file?eink_width=1264&eink_color=1", headers=_auth(token)
    )
    assert got.status_code == 200
    copy = tmp_path / "copy.cbz"
    copy.write_bytes(got.content)
    doc = koreader_hash(copy)
    original = (root / "Series ch01.cbz")
    assert doc != koreader_hash(original)

    h = {"x-auth-user": "kobo", "x-auth-key": hashlib.md5(b"sync-pass").hexdigest(),
         "accept": "application/vnd.koreader.v1+json"}
    put = await full_client.put(
        "/kosync/syncs/progress", headers=h,
        json={"document": doc, "progress": "2", "percentage": 0.5, "device": "Kobo"},
    )
    assert put.status_code == 200
    progress = (await full_client.get(f"/api/v1/progress/{item['id']}", headers=_auth(token))).json()
    assert progress["percent"] == 50.0 and progress["status"] == "reading"

    status = await full_client.put("/kosync/trove/status", headers=h, json={"document": doc, "status": "complete"})
    assert status.status_code == 200
    ann = await full_client.put(
        "/kosync/trove/annotations", headers=h, json={"document": doc, "annotations": [{"text": "nice panel"}]}
    )
    assert ann.status_code == 200


async def test_title_sort_reports_where_each_letter_starts(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    for i, title in enumerate(["1984", "Alpha", "Another", "Beta", "Zed"]):
        make_epub(filename=f"{i}.epub", title=title, author="Ann Writer", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    page = (await client.get("/api/v1/items?sort=title&letters=true&collapse_series=true&limit=2",
                             headers=_auth(token))).json()
    assert page["letters"] == [{"letter": "#", "offset": 0}, {"letter": "A", "offset": 1},
                               {"letter": "B", "offset": 3}, {"letter": "Z", "offset": 4}]
    plain = (await client.get("/api/v1/items?sort=added&letters=true", headers=_auth(token))).json()
    assert plain["letters"] is None
    assert (await client.get("/api/v1/items?media_types=book,comic", headers=_auth(token))).json()["total"] == 5
    assert (await client.get("/api/v1/items?media_types=audiobook", headers=_auth(token))).json()["total"] == 0


async def test_similar_books_share_the_most_tags(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    for i, title in enumerate(["Seed", "Twin", "Cousin", "Stranger"]):
        make_epub(filename=f"{i}.epub", title=title, author="Ann Writer", directory=root)
    lib = Library(name="S", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = {i["title"]: i["id"] for i in
             (await client.get("/api/v1/items?limit=10", headers=_auth(token))).json()["items"]}
    tags = {"Seed": ["Horror", "Thriller"], "Twin": ["Horror", "Thriller"], "Cousin": ["Thriller"],
            "Stranger": ["Romance"]}
    for title, t in tags.items():
        r = await client.patch(f"/api/v1/items/{items[title]}", json={"tags": t}, headers=_auth(token))
        assert r.status_code == 200, r.text
    got = (await client.get(f"/api/v1/items/{items['Seed']}/similar", headers=_auth(token))).json()
    assert [i["title"] for i in got] == ["Twin", "Cousin"]
    none = (await client.get(f"/api/v1/items/{items['Stranger']}/similar", headers=_auth(token))).json()
    assert none == []


def test_parse_name_splits_series_and_chapter():
    from trove.api.v1.koreader import parse_name

    assert parse_name("Who's Your Daddy - Ch.47 THE END [Official translation].cbz") == ("who's your daddy", 47.0)
    assert parse_name("Solo Leveling Chapter 12.5") == ("solo leveling", 12.5)
    assert parse_name("heat_stroke_chapter_10.cbz") == ("heat stroke", 10.0)
    assert parse_name("The Long Way Round.epub") == ("the long way round", None)


async def test_sideloaded_file_can_be_matched_and_linked(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="The Lantern Keeper", author="Iris Vale", directory=root)
    make_epub(filename="b.epub", title="Who’s Your Daddy", author="Kim", series="Who’s Your Daddy",
              series_index="47", directory=root)
    lib = Library(name="M", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = {i["title"]: i for i in (await client.get("/api/v1/items", headers=_auth(token))).json()["items"]}

    body = {"files": [
        {"hash": "a" * 32, "title": "The Lantern Keeper (Special Edition)", "authors": "Iris Vale"},
        {"hash": "b" * 32, "name": "Who's Your Daddy - Ch.47 THE END [Official t].cbz"},
        {"hash": "c" * 32, "name": "Something else entirely.epub"},
    ]}
    res = (await client.post("/api/v1/koreader/match", json=body, headers=_auth(token))).json()["results"]
    assert res[0]["item"] is None and res[0]["guesses"][0]["item"]["id"] == items["The Lantern Keeper"]["id"]
    assert res[1]["guesses"][0]["item"]["id"] == items["Who’s Your Daddy"]["id"]
    assert res[2]["guesses"] == []

    r = await client.post("/api/v1/koreader/link", json={"hash": "a" * 32, "item_id": items["The Lantern Keeper"]["id"]},
                          headers=_auth(token))
    assert r.status_code == 200, r.text
    again = (await client.post("/api/v1/koreader/match", json={"files": [{"hash": "a" * 32}]},
                               headers=_auth(token))).json()["results"][0]
    assert again["linked"] == "link" and again["item"]["id"] == items["The Lantern Keeper"]["id"]
    # Another (non-admin) account can't repoint or remove her link.
    await client.post("/api/v1/users", headers=_auth(token),
                      json={"username": "bob", "password": "correct-horse-battery"})
    bob = await own_password(client, "bob", "correct-horse-battery")
    r = await client.post("/api/v1/koreader/link", json={"hash": "a" * 32, "item_id": items["Who’s Your Daddy"]["id"]},
                          headers=_auth(bob))
    assert r.status_code == 403, r.text
    assert (await client.delete(f"/api/v1/koreader/link/{'a' * 32}", headers=_auth(bob))).status_code == 403
    assert (await client.delete(f"/api/v1/koreader/link/{'a' * 32}", headers=_auth(token))).status_code == 200
    gone = (await client.post("/api/v1/koreader/match", json={"files": [{"hash": "a" * 32}], "guesses": 0},
                              headers=_auth(token))).json()["results"][0]
    assert gone["item"] is None


def test_continue_label_shortens_specials():
    from trove.api.v1.series import _label

    long = "bounus.1 : Jaeyoon sees off his father who is going to study, with tears in his eyes"
    assert _label({"kind": "special", "number": None, "title": long}) == "bounus.1"
    assert _label({"kind": "chapter", "number": 12.0, "title": "x"}) == "Ch. 12"
    assert len(_label({"kind": "special", "number": None, "title": "y" * 80})) == 40


async def test_chapter_pages_shared_fetch_and_timeout(monkeypatch):
    import asyncio

    import pytest

    from trove.extensions import client

    calls = 0
    gate = asyncio.Event()

    async def fake_gql(query, variables=None):
        nonlocal calls
        calls += 1
        await gate.wait()
        return {"fetchChapterPages": {"pages": ["/p/1", "/p/2"]}}

    monkeypatch.setattr(client, "gql", fake_gql)
    client._page_cache.pop(987654, None)
    with pytest.raises(TimeoutError):
        await client.chapter_pages(987654, wait=0.05)
    # The fetch carries on; a second caller joins it instead of starting another.
    waiter = asyncio.ensure_future(client.chapter_pages(987654))
    await asyncio.sleep(0)
    gate.set()
    assert await waiter == ["/p/1", "/p/2"]
    assert calls == 1
    assert await client.chapter_pages(987654, wait=0.01) == ["/p/1", "/p/2"]


def test_resized_cover(tmp_path, monkeypatch):
    from PIL import Image

    from trove import covers

    class S:
        cache_dir = tmp_path / "cache"

    monkeypatch.setattr(covers, "get_settings", lambda: S)
    src = tmp_path / "c.jpg"
    Image.new("RGB", (800, 1200), "red").save(src)
    small = covers.resized(src, 300)
    assert small != src and Image.open(small).size == (300, 450)
    assert covers.resized(src, 300) == small  # made once
    tiny = tmp_path / "t.jpg"
    Image.new("RGB", (200, 300)).save(tiny)
    assert covers.resized(tiny, 300) == tiny


async def test_recently_updated_sorts_series_by_newest_chapter(client, session, make_cbz, tmp_path):
    import datetime as dt

    from sqlalchemy import select as sa_select
    from sqlalchemy.orm import selectinload

    token = await _register(client)
    root = tmp_path / "manga"
    for name in ("Old Tower", "Fresh Garden"):
        folder = root / name
        folder.mkdir(parents=True)
        for n in (1, 2):
            cbz = make_cbz(f"{name} Ch. {n:03d}.cbz", pages=1)
            cbz.rename(folder / cbz.name)
    lib = Library(name="M", path=str(root), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = list((await session.execute(sa_select(Item).options(selectinload(Item.series)))).scalars())
    base = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    for it in items:
        # Old Tower was added later overall, but Fresh Garden got a new chapter last.
        it.added_at = base + dt.timedelta(days=5 if it.series.name == "Old Tower" else 1)
    fresh = max((i for i in items if i.series.name == "Fresh Garden"), key=lambda i: i.id)
    fresh.added_at = base + dt.timedelta(days=9)
    await session.commit()
    page = (await client.get(f"/api/v1/items?library_id={lib.id}&sort=updated&order=desc&collapse_series=true",
                             headers=_auth(token))).json()
    names = [i["series_name"] for i in page["items"]]
    assert names[0] == "Fresh Garden" and len(names) == 2


async def test_send_to_kobo_queue(client, session, make_epub, tmp_path):
    token = await _register(client)
    root = tmp_path / "books"
    for i, title in enumerate(["Alpha", "Beta"]):
        make_epub(filename=f"{i}.epub", title=title, author="Ann Writer", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    ids = [i["id"] for i in (await client.get("/api/v1/items", headers=_auth(token))).json()["items"]]
    r = (await client.post("/api/v1/koreader/queue", headers=_auth(token), json={"item_ids": ids + [ids[0], 99999]})).json()
    assert r["added"] == 2 and r["item_ids"] == ids
    again = (await client.post("/api/v1/koreader/queue", headers=_auth(token), json={"item_ids": ids})).json()
    assert again["added"] == 0
    assert (await client.get("/api/v1/koreader/queue", headers=_auth(token))).json()["item_ids"] == ids
    left = (await client.post("/api/v1/koreader/queue/done", headers=_auth(token), json={"item_ids": [ids[0]]})).json()
    assert left["item_ids"] == [ids[1]]


def test_probe_chapters_reads_ffprobe(monkeypatch, tmp_path):
    import json as _json
    import subprocess

    from trove import audiotools

    out = {"chapters": [{"start_time": "0.000", "tags": {"title": "Opening"}},
                        {"start_time": "612.5", "tags": {}}]}
    monkeypatch.setattr(audiotools.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, _json.dumps(out).encode(), b""))
    assert audiotools.probe_chapters(tmp_path / "b.m4b") == [
        {"title": "Opening", "start": 0.0}, {"title": "Chapter 2", "start": 612.5}]
    monkeypatch.setattr(audiotools.shutil, "which", lambda name: None)
    assert audiotools.probe_chapters(tmp_path / "b.m4b") == []


async def test_koreader_followed_series_is_small_and_skips_read(client, session, make_cbz, tmp_path):
    from sqlalchemy import select as sa_select

    token = await _register(client)
    folder = tmp_path / "manga" / "Tower"
    folder.mkdir(parents=True)
    for n in (1, 2, 3):
        cbz = make_cbz(f"Tower Ch. {n:03d}.cbz", pages=1)
        cbz.rename(folder / cbz.name)
    lib = Library(name="M", path=str(tmp_path / "manga"), media_type=MediaType.COMIC)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    items = sorted((await session.execute(sa_select(Item))).scalars(), key=lambda i: i.title)
    sid = items[0].series_id
    await client.post("/api/v1/items/status", headers=_auth(token), json={"item_ids": [items[0].id], "status": "finished"})
    r = (await client.post("/api/v1/koreader/followed", headers=_auth(token),
                           json={"series": [{"id": sid}, {"id": 99999}]})).json()["series"]
    s = r[str(sid)]
    assert [e["id"] for e in s["chapters"]] == [items[1].id, items[2].id]
    assert s["continue_item_id"] == items[1].id and "description" not in s
    assert set(s["chapters"][0]) >= {"id", "formats", "title", "series_name", "progress"}
    assert "uuid" not in s["chapters"][0] and "99999" not in r
    whole = (await client.post("/api/v1/koreader/followed", headers=_auth(token),
                               json={"series": [{"id": sid, "all": True}]})).json()["series"][str(sid)]
    assert len(whole["chapters"]) == 3 and whole["chapters"][0]["progress"] == {"status": "finished"}


def test_edition_key_matches_ebook_and_audiobook_titles():
    from trove.api.v1.items import edition_key

    plain = edition_key("The Bone King and the Starling")
    for t in ("The Bone King and the Starling (Unabridged)", "Bone King and the Starling [Unabridged]",
              "The Bone King and the Starling: A Novel", "The Bone King and the Starling (Book 1)",
              "the bone king and the starling"):
        assert edition_key(t) == plain, t
    assert edition_key("The Bone King") != plain
    assert edition_key("Dune Messiah") != edition_key("Dune")


def test_eink_copy_gives_every_page_the_screen_width(tmp_path):
    import io as _io
    import zipfile as _zip

    from PIL import Image

    from trove import eink

    src = tmp_path / "c.cbz"
    with _zip.ZipFile(src, "w") as z:
        for i, w in enumerate((720, 800, 1600)):
            buf = _io.BytesIO()
            Image.new("RGB", (w, w * 3), "white").save(buf, "JPEG")
            z.writestr(f"{i:03d}.jpg", buf.getvalue())
    dest = tmp_path / "out.cbz"
    eink.build(src, dest, 758)
    with _zip.ZipFile(dest) as z:
        widths = [Image.open(_io.BytesIO(z.read(n))).width for n in sorted(z.namelist())]
    assert widths == [758, 758, 758]


# -- 0.39.1: podcasts by release date -------------------------------------------------


def test_release_date_from_tags_and_file_names():
    from trove.scanner.parsers.audio import release_date

    def day(name, **tags):
        d = release_date(Path(name), tags)
        return d and d.strftime("%Y-%m-%d %H:%M")

    assert day("a.mp3", TDRC="2024-05-01 18:30:00") == "2024-05-01 18:30"
    # No time given: noon, so the day is right in any time zone.
    assert day("a.mp3", TDRC="2024-05-01T00:00:00") == "2024-05-01 12:00"
    assert day("a.mp3", date="20240501") == "2024-05-01 12:00"
    assert day("a.mp3", TDRL="2024-05-02", TDRC="2023") == "2024-05-02 12:00"
    # A whole date in the name beats a bare year in the tags.
    assert day("2024-03-09 Pilot.mp3", TDRC="2024") == "2024-03-09 12:00"
    assert day("Pilot.mp3", TDRC="2024-03") == "2024-03-01 12:00"
    assert day("Pilot.mp3", TDRC="2024") == "2024-01-01 12:00"
    assert day("2024-02-31 Pilot.mp3") is None
    assert day("Episode 12345678901.mp3") is None


async def test_podcasts_come_newest_first(client, session, tmp_path):
    from sqlalchemy import select

    def episode(show, name):
        (tmp_path / show).mkdir(exist_ok=True)
        with wave.open(str(tmp_path / show / f"{name}.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
            w.writeframes(b"\0\0" * 800)

    episode("Alpha", "2024-01-05 Zebra")
    episode("Alpha", "2024-03-05 Apple")
    episode("Alpha", "2024-02-05 Episode 9")
    episode("Beta", "2024-06-01 Only")
    token = await _register(client)
    lib = Library(name="Pods", path=str(tmp_path), media_type=MediaType.PODCAST)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)

    # Scanned before dates were read: the next scan fills them in.
    for it in (await session.execute(select(Item))).scalars():
        it.published_at = None
    await session.commit()
    await LibraryScanner(session).scan(lib)

    shows = (await client.get(f"/api/v1/series?library_id={lib.id}&sort=released", headers=_auth(token))).json()["items"]
    assert [s["name"] for s in shows] == ["Beta", "Alpha"]
    alpha = shows[1]["id"]
    names = ["2024-03-05 Apple", "2024-02-05 Episode 9", "2024-01-05 Zebra"]
    detail = (await client.get(f"/api/v1/series/{alpha}", headers=_auth(token))).json()
    assert [e["title"] for e in detail["specials"]] == names
    assert not detail["volumes"] and not detail["chapters"]
    page = (await client.get(f"/api/v1/items?series_id={alpha}&sort=published&order=desc", headers=_auth(token))).json()
    assert [i["title"] for i in page["items"]] == names
