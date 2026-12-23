"""Personal libraries: private to their owner, admins included, until shared."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import httpx
import pytest_asyncio
from sqlalchemy import select

from trove.models import Item, Library, MediaFile, MediaType, Series, User

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000" "1f15c4890000000a49444154789c6300010000050001"
                    "0d0a2db40000000049454e44ae426082")


@pytest_asyncio.fixture
async def app(session, settings, tmp_path, monkeypatch):
    """The real thing: every request opens its own database session, as in production."""
    from fastapi import FastAPI

    from trove.api.router import api_router
    from trove.kobo.router import router as kobo_router
    from trove.kosync.router import router as kosync_router
    from trove.opds.router import router as opds_router

    settings.user_libraries_path = str(tmp_path / "people")

    async def no_lookups(*_a, **_k):
        return None

    monkeypatch.setattr("trove.api.v1.metadata.enrich_in_background", no_lookups)
    app = FastAPI()
    for r in (api_router, kosync_router, opds_router, kobo_router):
        app.include_router(r)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


class Person:
    def __init__(self, client, name, token):
        self.c, self.name, self.h = client, name, {"Authorization": f"Bearer {token}"}

    async def __call__(self, method, path, ok=True, **kw):
        r = await self.c.request(method, "/api/v1" + path, headers={**self.h, **kw.pop("headers", {})}, **kw)
        if ok:
            assert r.status_code < 300, (method, path, r.status_code, r.text[:500])
        return r

    async def get(self, path):
        return (await self("GET", path)).json()


@pytest_asyncio.fixture
async def people(app):
    r = await app.post("/api/v1/auth/register", json={"username": "boss", "password": "password-one"})
    boss = Person(app, "boss", r.json()["access_token"])
    out = [boss]
    for name in ("ana", "ben"):
        out.append(await _join(app, boss, name))
    return out


async def _join(app, boss, name):
    """Someone the admin adds, who then picks "password-one" themselves."""
    await boss("POST", "/users", json={"username": name, "password": "given-by-boss"})
    r = await app.post("/api/v1/auth/login", json={"username": name, "password": "given-by-boss"})
    r = await app.put("/api/v1/me/password", json={"new_password": "password-one"},
                      headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    return Person(app, name, r.json()["access_token"])


async def _upload(who, library_id, name, data, group=None):
    h = {"X-Filename": quote(name)} | ({"X-Group": quote(group)} if group else {})
    return await who("POST", f"/my/libraries/{library_id}/upload", ok=False, headers=h, content=data)


async def _make(who, name="Mine", kind="book", **kw):
    return (await who("POST", "/my/libraries", json={"name": name, "media_type": kind, **kw})).json()["id"]


def _cbz(path: Path, series="Quiet Harbour", number=1) -> bytes:
    with zipfile.ZipFile(path, "w") as z:
        for n in range(3):
            z.writestr(f"{n}.png", PNG)
        z.writestr("ComicInfo.xml", f"<ComicInfo><Series>{series}</Series><Number>{number}</Number>"
                                    "<Writer>Secret Writer</Writer><Genre>SecretGenre</Genre></ComicInfo>")
    return path.read_bytes()


async def test_private_from_everyone_until_shared(app, people, session, make_epub, tmp_path):
    boss, ana, ben = people
    epub = make_epub(filename="s.epub", title="Zebra Diary", author="Hidden Author").read_bytes()
    lib = await _make(ana)
    assert (await _upload(ana, lib, "s.epub", epub)).status_code == 201
    comics = await _make(ana, "Comics", "comic")
    assert (await _upload(ana, comics, "ch1.cbz", _cbz(tmp_path / "x.cbz"))).status_code == 201

    items = (await ana.get("/items?limit=50"))["items"]
    book = next(i for i in items if i["title"] == "Zebra Diary")
    comic = next(i for i in items if i["library_id"] == comics)
    series = comic["series_id"]
    assert (await ana.get(f"/items/{book['id']}"))["title"] == "Zebra Diary"
    row = await session.scalar(select(MediaFile).where(MediaFile.item_id == book["id"]))
    folder = Path(row.path)
    assert folder == tmp_path / "people" / "ana" / "Mine" / "Hidden Author" / "s.epub" and folder.is_file()

    secrets = ("Zebra", "Hidden Author", "Quiet Harbour", "Secret Writer", "SecretGenre", '"Mine"', "Analytical Press")
    listings = [
        "/items?limit=50", "/items?q=zebra", "/libraries", "/series", "/genres", "/facets", "/authors", "/activity",
        "/dashboard/continue", "/dashboard/recent-finished", "/dashboard/new-chapters", "/dashboard/stats", "/stats",
        "/stats/history", "/want-to-read", "/sessions/recent", "/my/libraries", "/koreader/overview",
        f"/series/{series}/links", f"/libraries/{lib}/scans", f"/items?library_id={lib}", f"/facets?library_id={lib}",
        f"/series?library_id={comics}", "/series/genres",
    ]
    one_thing = [
        f"/items/{book['id']}", f"/items/{book['id']}/cover", f"/items/{book['id']}/file", f"/items/{book['id']}/similar",
        f"/items/{book['id']}/review", f"/items/{book['id']}/convert", f"/items/{book['id']}/tracking",
        f"/items/{book['id']}/matches", f"/items/{comic['id']}/cover", f"/series/{series}", f"/series/{series}/cover",
        f"/series/{series}/matches", f"/series/{series}/zip", f"/series/{series}/tracking",
    ]
    boss_only = ["/duplicates", "/library-health", "/bookdrop", f"/libraries/{lib}/metadata-sources"]
    for who in (boss, ben):
        for path in listings + (boss_only if who is boss else []):
            r = await who("GET", path, ok=False)
            assert r.status_code in (200, 404), (path, r.status_code, r.text[:300])
            assert not [s for s in secrets if s in r.text], (who.name, path, r.text[:600])
        for path in one_thing:
            assert (await who("GET", path, ok=False)).status_code == 404, (who.name, path)
        for method, path, body in [
            ("PATCH", f"/items/{book['id']}", {"title": "x"}), ("PUT", f"/progress/{book['id']}", {"percent": 5}),
            ("PATCH", f"/my/libraries/{lib}", {"shared": True}), ("DELETE", f"/my/libraries/{lib}", None),
            ("DELETE", f"/my/items/{book['id']}", None), ("POST", f"/my/libraries/{lib}/scan", None),
            ("PATCH", f"/series/{series}", {"name": "x"}),
        ]:
            r = await who(method, path, ok=False, json=body)
            assert r.status_code in (403, 404), (who.name, method, path, r.status_code, r.text[:200])
        assert (await _upload(who, lib, "n.epub", epub)).status_code == 404
        auth = (who.name, "password-one")
        for path in ("/opds", "/opds/recent", "/opds/series", "/opds/search?q=zebra", f"/opds/library/{lib}",
                     f"/opds/series/{series}"):
            r = await app.get(path, auth=auth)
            assert not [s for s in secrets if s in r.text], (who.name, path)
        assert (await app.get(f"/opds/download/{book['id']}/epub", auth=auth)).status_code == 404
        assert (await who("POST", "/items/status", json={"item_ids": [book["id"]], "status": "finished"})).json() == {
            "updated": 0}
    assert (await boss("PATCH", f"/libraries/{lib}", ok=False, json={"name": "x"})).status_code == 404
    assert (await boss("DELETE", f"/libraries/{lib}", ok=False)).status_code == 404
    # What an admin does see: that it exists, whose it is, how big. Not where or what.
    listed = await boss.get("/personal-libraries")
    assert {(x["name"], x["owner"], x["item_count"]) for x in listed} == {("Mine", "ana", 1), ("Comics", "ana", 1)}
    assert (await ben("GET", "/personal-libraries", ok=False)).status_code == 403

    await ana("PATCH", f"/my/libraries/{lib}", json={"shared": True})
    for who in (boss, ben):
        assert [i["title"] for i in (await who.get("/items?limit=50"))["items"]] == ["Zebra Diary"]
        got = next(x for x in await who.get("/libraries") if x["id"] == lib)
        assert (got["owner"], got["mine"], got["shared"], got["path"]) == ("ana", False, True, "")
        assert "Zebra" in (await app.get("/opds/recent", auth=(who.name, "password-one"))).text
        assert (await who("DELETE", f"/my/items/{book['id']}", ok=False)).status_code == 404
    assert (await ben("PATCH", f"/items/{book['id']}", ok=False, json={"title": "x"})).status_code == 403
    await ben("PUT", f"/progress/{book['id']}", json={"percent": 40, "status": "reading"})
    assert "Zebra" in (await ben("GET", "/dashboard/continue")).text

    await ana("PATCH", f"/my/libraries/{lib}", json={"shared": False})
    assert "Zebra" not in (await ben("GET", "/dashboard/continue")).text
    assert (await ben("GET", f"/items/{book['id']}", ok=False)).status_code == 404


async def test_every_get_endpoint_keeps_private_things_private(app, people, make_epub, tmp_path):
    """Ask everything that can be asked without knowing a path in advance, so an
    endpoint added later is covered too."""
    boss, ana, ben = people
    lib = await _make(ana, "Attic Shelf")
    await _upload(ana, lib, "s.epub", make_epub(filename="s.epub", title="Zebra Diary", author="Hidden Author").read_bytes())
    comics = await _make(ana, "Attic Comics", "comic")
    await _upload(ana, comics, "ch1.cbz", _cbz(tmp_path / "x.cbz"))
    items = (await ana.get("/items?limit=50"))["items"]
    comic = next(i for i in items if i["library_id"] == comics)
    book = next(i for i in items if i["library_id"] == lib)
    skip = re.compile(r"extensions|oidc|/drive|browse/paths|plugin|/search|backup|discover|/requests/services")
    asked = 0
    for template, methods in app._transport.app.openapi()["paths"].items():
        if "get" not in methods or not template.startswith("/api/v1") or skip.search(template):
            continue
        for item in (book, comic):
            path = template.removeprefix("/api/v1")
            for key, value in {"item_id": item["id"], "library_id": item["library_id"], "series_id": comic["series_id"],
                               "author_id": 1, "year": 2026, "sequence": 0}.items():
                path = path.replace("{" + key + "}", str(value))
            if "{" in path:
                continue
            for who in (boss, ben):
                try:
                    r = await who("GET", path, ok=False)
                except Exception as exc:  # noqa: BLE001 - e.g. it needs the network, which isn't a leak
                    print("couldn't ask", path, repr(exc)[:80])
                    continue
                asked += 1
                if path == "/personal-libraries" or path == "/authors/1":
                    continue
                for secret in ("Zebra", "Quiet Harbour", "Attic", "Hidden Author", "Secret Writer"):
                    assert secret not in r.text, (who.name, path, r.text[:400])
    assert asked > 150, asked


async def test_owner_can_edit_and_delete_their_own(app, people, session, make_epub, tmp_path):
    _, ana, _ = people
    lib = await _make(ana)
    data = make_epub(filename="s.epub", title="Old", author="A B").read_bytes()
    other = make_epub(filename="o.epub", title="Other", author="A B").read_bytes()
    for name, body in (("one.epub", data), ("one.epub", other), ("two.epub", data)):
        assert (await _upload(ana, lib, name, body)).status_code == 201
    # The very same file again, as when a folder is sent twice, isn't kept twice.
    assert (await _upload(ana, lib, "one.epub", data)).json()["name"] == "one.epub"
    base = tmp_path / "people" / "ana" / "Mine"
    assert sorted(p.name for p in base.rglob("*.epub")) == ["one (2).epub", "one.epub", "two.epub"]
    items = (await ana.get("/items?limit=50"))["items"]
    assert len(items) == 3
    assert (await ana("PATCH", f"/items/{items[0]['id']}", json={"title": "New"})).json()["title"] == "New"
    for i in items:
        await ana("DELETE", f"/my/items/{i['id']}")
    assert (await ana.get("/items"))["items"] == []
    assert list(base.iterdir()) == []  # the author's folder went with the last book
    out = await ana.get("/my/libraries")
    assert out["libraries"][0]["item_count"] == 0 and out["used_bytes"] == 0
    await _upload(ana, lib, "one.epub", data)
    await ana("DELETE", f"/my/libraries/{lib}")
    assert not base.exists() and (tmp_path / "people" / "ana").is_dir()
    assert (await session.scalars(select(Item))).all() == []


async def test_uploads_are_checked_and_filed(app, people, make_epub, tmp_path, settings, session):
    boss, ana, _ = people
    audio = await _make(ana, "Listen", "audiobook")
    epub = make_epub(filename="s.epub").read_bytes()
    r = await _upload(ana, audio, "s.epub", epub)
    assert r.status_code == 400 and "holds audiobooks" in r.json()["detail"]
    assert (await _upload(ana, audio, "", b"x")).status_code == 400
    assert (await _upload(ana, audio, "e.mp3", b"")).status_code == 400
    base = tmp_path / "people" / "ana" / "Listen"
    for n in (1, 2):
        assert (await _upload(ana, audio, f"{n}.mp3", b"not really audio", group="Earthsea")).status_code == 201
    assert sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()) == [
        "Earthsea/1.mp3", "Earthsea/2.mp3"]
    # Nobody gets out of their folder by what they call a file or a group.
    assert (await _upload(ana, audio, "../../../evil.mp3", b"x", group="../../..")).status_code == 201
    assert not [p for p in tmp_path.rglob("*evil*") if base not in p.parents]
    assert not [p for p in base.iterdir() if p.name.startswith(".")]
    comics = await _make(ana, "Comics", "comic")
    for n in (1, 2):
        await _upload(ana, comics, f"Chapter {n}.zip", _cbz(tmp_path / "z.zip", number=n), group="Quiet Harbour")
    series = (await ana.get("/series"))["items"]
    assert [s["name"] for s in series] == ["Quiet Harbour"]
    sid = series[0]["id"]
    assert (await ana.get(f"/series/{sid}"))["mine"]
    assert (await boss("DELETE", f"/my/series/{sid}", ok=False)).status_code == 404
    await ana("PATCH", f"/series/{sid}", json={"description": "Mine to edit"})
    await ana("DELETE", f"/my/series/{sid}")
    assert (await ana.get("/series"))["items"] == [] and list((tmp_path / "people" / "ana" / "Comics").iterdir()) == []

    from trove.sources import settings as source_settings

    await source_settings.save(session, {"own_library_limit_gb": 0.0000001})
    await session.commit()
    assert (await _upload(ana, audio, "3.mp3", b"x" * 500)).status_code == 413
    ana_id = (await session.scalar(select(User.id).where(User.username == "ana")))
    assert (await ana.get("/auth/me"))["own_libraries"] is True
    await boss("PATCH", f"/users/{ana_id}", json={"permissions": {"own_libraries": False}})
    assert (await ana.get("/auth/me"))["own_libraries"] is False and (await boss.get("/auth/me"))["own_libraries"] is True
    assert (await ana("POST", "/my/libraries", ok=False, json={"name": "x", "media_type": "book"})).status_code == 403
    assert (await _upload(ana, audio, "3.mp3", b"x")).status_code == 403
    assert (await ana("POST", "/my/libraries", ok=False, json={"name": "x", "media_type": "podcast"})).status_code == 403


async def test_accounts_limited_to_some_libraries(app, people, session, make_epub, tmp_path):
    boss, ana, ben = people
    kids = tmp_path / "kids"
    kids.mkdir()
    await boss("POST", "/libraries", json={"name": "Kids", "path": str(kids), "media_type": "book"})
    kid_id = next(x["id"] for x in await boss.get("/libraries") if x["name"] == "Kids")
    ben_id = await session.scalar(select(User.id).where(User.username == "ben"))
    await boss("PATCH", f"/users/{ben_id}", json={"library_ids": [kid_id]})
    theirs = await _make(ana, "Grown-up", shared=True)
    mine = await _make(ben, "Ben's")
    assert {x["id"] for x in await ben.get("/libraries")} == {kid_id, mine}
    assert {x["id"] for x in await boss.get("/libraries")} == {kid_id, theirs}
    r = await boss("POST", "/libraries", ok=False, json={
        "name": "Peek", "path": str(tmp_path / "people" / "ana"), "media_type": "book"})
    assert r.status_code == 400
    key = (await ben("POST", "/me/api-keys", json={"name": "k", "library_ids": [kid_id]})).json()["key"]
    r = await app.get("/api/v1/libraries", headers={"X-Api-Key": key})
    assert [x["id"] for x in r.json()] == [kid_id]
    assert (await app.delete(f"/api/v1/my/libraries/{mine}", headers={"X-Api-Key": key})).status_code == 404


async def test_a_server_library_above_never_picks_up_private_files(people, settings, make_epub, tmp_path):
    from trove.scanner.walker import walk

    _, ana, _ = people
    lib = await _make(ana)
    await _upload(ana, lib, "s.epub", make_epub(filename="s.epub").read_bytes())
    (tmp_path / "people" / "ana" / "Mine" / "x.m4b").write_bytes(b"x")
    (tmp_path / "people" / "ana" / "Mine" / "x.cbz").write_bytes(b"x")
    for kind in (MediaType.BOOK, MediaType.AUDIOBOOK, MediaType.COMIC):
        found = [str(c.primary) for c in walk(tmp_path, kind)]
        assert not [p for p in found if "/people/" in p]
    assert len(list(walk(tmp_path / "people" / "ana" / "Mine", MediaType.BOOK))) == 1


async def test_deleting_an_account_takes_its_libraries(app, people, session):
    boss, ana, _ = people
    await _make(ana)
    ana_id = await session.scalar(select(User.id).where(User.username == "ana"))
    await boss("DELETE", f"/users/{ana_id}")
    assert (await session.scalars(select(Library))).all() == []
    # The same name again starts empty, not in the old account's folder.
    await _make(await _join(app, boss, "ana"))
    assert (await session.scalar(select(Library.path))).endswith("/ana/Mine (2)")


async def test_requests_and_downloads_ignore_private_libraries(people, session):
    from trove.models import MediaRequest
    from trove.services.dispatch import in_library
    from trove.sources.settings import manga_library

    _, ana, _ = people
    comics = await _make(ana, "C", "comic")
    ids = dict((await session.execute(select(User.username, User.id))).all())
    s = Series(library_id=comics, name="Quiet Harbour", sort_name="Quiet Harbour")
    session.add(s)
    await session.flush()
    session.add(Item(library_id=comics, series_id=s.id, media_type=MediaType.COMIC, uuid="u1", title="1", sort_title="1"))
    await session.commit()
    ask = {who: MediaRequest(user_id=ids[who], kind="manga", title="Quiet Harbour") for who in ("ana", "ben")}
    assert await in_library(session, ask["ana"]) and not await in_library(session, ask["ben"])
    assert await manga_library(session, create=False) is None


# -- Google Drive ------------------------------------------------------------------------


class FakeGoogle:
    """The parts of Google that Trove talks to."""

    def __init__(self):
        self.files: dict[str, dict] = {}
        self.codes: dict[str, str] = {}
        self.revoked = False
        self.downloads: list[str] = []
        self.calls: list[httpx.Request] = []

    def add(self, fid, name, parent, data=None):
        f = {"id": fid, "name": name, "parent": parent}
        if data is None:
            f["mimeType"] = "application/vnd.google-apps.folder"
        else:
            f |= {"mimeType": "application/octet-stream", "data": data, "size": str(len(data)),
                  "md5Checksum": hashlib.md5(data).hexdigest()}
        self.files[fid] = f

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path == "/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            assert (form["client_id"], form["client_secret"]) == ("cid", "shh")
            if self.revoked:
                return httpx.Response(400, json={"error": "invalid_grant"})
            if form["grant_type"] == "authorization_code":
                want = self.codes.pop(form["code"])
                got = hashlib.sha256(form["code_verifier"].encode()).digest()
                import base64

                assert base64.urlsafe_b64encode(got).rstrip(b"=").decode() == want
                return httpx.Response(200, json={"access_token": "at", "refresh_token": "rt", "expires_in": 3600,
                                                 "scope": "https://www.googleapis.com/auth/drive.readonly"})
            assert form["refresh_token"] == "rt"
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        if path == "/revoke":
            return httpx.Response(200)
        assert request.headers["authorization"] == "Bearer at"
        if path.endswith("/about"):
            return httpx.Response(200, json={"user": {"emailAddress": "ana@example.com"}})
        if path.endswith("/files"):
            q = request.url.params["q"]
            parent = re.search(r"'((?:[^'\\]|\\.)*)' in parents", q).group(1)
            only = "mimeType = " in q
            rows = [{k: v for k, v in f.items() if k not in ("data", "parent")} for f in self.files.values()
                    if f["parent"] == parent and (not only or f["mimeType"].endswith("folder"))]
            # Two to a page, so paging is exercised.
            start = int(request.url.params.get("pageToken") or 0)
            more = {"nextPageToken": str(start + 2)} if start + 2 < len(rows) else {}
            return httpx.Response(200, json={"files": rows[start:start + 2], **more})
        f = self.files.get(path.rsplit("/", 1)[1])
        if f is None:
            return httpx.Response(404, json={"error": {"message": "File not found"}})
        if request.url.params.get("alt") == "media":
            self.downloads.append(f["name"])
            return httpx.Response(200, content=f["data"])
        return httpx.Response(200, json={k: v for k, v in f.items() if k not in ("data", "parent")})


@pytest_asyncio.fixture
async def google(session, settings, monkeypatch):
    from trove import drive
    from trove.sources import settings as source_settings

    fake = FakeGoogle()
    monkeypatch.setattr(drive, "transport", httpx.MockTransport(fake))
    settings.external_url = "https://trove.example.com"
    await source_settings.save(session, {"google_client_id": "cid", "google_client_secret": "shh"})
    await session.commit()
    drive._access.clear()
    yield fake
    drive._access.clear()


async def _consent(google, url, code="gcode"):
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert q["scope"].endswith("drive.readonly") and q["access_type"] == "offline"
    assert q["redirect_uri"] == "https://trove.example.com/api/v1/drive/callback"
    google.codes[code] = q["code_challenge"]
    return q["state"]


async def _connect(app, who, google):
    url = (await who("POST", "/drive/connect", json={})).json()["url"]
    cookie = app.cookies.get("trove_drive") or next(iter(app.cookies.jar)).value
    state = await _consent(google, url)
    r = await app.get(f"/api/v1/drive/callback?code=gcode&state={state}", cookies={"trove_drive": cookie})
    assert r.headers["location"] == "https://trove.example.com/#/my-libraries?connected=1"


async def test_drive_folder_is_copied_and_watched(app, people, google, make_epub, session, tmp_path):
    from trove import drive

    _, ana, ben = people
    await _connect(app, ana, google)
    st = await ana.get("/drive")
    assert st["connected"] and st["account"] == "ana@example.com" and "redirect_uri" not in st
    assert not (await ben.get("/drive"))["connected"]
    data = make_epub(filename="s.epub", title="From Drive", author="A B").read_bytes()
    google.add("F", "My books", "root")
    google.add("S", "Sub/folder", "F")
    google.add("a", "one.epub", "F", data)
    google.add("b", "../two.epub", "S", data + b" ")
    google.add("c", "song.mp3", "F", b"x")
    google.add("d", "three.epub", "F", data + b"  ")
    assert await ana.get("/drive/folders") == [{"id": "F", "name": "My books"}]
    lib = await _make(ana)
    out = (await ana("PUT", f"/my/libraries/{lib}/drive", json={"folder_id": "F"})).json()
    assert out["drive"]["folder_name"] == "My books" and out["drive"]["watch"]
    base = tmp_path / "people" / "ana" / "Mine"

    def there():
        return sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file())

    assert there() == ["Sub folder/two.epub", "one.epub", "three.epub"], there()
    assert len((await ana.get("/items?limit=50"))["items"]) == 3
    assert (await ana.get("/my/libraries"))["libraries"][0]["drive"]["last_error"] is None

    google.downloads.clear()
    await drive.sync_watched()
    assert google.downloads == []  # nothing new, nothing fetched

    item = next(i for i in (await ana.get("/items?limit=50"))["items"])
    gone = Path(await session.scalar(select(MediaFile.path).where(MediaFile.item_id == item["id"])))
    await ana("DELETE", f"/my/items/{item['id']}")
    google.add("e", "four.epub", "S", data + b"    ")  # added in Drive
    google.add("d", "three.epub", "F", data + b"      ")  # changed in Drive
    del google.files["b"]  # removed in Drive: the copy stays
    await drive.sync_watched()
    names = there()
    assert "Sub folder/four.epub" in names and gone.relative_to(base).as_posix() not in names and len(names) == 3
    assert not [p for p in base.iterdir() if p.name.startswith(".")]

    await ana("PATCH", f"/my/libraries/{lib}/drive", json={"watch": False})
    google.add("g", "five.epub", "F", data + b"5")
    await drive.sync_watched()
    assert "five.epub" not in there()
    await ana("POST", f"/my/libraries/{lib}/drive/sync")
    assert "five.epub" in there()

    for method, path, body in [("PUT", f"/my/libraries/{lib}/drive", {"folder_id": "F"}),
                               ("POST", f"/my/libraries/{lib}/drive/sync", None),
                               ("DELETE", f"/my/libraries/{lib}/drive", None)]:
        assert (await ben(method, path, ok=False, json=body)).status_code == 404

    google.revoked = True
    drive._access.clear()
    await ana("POST", f"/my/libraries/{lib}/drive/sync")
    st = await ana.get("/drive")
    assert not st["connected"] and "Connect it again" in st["error"]
    assert "Connect it again" in (await ana.get("/my/libraries"))["libraries"][0]["drive"]["last_error"]
    await ana("DELETE", "/drive")
    assert (await ana.get("/drive"))["account"] is None and google.calls[-1].url.path == "/revoke"
    assert (await ana.get("/my/libraries"))["libraries"][0]["item_count"] >= 3  # copies stay


async def test_a_damaged_download_is_not_kept(app, people, google, tmp_path):
    _, ana, _ = people
    await _connect(app, ana, google)
    google.add("F", "Books", "root")
    google.add("a", "one.epub", "F", b"whole")
    google.files["a"]["data"] = b"hal"
    lib = await _make(ana)
    await ana("PUT", f"/my/libraries/{lib}/drive", json={"folder_id": "F"})
    assert list((tmp_path / "people" / "ana" / "Mine").iterdir()) == []
    assert "one.epub" in (await ana.get("/my/libraries"))["libraries"][0]["drive"]["last_error"]
    google.files["a"]["data"] = b"whole"
    await ana("POST", f"/my/libraries/{lib}/drive/sync")
    assert (tmp_path / "people" / "ana" / "Mine" / "one.epub").read_bytes() == b"whole"


async def test_drive_connection_cannot_be_planted_on_someone_else(app, people, google):
    from trove.api.v1.drive import _hash

    _, ana, ben = people
    # Ben starts, and gets Ana to open the link: her browser lacks his cookie.
    url = (await ben("POST", "/drive/connect", json={})).json()["url"]
    app.cookies.clear()
    state = await _consent(google, url)
    r = await app.get(f"/api/v1/drive/callback?code=gcode&state={state}")
    assert "error=" in r.headers["location"] and not (await ben.get("/drive"))["connected"]
    # The same through the app: the code reaches Ana's phone, which can't use it.
    url = (await ben("POST", "/drive/connect", json={"challenge": _hash("bens-secret")})).json()["url"]
    state = await _consent(google, url)
    r = await app.get(f"/api/v1/drive/callback?code=gcode&state={state}")
    assert r.headers["location"].startswith("trove://drive?code=") and not (await ben.get("/drive"))["connected"]
    code = r.headers["location"].split("code=")[1]
    assert (await ana("POST", "/drive/finish", ok=False, json={"code": code, "verifier": "guess"})).status_code == 400
    # The honest way works, once.
    url = (await ben("POST", "/drive/connect", json={"challenge": _hash("bens-secret")})).json()["url"]
    state = await _consent(google, url)
    code = (await app.get(f"/api/v1/drive/callback?code=gcode&state={state}")).headers["location"].split("code=")[1]
    assert (await ben("POST", "/drive/finish", json={"code": code, "verifier": "bens-secret"})).json()["connected"]
    assert (await ben("POST", "/drive/finish", ok=False, json={"code": code, "verifier": "bens-secret"})).status_code == 400
    r = await app.get("/api/v1/drive/callback?code=x&state=made-up")
    assert "error=" in r.headers["location"]


async def test_drive_secrets_stay_put(app, people, google, session, settings):
    from sqlalchemy import text

    boss, ana, _ = people
    await _connect(app, ana, google)
    raw = (await session.execute(text("SELECT access_token FROM user_integrations"))).scalar_one()
    assert "rt" != raw and len(raw) > 40
    assert '"rt"' not in (await ana("GET", "/metadata/integrations")).text
    assert "shh" not in json.dumps(await boss.get("/sources/settings"))
    settings.external_url = "http://192.168.1.5:11881"
    assert "https" in (await boss.get("/drive"))["problem"]
    settings.external_url = "http://localhost:11881"
    assert (await boss.get("/drive"))["problem"] is None


def test_migration_keeps_what_is_there(tmp_path, monkeypatch):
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
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db}")
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "0028_koreader_folder_series")
    con = sqlite3.connect(db)
    con.execute("INSERT INTO libraries (id,name,path,media_type,enabled,fetch_metadata) VALUES (1,'B','/b','BOOK',1,0)")
    con.execute("INSERT INTO series (id,library_id,name,sort_name) VALUES (1,1,'S','S')")
    con.commit()
    con.close()
    command.upgrade(cfg, "head")
    con = sqlite3.connect(db)
    assert con.execute("SELECT name, owner_id, shared FROM libraries").fetchall() == [("B", None, 0)]
    assert con.execute("SELECT count(*) FROM series").fetchone() == (1,)
    con.close()
    command.downgrade(cfg, "0028_koreader_folder_series")
    command.upgrade(cfg, "head")
    con = sqlite3.connect(db)
    assert con.execute("SELECT count(*) FROM libraries").fetchone() == (1,)


