"""API smoke tests: auth, catalog, progress."""

from __future__ import annotations

import pytest

from trove.models import Item, Library, MediaType
from trove.scanner import LibraryScanner


async def _register(client, username="alice", password="correct-horse-battery"):
    response = await client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_first_user_becomes_admin(client):
    token = await _register(client)
    me = await client.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200
    assert me.json()["is_admin"] is True


async def test_second_registration_is_closed_by_default(client):
    await _register(client)
    response = await client.post(
        "/api/v1/auth/register", json={"username": "bob", "password": "another-password"}
    )
    assert response.status_code == 403


async def test_login_rejects_bad_password_without_leaking_which_field(client):
    await _register(client)
    wrong_password = await client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "nope"}
    )
    no_such_user = await client.post(
        "/api/v1/auth/login", json={"username": "nobody", "password": "nope"}
    )
    assert wrong_password.status_code == no_such_user.status_code == 401
    assert wrong_password.json()["detail"] == no_such_user.json()["detail"]


async def test_refresh_token_cannot_be_used_as_an_access_token(client):
    await _register(client)
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "correct-horse-battery"},
    )
    refresh = login.json()["refresh_token"]
    response = await client.get("/api/v1/auth/me", headers=_auth(refresh))
    assert response.status_code == 401


async def test_unauthenticated_requests_are_rejected(client):
    for path in ("/api/v1/items", "/api/v1/libraries", "/api/v1/auth/me"):
        assert (await client.get(path)).status_code == 401


async def test_item_listing_search_and_detail(client, session, tmp_path, make_epub):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub("a.epub", title="The Left Hand of Darkness", author="Ursula Le Guin", directory=root)
    make_epub("b.epub", title="Neuromancer", author="William Gibson", directory=root)

    library = Library(name="Books", path=str(root), media_type=MediaType.BOOK)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)

    listing = await client.get("/api/v1/items", headers=_auth(token))
    assert listing.status_code == 200
    assert listing.json()["total"] == 2

    by_author = await client.get("/api/v1/items?q=Gibson", headers=_auth(token))
    assert [i["title"] for i in by_author.json()["items"]] == ["Neuromancer"]

    item_id = by_author.json()["items"][0]["id"]
    detail = await client.get(f"/api/v1/items/{item_id}", headers=_auth(token))
    assert detail.status_code == 200
    assert detail.json()["authors"] == ["William Gibson"]
    assert "epub" in detail.json()["formats"]


async def test_progress_round_trip_and_finish_threshold(client, session, tmp_path, make_epub):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub("a.epub", directory=root)
    library = Library(name="Books", path=str(root), media_type=MediaType.BOOK)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)
    item = await session.scalar(__import__("sqlalchemy").select(Item))

    partial = await client.put(
        f"/api/v1/progress/{item.id}",
        headers=_auth(token),
        json={"percent": 42.0, "locator": "epubcfi(/6/4!/4/2)"},
    )
    assert partial.status_code == 200
    assert partial.json()["status"] == "reading"
    assert partial.json()["locator"] == "epubcfi(/6/4!/4/2)"

    # Past the threshold the book is finished without the client saying so —
    # EPUBs rarely reach a true 100%.
    done = await client.put(
        f"/api/v1/progress/{item.id}", headers=_auth(token), json={"percent": 98.0}
    )
    assert done.json()["status"] == "finished"


async def test_creating_a_library_rejects_a_missing_path(client):
    token = await _register(client)
    response = await client.post(
        "/api/v1/libraries",
        headers=_auth(token),
        json={"name": "Nope", "path": "/definitely/not/here", "media_type": "book"},
    )
    assert response.status_code == 400
    assert "not a directory" in response.json()["detail"]


async def test_cover_endpoint_accepts_a_query_token(client, session, tmp_path, make_epub):
    token = await _register(client)
    root = tmp_path / "books"
    make_epub("a.epub", directory=root)
    library = Library(name="Books", path=str(root), media_type=MediaType.BOOK)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)
    item = await session.scalar(__import__("sqlalchemy").select(Item))

    # <img> cannot send a header, so the token goes in the query string.
    with_query = await client.get(f"/api/v1/items/{item.id}/cover?access_token={token}")
    assert with_query.status_code == 200
    assert with_query.headers["content-type"] == "image/jpeg"

    assert (await client.get(f"/api/v1/items/{item.id}/cover")).status_code == 401


@pytest.mark.parametrize("bad_token", ["", "garbage", "a.b.c"])
async def test_cover_endpoint_rejects_bad_query_tokens(client, bad_token):
    response = await client.get(f"/api/v1/items/1/cover?access_token={bad_token}")
    assert response.status_code == 401
