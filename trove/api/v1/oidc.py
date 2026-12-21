"""Single sign-on with OpenID Connect (authorization code flow + PKCE).

Works with Authentik, Authelia, Keycloak, Pocket ID, Zitadel, Google, etc.
Register `<external_url>/api/v1/auth/oidc/callback` as the redirect URI.

Flow:
1. The login page links to `/auth/oidc/login`, which redirects to the provider.
   State, nonce and the PKCE verifier travel in a signed, short-lived `state`
   JWT, so nothing is kept on the server between the two legs.
2. The provider sends the browser back to `/auth/oidc/callback`. Trove swaps the
   code for tokens directly with the provider (over TLS, authenticated with the
   client secret, so the ID token's claims can be trusted without fetching keys,
   per OIDC Core 3.1.3.7), checks issuer, audience, nonce and expiry, and finds
   or creates the user.
3. Trove never puts its own tokens in a URL: it redirects to the app with a
   one-time code (valid 60 s) that the app trades for tokens via POST.

Trove's phone, tablet and Mac apps sign in the same way in a browser sheet. They
open `/auth/oidc/login?app_challenge=<S256 challenge>` and are sent back to
`trove://sso?code=...`. Another app could claim that scheme, so the code only
works together with the verifier the challenge was made from.

Users are matched only by the provider's subject id. An existing local account
is linked from Settings → Account (while signed in), never by e-mail or name,
so a provider account can't take over a local one.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import re
import secrets
import time
from typing import Any

import httpx
import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_admin, current_user
from trove.config import get_settings
from trove.db import get_session
from trove.models import User
from trove.schemas import TokenPair
from trove.security import hash_password

router = APIRouter(prefix="/auth/oidc", tags=["auth"])

_discovery: dict[str, Any] = {}
_discovery_at = 0.0
# one-time code -> (user id, expiry, the app's challenge if an app asked)
_codes: dict[str, tuple[int, float, str | None]] = {}

APP_URL = "trove://sso"
APP_CHALLENGE = r"^[A-Za-z0-9_-]{43}$"  # base64url of a SHA-256, unpadded


class OidcError(Exception):
    pass


def enabled() -> bool:
    s = get_settings()
    return bool(s.oidc_issuer and s.oidc_client_id and s.oidc_client_secret)


def _redirect_uri() -> str:
    return get_settings().external_url.rstrip("/") + "/api/v1/auth/oidc/callback"


def _app_url(fragment: str) -> str:
    return get_settings().external_url.rstrip("/") + "/#" + fragment


async def discovery() -> dict[str, Any]:
    global _discovery, _discovery_at
    if _discovery and time.time() - _discovery_at < 3600:
        return _discovery
    issuer = (get_settings().oidc_issuer or "").rstrip("/")
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        r = await client.get(f"{issuer}/.well-known/openid-configuration")
        r.raise_for_status()
        _discovery, _discovery_at = r.json(), time.time()
    return _discovery


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _sign_state(payload: dict[str, Any]) -> str:
    payload = {**payload, "exp": int(time.time()) + 600, "typ": "oidc-state"}
    return jwt.encode(payload, get_settings().secret_key, algorithm="HS256")


def _read_state(state: str) -> dict[str, Any]:
    try:
        data = jwt.decode(state, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise OidcError("The sign-in link expired. Try again.") from exc
    if data.get("typ") != "oidc-state":
        raise OidcError("Bad sign-in state")
    return data


BIND_COOKIE = "trove_oidc"


def _bind_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def authorize_url(link_user_id: int | None = None, app_challenge: str | None = None) -> tuple[str, str]:
    """(provider URL, browser-binding secret for the cookie)."""
    from urllib.parse import urlencode

    disco = await discovery()
    s = get_settings()
    verifier = _b64(secrets.token_bytes(32))
    nonce = _b64(secrets.token_bytes(16))
    # The state is only honoured in the browser holding this secret (cookie),
    # so a sign-in or account-link started by someone else can't be completed
    # in your browser (login CSRF / SSO-link hijack).
    bind = secrets.token_urlsafe(24)
    state = _sign_state({"v": verifier, "n": nonce, "link": link_user_id, "b": _bind_hash(bind), "app": app_challenge})
    params = {
        "response_type": "code",
        "client_id": s.oidc_client_id,
        "redirect_uri": _redirect_uri(),
        "scope": s.oidc_scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256",
    }
    return f"{disco['authorization_endpoint']}?{urlencode(params)}", bind


def _set_bind_cookie(response, bind: str) -> None:
    response.set_cookie(
        BIND_COOKIE, bind, max_age=600, httponly=True, samesite="lax",
        secure=get_settings().external_url.startswith("https://"), path="/api/v1/auth/oidc",
    )


async def exchange_code(code: str, state: dict[str, Any]) -> dict[str, Any]:
    """Code -> verified claims (ID token claims merged with userinfo)."""
    disco = await discovery()
    s = get_settings()
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            disco["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": _redirect_uri(),
                "code_verifier": state["v"],
            },
            auth=(s.oidc_client_id or "", s.oidc_client_secret or ""),
            headers={"Accept": "application/json"},
        )
        if r.status_code >= 400:
            raise OidcError(f"The provider refused the sign-in ({r.status_code}): {r.text[:200]}")
        tokens = r.json()
        id_token = tokens.get("id_token")
        if not id_token:
            raise OidcError("The provider sent no ID token (is the 'openid' scope set?)")
        claims = jwt.decode(id_token, options={"verify_signature": False})
        issuer = disco.get("issuer") or s.oidc_issuer
        if claims.get("iss", "").rstrip("/") != (issuer or "").rstrip("/"):
            raise OidcError("ID token from the wrong issuer")
        aud = claims.get("aud")
        if (aud if isinstance(aud, list) else [aud]).count(s.oidc_client_id) == 0:
            raise OidcError("ID token for a different client")
        if claims.get("nonce") != state["n"]:
            raise OidcError("Sign-in replay detected (nonce mismatch)")
        if int(claims.get("exp", 0)) < time.time() - 60:
            raise OidcError("ID token expired")
        if disco.get("userinfo_endpoint") and tokens.get("access_token"):
            try:
                u = await client.get(
                    disco["userinfo_endpoint"], headers={"Authorization": f"Bearer {tokens['access_token']}"}
                )
                if u.status_code == 200:
                    info = u.json()
                    if info.get("sub") == claims.get("sub"):
                        claims = {**info, **claims}
            except httpx.HTTPError:
                pass
    if not claims.get("sub"):
        raise OidcError("ID token has no subject")
    return claims


def _username_from(claims: dict[str, Any]) -> str:
    raw = claims.get("preferred_username") or (claims.get("email") or "").split("@")[0] or claims.get("name") or "user"
    name = re.sub(r"[^A-Za-z0-9_.\-@]+", "", str(raw))[:60]
    return name if len(name) >= 2 else f"user{secrets.randbelow(10**6)}"


def _is_admin(claims: dict[str, Any]) -> bool:
    group = get_settings().oidc_admin_group
    if not group:
        return False
    groups = claims.get("groups") or claims.get("roles") or []
    if isinstance(groups, str):
        groups = [groups]
    return group in groups


async def user_for(session: AsyncSession, claims: dict[str, Any], link_user_id: int | None) -> User:
    s = get_settings()
    subject = f"{(s.oidc_issuer or '').rstrip('/')}|{claims['sub']}"[:255]
    user = await session.scalar(select(User).where(User.oidc_subject == subject))
    if link_user_id is not None:
        target = await session.get(User, link_user_id)
        if target is None:
            raise OidcError("Account not found")
        if user is not None and user.id != target.id:
            raise OidcError("That SSO account is already linked to another Trove user")
        target.oidc_subject = subject
        await session.commit()
        return target
    if user is None:
        if not s.oidc_auto_register:
            raise OidcError("No Trove account is linked to this SSO login. Ask an admin to create one.")
        base = _username_from(claims)
        name, n = base, 2
        while await session.scalar(select(User.id).where(func.lower(User.username) == name.lower())):
            name, n = f"{base}{n}", n + 1
        first = (await session.scalar(select(func.count()).select_from(User))) == 0
        user = User(
            username=name,
            display_name=(claims.get("name") or None),
            password_hash=hash_password(secrets.token_urlsafe(32)),  # unusable for password login
            is_admin=first or _is_admin(claims),
            is_active=True,
            oidc_subject=subject,
        )
        session.add(user)
    elif s.oidc_admin_group:
        # Keep admin rights in step with the provider's group.
        user.is_admin = _is_admin(claims)
    if not user.is_active:
        raise OidcError("This account is disabled")
    user.last_login_at = dt.datetime.now(dt.UTC)
    await session.commit()
    await session.refresh(user)
    return user


def _one_time_code(user_id: int, app_challenge: str | None = None) -> str:
    now = time.time()
    for k in [k for k, entry in _codes.items() if entry[1] < now]:
        _codes.pop(k, None)
    code = secrets.token_urlsafe(24)
    _codes[code] = (user_id, now + 60, app_challenge)
    return code


# -- routes ------------------------------------------------------------------------


@router.get("/config")
async def oidc_config() -> dict[str, Any]:
    s = get_settings()
    return {"enabled": enabled(), "name": s.oidc_name, "only": bool(s.oidc_only and enabled()),
            "app": True}  # this server can hand a sign-in to the apps


@router.get("/login")
async def oidc_login(app_challenge: str | None = Query(default=None, pattern=APP_CHALLENGE)) -> RedirectResponse:
    if not enabled():
        raise HTTPException(404, "Single sign-on isn't set up")
    try:
        url, bind = await authorize_url(app_challenge=app_challenge)
        response = RedirectResponse(url, status_code=302)
        _set_bind_cookie(response, bind)
        return response
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Couldn't reach the SSO provider: {exc}") from exc


@router.post("/link")
async def oidc_link(user: User = Depends(current_user)) -> JSONResponse:
    """Start linking the signed-in account to an SSO login; returns the URL to open."""
    if not enabled():
        raise HTTPException(404, "Single sign-on isn't set up")
    url, bind = await authorize_url(link_user_id=user.id)
    response = JSONResponse({"url": url})
    _set_bind_cookie(response, bind)
    return response


@router.delete("/link", status_code=204)
async def oidc_unlink(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> None:
    u = await session.get(User, user.id)
    if u is not None:
        u.oidc_subject = None
        await session.commit()


@router.get("/callback")
async def oidc_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    trove_oidc: str | None = Cookie(default=None),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    from urllib.parse import quote

    st: dict[str, Any] = {}

    def failed(detail: str) -> RedirectResponse:
        said = quote(detail[:200])
        return RedirectResponse(f"{APP_URL}?error={said}" if st.get("app") else _app_url(f"/login?sso_error={said}"),
                                status_code=302)

    try:
        if state:
            st = _read_state(state)
        if error or not code or not state:
            return failed(error_description or error or "Sign-in was cancelled")
        if not trove_oidc or not secrets.compare_digest(_bind_hash(trove_oidc), str(st.get("b") or "")):
            raise OidcError("This sign-in was started in a different browser. Start it again here.")
        claims = await exchange_code(code, st)
        user = await user_for(session, claims, st.get("link"))
    except (OidcError, httpx.HTTPError, jwt.PyJWTError) as exc:
        return failed(str(exc))
    if st.get("link"):
        return RedirectResponse(_app_url("/settings?tab=account&sso=linked"), status_code=302)
    if st.get("app"):
        return RedirectResponse(f"{APP_URL}?code={_one_time_code(user.id, st['app'])}", status_code=302)
    return RedirectResponse(_app_url(f"/login?sso={_one_time_code(user.id)}"), status_code=302)


# -- settings (admins) --------------------------------------------------------------


@router.get("/settings")
async def sso_settings(_: User = Depends(current_admin)) -> dict[str, Any]:
    from trove import ssoconfig

    return {**ssoconfig.view(), "enabled": enabled()}


@router.put("/settings")
async def save_sso_settings(
    patch: dict[str, Any], session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> dict[str, Any]:
    from trove import ssoconfig

    try:
        await ssoconfig.save(session, patch)
    except ssoconfig.SsoConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {**ssoconfig.view(), "enabled": enabled()}


class TestIn(BaseModel):
    issuer: str


@router.post("/test")
async def test_issuer(body: TestIn, _: User = Depends(current_admin)) -> dict[str, Any]:
    """Fetch the provider's discovery document so a typo shows before anyone signs in."""
    from trove import ssoconfig

    try:
        issuer = ssoconfig._clean("oidc_issuer", body.issuer)
    except ssoconfig.SsoConfigError as exc:
        return {"ok": False, "detail": str(exc)}
    if not issuer:
        return {"ok": False, "detail": "Enter the issuer address first"}
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            r = await client.get(f"{issuer}/.well-known/openid-configuration")
        if r.status_code != 200:
            return {"ok": False, "detail": f"{issuer} answered {r.status_code}. Check the issuer address "
                                           "(Authentik needs the full /application/o/<slug> path)."}
        doc = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        return {"ok": False, "detail": f"Couldn't reach {issuer} from the Trove server: {exc}"}
    found = str(doc.get("issuer") or "").rstrip("/")
    if found != issuer:
        return {"ok": False, "detail": f"The provider calls itself {found}, not {issuer}. Use {found} as the issuer."}
    missing = [k for k in ("authorization_endpoint", "token_endpoint") if not doc.get(k)]
    if missing:
        return {"ok": False, "detail": "The provider's settings are missing " + ", ".join(missing)}
    pkce = "S256" in (doc.get("code_challenge_methods_supported") or ["S256"])
    return {"ok": True, "detail": "Found the provider." + ("" if pkce else " It doesn't list PKCE (S256) support, "
                                                            "so sign-in may fail.")}


class ExchangeIn(BaseModel):
    code: str
    verifier: str | None = None  # sent by the apps, which started with its challenge


@router.post("/exchange", response_model=TokenPair)
async def oidc_exchange(payload: ExchangeIn, session: AsyncSession = Depends(get_session)) -> TokenPair:
    from trove.api.v1.auth import _issue

    entry = _codes.pop(payload.code, None)
    if entry is None or entry[1] < time.time():
        raise HTTPException(400, "That sign-in link has expired. Try again.")
    if entry[2] is not None:
        made = _b64(hashlib.sha256((payload.verifier or "").encode()).digest())
        if not secrets.compare_digest(made, entry[2]):
            raise HTTPException(400, "That sign-in was started somewhere else. Try again.")
    user = await session.get(User, entry[0])
    if user is None or not user.is_active:
        raise HTTPException(403, "This account is disabled")
    return _issue(user)

