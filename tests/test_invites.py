"""Sign-up links, and choosing your own password after an admin set one."""

from __future__ import annotations

import datetime as dt
from base64 import b64encode

from sqlalchemy import select, update

from tests.test_personal_libraries import app  # noqa: F401 - the app as production runs it
from trove.models import Invite, User


async def _call(c, method, path, token=None, **kw):
    h = {"Authorization": f"Bearer {token}"} if token else {}
    return await c.request(method, "/api/v1" + path, headers=h, **kw)


async def _boss(c):
    r = await _call(c, "POST", "/auth/register", json={"username": "boss", "password": "password-one"})
    return r.json()["access_token"]


async def _login(c, name, password):
    return await _call(c, "POST", "/auth/login", json={"username": name, "password": password})


async def test_own_password_first(app):  # noqa: F811
    boss = await _boss(app)
    r = await _call(app, "POST", "/users", boss, json={"username": "ana", "password": "given-to-her"})
    assert r.status_code == 201 and r.json()["must_change_password"] is True
    signed = (await _login(app, "ana", "given-to-her")).json()
    t = signed["access_token"]
    assert signed["must_change_password"] is True
    # Nothing but the change itself, by header or in the address, nor with renewed tokens.
    r = await _call(app, "GET", "/libraries", t)
    assert r.status_code == 403 and "own password" in r.json()["detail"]
    assert (await _call(app, "GET", f"/items/1/cover?access_token={t}")).status_code == 403
    assert (await _call(app, "POST", "/me/api-keys", t, json={"name": "x"})).status_code == 403
    again = (await _call(app, "POST", "/auth/refresh", json={"refresh_token": signed["refresh_token"]})).json()
    assert again["must_change_password"] and (await _call(app, "GET", "/libraries", again["access_token"])).status_code == 403
    basic = {"Authorization": "Basic " + b64encode(b"ana:given-to-her").decode()}
    assert (await app.get("/opds", headers=basic)).status_code == 401
    assert (await _call(app, "GET", "/auth/me", t)).json()["must_change_password"] is True

    r = await _call(app, "PUT", "/me/password", t, json={"new_password": "given-to-her"})
    assert r.status_code == 400
    r = await _call(app, "PUT", "/me/password", t, json={"new_password": "her-own-words"})
    assert r.status_code == 200 and r.json()["must_change_password"] is False
    assert (await _call(app, "GET", "/libraries", r.json()["access_token"])).status_code == 200
    assert (await _call(app, "GET", "/libraries", t)).status_code == 401
    assert (await _login(app, "ana", "given-to-her")).status_code == 401
    assert (await app.get("/opds", headers={"Authorization": "Basic " + b64encode(b"ana:her-own-words").decode()})).status_code == 200
    # From here on the current password is needed again.
    t = r.json()["access_token"]
    assert (await _call(app, "PUT", "/me/password", t, json={"new_password": "another-one"})).status_code == 400


async def test_reset_asks_again_but_not_yourself(app):  # noqa: F811
    boss = await _boss(app)
    ana = (await _call(app, "POST", "/users", boss, json={"username": "ana", "password": "given-to-her"})).json()["id"]
    t = (await _login(app, "ana", "given-to-her")).json()["access_token"]
    t = (await _call(app, "PUT", "/me/password", t, json={"new_password": "her-own-words"})).json()["access_token"]
    key = (await _call(app, "POST", "/me/api-keys", t, json={"name": "reader"})).json()["key"]
    r = await _call(app, "PATCH", f"/users/{ana}", boss, json={"password": "reset-by-boss"})
    assert r.json()["must_change_password"] is True
    assert (await _login(app, "ana", "reset-by-boss")).json()["must_change_password"] is True
    # Her API key works on, but can't be used to set the password.
    assert (await _call(app, "GET", "/libraries", key)).status_code == 200
    assert (await _call(app, "PUT", "/me/password", key, json={"new_password": "taken-over"})).status_code == 403
    me = (await _call(app, "GET", "/auth/me", boss)).json()["id"]
    r = await _call(app, "PATCH", f"/users/{me}", boss, json={"password": "boss-new-one"})
    assert r.json()["must_change_password"] is False


async def test_invite(app, session):  # noqa: F811
    boss = await _boss(app)
    libs = {"library_ids": [7], "permissions": {"download": False}, "auto_approve_requests": True, "is_admin": True}
    r = await _call(app, "POST", "/invites", boss, json={"note": "Ana", "expires_in_hours": 3, "access": libs})
    assert r.status_code == 201
    token = r.json()["url"].split("/#/invite/")[1]
    left = dt.datetime.fromisoformat(r.json()["expires_at"]) - dt.datetime.now(dt.UTC)
    assert dt.timedelta(hours=2, minutes=59) < left <= dt.timedelta(hours=3)
    # The secret isn't stored, and isn't shown again.
    assert token not in str((await session.execute(select(Invite.token_hash, Invite.access))).all())
    listed = (await _call(app, "GET", "/invites", boss)).json()
    assert listed[0]["note"] == "Ana" and "url" not in listed[0]
    seen = await _call(app, "POST", "/auth/invite/check", json={"token": token})
    assert seen.status_code == 200 and seen.json()["note"] is None

    def join(name, t=token):
        return _call(app, "POST", "/auth/invite/accept", json={"token": t, "username": name, "password": "her-own-words"})

    # A name that's taken doesn't use the link up.
    assert (await join("BOSS")).status_code == 409
    r = await join("ana")
    assert r.status_code == 201 and r.json()["must_change_password"] is False
    ana = await session.scalar(select(User).where(User.username == "ana"))
    assert (ana.is_admin, ana.auto_approve_requests, ana.library_ids) == (False, True, "[7]")
    assert (await _call(app, "GET", "/me/permissions", r.json()["access_token"])).json()["permissions"]["download"] is False
    assert (await join("bea")).status_code == 410
    assert (await _call(app, "POST", "/auth/invite/check", json={"token": token})).status_code == 410
    # The admin sees who came with it, also after making other links and once the account is gone.
    assert (await _call(app, "POST", "/invites", boss, json={"note": "Bea"})).status_code == 201
    bea, used = (await _call(app, "GET", "/invites", boss)).json()
    assert (bea["note"], bea["used_by"], bea["used_at"]) == ("Bea", None, None)
    assert (used["note"], used["used_by"], used["account_exists"]) == ("Ana", "ana", True) and used["used_at"]
    # Only admins.
    for method, path in (("GET", "/invites"), ("POST", "/invites"), ("DELETE", "/invites/1")):
        assert (await _call(app, method, path, r.json()["access_token"], json={})).status_code == 403
    await _call(app, "DELETE", f"/users/{ana.id}", boss)
    assert [(i["used_by"], i["account_exists"]) for i in (await _call(app, "GET", "/invites", boss)).json()][1] == ("ana", False)
    await _call(app, "DELETE", f"/invites/{used['id']}", boss)
    assert [i["note"] for i in (await _call(app, "GET", "/invites", boss)).json()] == ["Bea"]


async def test_invite_expires_and_can_be_withdrawn(app, session):  # noqa: F811
    boss = await _boss(app)
    made = (await _call(app, "POST", "/invites", boss, json={"expires_in_hours": 1})).json()
    token = made["url"].split("/invite/")[1]
    await session.execute(update(Invite).values(expires_at=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)))
    await session.commit()
    body = {"token": token, "username": "ana", "password": "her-own-words"}
    assert (await _call(app, "POST", "/auth/invite/accept", json=body)).status_code == 410
    assert (await _call(app, "GET", "/invites", boss)).json() == []
    made = (await _call(app, "POST", "/invites", boss, json={})).json()
    await _call(app, "DELETE", f"/invites/{made['id']}", boss)
    body["token"] = made["url"].split("/invite/")[1]
    assert (await _call(app, "POST", "/auth/invite/check", json={"token": body["token"]})).status_code == 410
    for hours in (0, 366 * 24 + 1):
        assert (await _call(app, "POST", "/invites", boss, json={"expires_in_hours": hours})).status_code == 422
