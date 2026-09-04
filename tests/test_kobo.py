"""Kobo device authentication.

The sync token is a bearer credential in a URL and the device's only
credential, so these tests pin down that it is stored as a hash, still
authenticates, and that URLs handed back to the device are rebuilt from the
token it sent rather than from anything we kept.
"""

from __future__ import annotations

import pytest

from trove.crypto import generate_token, hash_token
from trove.models import KoboDevice, Library, MediaType, User
from trove.security import hash_password


@pytest.fixture
async def user(session):
    user = User(username="alice", password_hash=hash_password("x" * 12))
    session.add(user)
    await session.commit()
    return user


@pytest.fixture
async def kobo_app(session, settings):
    """The Kobo blueprint mounted on its own, with the test session injected."""
    import httpx
    from fastapi import FastAPI

    from trove.db import get_session
    from trove.kobo.router import router

    app = FastAPI()
    app.include_router(router)

    async def override():
        yield session

    app.dependency_overrides[get_session] = override
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def _register(session, user) -> str:
    token = generate_token()
    session.add(KoboDevice(user_id=user.id, name="Clara", sync_token_hash=hash_token(token)))
    await session.commit()
    return token


async def test_valid_token_authenticates(kobo_app, session, user):
    token = await _register(session, user)
    response = await kobo_app.get(f"/kobo/{token}/v1/initialization")
    assert response.status_code == 200
    assert "library_sync" in response.json()["Resources"]


async def test_unknown_token_is_rejected(kobo_app, session, user):
    await _register(session, user)
    response = await kobo_app.get(f"/kobo/{'0' * 32}/v1/initialization")
    assert response.status_code == 401


async def test_a_disabled_device_is_rejected(kobo_app, session, user):
    """Revoking a device must take effect immediately."""
    token = await _register(session, user)
    device = await session.scalar(__import__("sqlalchemy").select(KoboDevice))
    device.enabled = False
    session.add(device)
    await session.commit()

    assert (await kobo_app.get(f"/kobo/{token}/v1/initialization")).status_code == 401


async def test_urls_are_built_from_the_supplied_token(kobo_app, session, user):
    """Regression: these URLs used to be built from a stored plaintext token.
    Now that only a hash is kept, they must come from the request itself."""
    token = await _register(session, user)
    resources = (await kobo_app.get(f"/kobo/{token}/v1/initialization")).json()["Resources"]
    for value in resources.values():
        if "/kobo/" in value:
            assert token in value, value
    assert hash_token(token) not in str(resources)


async def test_sync_download_url_carries_the_request_token(
    kobo_app, session, user, tmp_path, make_epub
):
    from trove.scanner import LibraryScanner

    root = tmp_path / "books"
    make_epub("a.epub", title="Neuromancer", directory=root)
    library = Library(name="Books", path=str(root), media_type=MediaType.BOOK)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)

    token = await _register(session, user)
    response = await kobo_app.get(f"/kobo/{token}/v1/library/sync")
    assert response.status_code == 200

    entitlements = response.json()
    assert len(entitlements) == 1
    metadata = entitlements[0]["NewEntitlement"]["BookMetadata"]
    assert metadata["Title"] == "Neuromancer"
    assert token in metadata["DownloadUrls"][0]["Url"]


async def test_the_database_never_holds_the_token(session, user):
    from sqlalchemy import text

    token = await _register(session, user)
    rows = (await session.execute(text("SELECT sync_token_hash FROM kobo_devices"))).all()
    assert rows and rows[0][0] == hash_token(token)
    assert token not in str(rows)
