"""Music left Trove after 0.41. What a server had stays in its database, out of sight."""

from sqlalchemy import select, text

from tests.test_media_hub import _auth, _register
from trove.api.access import INCLUDE_RETIRED
from trove.models import Library, MediaRequest, MediaType, User


async def test_old_music_is_kept_but_never_shown_or_scanned(client, session, tmp_path, monkeypatch):
    import trove.api.v1.libraries as libs

    token = await _register(client)
    boss = await session.scalar(select(User))
    folder = tmp_path / "music"
    folder.mkdir()
    old = Library(name="Songs", path=str(folder.resolve()), media_type=MediaType.MUSIC)
    books = Library(name="Books", path=str(tmp_path), media_type=MediaType.BOOK)
    session.add_all([old, books, MediaRequest(user_id=boss.id, kind="music", title="Blue", status="pending")])
    await session.commit()
    old_id, books_id = old.id, books.id
    session.expunge_all()

    # The website, and an app from before that asks for music by name.
    for path in ("/api/v1/libraries", "/api/v1/libraries?music=true"):
        assert [x["name"] for x in (await client.get(path, headers=_auth(token))).json()] == ["Books"]
    assert (await client.get("/api/v1/requests", headers=_auth(token))).json() == []
    assert (await client.get("/api/v1/dashboard/stats", headers=_auth(token))).json()["requests"] == {}
    assert (await client.get("/api/v1/music/home", headers=_auth(token))).status_code == 404
    ask = {"kind": "music", "title": "Hejira"}
    assert (await client.post("/api/v1/requests", headers=_auth(token), json=ask)).status_code == 422

    scanned = []

    async def fake_scan(library_id, *a, **k):
        scanned.append(library_id)

    monkeypatch.setattr(libs, "run_scan", fake_scan)
    await libs.scan_all_enabled()
    assert scanned == [books_id]

    # A new one can't be made, and its folder is still taken.
    new = {"name": "More", "path": str(folder), "media_type": "music"}
    assert (await client.post("/api/v1/libraries", headers=_auth(token), json=new)).status_code == 400
    new["media_type"] = "book"
    assert (await client.post("/api/v1/libraries", headers=_auth(token), json=new)).status_code == 409

    assert await session.scalar(select(Library.name).where(Library.id == old_id), execution_options=INCLUDE_RETIRED) == "Songs"
    assert await session.scalar(text("SELECT count(*) FROM media_requests WHERE kind = 'music'")) == 1
