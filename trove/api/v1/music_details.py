"""Looking up and fixing the details, covers and pictures in the music library."""

from __future__ import annotations

import asyncio
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.access import music_condition, owns_library, require
from trove.api.deps import current_user
from trove.api.v1.music import album as album_out
from trove.api.v1.music import artist as artist_out
from trove.db import get_session
from trove.models import Album, MusicArtist, Track, User
from trove.music import details
from trove.music.matching import key, main_artist, title_key
from trove.music.scan import set_picture
from trove.scanner.parsers.base import sort_title_for

router = APIRouter(prefix="/music", tags=["music"])
BIGGEST = 15 * 1024 * 1024


async def _mine(session: AsyncSession, user: User, table, row_id: int):
    """The album, artist or song, if this person may change it."""
    row = await session.scalar(select(table).where(table.id == row_id, music_condition(user, table)))
    if row is None:
        raise HTTPException(404, f"{ {Album: 'Album', MusicArtist: 'Artist', Track: 'Song'}[table]} not found")
    if not owns_library(user, row.library_id):
        require(user, "edit_metadata")
    return row


async def _sent_image(request: Request) -> bytes:
    """An uploaded picture, or the one at {"url": …}."""
    if request.headers.get("content-type", "").startswith("application/json"):
        url = str((await request.json()).get("url") or "")
        if not url.startswith(("http://", "https://")):
            raise HTTPException(400, "Give the http(s) address of an image")
        data = await details.image(url)
    else:
        if int(request.headers.get("content-length") or 0) > BIGGEST:
            raise HTTPException(413, "That image is too big (15 MB at most)")
        data = await request.body()
    if not data or len(data) > BIGGEST:
        raise HTTPException(400, "That isn't a usable image (15 MB at most)")
    return data


async def _fetch(source: str, ref: str) -> details.AlbumFound:
    try:
        found = await asyncio.wait_for(details.get(source, ref), 45)
    except details.Unreachable as exc:
        raise HTTPException(502, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(504, "That took too long. Try again.") from exc
    if found is None:
        raise HTTPException(404, "That album isn't there any more. Search again.")
    return found


# -- albums --------------------------------------------------------------------


@router.get("/albums/{album_id}/matches")
async def album_matches(album_id: int, title: str | None = Query(None, max_length=300),
                        artist: str | None = Query(None, max_length=300),
                        session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    a = await _mine(session, user, Album, album_id)
    # An album that is here twice, as FLAC and MP3, still has each song once.
    songs = len({tuple(r) for r in await session.execute(select(Track.disc, Track.number, Track.match_key).where(
        Track.album_id == a.id, Track.missing.is_(False)))})
    title = (title or a.title).strip()
    artist = (a.artist.name if artist is None else artist).strip() or None
    if artist and key(artist) == key(details.VARIOUS):
        artist = None
    await session.commit()  # the answers can take a while
    found, problems = await details.search(title, artist, songs)
    return {"songs": songs, "problems": problems, "matches": [
        {**{k: v for k, v in asdict(f).items() if k != "tracks"}, "label": details.LABELS[f.source]} for f in found[:30]]}


class MatchIn(BaseModel):
    source: str = Field(max_length=20)
    ref: str = Field(max_length=64)
    replace: bool = True
    cover: bool = True
    songs: bool = False


@router.post("/albums/{album_id}/match")
async def use_match(album_id: int, body: MatchIn, session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict:
    a = await _mine(session, user, Album, album_id)
    bare = a.cover_path is None
    await session.commit()
    found = await _fetch(body.source, body.ref)
    wanted = body.cover and (body.replace or bare)
    picture = await details.image(found.cover) or await details.image(found.thumb) if wanted else None
    a = await _mine(session, user, Album, album_id)
    changed = await details.apply(session, a, found, picture, body.replace, body.songs)
    await session.commit()
    return {"songs_changed": changed, "cover": bool(picture), "no_cover": wanted and not picture,
            "album": await album_out(album_id, session, user)}


class AlbumPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=1024)
    artist: str | None = Field(None, min_length=1, max_length=512)
    year: int | None = Field(None, ge=1000, le=2999)
    genre: str | None = Field(None, max_length=128)
    locked: bool | None = None


@router.patch("/albums/{album_id}")
async def change_album(album_id: int, body: AlbumPatch, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> dict:
    a = await _mine(session, user, Album, album_id)
    given = body.model_fields_set
    title, artist = (body.title or "").strip(), (body.artist or "").strip()
    if ("title" in given and not title) or ("artist" in given and not artist):
        raise HTTPException(400, "An album needs a title and an artist")
    await details.set_album(session, a, title=title or None, artist=artist or None)
    if "year" in given:
        a.year = body.year
    if "genre" in given:
        a.genre = (body.genre or "").strip() or None
    if body.locked is not None:
        a.locked = body.locked
    await session.commit()
    return await album_out(album_id, session, user)


@router.post("/albums/{album_id}/cover")
async def change_cover(album_id: int, request: Request, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> dict:
    await _mine(session, user, Album, album_id)
    await session.commit()
    data = await _sent_image(request)
    a = await _mine(session, user, Album, album_id)
    if not await set_picture(a, data):
        raise HTTPException(400, "That isn't an image Trove can read")
    a.locked = True
    await session.commit()
    return await album_out(album_id, session, user)


@router.post("/albums/{album_id}/reset")
async def reset_album(album_id: int, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict:
    """Back to what the files say, for the album and its songs."""
    a = await _mine(session, user, Album, album_id)
    try:
        await details.as_files_say(session, a)
    except details.Unreachable as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return await album_out(album_id, session, user)


# -- artists -------------------------------------------------------------------


@router.get("/artists/{artist_id}/matches")
async def artist_matches(artist_id: int, name: str | None = Query(None, max_length=300),
                         session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    a = await _mine(session, user, MusicArtist, artist_id)
    name = (name or a.name).strip()
    await session.commit()
    try:
        found = await details.search_artists(name)
    except details.Unreachable as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"matches": [{**asdict(f), "label": details.LABELS[f.source]} for f in found if f.picture]}


class ArtistPatch(BaseModel):
    name: str = Field(min_length=1, max_length=512)


@router.patch("/artists/{artist_id}")
async def change_artist(artist_id: int, body: ArtistPatch, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_user)) -> dict:
    """Renames an artist. A name another one here has already puts the two together."""
    a = await _mine(session, user, MusicArtist, artist_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "An artist needs a name")
    old = a.name
    other = await details.artist_called(session, a.library_id, name) if key(name) not in (a.key, a.words) else a
    songs = (Track.library_id == a.library_id, Track.artist_id == a.id)
    if other.id != a.id:
        for album in list(await session.scalars(select(Album).where(Album.artist_id == a.id))):
            await details.set_album(session, album, artist=name)
        # A song's own main artist may be this one on albums by somebody else.
        await session.execute(update(Track).where(*songs, Track.artist_name == old)
                              .values(artist_name=other.name, artist_id=other.id, locked=True)
                              .execution_options(synchronize_session=False))
        await session.execute(update(Track).where(*songs).values(artist_id=other.id, locked=True)
                              .execution_options(synchronize_session=False))
        other.picture_path, a.picture_path = other.picture_path or a.picture_path, None if not other.picture_path else a.picture_path
    else:
        a.name, a.sort_name, a.words, a.locked = name, sort_title_for(name)[:512], key(name)[:512], True
        await session.execute(update(Track).where(*songs, Track.artist_name == old).values(artist_name=name)
                              .execution_options(synchronize_session=False))
        for album in await session.scalars(select(Album).where(Album.artist_id == a.id)):
            album.words = f"{key(name)[:500]} {key(album.title)[:1000]}"
    found = other.id
    await session.commit()
    for row in list(session):  # the updates above went past what's loaded
        if isinstance(row, (Album, MusicArtist, Track)):
            session.expire(row)
    return await artist_out(found, session, user)


@router.post("/artists/{artist_id}/picture")
async def change_picture(artist_id: int, request: Request, session: AsyncSession = Depends(get_session),
                         user: User = Depends(current_user)) -> dict:
    await _mine(session, user, MusicArtist, artist_id)
    await session.commit()
    data = await _sent_image(request)
    a = await _mine(session, user, MusicArtist, artist_id)
    if not await set_picture(a, data):
        raise HTTPException(400, "That isn't an image Trove can read")
    await session.commit()
    return await artist_out(artist_id, session, user)


# -- songs ---------------------------------------------------------------------


class TrackPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=1024)
    artist: str | None = Field(None, min_length=1, max_length=1024)
    disc: int | None = Field(None, ge=1, le=999)
    number: int | None = Field(None, ge=0, le=9999)
    genre: str | None = Field(None, max_length=128)


@router.patch("/tracks/{track_id}")
async def change_track(track_id: int, body: TrackPatch, session: AsyncSession = Depends(get_session),
                       user: User = Depends(current_user)) -> dict:
    t = await _mine(session, user, Track, track_id)
    if title := (body.title or "").strip():
        t.title, t.match_key = title, title_key(title)
    if (name := (body.artist or "").strip()) and name != t.artist_name:
        t.artist_name = name
        t.artist_id = (await details.artist_called(session, t.library_id, main_artist(name))).id
    if body.disc:
        t.disc = body.disc
    if "number" in body.model_fields_set:
        t.number = body.number
    if "genre" in body.model_fields_set:
        t.genre = (body.genre or "").strip() or None
    t.locked = True
    album_id = t.album_id
    await session.commit()
    return await album_out(album_id, session, user)
