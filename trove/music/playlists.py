"""Playlists: adding songs, keeping their order, and filling the places of songs the
library didn't have yet."""

from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.access import music_condition
from trove.models import Playlist, PlaylistEntry, Track, User
from trove.music.matching import best_match, title_key

log = logging.getLogger(__name__)


def as_song(track: Track) -> dict:
    return {"id": track.id, "title": track.title, "artist": track.artist_name, "album": track.album.title,
            "duration": track.duration}


def entry_for(track: Track, position: int) -> PlaylistEntry:
    return PlaylistEntry(position=position, track_id=track.id, title=track.title, artist=track.artist_name,
                         album=track.album.title, duration=track.duration)


async def next_position(session: AsyncSession, playlist_id: int) -> int:
    top = await session.scalar(select(func.max(PlaylistEntry.position)).where(PlaylistEntry.playlist_id == playlist_id))
    return 0 if top is None else top + 1


async def candidates(session: AsyncSession, user: User, titles: set[str]) -> dict[str, list[dict]]:
    """Songs this person can play that go by any of these titles."""
    out: dict[str, list[dict]] = {}
    keys = sorted(titles)
    for i in range(0, len(keys), 400):
        rows = await session.scalars(select(Track).where(
            Track.match_key.in_(keys[i:i + 400]), Track.missing.is_(False), music_condition(user, Track)))
        for t in rows:
            out.setdefault(t.match_key, []).append(as_song(t))
    return out


async def match(session: AsyncSession, user: User, wanted: list[dict]) -> list[int | None]:
    """The song here for each one from elsewhere, or None."""
    found = await candidates(session, user, {title_key(w["title"]) for w in wanted})
    out: list[int | None] = []
    for w in wanted:
        hit = best_match(w, found.get(title_key(w["title"]), []))
        out.append(hit["id"] if hit else None)
    # A title spelled a little differently: look through what its artist has here.
    for i, w in enumerate(wanted):
        if out[i] is not None or not w.get("artist"):
            continue
        words = [x for x in title_key(w["title"]).split() if len(x) > 2]
        if not words:
            continue
        longest = max(words, key=len)
        rows = await session.scalars(select(Track).where(
            Track.match_key.contains(longest, autoescape=True), Track.missing.is_(False),
            music_condition(user, Track)).limit(200))
        hit = best_match(w, [as_song(t) for t in rows])
        out[i] = hit["id"] if hit else None
    return out


async def fill_waiting(session: AsyncSession) -> int:
    """After a scan: give waiting songs that have arrived their place in the playlist."""
    rows = (await session.execute(
        select(PlaylistEntry, Playlist.user_id).join(Playlist, Playlist.id == PlaylistEntry.playlist_id)
        .where(PlaylistEntry.track_id.is_(None), PlaylistEntry.removed.is_(False)))).all()
    by_user: dict[int, list[PlaylistEntry]] = {}
    for entry, user_id in rows:
        by_user.setdefault(user_id, []).append(entry)
    filled = 0
    for user_id, entries in by_user.items():
        user = await session.get(User, user_id)
        if user is None:
            continue
        wanted = [{"title": e.title, "artist": e.artist, "duration": e.duration} for e in entries]
        for entry, track_id in zip(entries, await match(session, user, wanted), strict=True):
            if track_id is not None:
                entry.track_id = track_id
                filled += 1
        await session.commit()
    if filled:
        log.info("%d playlist song(s) that were missing are here now", filled)
    return filled

