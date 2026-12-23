"""Bring a playlist over from somewhere else, and keep a followed one up to date."""

from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import Playlist, PlaylistEntry, User
from trove.music import elsewhere
from trove.music.playlists import match

log = logging.getLogger(__name__)

EVERY = dt.timedelta(hours=24)


def _keys(songs: list[dict]) -> list[str]:
    """Each song's id there. A song that's in the list twice needs two."""
    seen: dict[str, int] = {}
    out = []
    for s in songs:
        key = s["key"] or f"{s['title']}\0{s['artist']}\0{s['album']}"[:480]
        seen[key] = seen.get(key, 0) + 1
        out.append(key if seen[key] == 1 else f"{key}#{seen[key]}")
    return out


async def put(session: AsyncSession, user: User, found: elsewhere.Found, follow: bool | None = None) -> tuple[Playlist, dict]:
    """Make this playlist here, or bring the one made from it before up to date.

    New songs go in next to the ones they follow there, and ones taken out there go. Songs
    added here stay, and ones removed here don't come back.
    """
    playlist = await session.scalar(select(Playlist).where(
        Playlist.user_id == user.id, Playlist.source == found.source, Playlist.source_ref == found.ref))
    if playlist is None:
        playlist = Playlist(user_id=user.id, name=found.name[:255], source=found.source, source_ref=found.ref)
        session.add(playlist)
        await session.flush()
    entries = list(await session.scalars(select(PlaylistEntry).where(PlaylistEntry.playlist_id == playlist.id)
                                         .order_by(PlaylistEntry.position, PlaylistEntry.id)))
    keys = _keys(found.songs)
    known = {e.source_key: e for e in entries if e.source_key}
    gone = 0
    # Nothing at all, or only the start of it, says nothing about what's no longer there.
    if keys and not found.partial:
        still = set(keys)
        for e in [e for e in entries if e.source_key and e.source_key not in still]:
            entries.remove(e)
            await session.delete(e)
            gone += not e.removed
    new = [(k, s) for k, s in zip(keys, found.songs, strict=True) if k not in known]
    tracks = dict(zip([k for k, _ in new], await match(session, user, [s for _, s in new]), strict=True))
    order: dict[str | None, list[PlaylistEntry]] = {}  # new songs by the known one they follow
    after: str | None = None
    for key, song in zip(keys, found.songs, strict=True):
        if key in known:
            after = key
            continue
        entry = PlaylistEntry(playlist_id=playlist.id, position=0, track_id=tracks[key], title=song["title"], artist=song["artist"],
                              album=song["album"], duration=song["duration"], source_key=key)
        session.add(entry)
        order.setdefault(after, []).append(entry)
    placed = order.get(None, [])
    for e in entries:
        placed.append(e)
        placed += order.get(e.source_key, []) if e.source_key else []
    for i, e in enumerate(placed):
        e.position = i
    if follow is not None:
        playlist.follow = follow and not found.ref.startswith("file:")
    playlist.checked_at, playlist.last_error = dt.datetime.now(dt.UTC), None
    await session.commit()
    return playlist, {"added": len(new), "removed": gone, "here": sum(1 for t in tracks.values() if t), "note": found.note}


async def check_followed() -> None:
    """Look once a day whether followed playlists changed. Runs from the scheduler."""
    from trove.db import get_sessionmaker

    before = dt.datetime.now(dt.UTC) - EVERY
    async with get_sessionmaker()() as session:
        ids = list(await session.scalars(select(Playlist.id).where(
            Playlist.follow.is_(True), or_(Playlist.checked_at.is_(None), Playlist.checked_at < before)).order_by(Playlist.checked_at)))
    for pid in ids:
        async with get_sessionmaker()() as session:
            await check(session, pid)


async def check(session: AsyncSession, playlist_id: int) -> dict | None:
    playlist = await session.get(Playlist, playlist_id)
    user = await session.get(User, playlist.user_id) if playlist else None
    if playlist is None or user is None or not user.is_active or not playlist.source or not playlist.source_ref:
        return None
    source, ref, name = playlist.source, playlist.source_ref, playlist.name
    try:
        return (await put(session, user, await elsewhere.read(session, user.id, source, ref)))[1]
    except elsewhere.CantRead as exc:
        log.info("couldn't check the followed playlist %r: %s", name, exc)
        playlist.last_error, playlist.checked_at = str(exc), dt.datetime.now(dt.UTC)
        await session.commit()
        return None
