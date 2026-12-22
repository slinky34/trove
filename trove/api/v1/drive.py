"""Connecting a Google Drive account. See trove/drive.py.

Starting returns Google's address to open. How the answer gets back to the person who
asked, and to nobody else, depends on where they started:

* In the browser, a cookie set at the start must come back with Google's answer.
* The apps send the hash of a secret they keep. They're handed a one-time code, and
  only that secret, sent by the same signed-in person, turns it into a connection.

Without this, someone could send you their own "connect" link and get your Drive.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from fastapi import APIRouter, Cookie, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from trove import drive
from trove.api.access import permissions
from trove.api.deps import current_session_user, current_user
from trove.config import get_settings
from trove.db import get_session
from trove.models import User

router = APIRouter(prefix="/drive", tags=["google drive"])

APP_URL = "trove://drive"
COOKIE = "trove_drive"
MINUTES = 10

# One process, so memory is enough: state -> what was started, code -> what Google gave.
_started: dict[str, dict[str, Any]] = {}
_granted: dict[str, dict[str, Any]] = {}


def _hash(value: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).rstrip(b"=").decode()


def _keep(store: dict[str, dict[str, Any]], entry: dict[str, Any]) -> str:
    now = time.time()
    for key in [k for k, e in store.items() if e["until"] < now]:
        del store[key]
    key = secrets.token_urlsafe(32)
    store[key] = {**entry, "until": now + MINUTES * 60}
    return key


def _take(store: dict[str, dict[str, Any]], key: str | None) -> dict[str, Any] | None:
    entry = store.pop(key or "", None)
    return entry if entry and entry["until"] >= time.time() else None


@asynccontextmanager
async def telling():
    """Turn what went wrong with Google into an answer the person can read."""
    try:
        yield
    except drive.DriveError as exc:
        raise HTTPException(409, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "The server couldn't reach Google") from exc


def address_problem() -> str | None:
    """Why Google would refuse this server's address, if it would."""
    url = urlparse(get_settings().external_url)
    host = url.hostname or ""
    if host == "localhost":
        return None
    if url.scheme != "https":
        return "Google only works with an https:// address. Set TROVE_EXTERNAL_URL to one."
    if ":" in host or host.replace(".", "").isdigit() or "." not in host:
        return "Google needs a domain name, not an IP address. Set TROVE_EXTERNAL_URL to one."
    return None


@router.get("")
async def status(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict[str, Any]:
    client_id, secret = await drive.client_config(session)
    row = await drive.integration(session, user.id)
    out: dict[str, Any] = {
        "available": bool(client_id and secret), "connected": row is not None and row.enabled,
        "account": row.remote_username if row else None, "error": row.last_error if row else None,
        "check_minutes": get_settings().drive_check_minutes,
    }
    if user.is_admin:
        out["redirect_uri"], out["problem"] = drive.redirect_uri(), address_problem()
    return out


class ConnectIn(BaseModel):
    # From the apps: base64url(SHA-256(verifier)), unpadded.
    challenge: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{43}$")


@router.post("/connect")
async def connect(body: ConnectIn, session: AsyncSession = Depends(get_session),
                  user: User = Depends(current_session_user)) -> JSONResponse:
    if not permissions(user)["own_libraries"]:
        raise HTTPException(403, "Your account isn't allowed to have libraries of its own")
    client_id, secret = await drive.client_config(session)
    if not client_id or not secret:
        raise HTTPException(409, "Google Drive isn't set up on this server yet. Ask its admin.")
    verifier, browser = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    state = _keep(_started, {"user": user.id, "verifier": verifier, "app": body.challenge, "browser": _hash(browser)})
    response = JSONResponse({"url": drive.consent_url(client_id, state, _hash(verifier))})
    if body.challenge is None:
        response.set_cookie(COOKIE, browser, max_age=MINUTES * 60, httponly=True, samesite="lax",
                            secure=get_settings().external_url.startswith("https://"), path="/api/v1/drive")
    return response


@router.get("/callback")
async def callback(code: str | None = Query(default=None), state: str | None = Query(default=None),
                   error: str | None = Query(default=None), trove_drive: str | None = Cookie(default=None),
                   session: AsyncSession = Depends(get_session)) -> RedirectResponse:
    started = _take(_started, state)
    app = bool(started and started["app"])

    def back(query: str) -> RedirectResponse:
        base = get_settings().external_url.rstrip("/") + "/#/my-libraries"
        return RedirectResponse(f"{APP_URL if app else base}?{query}", status_code=302)

    def failed(why: str) -> RedirectResponse:
        return back("error=" + quote(why[:300]))

    if started is None:
        return failed("That took too long. Try connecting again.")
    if error or not code:
        return failed("Google Drive wasn't connected" + ("" if error in (None, "access_denied") else f": {error}"))
    if not app and not secrets.compare_digest(_hash(trove_drive or ""), started["browser"]):
        return failed("This was started in a different browser. Start again here.")
    user = await session.get(User, started["user"])
    if user is None or not user.is_active:
        return failed("This account is disabled")
    try:
        grant = await drive.redeem(session, code, started["verifier"])
    except drive.DriveError as exc:
        return failed(str(exc))
    except httpx.HTTPError:
        return failed("The server couldn't reach Google")
    if app:
        return back("code=" + _keep(_granted, {"user": user.id, "app": started["app"], "grant": grant}))
    await drive.connect(session, user.id, grant)
    return back("connected=1")


class FinishIn(BaseModel):
    code: str
    verifier: str


@router.post("/finish")
async def finish(body: FinishIn, session: AsyncSession = Depends(get_session),
                 user: User = Depends(current_session_user)) -> dict[str, Any]:
    entry = _take(_granted, body.code)
    if entry is None:
        raise HTTPException(400, "That took too long. Try connecting again.")
    if entry["user"] != user.id or not secrets.compare_digest(_hash(body.verifier), entry["app"]):
        raise HTTPException(400, "This was started somewhere else. Try connecting again.")
    await drive.connect(session, user.id, entry["grant"])
    return {"connected": True, "account": entry["grant"]["email"]}


@router.delete("", status_code=204)
async def disconnect(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> None:
    await drive.disconnect(session, user.id)


@router.get("/folders")
async def folders(parent: str = Query(default="root", max_length=256), session: AsyncSession = Depends(get_session),
                  user: User = Depends(current_user)) -> list[dict[str, str]]:
    async with telling():
        return await drive.folders(session, user.id, parent)
