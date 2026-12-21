"""Signing in to the phone, tablet and Mac apps through the SSO provider."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

VERIFIER = "v" * 43
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
BASE = "/api/v1/auth/oidc"


@pytest.fixture
async def sso(client, monkeypatch):
    """A client against the real routes, with only the provider itself faked."""
    from trove.api.v1 import oidc
    from trove.config import get_settings

    s = get_settings()
    for key, value in {"oidc_issuer": "https://id.test", "oidc_client_id": "trove", "oidc_client_secret": "x",
                       "oidc_auto_register": True, "external_url": "http://trove.test"}.items():
        monkeypatch.setattr(s, key, value)

    async def discovery():
        return {"issuer": "https://id.test", "authorization_endpoint": "https://id.test/authorize",
                "token_endpoint": "https://id.test/token"}

    async def exchange_code(code, state):
        if code != "good":
            raise oidc.OidcError("The provider refused the sign-in")
        return {"sub": "abc", "preferred_username": "reader"}

    monkeypatch.setattr(oidc, "discovery", discovery)
    monkeypatch.setattr(oidc, "exchange_code", exchange_code)
    oidc._codes.clear()
    return client


async def start(client: httpx.AsyncClient, **params) -> str:
    r = await client.get(f"{BASE}/login", params=params)
    assert r.status_code == 302, r.text
    return parse_qs(urlsplit(r.headers["location"]).query)["state"][0]


async def finish(client: httpx.AsyncClient, **params) -> str:
    r = await client.get(f"{BASE}/callback", params=params)
    assert r.status_code == 302
    return r.headers["location"]


async def test_app_gets_a_code_only_it_can_use(sso):
    assert (await sso.get(f"{BASE}/config")).json()["app"] is True
    where = await finish(sso, code="good", state=await start(sso, app_challenge=CHALLENGE))
    assert where.startswith("trove://sso?code=")
    code = where.split("code=")[1]
    r = await sso.post(f"{BASE}/exchange", json={"code": code, "verifier": VERIFIER})
    assert r.status_code == 200 and r.json()["access_token"]
    # Once only.
    assert (await sso.post(f"{BASE}/exchange", json={"code": code, "verifier": VERIFIER})).status_code == 400


@pytest.mark.parametrize("body", [{}, {"verifier": "w" * 43}, {"verifier": ""}])
async def test_a_stolen_code_is_useless_and_spent(sso, body):
    where = await finish(sso, code="good", state=await start(sso, app_challenge=CHALLENGE))
    code = where.split("code=")[1]
    assert (await sso.post(f"{BASE}/exchange", json={"code": code, **body})).status_code == 400
    assert (await sso.post(f"{BASE}/exchange", json={"code": code, "verifier": VERIFIER})).status_code == 400


async def test_failures_go_back_to_the_app(sso):
    state = await start(sso, app_challenge=CHALLENGE)
    assert await finish(sso, code="bad", state=state) == "trove://sso?error=The%20provider%20refused%20the%20sign-in"
    assert await finish(sso, error="access_denied", state=state) == "trove://sso?error=access_denied"


async def test_another_browser_cannot_finish_it(sso):
    state = await start(sso, app_challenge=CHALLENGE)
    sso.cookies.clear()
    assert (await finish(sso, code="good", state=state)).startswith("trove://sso?error=")


async def test_the_web_app_is_unchanged(sso):
    where = await finish(sso, code="good", state=await start(sso))
    assert where.startswith("http://trove.test/#/login?sso=")
    r = await sso.post(f"{BASE}/exchange", json={"code": where.split("sso=")[1]})
    assert r.status_code == 200
    assert (await finish(sso, error="access_denied")).startswith("http://trove.test/#/login?sso_error=")
    assert (await finish(sso, code="good", state="nonsense")).startswith("http://trove.test/#/login?sso_error=")


@pytest.mark.parametrize("bad", ["short", "x" * 44, "x" * 42 + "=", "https://evil.test/" + "x" * 25])
async def test_odd_challenges_are_refused(sso, bad):
    assert (await sso.get(f"{BASE}/login", params={"app_challenge": bad})).status_code == 422
