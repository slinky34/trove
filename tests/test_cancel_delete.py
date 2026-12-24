"""Canceling a request really stops it, and admins can delete a book with its file."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from tests.test_personal_libraries import app, people  # noqa: F401 - fixtures
from trove.models import Item, Library, MediaRequest, MediaType, SourceFollow, User
from trove.services import dispatch
from trove.sources import books, direct, settings

MD5 = "a" * 32


@pytest.fixture
def cfg(monkeypatch, tmp_path):
    values = {"book_folder": str(tmp_path / "books"), "libgen_mirrors": "https://mirror.test"}

    async def load(session):
        return values

    monkeypatch.setattr(settings, "load", load)
    return values


class Slow(httpx.AsyncByteStream):
    """A book that stops halfway until it's told to go on."""

    def __init__(self):
        self.halfway, self.go_on = asyncio.Event(), asyncio.Event()

    async def __aiter__(self):
        yield b"PK" + b"x" * (1 << 16)
        self.halfway.set()
        await self.go_on.wait()
        yield b"y" * (1 << 16)


@pytest.fixture
def mirror(monkeypatch):
    body = Slow()

    async def url(cfg, md5):
        return "https://mirror.test/get.php"

    real = httpx.AsyncClient
    monkeypatch.setattr(direct, "_libgen_url", url)
    monkeypatch.setattr(direct, "_client", lambda *_: real(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=body))))
    return body


async def _request(session, status="approved", **kw):
    user = await session.scalar(select(User).limit(1))
    if user is None:
        user = User(username="u", password_hash="x", is_admin=True)
        session.add(user)
        await session.flush()
    kw = {"kind": "book", "title": "Sweet", "creator": "A King",
          "payload": f'{{"source": "libgen", "md5": "{MD5}", "format": "epub"}}'} | kw
    req = MediaRequest(user_id=user.id, status=status, **kw)
    session.add(req)
    await session.commit()
    return req.id


async def _run(request_id):
    from trove.api.v1.requests import _fulfil_in_background

    return asyncio.create_task(_fulfil_in_background(request_id))


async def _status(session, request_id):
    return (await session.execute(select(MediaRequest.status, MediaRequest.note)
                                  .where(MediaRequest.id == request_id))).one_or_none()


def _files(tmp_path):
    return [p for p in (tmp_path / "books").rglob("*")]


@pytest.mark.parametrize("how", ["cancel", "delete", "decline"])
async def test_stopping_halfway_leaves_nothing(app, people, session, cfg, mirror, tmp_path, how):  # noqa: F811
    boss = people[0]
    rid = await _request(session)
    task = await _run(rid)
    await asyncio.wait_for(mirror.halfway.wait(), 5)
    assert [p.name for p in _files(tmp_path) if p.is_file()] == ["Sweet.epub.part"]
    acts = (await boss.get("/activity"))["items"]
    assert [a["cancel"] for a in acts if a["kind"] == "request"] == [f"/requests/{rid}/cancel"]
    if how == "delete":
        await boss("DELETE", f"/requests/{rid}")
    else:
        await boss("POST", f"/requests/{rid}/{how}")
        r = await boss("POST", f"/requests/{rid}/approve", ok=False)
        assert r.status_code == 409  # the first try hasn't stopped yet
    mirror.go_on.set()
    await asyncio.wait_for(task, 5)
    assert _files(tmp_path) == []
    assert not books.is_busy(rid)
    row = await _status(session, rid)
    assert row is None if how == "delete" else row[0] == {"cancel": "canceled", "decline": "declined"}[how]


async def test_too_late_says_so(app, people, session, cfg, mirror, tmp_path):  # noqa: F811
    rid = await _request(session)
    mirror.go_on.set()
    await asyncio.wait_for(await _run(rid), 5)
    r = (await people[0]("POST", f"/requests/{rid}/cancel")).json()
    assert r["status"] == "available" and "finished" in r["note"]
    assert (tmp_path / "books" / "A King" / "Sweet.epub").is_file()
    assert (await people[0]("POST", f"/requests/{rid}/cancel", ok=False)).status_code == 409


async def test_only_your_own(app, people, session, cfg):  # noqa: F811
    boss, ana, ben = people
    ana_id = await session.scalar(select(User.id).where(User.username == "ana"))
    rid = await _request(session)
    mine = await _request(session, title="Hers")
    (await session.get(MediaRequest, mine)).user_id = ana_id
    await session.commit()
    assert (await ana("POST", f"/requests/{rid}/cancel", ok=False)).status_code == 404
    assert (await ben("POST", f"/requests/{mine}/cancel", ok=False)).status_code == 404
    assert (await ana("POST", f"/requests/{mine}/cancel")).json()["status"] == "canceled"


class FakeQbit:
    def __init__(self, done: Path):
        self.removed, self.done, self.asked = [], done, asyncio.Event()
        self.answer = asyncio.Event()
        self.answer.set()

    def __call__(self, cfg):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def add(self, payload, tag):
        self.asked.set()
        await self.answer.wait()

    async def by_tag(self, tag):
        self.asked.set()
        await self.answer.wait()
        return [{"hash": "h", "progress": 1.0, "content_path": str(self.done)}]

    async def remove(self, tag):
        self.removed.append(tag)


@pytest.fixture
def qbit(monkeypatch, cfg, tmp_path):
    done = tmp_path / "done.epub"
    done.write_bytes(b"PK")
    fake = FakeQbit(done)
    cfg["qbittorrent_url"] = "http://qbit.test"
    cfg["prowlarr_url"] = "http://prowlarr.test"
    monkeypatch.setattr(books, "_Qbit", fake)
    return fake


@pytest.mark.parametrize("how", ["cancel", "delete"])
async def test_canceled_torrent_leaves_the_client(app, people, session, qbit, tmp_path, how):  # noqa: F811
    rid = await _request(session, "processing", service="qbittorrent", external_ref="trove-7")
    # Canceled while the poller is asking qBittorrent, which then says it has finished.
    qbit.answer.clear()
    poll = asyncio.create_task(books.poll_clients())
    await asyncio.wait_for(qbit.asked.wait(), 5)
    await (people[0]("POST", f"/requests/{rid}/cancel") if how == "cancel" else people[0]("DELETE", f"/requests/{rid}"))
    qbit.answer.set()
    await asyncio.wait_for(poll, 5)
    assert qbit.removed == ["trove-7"]
    assert _files(tmp_path) == []
    row = await _status(session, rid)
    assert row is None if how == "delete" else row == ("canceled", "Canceled")


@pytest.mark.parametrize("how", ["cancel", "delete"])
async def test_canceled_while_the_client_takes_it(app, people, session, qbit, how):  # noqa: F811
    rid = await _request(session, payload='{"source": "prowlarr", "protocol": "torrent", "magnet": "magnet:?x"}')
    qbit.answer.clear()
    task = await _run(rid)
    await asyncio.wait_for(qbit.asked.wait(), 5)
    await (people[0]("POST", f"/requests/{rid}/cancel") if how == "cancel" else people[0]("DELETE", f"/requests/{rid}"))
    qbit.answer.set()
    await asyncio.wait_for(task, 5)
    assert qbit.removed == [f"trove-{rid}"]


async def test_a_torrent_nobody_canceled_still_arrives(session, qbit, tmp_path):
    rid = await _request(session, "processing", service="qbittorrent", external_ref="trove-7")
    await books.poll_clients()
    assert (tmp_path / "books" / "A King" / "Sweet.epub").is_file()
    assert "Imported 1" in (await _status(session, rid))[1] and qbit.removed == []


async def test_sabnzbd_is_told_to_drop_it(monkeypatch):
    asked = []

    async def sab(cfg, params):
        asked.append(params)
        return {}

    monkeypatch.setattr(books, "_sab", sab)
    await books.remove_from_client({"sabnzbd_url": "http://sab.test"}, "sabnzbd", "nzo1")
    assert [(a["mode"], a["name"], a["value"]) for a in asked] == [("queue", "delete", "nzo1"), ("history", "delete", "nzo1")]


async def test_manga_stops_being_followed_unless_it_was_before(session, cfg, tmp_path):
    import datetime as dt

    lib = Library(name="M", path=str(tmp_path), media_type=MediaType.COMIC)
    session.add(lib)
    await session.flush()
    rid = await _request(session, "processing", kind="manga", service="mangadex")
    for sid, days in (("new", 0), ("old", -9)):
        session.add(SourceFollow(library_id=lib.id, source="mangadex", source_id=sid, title=sid, folder=str(tmp_path),
                                 request_id=rid, created_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=days, seconds=5)))
    await session.commit()
    await dispatch.cancel(session, await session.get(MediaRequest, rid))
    assert list(await session.scalars(select(SourceFollow.source_id))) == ["old"]


async def test_admin_deletes_a_book_and_sees_where_it_is(app, people, session, make_epub, tmp_path):  # noqa: F811
    from trove.scanner.service import LibraryScanner

    boss, ana, _ = people
    root = tmp_path / "lib"
    one = make_epub("one.epub", title="One", directory=root / "Ada")
    two = make_epub("two.epub", title="Two", isbn=None, directory=root / "Ada")
    lib = Library(name="Books", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    ids = {t: i for i, t in (await session.execute(select(Item.id, Item.title))).all()}

    seen = await boss.get(f"/items/{ids['One']}")
    assert seen["can_delete"] and seen["files"][0]["location"] == str(one)
    hers = await ana.get(f"/items/{ids['One']}")
    assert not hers["can_delete"] and hers["files"][0]["location"] is None and str(root) not in str(hers)
    assert (await ana("DELETE", f"/items/{ids['One']}", ok=False)).status_code == 403
    assert one.exists()

    await boss("DELETE", f"/items/{ids['One']}")
    assert not one.exists() and two.exists()
    assert (await boss("GET", f"/items/{ids['One']}", ok=False)).status_code == 404

    # A read-only library: say so, and keep the book listed.
    two.parent.chmod(0o555)
    try:
        r = await boss("DELETE", f"/items/{ids['Two']}", ok=False)
        assert r.status_code == 409 and "read-only" in r.json()["detail"]
    finally:
        two.parent.chmod(0o755)
    assert two.exists() and (await boss.get(f"/items/{ids['Two']}"))["title"] == "Two"
    await boss("DELETE", f"/items/{ids['Two']}")
    assert root.is_dir() and list(root.iterdir()) == []


async def test_admin_cannot_delete_from_a_private_library(app, people, session, make_epub):  # noqa: F811
    from tests.test_personal_libraries import _make, _upload

    boss, ana, _ = people
    mine = await _make(ana)
    await _upload(ana, mine, "b.epub", make_epub("b.epub").read_bytes())
    item = (await ana.get(f"/items?library_id={mine}"))["items"][0]["id"]
    assert (await boss("DELETE", f"/items/{item}", ok=False)).status_code == 404
    assert (await ana.get(f"/items/{item}"))["files"][0]["location"]
