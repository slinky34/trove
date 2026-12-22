"""Regression tests for the 0.12.0 security review fixes."""

from __future__ import annotations

import base64
import zipfile

import httpx
import pytest

from trove.models import Library, MediaType
from trove.scanner import LibraryScanner


async def _register(client, username="alice", password="correct-horse-battery"):
    r = await client.post("/api/v1/auth/register", json={"username": username, "password": password})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _second(client, admin, username="bob", password="correct-horse-battery"):
    r = await client.post("/api/v1/users", headers=_auth(admin), json={"username": username, "password": "given-by-the-admin"})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    tok = (await client.post("/api/v1/auth/login", json={"username": username, "password": "given-by-the-admin"})).json()
    # They pick their own password before anything else works.
    tok = (await client.put("/api/v1/me/password", headers=_auth(tok["access_token"]), json={"new_password": password})).json()
    return uid, tok["access_token"]


async def _book(session, make_epub, tmp_path):
    root = tmp_path / "books"
    make_epub(filename="a.epub", title="Alpha", directory=root)
    lib = Library(name="B", path=str(root), media_type=MediaType.BOOK)
    session.add(lib)
    await session.commit()
    await LibraryScanner(session).scan(lib)
    return lib


async def test_non_admins_cannot_edit_items_or_metadata(client, session, make_epub, tmp_path):
    admin = await _register(client)
    await _book(session, make_epub, tmp_path)
    _, bob = await _second(client, admin)
    item_id = (await client.get("/api/v1/items", headers=_auth(bob))).json()["items"][0]["id"]
    assert (await client.patch(f"/api/v1/items/{item_id}", headers=_auth(bob), json={"title": "x", "tags": []})).status_code == 403
    assert (await client.post(f"/api/v1/items/{item_id}/cover", headers=_auth(bob),
                              json={"url": "http://169.254.169.254/"})).status_code == 403
    assert (await client.post(f"/api/v1/metadata/items/{item_id}/apply", headers=_auth(bob),
                              json={"provider": "openlibrary", "remote_id": "x"})).status_code == 403
    assert (await client.post(f"/api/v1/metadata/items/{item_id}/refresh", headers=_auth(bob))).status_code == 403
    # Admin still can.
    assert (await client.patch(f"/api/v1/items/{item_id}", headers=_auth(admin), json={"title": "Alpha 2"})).status_code == 200


async def test_send_to_device_respects_access_and_download(client, session, make_epub, tmp_path):
    admin = await _register(client)
    await _book(session, make_epub, tmp_path)
    uid, bob = await _second(client, admin)
    item_id = (await client.get("/api/v1/items", headers=_auth(admin))).json()["items"][0]["id"]
    await client.patch(f"/api/v1/users/{uid}", headers=_auth(admin), json={"permissions": {"download": False}})
    r = await client.post(f"/api/v1/items/{item_id}/send", headers=_auth(bob), json={"email": "x@kindle.com"})
    assert r.status_code == 403


def test_ssrf_guard_blocks_private_addresses(monkeypatch, settings):
    from trove.safety import UnsafeURL, check_public_url

    monkeypatch.setattr(settings, "allow_private_urls", False)
    for url in ("http://127.0.0.1:4567/api", "http://169.254.169.254/latest/meta-data/",
                "http://10.0.0.5/", "http://[::1]/", "file:///etc/passwd", "gopher://x"):
        with pytest.raises(UnsafeURL):
            check_public_url(url)
    monkeypatch.setattr(settings, "allow_private_urls", True)
    check_public_url("http://10.0.0.5/")  # opt-in allows LAN


async def test_fetch_image_refuses_internal_urls(monkeypatch, settings):
    from trove.metadata.service import fetch_image

    monkeypatch.setattr(settings, "allow_private_urls", False)
    assert await fetch_image("http://127.0.0.1:9/whatever.jpg") is None


def test_unreadable_cover_bytes_are_not_stored():
    from trove.covers import store_cover

    assert store_cover("abcd-1", b"<html>internal secret</html>", ".jpg") is None


def test_untrusted_image_types_are_neutralised():
    from trove.safety import image_type

    assert image_type("text/html", b"<script>") == "application/octet-stream"
    assert image_type("image/svg+xml", b"<svg onload=alert(1)>") == "application/octet-stream"
    assert image_type("image/jpeg") == "image/jpeg"
    assert image_type(None, b"\x89PNG\r\n\x1a\nxxxx") == "image/png"


def test_prowlarr_payload_must_come_from_prowlarr():
    from trove.sources.books import BookSourceError, _check_prowlarr_payload

    cfg = {"prowlarr_url": "http://prowlarr:9696"}
    _check_prowlarr_payload(cfg, {"download_url": "http://prowlarr:9696/1/download?link=x"})
    _check_prowlarr_payload(cfg, {"magnet": "magnet:?xt=urn:btih:abc"})
    for bad in ({"download_url": "http://169.254.169.254/"}, {"download_url": "http://prowlarr:9696.evil.com/x"},
                {"magnet": "http://internal/"}, {}):
        with pytest.raises(BookSourceError):
            _check_prowlarr_payload(cfg, bad)


def test_comic_page_size_cap(tmp_path, monkeypatch):
    from trove import comics

    path = tmp_path / "bomb.cbz"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("001.jpg", b"\0" * 200_000)
    monkeypatch.setattr(comics, "MAX_ENTRY_BYTES", 100_000)
    with pytest.raises(comics.ArchiveError):
        comics.read_entry(path, "001.jpg")


async def test_password_change_signs_out_other_sessions(client):
    old = await _register(client)
    r = await client.put("/api/v1/me/password", headers=_auth(old),
                         json={"current_password": "correct-horse-battery", "new_password": "new-horse-battery-1"})
    assert r.status_code == 200
    new = r.json()
    assert (await client.get("/api/v1/auth/me", headers=_auth(old))).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=_auth(new["access_token"]))).status_code == 200


async def test_login_rate_limit(client):
    await _register(client)
    for _ in range(10):
        r = await client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong-password"})
        assert r.status_code == 401
    r = await client.post("/api/v1/auth/login", json={"username": "alice", "password": "correct-horse-battery"})
    assert r.status_code == 429


async def test_oidc_only_blocks_password_login_for_non_admins(client, monkeypatch, settings):
    admin = await _register(client)
    await _second(client, admin)
    monkeypatch.setattr(settings, "oidc_issuer", "https://idp.test")
    monkeypatch.setattr(settings, "oidc_client_id", "trove")
    monkeypatch.setattr(settings, "oidc_client_secret", "s")
    monkeypatch.setattr(settings, "oidc_only", True)
    r = await client.post("/api/v1/auth/login", json={"username": "bob", "password": "correct-horse-battery"})
    assert r.status_code == 403
    r = await client.post("/api/v1/auth/login", json={"username": "alice", "password": "correct-horse-battery"})
    assert r.status_code == 200  # admin break-glass


async def test_preferences_cannot_drop_feed_nonce(client):
    token = await _register(client)
    await client.post("/api/v1/me/feeds/reset", headers=_auth(token))
    before = (await client.get("/api/v1/me/preferences", headers=_auth(token))).json()["feed_nonce"]
    await client.put("/api/v1/me/preferences", headers=_auth(token), json={"theme": "dark", "feed_nonce": "0"})
    after = (await client.get("/api/v1/me/preferences", headers=_auth(token))).json()
    assert after["feed_nonce"] == before and after["theme"] == "dark"


async def test_security_headers_on_app(session):
    from trove.main import create_app

    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/v1/version")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "no-referrer"


def test_access_token_redacted_from_access_log():
    import logging

    from trove.main import _RedactTokens

    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s"', ("1.2.3.4", "GET", "/api/v1/items/1/cover?access_token=eyJsecret&x=1"), None)
    _RedactTokens().filter(rec)
    assert "eyJsecret" not in rec.getMessage() and "access_token=[redacted]&x=1" in rec.getMessage()


async def test_opds_cache_drops_old_password(client, session, make_epub, tmp_path):
    from trove.opds.router import router as opds_router

    token = await _register(client)
    # mount OPDS on the same test app
    client._transport.app.include_router(opds_router)  # type: ignore[attr-defined]
    cred = base64.b64encode(b"alice:correct-horse-battery").decode()
    assert (await client.get("/opds/recent", headers={"Authorization": f"Basic {cred}"})).status_code == 200
    await client.put("/api/v1/me/password", headers=_auth(token),
                     json={"current_password": "correct-horse-battery", "new_password": "new-horse-battery-1"})
    session.expunge_all()
    assert (await client.get("/opds/recent", headers={"Authorization": f"Basic {cred}"})).status_code == 401
