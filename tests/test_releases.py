"""Chapter release dates and the home page's New chapters shelf."""

from __future__ import annotations

import datetime as dt
import uuid

from trove.models import Item, Library, MediaType, Series
from trove.scanner.service import _keep_finer_date
from trove.sources.mangadex import parse_release
from trove.sources.releases import _number


async def _token(client) -> str:
    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def test_chapter_numbers_and_dates_parse():
    assert _number("41") == 41.0
    assert _number("12-13") == 12.0
    assert _number("6.5") == 6.5
    assert _number("Oneshot") is None
    assert parse_release("2026-11-29") == dt.datetime(2026, 11, 29, tzinfo=dt.UTC)
    assert parse_release("2026-11-29T08:00:00+00:00").day == 29
    assert parse_release("nope") is None


def test_a_month_only_file_date_does_not_overwrite_an_exact_release_day():
    exact = dt.datetime(2026, 11, 29, tzinfo=dt.UTC)
    month = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
    assert _keep_finer_date(exact, month) == exact
    assert _keep_finer_date(None, month) == month
    other = dt.datetime(2026, 12, 1, tzinfo=dt.UTC)
    assert _keep_finer_date(exact, other) == other


async def test_new_chapters_groups_by_series_newest_release_first(client, session, tmp_path):
    token = await _token(client)
    lib = Library(name="Manga", path=str(tmp_path), media_type=MediaType.COMIC)
    session.add(lib)
    await session.flush()
    a = Series(library_id=lib.id, name="Alpha")
    b = Series(library_id=lib.id, name="Beta")
    session.add_all([a, b])
    await session.flush()
    now = dt.datetime.now(dt.UTC)

    def chapter(series, n, days_ago):
        return Item(
            library_id=lib.id, series_id=series.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()),
            title=f"Chapter {n}", sort_title=f"Chapter {n}", series_index=float(n),
            published_at=now - dt.timedelta(days=days_ago) if days_ago is not None else None,
        )

    session.add_all([
        chapter(a, 1, 90),  # too old
        chapter(a, 2, 5),
        chapter(a, 3, 1),
        chapter(b, 7, 3),
        chapter(b, 8, None),  # no release date: not on the shelf
    ])
    await session.commit()

    r = await client.get("/api/v1/dashboard/new-chapters", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [(x["series_name"], x["series_index"], x["series_item_count"]) for x in rows] == [
        ("Alpha", 3.0, 2),
        ("Beta", 7.0, 1),
    ]
    assert rows[0]["released_at"]


def test_pasted_links_in_manga_search():
    from trove.services.dispatch import parse_manga_link

    assert parse_manga_link("solo leveling") is None
    assert parse_manga_link(
        "https://mangadex.org/title/32d76d19-8a05-4db0-9fc2-e0b0648fe9d0/solo-leveling"
    ) == {"mangadex_id": "32d76d19-8a05-4db0-9fc2-e0b0648fe9d0"}
    img = parse_manga_link(
        "https://ccdn.lezhin.com/v2/comics/7011740547702308/images/tall.webp?updated=1761694596283&width=1200"
    )
    assert "image" in img["message"]
    assert parse_manga_link("https://www.lezhin.com/en/comic/bj_alex") == {"title": "bj alex"}
    assert parse_manga_link("https://example.com/manga/heat-stroke/chapter-12") == {"title": "heat stroke"}


async def test_upload_chapters_into_a_series(client, session, tmp_path, monkeypatch):
    import io
    import zipfile

    from trove.api.v1 import libraries

    async def no_scan(*_a, **_k):
        return None

    monkeypatch.setattr(libraries, "run_scan", no_scan)
    token = await _token(client)
    lib = Library(name="Manga", path=str(tmp_path), media_type=MediaType.COMIC)
    session.add(lib)
    await session.flush()
    s = Series(library_id=lib.id, name="Heat Stroke")
    session.add(s)
    await session.commit()
    auth = {"Authorization": f"Bearer {token}"}

    pages = [("files", (f"{n}.jpg", b"\xff\xd8fake", "image/jpeg")) for n in (10, 2, 1)]
    r = await client.post(f"/api/v1/series/{s.id}/upload", headers=auth, files=pages,
                          data={"mode": "images", "chapter": "42"})
    assert r.status_code == 200, r.text
    made = tmp_path / "Heat Stroke" / "Heat Stroke Ch. 0042.cbz"
    assert r.json()["saved"] == [made.name]
    with zipfile.ZipFile(made) as zf:
        names = zf.namelist()
        assert names[:3] == ["0001.jpg", "0002.jpg", "0003.jpg"]
        assert "<Number>42</Number>" in zf.read("ComicInfo.xml").decode()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("001.png", b"png")
    r = await client.post(f"/api/v1/series/{s.id}/upload", headers=auth,
                          files=[("files", ("heat_stroke_ch_43.zip", buf.getvalue(), "application/zip"))])
    assert r.status_code == 200, r.text
    assert r.json()["saved"] == ["Heat Stroke Ch. 0043.cbz"]

    r = await client.post(f"/api/v1/series/{s.id}/upload", headers=auth,
                          files=[("files", ("notes.txt", b"x", "text/plain"))])
    assert r.status_code == 400


async def test_api_keys_sign_in_third_party_apps(client, session):
    import base64

    token = await _token(client)
    auth = {"Authorization": f"Bearer {token}"}
    r = await client.post("/api/v1/me/api-keys", headers=auth, json={"name": "Panels"})
    assert r.status_code == 201, r.text
    key = r.json()["key"]
    assert key.startswith("trove_")

    # As a Bearer token, as X-Api-Key, and as the password in Basic auth (OPDS).
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {key}"})).json()["username"] == "ann"
    assert (await client.get("/api/v1/auth/me", headers={"X-Api-Key": key})).status_code == 200
    from trove.opds.router import opds_user

    class Req:
        headers = {"authorization": "Basic " + base64.b64encode(f"anyone:{key}".encode()).decode()}
        client = type("C", (), {"host": "127.0.0.1"})()

    assert (await opds_user(Req(), session)).username == "ann"

    # A key can't make more keys; a wrong key gets nothing.
    assert (await client.post("/api/v1/me/api-keys", headers={"X-Api-Key": key}, json={"name": "x"})).status_code == 403
    assert (await client.get("/api/v1/auth/me", headers={"X-Api-Key": key + "x"})).status_code == 401

    listed = (await client.get("/api/v1/me/api-keys", headers=auth)).json()
    assert [k["name"] for k in listed] == ["Panels"] and "key" not in listed[0]
    assert (await client.delete(f"/api/v1/me/api-keys/{listed[0]['id']}", headers=auth)).status_code == 204
    assert (await client.get("/api/v1/auth/me", headers={"X-Api-Key": key})).status_code == 401


async def test_chapter_upload_permission_and_library_limit(client, session, tmp_path, monkeypatch):
    from trove.api.v1 import libraries

    async def no_scan(*_a, **_k):
        return None

    monkeypatch.setattr(libraries, "run_scan", no_scan)
    admin = await _token(client)
    a_lib = Library(name="Mine", path=str(tmp_path / "a"), media_type=MediaType.COMIC)
    b_lib = Library(name="Theirs", path=str(tmp_path / "b"), media_type=MediaType.COMIC)
    session.add_all([a_lib, b_lib])
    await session.flush()
    sa, sb = Series(library_id=a_lib.id, name="A"), Series(library_id=b_lib.id, name="B")
    session.add_all([sa, sb])
    await session.commit()
    r = await client.post("/api/v1/users", headers={"Authorization": f"Bearer {admin}"},
                          json={"username": "bob", "password": "correct-horse-battery"})
    bob_id = r.json()["id"]
    bob = (await client.post("/api/v1/auth/login", json={"username": "bob", "password": "correct-horse-battery"})).json()["access_token"]
    page = [("files", ("1.jpg", b"\xff\xd8x", "image/jpeg"))]

    async def upload(series_id):
        return (await client.post(f"/api/v1/series/{series_id}/upload", headers={"Authorization": f"Bearer {bob}"},
                                  files=page, data={"mode": "images", "chapter": "1"})).status_code

    assert await upload(sa.id) == 403
    assert (await client.get(f"/api/v1/series/{sa.id}", headers={"Authorization": f"Bearer {bob}"})).json()["can_upload"] is False
    # Allowed, but only into "Mine".
    r = await client.patch(f"/api/v1/users/{bob_id}", headers={"Authorization": f"Bearer {admin}"},
                           json={"permissions": {"upload_chapters": True}, "chapter_libraries": [a_lib.id]})
    assert r.json()["chapter_libraries"] == [a_lib.id]
    assert await upload(sa.id) == 200
    assert await upload(sb.id) == 403
    assert (await client.get(f"/api/v1/series/{sa.id}", headers={"Authorization": f"Bearer {bob}"})).json()["can_upload"] is True


async def test_series_cover_upload(client, session, tmp_path):
    import io

    from PIL import Image

    admin = await _token(client)
    lib = Library(name="M", path=str(tmp_path), media_type=MediaType.COMIC)
    session.add(lib)
    await session.flush()
    s = Series(library_id=lib.id, name="S")
    session.add(s)
    await session.commit()
    buf = io.BytesIO()
    Image.new("RGB", (60, 90), "red").save(buf, "PNG")
    r = await client.post(f"/api/v1/series/{s.id}/cover", content=buf.getvalue(),
                          headers={"Authorization": f"Bearer {admin}", "Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    bad = await client.post(f"/api/v1/series/{s.id}/cover", content=b"not an image",
                            headers={"Authorization": f"Bearer {admin}", "Content-Type": "image/png"})
    assert bad.status_code == 400


async def test_koreader_plugin_updates_and_device_download(full_client):
    client = full_client
    import hashlib
    import io
    import zipfile

    from trove.api.v1.koreader import PLUGIN_DIR, plugin_version

    latest = (await client.get("/api/v1/koreader/plugin/latest")).json()
    assert latest["version"] == plugin_version() and latest["version"] != "0"
    main = next(f for f in latest["files"] if f["path"] == "main.lua")
    body = (await client.get("/api/v1/koreader/plugin/file", params={"path": "main.lua"})).content
    assert hashlib.sha256(body).hexdigest() == main["sha256"] == hashlib.sha256((PLUGIN_DIR / "main.lua").read_bytes()).hexdigest()
    assert (await client.get("/api/v1/koreader/plugin/file", params={"path": "../_meta.lua"})).status_code == 404
    assert (await client.get("/api/v1/koreader/plugin/file", params={"path": "/etc/passwd"})).status_code == 404

    token = await _token(client)
    r = await client.post("/api/v1/koreader/plugin/device", headers={"Authorization": f"Bearer {token}"}, json={"name": "Kobo Libra"})
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert "trove.koplugin/main.lua" in zf.namelist()
        config = zf.read("trove.koplugin/trove_config.lua").decode()
    key = config.split('api_key = "')[1].split('"')[0]
    assert key.startswith("trove_") and 'username = "ann"' in config

    # The key signs the plugin in, and md5(key) is a working KOReader sync password.
    assert (await client.get("/api/v1/koreader/whoami", headers={"X-Api-Key": key})).json()["username"] == "ann"
    sync = {"x-auth-user": "ann", "x-auth-key": hashlib.md5(key.encode()).hexdigest(), "Accept": "application/vnd.koreader.v1+json"}
    assert (await client.get("/kosync/users/auth", headers=sync)).status_code == 200
    bad = dict(sync, **{"x-auth-key": hashlib.md5(b"nope").hexdigest()})
    assert (await client.get("/kosync/users/auth", headers=bad)).status_code == 401
