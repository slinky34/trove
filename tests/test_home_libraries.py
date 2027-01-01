"""Leaving libraries off the home screen: an admin's setting, and everyone's own choice."""

from __future__ import annotations

import datetime as dt

import pytest
import pytest_asyncio

from trove.models import (
    Bookmark,
    Item,
    Library,
    MediaType,
    ReadingProgress,
    ReadStatus,
    Series,
    User,
)
from trove.security import create_token

API = "/api/v1"


@pytest_asyncio.fixture
async def home(client, session):
    """Two comic libraries, each with one story being read, and two readers."""
    now = dt.datetime.now(dt.UTC)
    boss = User(username="boss", password_hash="x", is_admin=True)
    reader = User(username="reader", password_hash="x")
    libs = [Library(name=n, path=f"/library/{n}", media_type=MediaType.COMIC) for n in ("Main", "Other")]
    session.add_all([boss, reader, *libs])
    await session.flush()
    for lib in libs:
        series = Series(name=f"{lib.name} story", library_id=lib.id)
        session.add(series)
        await session.flush()
        for n, status in ((1, ReadStatus.READING), (2, ReadStatus.WANT_TO_READ), (3, ReadStatus.FINISHED)):
            item = Item(title=f"{lib.name} {n}", sort_title=f"{lib.name} {n}", library_id=lib.id, series_id=series.id,
                        media_type=MediaType.COMIC, published_at=now, uuid=f"{lib.name}-{n}")
            session.add(item)
            await session.flush()
            for user in (boss, reader):
                session.add(ReadingProgress(user_id=user.id, item_id=item.id, status=status, percent=40,
                                            last_read_at=now, finished_at=now))
            if n == 1:
                session.add(Bookmark(user_id=reader.id, item_id=item.id, locator="x", highlight_text=f"{lib.name} words"))
    await session.commit()
    ids = {lib.name: lib.id for lib in libs}

    def as_(user):
        h = {"Authorization": f"Bearer {create_token(user.id)}"}

        async def call(method, path, **kw):
            r = await client.request(method, API + path, headers=h, **kw)
            assert r.status_code < 300, (path, r.text)
            return r.json() if r.content else None
        return call
    return as_(boss), as_(reader), ids, client


def names(data) -> set[str]:
    rows = data["items"] if isinstance(data, dict) else data
    return {(r.get("title") or r.get("name") or r.get("book")).split()[0] for r in rows}


HOME = ["/dashboard/continue", "/dashboard/new-chapters", "/dashboard/recent-finished?limit=9", "/items?home=true",
        "/series?home=true", "/want-to-read?home=true"]
ELSEWHERE = ["/dashboard/continue?everywhere=true", "/dashboard/new-chapters?everywhere=true",
             "/dashboard/recent-finished?limit=9&everywhere=true", "/items", "/series", "/want-to-read"]


async def test_own_choice_only_changes_your_own_home(home):
    boss, reader, ids, _ = home
    for path in HOME + ELSEWHERE:
        assert names(await reader("GET", path)) == {"Main", "Other"}, path
    await reader("PATCH", "/me/home-libraries", json={"libraries": {ids["Other"]: False}})
    for path in HOME:
        assert names(await reader("GET", path)) == {"Main"}, path
        assert names(await boss("GET", path)) == {"Main", "Other"}, path
    for path in ELSEWHERE:
        assert names(await reader("GET", path)) == {"Main", "Other"}, path
    # Asking for the library by name still works.
    for path in ("/dashboard/continue?", "/dashboard/new-chapters?", "/items?home=true&", "/series?home=true&"):
        assert names(await reader("GET", f"{path}library_id={ids['Other']}")) == {"Other"}, path
    assert names(await reader("GET", "/highlights?home=true")) == {"Main"}
    assert names(await reader("GET", "/highlights")) == {"Main", "Other"}


async def test_shelf_on_home_leaves_the_library_out(home):
    _, reader, ids, _ = home
    await reader("PATCH", "/me/home-libraries", json={"libraries": {ids["Other"]: False}})
    every = [i["id"] for i in (await reader("GET", "/items"))["items"]]
    by_hand = await reader("POST", "/shelves", json={"name": "Mine"})
    await reader("POST", f"/shelves/{by_hand['id']}/items", json={"item_ids": every})
    smart = await reader("POST", "/shelves", json={"name": "Smart", "rules": {"statuses": "reading"}})
    for shelf in (by_hand, smart):
        assert names(await reader("GET", f"/shelves/{shelf['id']}/items")) == {"Main", "Other"}
        assert names(await reader("GET", f"/shelves/{shelf['id']}/items?home=true")) == {"Main"}


async def test_admin_sets_the_start_and_your_choice_wins(home):
    boss, reader, ids, _ = home
    await boss("PATCH", f"/libraries/{ids['Other']}", json={"show_on_home": False})
    assert names(await reader("GET", "/dashboard/continue")) == {"Main"}
    await reader("PATCH", "/me/home-libraries", json={"libraries": {ids["Other"]: True}})
    assert names(await reader("GET", "/dashboard/continue")) == {"Main", "Other"}
    assert names(await boss("GET", "/dashboard/continue")) == {"Main"}
    lib = next(x for x in await reader("GET", "/libraries") if x["name"] == "Other")
    assert (lib["show_on_home"], lib["home_choice"], lib["on_home"]) == (False, True, True)
    await reader("PATCH", "/me/home-libraries", json={"libraries": {ids["Other"]: None}})
    assert names(await reader("GET", "/dashboard/continue")) == {"Main"}
    # Null isn't an answer for the server's own setting.
    await boss("PATCH", f"/libraries/{ids['Other']}", json={"show_on_home": None})
    assert names(await reader("GET", "/dashboard/continue")) == {"Main"}


async def test_choice_survives_other_preferences_and_goes_with_the_library(home):
    boss, reader, ids, _ = home
    await reader("PATCH", "/me/home-libraries", json={"libraries": {ids["Other"]: False}})
    # A browser or app saving an older copy of the preferences.
    await reader("PUT", "/me/preferences", json={"home_style": "bookshelf", "home_libraries": {}})
    prefs = await reader("GET", "/me/preferences")
    assert prefs == {"home_style": "bookshelf", "home_libraries": {str(ids["Other"]): False}}
    await boss("DELETE", f"/libraries/{ids['Other']}")
    assert (await reader("GET", "/me/preferences"))["home_libraries"] == {}


async def test_library_page_opens_as_you_left_it(home):
    boss, reader, ids, _ = home
    path = f"/me/library-views/{ids['Other']}"
    await reader("PATCH", path, json={"view": "items", "sort": "added"})
    await reader("PATCH", path, json={"sort": "updated"})
    await reader("PUT", "/me/preferences", json={"home_style": "bookshelf"})
    mine = {x["name"]: x["my_view"] for x in await reader("GET", "/libraries")}
    assert mine == {"Main": None, "Other": {"view": "items", "sort": "updated"}}
    assert all(x["my_view"] is None for x in await boss("GET", "/libraries"))
    for bad, body in ((path, {"sort": "nonsense"}), ("/me/library-views/999", {"sort": "added"})):
        with pytest.raises(AssertionError):
            await reader("PATCH", bad, json=body)
    await boss("DELETE", f"/libraries/{ids['Other']}")
    assert (await reader("GET", "/me/preferences"))["library_views"] == {}


async def test_only_libraries_you_can_see(home):
    _, reader, _, _ = home
    with pytest.raises(AssertionError, match="Library not found"):
        await reader("PATCH", "/me/home-libraries", json={"libraries": {999: False}})
