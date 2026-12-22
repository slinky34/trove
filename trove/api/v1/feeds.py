"""Private podcast feeds for audiobooks (Audiobookshelf's "Open RSS feed").

Paste the feed URL into any podcast app (Overcast, Pocket Casts, AntennaPod,
Apple Podcasts...) and listen there. Each file of the audiobook is an episode.

The URL carries a signed token tied to the user and item, so it works without a
login (podcast apps can't log in) but can't be guessed or reused for other
items. Settings → Account → "Reset feed links" invalidates every link the user
has handed out (the token includes a per-user nonce).
"""

from __future__ import annotations

import datetime as dt
import email.utils
import json
import secrets
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.api.deps import current_user
from trove.config import get_settings
from trove.db import get_session
from trove.models import Item, ItemCredit, MediaType, User

router = APIRouter(tags=["feeds"])

AUDIO_TYPES = {
    "mp3": "audio/mpeg", "m4a": "audio/mp4", "m4b": "audio/mp4", "aac": "audio/aac",
    "ogg": "audio/ogg", "opus": "audio/ogg", "flac": "audio/flac", "wav": "audio/wav",
}


def _prefs(user: User) -> dict[str, Any]:
    try:
        data = json.loads(user.preferences or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _nonce(user: User) -> str:
    return str(_prefs(user).get("feed_nonce") or "0")


def _token(user: User, item_id: int) -> str:
    return jwt.encode(
        {"typ": "feed", "u": user.id, "i": item_id, "n": _nonce(user)},
        get_settings().secret_key, algorithm="HS256",
    )


async def _feed_user(session: AsyncSession, token: str, item_id: int) -> User:
    try:
        data = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(404, "Feed not found") from exc
    if data.get("typ") != "feed" or data.get("i") != item_id:
        raise HTTPException(404, "Feed not found")
    user = await session.get(User, int(data.get("u") or 0))
    if user is None or not user.is_active or data.get("n") != _nonce(user):
        raise HTTPException(404, "Feed not found")
    from trove.api.access import bind_viewer

    return await bind_viewer(session, user)


def _base() -> str:
    return get_settings().external_url.rstrip("/") + "/api/v1"


@router.get("/items/{item_id}/feed-link")
async def feed_link(item_id: int, session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict[str, str]:
    from trove.api.access import check_item_async, require

    item = await session.get(Item, item_id)
    await check_item_async(session, user, item)
    if item.media_type != MediaType.AUDIOBOOK:
        raise HTTPException(400, "Feeds are for audiobooks")
    require(user, "download")
    return {"url": f"{_base()}/feeds/{item_id}.xml?t={_token(user, item_id)}"}


@router.post("/me/feeds/reset")
async def reset_feeds(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    db_user = await session.get(User, user.id)
    prefs = _prefs(db_user)
    prefs["feed_nonce"] = secrets.token_urlsafe(8)
    db_user.preferences = json.dumps(prefs)
    await session.commit()
    return {"reset": True}


@router.get("/feeds/{item_id}.xml")
async def item_feed(item_id: int, t: str = Query(...), session: AsyncSession = Depends(get_session)) -> Response:
    from trove.api.access import check_item_async

    user = await _feed_user(session, t, item_id)
    item = await session.get(
        Item, item_id, options=[selectinload(Item.files), selectinload(Item.credits).selectinload(ItemCredit.author)]
    )
    await check_item_async(session, user, item)
    from trove.api.access import require

    require(user, "download")  # revoking download stops feed links too
    files = sorted((f for f in item.files if not f.missing), key=lambda f: f.sequence)
    author = ", ".join(c.author.name for c in item.credits if c.role in ("author", "writer")) if item.credits else ""
    base = _base()
    cover = f"{base}/feeds/{item_id}/cover?t={t}"
    # Newest-first is what podcast apps expect; give later parts later dates so
    # apps list part 1 at the bottom and play in order.
    start = item.added_at or dt.datetime.now(dt.UTC)
    entries = []
    for n, f in enumerate(files):
        pub = email.utils.format_datetime(start + dt.timedelta(minutes=n))
        title = item.title if len(files) == 1 else f"{item.title} – Part {n + 1}"
        mime = AUDIO_TYPES.get(f.fmt.lower(), "audio/mpeg")
        url = f"{base}/feeds/{item_id}/file/{f.sequence}?t={t}"
        dur = int(f.duration_seconds or 0)
        entries.append(
            "<item>"
            f"<title>{escape(title)}</title>"
            f"<guid isPermaLink=\"false\">trove-{item.uuid}-{f.sequence}</guid>"
            f"<pubDate>{pub}</pubDate>"
            f"<enclosure url={quoteattr(url)} length=\"{f.size_bytes}\" type=\"{mime}\"/>"
            f"<itunes:duration>{dur}</itunes:duration>"
            f"<itunes:episode>{n + 1}</itunes:episode>"
            "</item>"
        )
    desc = escape((item.description or "")[:4000])
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">'
        "<channel>"
        f"<title>{escape(item.title)}</title>"
        f"<description>{desc}</description>"
        f"<itunes:author>{escape(author)}</itunes:author>"
        f"<itunes:image href={quoteattr(cover)}/>"
        "<itunes:type>serial</itunes:type>"
        "<itunes:block>Yes</itunes:block>"
        f"{''.join(reversed(entries))}"
        "</channel></rss>"
    )
    return Response(body, media_type="application/rss+xml")


@router.get("/feeds/{item_id}/file/{sequence}")
async def feed_file(item_id: int, sequence: int, t: str = Query(...),
                    session: AsyncSession = Depends(get_session)) -> FileResponse:
    from trove.api.access import check_item_async

    user = await _feed_user(session, t, item_id)
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    await check_item_async(session, user, item)
    from trove.api.access import require

    require(user, "download")  # revoking download stops feed links too
    f = next((f for f in item.files if f.sequence == sequence and not f.missing), None)
    if f is None or not Path(f.path).is_file():
        raise HTTPException(404)
    return FileResponse(f.path, media_type=AUDIO_TYPES.get(f.fmt.lower(), "audio/mpeg"))


@router.get("/feeds/{item_id}/cover")
async def feed_cover(item_id: int, t: str = Query(...), session: AsyncSession = Depends(get_session)) -> FileResponse:
    from trove.covers import cover_path

    user = await _feed_user(session, t, item_id)
    item = await session.get(Item, item_id)
    from trove.api.access import check_item_async

    await check_item_async(session, user, item)
    from trove.api.access import require

    require(user, "download")  # revoking download stops feed links too
    path = cover_path(item.cover_path)
    if path is None:
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")
