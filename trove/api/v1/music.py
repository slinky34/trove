"""The music library: browsing, playing, favourites, play history and playlists."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.access import music_condition, owns_library, permissions, require
from trove.api.deps import current_user, current_user_or_query_token
from trove.covers import cover_path, resized
from trove.db import get_session
from trove.models import Album, MusicArtist, Play, Playlist, PlaylistEntry, Track, TrackLove, User
from trove.music import lastfm
from trove.music import playlists as lists
from trove.music.convert import FORMATS, CantConvert, converted
from trove.music.matching import fold

log = logging.getLogger(__name__)
router = APIRouter(prefix="/music", tags=["music"])

MEDIA_TYPES = {
    "mp3": "audio/mpeg", "m4a": "audio/mp4", "alac": "audio/mp4", "flac": "audio/flac", "ogg": "audio/ogg",
    "oga": "audio/ogg", "opus": "audio/ogg", "aac": "audio/aac", "wav": "audio/wav", "aiff": "audio/aiff",
    "aif": "audio/aiff", "wma": "audio/x-ms-wma",
}
LOSSLESS = {"flac", "alac", "wav", "aiff", "aif", "ape", "wv", "dsf"}


# -- shapes --------------------------------------------------------------------


def _cover(album: Album) -> str | None:
    """Changes with the picture, so apps can keep covers for good."""
    return Path(album.cover_path).stem[:12] if album.cover_path else None


def _picture(artist: MusicArtist) -> str | None:
    return Path(artist.picture_path).stem[:12] if artist.picture_path else None


def may_edit(user: User, library_id: int) -> bool:
    return owns_library(user, library_id) or permissions(user)["edit_metadata"]


def _album(a: Album) -> dict:
    return {"id": a.id, "title": a.title, "artist": a.artist.name, "artist_id": a.artist_id, "year": a.year,
            "genre": a.genre, "cover": _cover(a), "added_at": a.added_at}


def _track(t: Track, loved: set[int]) -> dict:
    return {
        "id": t.id, "title": t.title, "artist": t.artist_name, "artist_id": t.artist_id,
        "album": t.album.title, "album_id": t.album_id, "album_artist": t.album.artist.name,
        "cover": _cover(t.album), "disc": t.disc, "number": t.number, "year": t.year, "genre": t.genre,
        "duration": t.duration, "fmt": t.fmt, "bitrate": t.bitrate, "sample_rate": t.sample_rate,
        "bit_depth": t.bit_depth, "lossless": t.fmt in LOSSLESS, "size": t.size_bytes,
        "track_gain": t.track_gain, "album_gain": t.album_gain, "loved": t.id in loved, "missing": t.missing,
    }


async def _loved(session: AsyncSession, user: User, ids: list[int]) -> set[int]:
    out: set[int] = set()
    for i in range(0, len(ids), 500):
        out |= set(await session.scalars(select(TrackLove.track_id).where(
            TrackLove.user_id == user.id, TrackLove.track_id.in_(ids[i:i + 500]))))
    return out


async def _tracks(session: AsyncSession, user: User, tracks: list[Track]) -> list[dict]:
    loved = await _loved(session, user, [t.id for t in tracks])
    may = {lib: may_edit(user, lib) for lib in {t.library_id for t in tracks}}
    return [{**_track(t, loved), "can_edit": may[t.library_id]} for t in tracks]


def _here(user: User, table=Track):
    """What this person may see and can play now."""
    if table is Track:
        return and_(music_condition(user, Track), Track.missing.is_(False))
    # An album or artist is there when at least one of its songs is.
    if table is Album:
        songs = exists().where(Track.album_id == Album.id, Track.missing.is_(False))
    else:  # one list for all of them: asking artist by artist takes seconds in a big library
        songs = or_(MusicArtist.id.in_(select(Track.artist_id).where(Track.missing.is_(False))),
                    MusicArtist.id.in_(select(Album.artist_id).join(Track, Track.album_id == Album.id)
                                       .where(Track.missing.is_(False))))
    return and_(music_condition(user, table), songs)


def _words(q: str | None, *columns):
    """Every word has to be in one of the columns, which are all kept folded."""
    return and_(*(or_(*(c.contains(w, autoescape=True) for c in columns)) for w in fold(q).split()[:8]))


def _match_tracks(q: str):
    return _words(q, Track.match_key, func.lower(Track.title), func.lower(Track.artist_name), Album.key,
                  func.coalesce(Album.words, ""))


async def _get_track(session: AsyncSession, user: User, track_id: int) -> Track:
    t = await session.scalar(select(Track).where(Track.id == track_id, music_condition(user, Track)))
    if t is None:
        raise HTTPException(404, "Song not found")
    return t


# -- browsing ------------------------------------------------------------------


@router.get("/home")
async def home(limit: int = Query(20, ge=1, le=50), session: AsyncSession = Depends(get_session),
               user: User = Depends(current_user)) -> dict:
    """The first page of music: what's new, what was on lately, and what's played most."""
    here = _here(user, Album)
    new = await session.scalars(select(Album).where(here).order_by(Album.added_at.desc(), Album.id.desc()).limit(limit))
    heard = (select(Track.album_id, func.max(Play.played_at).label("at")).join(Play, Play.track_id == Track.id)
             .where(Play.user_id == user.id).group_by(Track.album_id).subquery())
    recent = await session.scalars(select(Album).join(heard, heard.c.album_id == Album.id).where(here)
                                   .order_by(heard.c.at.desc()).limit(limit))
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=90)
    most = await session.execute(
        select(MusicArtist, func.count(Play.id)).join(Track, Track.artist_id == MusicArtist.id)
        .join(Play, Play.track_id == Track.id)
        .where(music_condition(user, MusicArtist), Play.user_id == user.id, Play.played_at >= since)
        .group_by(MusicArtist.id).order_by(func.count(Play.id).desc()).limit(limit))
    count = {
        "songs": await session.scalar(select(func.count(Track.id)).where(_here(user))),
        "albums": await session.scalar(select(func.count(Album.id)).where(here)),
        "artists": await session.scalar(select(func.count(MusicArtist.id)).where(_here(user, MusicArtist))),
        "loved": await session.scalar(select(func.count(TrackLove.track_id)).join(Track, Track.id == TrackLove.track_id)
                                      .where(TrackLove.user_id == user.id, _here(user))),
    }
    top = [(a, n) for a, n in most.all()]
    covers = await _artist_covers(session, [a.id for a, _ in top])
    return {"added": [_album(a) for a in new], "recent": [_album(a) for a in recent],
            "artists": [{"id": a.id, "name": a.name, "plays": n, "cover": covers.get(a.id), "picture": _picture(a)} for a, n in top],
            "count": count}


async def _artist_covers(session: AsyncSession, ids: list[int]) -> dict[int, dict]:
    """A cover to stand in for each artist: their newest album's."""
    out: dict[int, dict] = {}
    rows = await session.scalars(select(Album).where(Album.artist_id.in_(ids), Album.cover_path.is_not(None))
                                 .order_by(Album.year.desc().nulls_last(), Album.id))
    for a in rows:
        out.setdefault(a.artist_id, {"album_id": a.id, "cover": _cover(a)})
    return out


@router.get("/artists")
async def artists(q: str | None = None, library_id: int | None = None, limit: int = Query(100, ge=1, le=500),
                  offset: int = Query(0, ge=0), session: AsyncSession = Depends(get_session),
                  user: User = Depends(current_user)) -> dict:
    """Artists with an album of their own. Guests on one song are found by searching."""
    where = [_here(user, MusicArtist)]
    where.append(_words(q, MusicArtist.key, func.coalesce(MusicArtist.words, "")) if q else exists().where(Album.artist_id == MusicArtist.id))
    if library_id:
        where.append(MusicArtist.library_id == library_id)
    total = await session.scalar(select(func.count(MusicArtist.id)).where(*where))
    rows = list(await session.scalars(select(MusicArtist).where(*where).order_by(func.lower(MusicArtist.sort_name), MusicArtist.id)
                                      .limit(limit).offset(offset)))
    ids = [a.id for a in rows]
    covers = await _artist_covers(session, ids)
    albums = dict((await session.execute(select(Album.artist_id, func.count(Album.id)).where(
        Album.artist_id.in_(ids), _here(user, Album)).group_by(Album.artist_id))).all())
    return {"total": total, "artists": [
        {"id": a.id, "name": a.name, "albums": albums.get(a.id, 0), "cover": covers.get(a.id), "picture": _picture(a)} for a in rows]}


@router.get("/artists/{artist_id}")
async def artist(artist_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    a = await session.scalar(select(MusicArtist).where(MusicArtist.id == artist_id, music_condition(user, MusicArtist)))
    if a is None:
        raise HTTPException(404, "Artist not found")
    newest = (Album.year.desc().nulls_last(), Album.sort_title)
    own = await session.scalars(select(Album).where(Album.artist_id == a.id, _here(user, Album)).order_by(*newest))
    on = await session.scalars(select(Album).where(
        Album.artist_id != a.id, _here(user, Album),
        exists().where(Track.album_id == Album.id, Track.artist_id == a.id, Track.missing.is_(False))).order_by(*newest))
    heard = (select(Play.track_id, func.count(Play.id).label("n")).where(Play.user_id == user.id)
             .group_by(Play.track_id).subquery())
    top = list(await session.scalars(select(Track).join(heard, heard.c.track_id == Track.id)
                                     .where(Track.artist_id == a.id, _here(user))
                                     .order_by(heard.c.n.desc(), Track.id).limit(10)))
    return {"id": a.id, "name": a.name, "picture": _picture(a), "can_edit": may_edit(user, a.library_id), "albums": [_album(x) for x in own], "appears_on": [_album(x) for x in on],
            "top": await _tracks(session, user, top)}


@router.get("/artists/{artist_id}/picture")
async def artist_picture(artist_id: int, w: int | None = Query(None, ge=64, le=800),
                         session: AsyncSession = Depends(get_session),
                         user: User = Depends(current_user_or_query_token)) -> Response:
    a = await session.scalar(select(MusicArtist).where(MusicArtist.id == artist_id, music_condition(user, MusicArtist)))
    return await _image(a.picture_path if a else None, w)


async def _image(stored: str | None, w: int | None) -> Response:
    path = cover_path(stored)
    if path is None:
        raise HTTPException(404, "No picture")
    if w:
        path = await asyncio.to_thread(resized, path, w)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=2592000"})


ALBUM_SORTS = {
    "title": (func.lower(Album.sort_title), Album.id),
    "artist": (func.lower(MusicArtist.sort_name), Album.year, Album.id),
    "added": (Album.added_at.desc(), Album.id.desc()),
    "year": (Album.year.desc().nulls_last(), Album.id),
    "random": (func.random(),),
}


@router.get("/albums")
async def albums(q: str | None = None, genre: str | None = None, library_id: int | None = None,
                 sort: Literal["title", "artist", "added", "year", "random"] = "title",
                 limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                 session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    where = [_here(user, Album)]
    if q:
        where.append(_words(q, Album.key, func.coalesce(Album.words, "")))
    if genre:
        where.append(Album.genre == genre)
    if library_id:
        where.append(Album.library_id == library_id)
    total = await session.scalar(select(func.count(Album.id)).where(*where))
    rows = await session.scalars(select(Album).join(MusicArtist, MusicArtist.id == Album.artist_id).where(*where)
                                 .order_by(*ALBUM_SORTS[sort]).limit(limit).offset(offset))
    return {"total": total, "albums": [_album(a) for a in rows]}


def _best_copies(tracks: list[Track]) -> list[Track]:
    """One of each song, when an album is there twice as FLAC and MP3."""
    best: dict[tuple, Track] = {}
    for t in tracks:
        k = (t.disc, t.number, t.match_key) if t.number is not None else (t.id,)
        old = best.get(k)
        if old is None or (t.fmt in LOSSLESS, t.bitrate or 0) > (old.fmt in LOSSLESS, old.bitrate or 0):
            best[k] = t
    keep = {t.id for t in best.values()}
    return [t for t in tracks if t.id in keep]


@router.get("/albums/{album_id}")
async def album(album_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    a = await session.scalar(select(Album).where(Album.id == album_id, music_condition(user, Album)))
    if a is None:
        raise HTTPException(404, "Album not found")
    rows = _best_copies(list(await session.scalars(
        select(Track).where(Track.album_id == a.id, Track.missing.is_(False))
        .order_by(Track.disc, Track.number.asc().nulls_last(), Track.path))))
    return {**_album(a), "can_edit": may_edit(user, a.library_id), "locked": a.locked, "source": a.source, "duration": sum(t.duration for t in rows), "tracks": await _tracks(session, user, rows)}


@router.get("/albums/{album_id}/cover")
async def album_cover(album_id: int, w: int | None = Query(None, ge=64, le=800),
                      session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user_or_query_token)) -> Response:
    a = await session.scalar(select(Album).where(Album.id == album_id, music_condition(user, Album)))
    return await _image(a.cover_path if a else None, w)


TRACK_SORTS = {
    "title": (func.lower(Track.title), Track.id),
    "artist": (func.lower(MusicArtist.sort_name), Album.year, Album.id, Track.disc, Track.number),
    "added": (Track.added_at.desc(), Track.id.desc()),
    "random": (func.random(),),
    "loved": (TrackLove.loved_at.desc(), Track.id),
}


@router.get("/tracks")
async def tracks(q: str | None = None, genre: str | None = None, library_id: int | None = None,
                 artist_id: int | None = None, loved: bool = False,
                 sort: Literal["title", "artist", "added", "random", "loved"] = "title",
                 limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
                 session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """Songs. `sort=random` is what shuffling the whole library plays."""
    if sort == "loved":
        loved = True
    where = [_here(user)]
    if q:
        where.append(_match_tracks(q))
    if genre:
        where.append(Track.genre == genre)
    if library_id:
        where.append(Track.library_id == library_id)
    if artist_id:
        where.append(or_(Track.artist_id == artist_id, Album.artist_id == artist_id))
    base = (select(Track).join(Album, Album.id == Track.album_id).join(MusicArtist, MusicArtist.id == Album.artist_id))
    if loved:
        base = base.join(TrackLove, and_(TrackLove.track_id == Track.id, TrackLove.user_id == user.id))
    base = base.where(*where)
    total = await session.scalar(select(func.count()).select_from(base.with_only_columns(Track.id).subquery()))
    rows = list(await session.scalars(base.order_by(*TRACK_SORTS[sort]).limit(limit).offset(offset)))
    return {"total": total, "tracks": await _tracks(session, user, rows)}


@router.get("/genres")
async def genres(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> list[dict]:
    rows = await session.execute(select(Track.genre, func.count(Track.id)).where(_here(user), Track.genre.is_not(None))
                                 .group_by(Track.genre).order_by(func.count(Track.id).desc()).limit(300))
    return [{"name": g, "songs": n} for g, n in rows.all()]


@router.get("/search")
async def search(q: str = Query(min_length=1, max_length=200), limit: int = Query(12, ge=1, le=50),
                 session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    if not fold(q):
        return {"artists": [], "albums": [], "tracks": []}
    found_artists = await artists(q=q, library_id=None, limit=limit, offset=0, session=session, user=user)
    found_albums = await albums(q=q, genre=None, library_id=None, sort="title", limit=limit, offset=0,
                                session=session, user=user)
    # Songs called that come before songs that are only on an album or by someone called that.
    named = _words(q, Track.match_key)
    rows = list(await session.scalars(
        select(Track).join(Album, Album.id == Track.album_id).where(_here(user), _match_tracks(q))
        .order_by(named.desc(), func.length(Track.match_key), Track.id).limit(limit * 2)))
    return {"artists": found_artists["artists"], "albums": found_albums["albums"],
            "tracks": await _tracks(session, user, rows)}


# -- playing -------------------------------------------------------------------


@router.get("/tracks/{track_id}/stream")
async def stream(track_id: int, to: str | None = Query(None, alias="as", description="mp3, aac or flac: convert to this"),
                 download: bool = False, session: AsyncSession = Depends(get_session),
                 user: User = Depends(current_user_or_query_token)) -> Response:
    """The song's file as it is, or converted for a player that can't play it."""
    if to is not None and to not in FORMATS:
        raise HTTPException(400, "Songs can be converted to mp3, aac or flac")
    t = await _get_track(session, user, track_id)
    if download:
        require(user, "download")
    path = Path(t.path)
    if t.missing or not path.is_file():
        raise HTTPException(410, "This song's file isn't there any more. Rescan the library.")
    kind, ext = MEDIA_TYPES.get(t.fmt, "application/octet-stream"), path.suffix
    if to and to != t.fmt:
        try:
            path = await converted(t, to)
        except CantConvert as exc:
            log.warning("couldn't convert %s to %s: %s", t.path, to, exc)
            raise HTTPException(502, "This song couldn't be converted") from exc
        ext, kind, _ = FORMATS[to]
    name = f"{t.artist_name} - {t.title}{ext}".replace("/", "_").replace("\\", "_")
    return FileResponse(path, media_type=kind, filename=name if download else None,
                        headers={"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=86400"})


@router.put("/tracks/{track_id}/love", status_code=204)
async def love(track_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> None:
    await _get_track(session, user, track_id)
    if await session.get(TrackLove, (user.id, track_id)) is None:
        session.add(TrackLove(user_id=user.id, track_id=track_id))
        await session.commit()


@router.delete("/tracks/{track_id}/love", status_code=204)
async def unlove(track_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> None:
    await session.execute(delete(TrackLove).where(TrackLove.user_id == user.id, TrackLove.track_id == track_id))
    await session.commit()


class PlayIn(BaseModel):
    track_id: int
    played_at: dt.datetime  # when it started
    seconds: float = Field(ge=0, le=86400)  # how much of it was heard


class PlaysIn(BaseModel):
    plays: list[PlayIn] = Field(max_length=500)


def counts(seconds: float, duration: float) -> bool:
    """Heard enough to be a play: half the song or four minutes, as Last.fm counts it."""
    return seconds >= 240 or (duration > 0 and seconds >= duration / 2 - 1)


@router.post("/plays")
async def add_plays(body: PlaysIn, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """Songs listened to. Several at once when a phone was offline; the same one sent twice counts once."""
    now = dt.datetime.now(dt.UTC)
    saved, seen = 0, set()
    account = await lastfm.integration(session, user.id)
    to_send = account is not None and account.enabled
    for p in body.plays:
        t = await session.scalar(select(Track).where(Track.id == p.track_id, music_condition(user, Track)))
        if t is None or not counts(p.seconds, t.duration):
            continue
        at = p.played_at if p.played_at.tzinfo else p.played_at.replace(tzinfo=dt.UTC)
        at = min(at.astimezone(dt.UTC), now).replace(microsecond=0)  # a phone's clock can be ahead
        if (t.id, at) in seen or await session.scalar(select(Play.id).where(
                Play.user_id == user.id, Play.track_id == t.id, Play.played_at == at)):
            continue
        seen.add((t.id, at))
        session.add(Play(user_id=user.id, track_id=t.id, title=t.title, artist=t.artist_name, album=t.album.title,
                         played_at=at, seconds=min(p.seconds, t.duration or p.seconds),
                         to_send=to_send and t.duration > 30))  # Last.fm doesn't take shorter ones
        saved += 1
    await session.commit()
    if saved and to_send:
        lastfm.wake.set()
    return {"saved": saved}


@router.get("/history")
async def history(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                  session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> list[dict]:
    plays = list(await session.scalars(select(Play).where(Play.user_id == user.id)
                                       .order_by(Play.played_at.desc(), Play.id.desc()).limit(limit).offset(offset)))
    ids = [p.track_id for p in plays if p.track_id]
    songs = {t["id"]: t for t in await _tracks(session, user, list(
        await session.scalars(select(Track).where(Track.id.in_(ids), _here(user)))))}
    return [{"id": p.id, "title": p.title, "artist": p.artist, "album": p.album, "played_at": _utc(p.played_at),
             "track": songs.get(p.track_id)} for p in plays]


def _utc(at: dt.datetime | None) -> dt.datetime | None:
    return at.replace(tzinfo=dt.UTC) if at and at.tzinfo is None else at


# -- playlists -----------------------------------------------------------------


class PlaylistIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(None, max_length=2000)
    shared: bool = False
    track_ids: list[int] = Field(default_factory=list, max_length=10_000)


class PlaylistPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=2000)
    shared: bool | None = None
    follow: bool | None = None


class TracksIn(BaseModel):
    track_ids: list[int] = Field(min_length=1, max_length=10_000)


class OrderIn(BaseModel):
    entry_ids: list[int] = Field(max_length=20_000)


async def _playlist(session: AsyncSession, user: User, playlist_id: int, change: bool = False) -> Playlist:
    p = await session.get(Playlist, playlist_id)
    if p is None or (p.user_id != user.id and not p.shared):
        raise HTTPException(404, "Playlist not found")
    if change and p.user_id != user.id:
        raise HTTPException(403, "Only the person who made this playlist can change it")
    return p


async def _summaries(session: AsyncSession, user: User, rows: list[Playlist]) -> list[dict]:
    ids = [p.id for p in rows]
    names = dict((await session.execute(select(User.id, func.coalesce(User.display_name, User.username))
                                        .where(User.id.in_({p.user_id for p in rows})))).all())
    live = and_(PlaylistEntry.playlist_id.in_(ids), PlaylistEntry.removed.is_(False))
    count = {i: (n, d or 0, w) for i, n, d, w in (await session.execute(
        select(PlaylistEntry.playlist_id, func.count(PlaylistEntry.id), func.sum(PlaylistEntry.duration),
               func.count(PlaylistEntry.id) - func.count(PlaylistEntry.track_id))
        .where(live).group_by(PlaylistEntry.playlist_id))).all()}
    # Up to four different covers, for the playlist's picture.
    covers: dict[int, list[dict]] = {}
    first = (select(PlaylistEntry.playlist_id, Track.album_id, func.min(PlaylistEntry.position).label("at"))
             .join(Track, Track.id == PlaylistEntry.track_id).where(live, _here(user))
             .group_by(PlaylistEntry.playlist_id, Track.album_id).subquery())
    turn = func.row_number().over(partition_by=first.c.playlist_id, order_by=first.c.at).label("turn")
    ranked = select(first.c.playlist_id, first.c.album_id, turn).subquery()
    found = await session.execute(select(ranked.c.playlist_id, Album).join(Album, Album.id == ranked.c.album_id)
                                  .where(ranked.c.turn <= 8, Album.cover_path.is_not(None)).order_by(ranked.c.turn))
    for pid, a in found.all():
        if len(covers.setdefault(pid, [])) < 4:
            covers[pid].append({"album_id": a.id, "cover": _cover(a)})
    return [{
        "id": p.id, "name": p.name, "description": p.description, "shared": p.shared, "mine": p.user_id == user.id,
        "owner": names.get(p.user_id), "source": p.source, "follow": p.follow,
        "can_follow": bool(p.source_ref) and not p.source_ref.startswith("file:"), "checked_at": _utc(p.checked_at),
        "last_error": p.last_error if p.user_id == user.id else None,
        "songs": count.get(p.id, (0, 0, 0))[0], "duration": count.get(p.id, (0, 0, 0))[1],
        "waiting": count.get(p.id, (0, 0, 0))[2], "covers": covers.get(p.id, []),
    } for p in rows]


@router.get("/playlists")
async def playlists(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> list[dict]:
    """Yours, then those others share."""
    rows = list(await session.scalars(select(Playlist).where(or_(Playlist.user_id == user.id, Playlist.shared.is_(True)))
                                      .order_by((Playlist.user_id != user.id), func.lower(Playlist.name), Playlist.id)))
    return await _summaries(session, user, rows)


async def _add(session: AsyncSession, user: User, playlist: Playlist, track_ids: list[int]) -> int:
    songs: dict[int, Track] = {}
    for i in range(0, len(track_ids), 500):
        songs |= {t.id: t for t in await session.scalars(select(Track).where(
            Track.id.in_(track_ids[i:i + 500]), music_condition(user, Track)))}
    at = await lists.next_position(session, playlist.id)
    added = 0
    for track_id in track_ids:
        if track_id in songs:
            entry = lists.entry_for(songs[track_id], at + added)
            entry.playlist_id = playlist.id
            session.add(entry)
            added += 1
    await session.commit()
    return added


@router.post("/playlists", status_code=201)
async def create_playlist(body: PlaylistIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(current_user)) -> dict:
    p = Playlist(user_id=user.id, name=body.name.strip() or "Playlist", description=body.description, shared=body.shared)
    session.add(p)
    await session.commit()
    if body.track_ids:
        await _add(session, user, p, body.track_ids)
    return (await _summaries(session, user, [p]))[0]


@router.get("/playlists/{playlist_id}")
async def playlist(playlist_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    p = await _playlist(session, user, playlist_id)
    entries = list(await session.scalars(select(PlaylistEntry).where(
        PlaylistEntry.playlist_id == p.id, PlaylistEntry.removed.is_(False)).order_by(PlaylistEntry.position, PlaylistEntry.id)))
    ids = list({e.track_id for e in entries if e.track_id})
    songs: list[Track] = []
    for i in range(0, len(ids), 500):
        songs += list(await session.scalars(select(Track).where(Track.id.in_(ids[i:i + 500]), _here(user))))
    by_id = {t["id"]: t for t in await _tracks(session, user, songs)}
    return {**(await _summaries(session, user, [p]))[0], "entries": [
        {"id": e.id, "title": e.title, "artist": e.artist, "album": e.album, "duration": e.duration,
         # No track: waiting for its file, or (`waiting` false) not there or not open to this person.
         "waiting": e.track_id is None, "track": by_id.get(e.track_id)} for e in entries]}


@router.patch("/playlists/{playlist_id}")
async def update_playlist(playlist_id: int, body: PlaylistPatch, session: AsyncSession = Depends(get_session),
                          user: User = Depends(current_user)) -> dict:
    p = await _playlist(session, user, playlist_id, change=True)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("follow") and (not p.source_ref or p.source_ref.startswith("file:")):
        raise HTTPException(400, "Only a playlist brought over from somewhere else can be followed")
    for field, value in changes.items():
        if value is not None or field == "description":
            setattr(p, field, value)
    await session.commit()
    return (await _summaries(session, user, [p]))[0]


@router.delete("/playlists/{playlist_id}", status_code=204)
async def delete_playlist(playlist_id: int, session: AsyncSession = Depends(get_session),
                          user: User = Depends(current_user)) -> None:
    p = await _playlist(session, user, playlist_id, change=True)
    await session.execute(delete(PlaylistEntry).where(PlaylistEntry.playlist_id == p.id))
    await session.execute(delete(Playlist).where(Playlist.id == p.id))
    await session.commit()


@router.post("/playlists/{playlist_id}/tracks")
async def add_to_playlist(playlist_id: int, body: TracksIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(current_user)) -> dict:
    p = await _playlist(session, user, playlist_id, change=True)
    return {"added": await _add(session, user, p, body.track_ids)}


@router.delete("/playlists/{playlist_id}/entries/{entry_id}", status_code=204)
async def remove_from_playlist(playlist_id: int, entry_id: int, session: AsyncSession = Depends(get_session),
                               user: User = Depends(current_user)) -> None:
    p = await _playlist(session, user, playlist_id, change=True)
    entry = await session.get(PlaylistEntry, entry_id)
    if entry is None or entry.playlist_id != p.id:
        raise HTTPException(404, "That song isn't in this playlist")
    if entry.source_key:
        entry.removed = True  # so following the original doesn't bring it back
    else:
        await session.delete(entry)
    await session.commit()


@router.put("/playlists/{playlist_id}/order", status_code=204)
async def order_playlist(playlist_id: int, body: OrderIn, session: AsyncSession = Depends(get_session),
                         user: User = Depends(current_user)) -> None:
    """Every song's place. Ones left out, added meanwhile on another device, go last."""
    p = await _playlist(session, user, playlist_id, change=True)
    entries = list(await session.scalars(select(PlaylistEntry).where(PlaylistEntry.playlist_id == p.id)
                                         .order_by(PlaylistEntry.position, PlaylistEntry.id)))
    place = {e: i for i, e in enumerate(body.entry_ids)}
    for i, e in enumerate(sorted(entries, key=lambda e: place.get(e.id, len(place)))):
        e.position = i
    await session.commit()
