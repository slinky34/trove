"""Send what people play to their Last.fm account.

The server's admin gets a free API key from Last.fm and saves it in Settings. Everyone then
connects an account of their own. Plays wait in the database until Last.fm has them, so
being offline loses nothing (Last.fm takes plays up to two weeks old).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import logging
from typing import Any

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trove import __version__
from trove.models import Play, UserIntegration

log = logging.getLogger(__name__)

PROVIDER = "lastfm"
API = "https://ws.audioscrobbler.com/2.0/"
OLDEST = dt.timedelta(days=13)
AT_ONCE = 50  # Last.fm's limit for one request
transport: httpx.AsyncBaseTransport | None = None  # replaced in tests
wake = asyncio.Event()
# Last.fm asks for fewer than two requests a second, everyone on this server together.
_turn = asyncio.Lock()
PAUSE = 0.6


class LastfmError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


async def app(session: AsyncSession) -> tuple[str, str]:
    from trove.sources import settings as source_settings

    cfg = await source_settings.load(session)
    return str(cfg.get("lastfm_api_key") or "").strip(), str(cfg.get("lastfm_api_secret") or "").strip()


def sign(params: dict[str, str], secret: str) -> str:
    return hashlib.md5(("".join(k + params[k] for k in sorted(params)) + secret).encode()).hexdigest()  # noqa: S324 - their scheme


async def call(key: str, secret: str, method: str, **params: str) -> dict[str, Any]:
    form = {"method": method, "api_key": key, **params}
    form |= {"api_sig": sign(form, secret), "format": "json"}
    async with _turn:
        async with httpx.AsyncClient(timeout=25, transport=transport, headers={"User-Agent": f"Trove/{__version__}"}) as http:
            r = await http.post(API, data=form)
        await asyncio.sleep(PAUSE)
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code != 200 or "error" in data:
        raise LastfmError(int(data.get("error") or 0), str(data.get("message") or f"Last.fm answered with an error ({r.status_code})"))
    return data


async def integration(session: AsyncSession, user_id: int) -> UserIntegration | None:
    return await session.scalar(select(UserIntegration).where(
        UserIntegration.user_id == user_id, UserIntegration.provider == PROVIDER))


async def connect(session: AsyncSession, user_id: int, token: str) -> str:
    key, secret = await app(session)
    if not key or not secret:
        raise LastfmError(0, "Last.fm isn't set up on this server")
    got = (await call(key, secret, "auth.getSession", token=token)).get("session") or {}
    if not got.get("key"):
        raise LastfmError(0, "Last.fm didn't confirm the sign-in")
    row = await integration(session, user_id) or UserIntegration(user_id=user_id, provider=PROVIDER)
    row.access_token, row.remote_username = got["key"], str(got.get("name") or "")[:128] or None
    row.sync_progress, row.enabled, row.last_error = False, True, None
    session.add(row)
    await session.commit()
    wake.set()
    return row.remote_username or ""


def _of(play: Play) -> dict[str, str]:
    out = {"artist": play.artist, "track": play.title, "timestamp": str(int(_utc(play.played_at).timestamp()))}
    return out | ({"album": play.album} if play.album else {})


def _utc(at: dt.datetime) -> dt.datetime:
    return at if at.tzinfo else at.replace(tzinfo=dt.UTC)


async def now_playing(session: AsyncSession, user_id: int, title: str, artist: str, album: str, duration: float) -> None:
    """Show a song as playing on their profile. Not worth an error when it fails."""
    row = await integration(session, user_id)
    key, secret = await app(session)
    if row is None or not row.enabled or not key or not secret:
        return
    try:
        await call(key, secret, "track.updateNowPlaying", sk=row.access_token, artist=artist, track=title,
                   **({"album": album} if album else {}), **({"duration": str(int(duration))} if duration else {}))
    except (LastfmError, httpx.HTTPError) as exc:
        log.info("Last.fm didn't take what's playing: %s", exc)


async def send_waiting() -> None:
    """Send every play that's waiting. Runs from the scheduler, and soon after each play."""
    from trove.db import get_sessionmaker

    async with get_sessionmaker()() as session:
        key, secret = await app(session)
        # Too old for Last.fm to take, or nobody to send them for any more.
        old = (Play.to_send.is_(True), Play.played_at < dt.datetime.now(dt.UTC) - OLDEST)
        if await session.scalar(select(Play.id).where(*old).limit(1)):
            await session.execute(update(Play).where(*old).values(to_send=False))
            await session.commit()
        if not key or not secret:
            return
        rows = list(await session.scalars(select(UserIntegration).where(
            UserIntegration.provider == PROVIDER, UserIntegration.enabled.is_(True))))
        for row in rows:
            await _send(session, row, key, secret)


async def _send(session: AsyncSession, row: UserIntegration, key: str, secret: str) -> None:
    user_id, token = row.user_id, row.access_token
    while True:
        plays = list(await session.scalars(select(Play).where(Play.user_id == user_id, Play.to_send.is_(True))
                                           .order_by(Play.played_at).limit(AT_ONCE)))
        if not plays:
            return
        form = {f"{k}[{i}]": v for i, p in enumerate(plays) for k, v in _of(p).items()}
        try:
            await call(key, secret, "track.scrobble", sk=token, **form)
        except LastfmError as exc:
            row.last_error = str(exc)[:300]
            if exc.code == 9:  # they took Trove's access away on Last.fm
                row.enabled = False
                row.last_error = "Last.fm has ended Trove's access. Connect it again."
            await session.commit()
            log.info("Last.fm didn't take plays: %s", exc)
            return
        except httpx.HTTPError as exc:
            log.info("couldn't reach Last.fm: %s", exc)
            return
        # It has seen them all. The few it ignores (no such artist, say) wouldn't go in later either.
        for p in plays:
            p.to_send = False
        row.last_error, row.last_sync_at = None, dt.datetime.now(dt.UTC)
        await session.commit()


async def worker() -> None:
    await asyncio.sleep(20)
    while True:
        wake.clear()
        try:
            await send_waiting()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("sending plays to Last.fm failed; will retry")
        try:
            await asyncio.wait_for(wake.wait(), timeout=600)
        except TimeoutError:
            pass
