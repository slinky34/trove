"""Playlists from elsewhere, and Last.fm.

Spotify and Last.fm sign-ins come back to this server. A cookie set at the start must come
back too, so nobody can be sent a link that joins someone else's account to theirs.
"""

from __future__ import annotations

import asyncio
import secrets
from contextlib import asynccontextmanager
from typing import Any, Literal
from urllib.parse import quote, urlencode

import httpx
from fastapi import APIRouter, Cookie, Depends, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.access import music_condition
from trove.api.deps import current_session_user, current_user
from trove.api.v1.drive import _hash, _keep, _take
from trove.api.v1.music import _playlist, _summaries
from trove.config import get_settings
from trove.db import get_session
from trove.models import Play, Track, User, UserIntegration
from trove.music import bringing, elsewhere, lastfm

router = APIRouter(prefix="/music", tags=["music"])

COOKIE = "trove_music"
MINUTES = 10
MAX_FILE = 200 * 1024 * 1024

# One process, so memory is enough.
_started: dict[str, dict[str, Any]] = {}
_pins: dict[int, dict[str, Any]] = {}
_busy: set[int] = set()
_background: set[asyncio.Task] = set()


@asynccontextmanager
async def telling():
    try:
        yield
    except elsewhere.CantRead as exc:
        raise HTTPException(409, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "The server couldn't reach that service") from exc


@asynccontextmanager
async def alone(user: User):
    """One import at a time for each person: two of the same playlist would make it twice."""
    if user.id in _busy:
        raise HTTPException(409, "A playlist is still being brought over. Wait for it to finish.")
    _busy.add(user.id)
    try:
        yield
    finally:
        _busy.discard(user.id)


def _home() -> str:
    return get_settings().external_url.rstrip("/")


@router.get("/connections")
async def connections(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """What this person has connected, and what the server is set up for."""
    async def about(provider: str, available: bool) -> dict:
        row = await elsewhere.integration(session, user.id, provider)
        return {"available": available, "connected": row is not None and row.enabled,
                "account": row.remote_username if row else None, "error": row.last_error if row else None}

    out = {
        "plex": await about(elsewhere.PLEX, True),
        "spotify": await about(elsewhere.SPOTIFY, all(await elsewhere.spotify_app(session))),
        "lastfm": await about(lastfm.PROVIDER, all(await lastfm.app(session))),
    }
    if user.is_admin:
        url = _home()
        out["spotify"]["redirect_uri"] = elsewhere.spotify_redirect()
        out["spotify"]["problem"] = None if url.startswith(("https://", "http://127.0.0.1:", "http://[::1]:")) else (
            "Spotify only works with an https:// address. Set TROVE_EXTERNAL_URL to one.")
    return out


@router.delete("/connections/{provider}", status_code=204)
async def disconnect(provider: Literal["plex", "spotify", "lastfm"], session: AsyncSession = Depends(get_session),
                     user: User = Depends(current_session_user)) -> None:
    await session.execute(delete(UserIntegration).where(
        UserIntegration.user_id == user.id, UserIntegration.provider == provider))
    if provider == "lastfm":
        await session.execute(update(Play).where(Play.user_id == user.id, Play.to_send.is_(True)).values(to_send=False))
    await session.commit()


# -- signing in -------------------------------------------------------------------


@router.post("/plex/connect")
async def plex_connect(user: User = Depends(current_session_user)) -> dict:
    async with telling():
        pin = await elsewhere.plex_start()
    _pins[user.id] = pin
    return {"url": pin["url"]}


@router.post("/plex/finish")
async def plex_finish(session: AsyncSession = Depends(get_session), user: User = Depends(current_session_user)) -> dict:
    """Ask every couple of seconds while the person is at Plex."""
    pin = _pins.get(user.id)
    if pin is None:
        raise HTTPException(409, "Start connecting Plex again.")
    async with telling():
        got = await elsewhere.plex_finish(pin)
    if got is None:
        return {"connected": False}
    _pins.pop(user.id, None)
    await elsewhere.keep(session, user.id, elsewhere.PLEX, got["token"], got["name"])
    return {"connected": True, "account": got["name"]}


@router.post("/{service}/connect")
async def connect(service: Literal["spotify", "lastfm"], session: AsyncSession = Depends(get_session),
                  user: User = Depends(current_session_user)) -> JSONResponse:
    key, secret = await (elsewhere.spotify_app(session) if service == "spotify" else lastfm.app(session))
    if not key or not secret:
        raise HTTPException(409, "That isn't set up on this server yet. Ask its admin.")
    browser = secrets.token_urlsafe(24)
    state = _keep(_started, {"user": user.id, "service": service, "browser": _hash(browser)})
    if service == "spotify":
        url = elsewhere.spotify_consent(key, state)
    else:
        # Last.fm adds "?token=…" to this address itself, so what we need back goes in the path.
        url = "https://www.last.fm/api/auth/?" + urlencode({"api_key": key, "cb": f"{_home()}/api/v1/music/lastfm/callback/{state}"})
    response = JSONResponse({"url": url})
    response.set_cookie(COOKIE, browser, max_age=MINUTES * 60, httponly=True, samesite="lax",
                        secure=_home().startswith("https://"), path="/api/v1/music")
    return response


async def _back(session: AsyncSession, service: str, state: str | None, cookie: str | None, code: str | None) -> RedirectResponse:
    def to(query: str) -> RedirectResponse:
        return RedirectResponse(f"{_home()}/#/settings?tab=account&panel=integrations&{query}", status_code=302)

    started = _take(_started, state)
    if started is None or started["service"] != service:
        return to("error=" + quote("That took too long. Try connecting again."))
    if not secrets.compare_digest(_hash(cookie or ""), started["browser"]):
        return to("error=" + quote("This was started in a different browser. Start again here."))
    user = await session.get(User, started["user"])
    if user is None or not user.is_active:
        return to("error=" + quote("This account is disabled"))
    if not code:
        return to("error=" + quote("It wasn't connected."))
    try:
        if service == "spotify":
            await elsewhere.spotify_connect(session, user.id, code)
        else:
            await lastfm.connect(session, user.id, code)
    except (elsewhere.CantRead, lastfm.LastfmError) as exc:
        return to("error=" + quote(str(exc)[:300]))
    except httpx.HTTPError:
        return to("error=" + quote("The server couldn't reach that service"))
    return to("connected=" + service)


@router.get("/spotify/callback")
async def spotify_callback(code: str | None = Query(None), state: str | None = Query(None), trove_music: str | None = Cookie(None),
                           session: AsyncSession = Depends(get_session)) -> RedirectResponse:
    return await _back(session, "spotify", state, trove_music, code)


@router.get("/lastfm/callback/{state}")
@router.get("/lastfm/callback/{state}/", include_in_schema=False)
async def lastfm_callback(state: str, token: str | None = Query(None), trove_music: str | None = Cookie(None),
                          session: AsyncSession = Depends(get_session)) -> RedirectResponse:
    return await _back(session, "lastfm", state, trove_music, token)


# -- bringing playlists over --------------------------------------------------------


@router.get("/import/{source}")
async def there(source: Literal["plex", "spotify"], session: AsyncSession = Depends(get_session),
                user: User = Depends(current_session_user)) -> list[dict]:
    """The playlists in this person's Plex or Spotify."""
    row = await elsewhere.integration(session, user.id, source)
    if row is None:
        raise HTTPException(409, "Connect it first.")
    async with telling():
        try:
            return await (elsewhere.plex_lists(row) if source == "plex" else elsewhere.spotify_lists(session, row))
        except ValueError as exc:
            raise elsewhere.CantRead("It gave an answer Trove doesn't understand.") from exc


class ImportIn(BaseModel):
    # A public link, or a playlist from the list above.
    link: str | None = Field(None, max_length=2000)
    source: Literal["plex", "spotify"] | None = None
    ref: str | None = Field(None, max_length=300, pattern=r"^[A-Za-z0-9/_-]+$")
    # Look there every day for songs that were added or taken out.
    follow: bool = True


@router.post("/import")
async def bring(body: ImportIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_session_user)) -> dict:
    async with alone(user), telling():
        source, ref = (body.source, body.ref) if body.source and body.ref else elsewhere.parse_link(body.link or "")
        found = await elsewhere.read(session, user.id, source, ref)
        playlist, result = await bringing.put(session, user, found, body.follow)
    return {**result, "playlist": (await _summaries(session, user, [playlist]))[0]}


@router.post("/import/file")
async def bring_file(file: UploadFile, pick: list[str] = Form(default=[]), session: AsyncSession = Depends(get_session),
                     user: User = Depends(current_session_user)) -> dict:
    """The Music app's export. Without `pick`, says which playlists are in it."""
    if (file.size or 0) > MAX_FILE:
        raise HTTPException(413, "That file is too big to be a playlist or library export.")
    async with alone(user), telling():
        found = await asyncio.to_thread(elsewhere.apple_file, file.file)
        if not pick:
            return {"playlists": [{"ref": f.ref, "name": f.name, "songs": len(f.songs)} for f in found]}
        done = []
        for f in found:
            if f.ref in pick:
                playlist, result = await bringing.put(session, user, f)
                done.append({**result, "playlist": (await _summaries(session, user, [playlist]))[0]})
    return {"done": done}


@router.post("/playlists/{playlist_id}/check")
async def check_now(playlist_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_session_user)) -> dict:
    """Look for changes where this playlist came from, now."""
    p = await _playlist(session, user, playlist_id, change=True)
    if not p.source_ref or p.source_ref.startswith("file:"):
        raise HTTPException(400, "This playlist can't be checked. Bring it in again with a new file.")
    async with alone(user):
        result = await bringing.check(session, p.id)
    if result is None:
        raise HTTPException(409, p.last_error or "It couldn't be checked.")
    return {**result, "playlist": (await _summaries(session, user, [p]))[0]}


class NowIn(BaseModel):
    track_id: int


@router.post("/now", status_code=204)
async def now(body: NowIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> None:
    """A song has started: shown as playing now on the person's Last.fm."""
    row = await lastfm.integration(session, user.id)
    t = await session.get(Track, body.track_id) if row and row.enabled else None
    if t is None or await session.scalar(select(Track.id).where(
            Track.id == t.id, music_condition(user, Track))) is None:
        return
    task = asyncio.create_task(_tell(user.id, t.title, t.artist_name, t.album.title, t.duration))
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _tell(user_id: int, *song: Any) -> None:
    from trove.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        await lastfm.now_playing(session, user_id, *song)
