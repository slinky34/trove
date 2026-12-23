"""Signing in on a TV with a code, and using a phone as its remote."""

from __future__ import annotations

import asyncio

import pytest

from tests.test_invites import _boss, _call
from tests.test_personal_libraries import app  # noqa: F401 - the app as production runs it
from trove.api.v1 import remote, signincode

TV = "tv-12345678"


@pytest.fixture(autouse=True)
def empty():
    signincode._codes.clear()
    remote._rooms.clear()


async def _second(app, boss):  # noqa: F811
    await _call(app, "POST", "/users", boss, json={"username": "ana", "password": "given-to-her"})
    t = (await _call(app, "POST", "/auth/login", json={"username": "ana", "password": "given-to-her"})).json()["access_token"]
    return (await _call(app, "PUT", "/me/password", t, json={"new_password": "her-own-words"})).json()["access_token"]


async def test_sign_in_with_a_code(app):  # noqa: F811
    boss = await _boss(app)
    made = await _call(app, "POST", "/auth/code", json={"name": "Living room"})
    assert made.status_code == 201
    code, secret = made.json()["code"], made.json()["secret"]
    claim = {"json": {"secret": secret}}
    assert (await _call(app, "POST", "/auth/code/claim", **claim)).status_code == 202
    # Looking and approving need someone signed in, and the code itself collects nothing.
    assert (await _call(app, "GET", f"/auth/code/{code}")).status_code == 401
    assert (await _call(app, "POST", f"/auth/code/{code}", json={"allow": True})).status_code == 401
    assert (await _call(app, "POST", "/auth/code/claim", json={"secret": code})).status_code == 410
    typed = code.lower().replace("-", " ")
    assert (await _call(app, "GET", f"/auth/code/{typed}", boss)).json() == {"name": "Living room"}
    assert (await _call(app, "POST", f"/auth/code/{code}", boss, json={"allow": True})).status_code == 204
    # Used: nobody else can approve it over the first.
    assert (await _call(app, "POST", f"/auth/code/{code}", boss, json={"allow": True})).status_code == 404
    signed = await _call(app, "POST", "/auth/code/claim", **claim)
    assert signed.status_code == 200
    assert (await _call(app, "GET", "/auth/me", signed.json()["access_token"])).json()["username"] == "boss"
    assert (await _call(app, "POST", "/auth/code/claim", **claim)).status_code == 410


async def test_codes_can_be_turned_down_and_run_out(app, monkeypatch):  # noqa: F811
    boss = await _boss(app)
    made = (await _call(app, "POST", "/auth/code", json={})).json()
    assert (await _call(app, "POST", f"/auth/code/{made['code']}", boss, json={"allow": False})).status_code == 204
    assert (await _call(app, "POST", "/auth/code/claim", json={"secret": made["secret"]})).status_code == 403
    monkeypatch.setattr(signincode, "LASTS", -1)
    made = (await _call(app, "POST", "/auth/code", json={})).json()
    assert (await _call(app, "GET", f"/auth/code/{made['code']}", boss)).status_code == 404
    assert (await _call(app, "POST", "/auth/code/claim", json={"secret": made["secret"]})).status_code == 410


async def test_an_api_key_cannot_approve_and_guessing_stops(app):  # noqa: F811
    boss = await _boss(app)
    key = (await _call(app, "POST", "/me/api-keys", boss, json={"name": "x"})).json()["key"]
    code = (await _call(app, "POST", "/auth/code", json={})).json()["code"]
    assert (await _call(app, "POST", f"/auth/code/{code}", key, json={"allow": True})).status_code == 403
    for _ in range(10):
        assert (await _call(app, "GET", "/auth/code/AAA-AAA", boss)).status_code == 404
    assert (await _call(app, "GET", f"/auth/code/{code}", boss)).status_code == 429


async def test_remote(app):  # noqa: F811
    boss = await _boss(app)
    ana = await _second(app, boss)
    now = {"kind": "audio", "title": "Dune", "playing": True, "position": 10, "duration": 100}
    assert (await _call(app, "GET", f"/remote/screens/{TV}/commands?wait=0", boss)).status_code == 404
    assert (await _call(app, "PUT", f"/remote/screens/{TV}", boss, json={"name": "Den", "now": now})).status_code == 204
    seen = (await _call(app, "GET", "/remote/screens", boss)).json()
    assert [s["name"] for s in seen["screens"]] == ["Den"] and seen["screens"][0]["now"]["title"] == "Dune"
    # Someone else's account neither sees it nor reaches it.
    assert (await _call(app, "GET", "/remote/screens", ana)).json()["screens"] == []
    assert (await _call(app, "POST", f"/remote/screens/{TV}/commands", ana, json={"do": "toggle"})).status_code == 404

    waiting = asyncio.create_task(_call(app, "GET", f"/remote/screens/{TV}/commands?wait=20", boss))
    watching = asyncio.create_task(_call(app, "GET", f"/remote/screens?wait=20&since={seen['version']}", boss))
    await asyncio.sleep(0.2)
    assert not waiting.done() and not watching.done()
    sent = await _call(app, "POST", f"/remote/screens/{TV}/commands", boss, json={"do": "skip", "value": 30})
    assert sent.status_code == 202
    got = (await asyncio.wait_for(waiting, 5)).json()["commands"]
    assert [(c["do"], c["value"]) for c in got] == [("skip", 30)] and not watching.done()
    # Not confirmed yet, so it comes again; then it doesn't.
    path = f"/remote/screens/{TV}/commands?wait=0&after="
    assert len((await _call(app, "GET", path + "0", boss)).json()["commands"]) == 1
    assert (await _call(app, "GET", path + str(got[0]["id"]), boss)).json()["commands"] == []
    await _call(app, "PUT", f"/remote/screens/{TV}", boss, json={"now": {**now, "playing": False, "position": 40}})
    after = (await asyncio.wait_for(watching, 5)).json()
    assert after["screens"][0]["now"]["position"] == 40
    assert (await _call(app, "DELETE", f"/remote/screens/{TV}", boss)).status_code == 204
    assert (await _call(app, "GET", "/remote/screens", boss)).json()["screens"] == []


async def test_remote_wants_something_to_play_and_drops_old_commands(app, monkeypatch):  # noqa: F811
    boss = await _boss(app)
    await _call(app, "PUT", f"/remote/screens/{TV}", boss, json={})
    path = f"/remote/screens/{TV}/commands"
    for bad in ({"do": "open"}, {"do": "songs"}, {"do": "seek"}, {"do": "format"}):
        assert (await _call(app, "POST", path, boss, json=bad)).status_code == 422
    await _call(app, "POST", path, boss, json={"do": "toggle"})
    monkeypatch.setattr(remote, "STALE", 0)
    assert (await _call(app, "GET", path + "?wait=0", boss)).json()["commands"] == []
    monkeypatch.setattr(remote, "GONE", -1)
    assert (await _call(app, "GET", "/remote/screens", boss)).json()["screens"] == []


async def test_waiting_keeps_no_database_connection(app):  # noqa: F811
    from trove.db import get_engine

    boss = await _boss(app)
    await _call(app, "PUT", f"/remote/screens/{TV}", boss, json={})
    waiting = [asyncio.create_task(_call(app, "GET", f"/remote/screens/{TV}/commands?wait=3", boss)) for _ in range(20)]
    await asyncio.sleep(1)
    assert get_engine().pool.checkedout() == 0
    await asyncio.gather(*waiting)


async def test_a_tv_from_before_music_left_is_still_found(app):  # noqa: F811
    boss = await _boss(app)
    now = {"kind": "song", "title": "Blue", "album_id": 4, "cover": "c", "position": 5, "duration": 9}
    assert (await _call(app, "PUT", f"/remote/screens/{TV}", boss, json={"name": "Den", "now": now})).status_code == 204
    s = (await _call(app, "GET", "/remote/screens", boss)).json()["screens"][0]
    assert (s["name"], s["now"]["kind"]) == ("Den", "none")
