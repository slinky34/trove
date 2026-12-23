"""Finding an album or an artist in Deezer, Apple Music and MusicBrainz, and using what
they say here.

* Nothing is ever written to the music files.
* What someone picks or types is locked: a scan leaves it alone. What is only filled in
  (a missing cover, year or genre) isn't, so better tags in the files still win.
* Looking up a whole library never changes a detail that is already there.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import __version__
from trove.models import Album, Library, MusicArtist, Track
from trove.music.matching import clean_title, first_of, key, title_key
from trove.music.scan import VARIOUS, MusicScanner, album_artists, say_as_file, set_picture
from trove.scanner.parsers.base import sort_title_for

log = logging.getLogger(__name__)

LABELS = {"deezer": "Deezer", "apple": "Apple Music", "musicbrainz": "MusicBrainz"}
SURE = 0.85  # used without anyone looking at it
NO_NAME = "Unknown Album"
transport: httpx.AsyncBaseTransport | None = None  # for tests
# Seconds between two questions, which is what each of them allows.
GAP = {"deezer": 0.12, "apple": 3.0, "musicbrainz": 1.1}
_locks = {name: asyncio.Lock() for name in GAP}
_last: dict[str, float] = {}


class Unreachable(Exception):
    """The site couldn't be asked. Says why, to be shown."""


@dataclass
class SongFound:
    title: str
    disc: int = 1
    number: int | None = None
    duration: float | None = None


@dataclass
class AlbumFound:
    source: str
    ref: str
    title: str
    artist: str
    year: int | None = None
    genre: str | None = None
    cover: str | None = None  # large
    thumb: str | None = None
    songs: int | None = None
    kind: str | None = None
    link: str | None = None
    score: float = 0.0
    tracks: list[SongFound] = field(default_factory=list)


@dataclass
class ArtistFound:
    source: str
    ref: str
    name: str
    picture: str | None = None
    thumb: str | None = None
    note: str | None = None
    score: float = 0.0


async def _ask(source: str, url: str, **params: Any) -> dict:
    async with _locks[source]:
        wait = _last.get(source, 0) + GAP[source] - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=20, transport=transport, follow_redirects=True, headers={
                    "user-agent": f"Trove/{__version__} (+https://github.com/slinky34/trove)"}) as client:
                r = await client.get(url, params=params)
                data = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError) as exc:
            raise Unreachable(f"{LABELS[source]} couldn't be reached. Try again in a moment.") from exc
        finally:
            _last[source] = time.monotonic()
    # Deezer says 200 and "Quota limit exceeded" inside.
    if r.status_code in (403, 429, 503) or (data.get("error") or {} if isinstance(data, dict) else {}).get("code") == 4:
        raise Unreachable(f"{LABELS[source]} wants fewer questions. Try again in a minute.")
    if r.status_code >= 400 and r.status_code != 404:
        raise Unreachable(f"{LABELS[source]} couldn't answer ({r.status_code}).")
    return data if isinstance(data, dict) else {}


def _year(text: Any) -> int | None:
    m = re.match(r"(1[89]\d\d|20\d\d)", str(text or ""))
    return int(m[1]) if m else None


# -- the three places ------------------------------------------------------------


def _deezer_picture(d: dict, name: str) -> tuple[str | None, str | None]:
    big = d.get(f"{name}_xl") or d.get(f"{name}_big")
    # Someone with no picture has an address without a number in it.
    if not big or f"/{name}//" in big or "/artist//" in big:
        return None, None
    return big, d.get(f"{name}_medium") or big


def _deezer(d: dict) -> AlbumFound:
    cover, thumb = _deezer_picture(d, "cover")
    genres = (d.get("genres") or {}).get("data") or []
    return AlbumFound("deezer", str(d.get("id") or ""), d.get("title") or "", (d.get("artist") or {}).get("name") or "",
                      _year(d.get("release_date")), genres[0].get("name") if genres else None, cover, thumb,
                      d.get("nb_tracks"), {"ep": "EP", "single": "Single"}.get(d.get("record_type") or ""), d.get("link"))


async def _deezer_search(title: str, artist: str | None) -> list[AlbumFound]:
    data = await _ask("deezer", "https://api.deezer.com/search/album", q=f"{artist or ''} {title}".strip()[:200], limit=10)
    return [_deezer(d) for d in data.get("data") or []]


async def _deezer_get(ref: str) -> AlbumFound | None:
    data = await _ask("deezer", f"https://api.deezer.com/album/{ref}")
    if not data.get("id"):
        return None
    out = _deezer(data)
    songs = await _ask("deezer", f"https://api.deezer.com/album/{ref}/tracks", limit=500)
    out.tracks = [SongFound(t.get("title") or "", t.get("disk_number") or 1, t.get("track_position"), t.get("duration"))
                  for t in songs.get("data") or []]
    return out


def _apple(d: dict) -> AlbumFound:
    title = d.get("collectionName") or ""
    kind = next((k for k in ("Single", "EP") if title.endswith(f" - {k}")), None)
    art = d.get("artworkUrl100")
    return AlbumFound(
        "apple", str(d.get("collectionId") or ""), title.removesuffix(f" - {kind}") if kind else title,
        d.get("artistName") or "", _year(d.get("releaseDate")), d.get("primaryGenreName"),
        re.sub(r"/\d+x\d+bb\.", "/1000x1000bb.", art) if art else None,
        re.sub(r"/\d+x\d+bb\.", "/250x250bb.", art) if art else None,
        d.get("trackCount"), kind, d.get("collectionViewUrl"))


async def _apple_search(title: str, artist: str | None) -> list[AlbumFound]:
    data = await _ask("apple", "https://itunes.apple.com/search", term=f"{artist or ''} {title}".strip()[:200],
                      entity="album", limit=10)
    return [_apple(d) for d in data.get("results") or [] if d.get("collectionId")]


async def _apple_get(ref: str) -> AlbumFound | None:
    data = await _ask("apple", "https://itunes.apple.com/lookup", id=ref, entity="song", limit=200)
    rows = data.get("results") or []
    album = next((d for d in rows if d.get("wrapperType") == "collection"), None)
    if album is None:
        return None
    out = _apple(album)
    out.tracks = [SongFound(d.get("trackName") or "", d.get("discNumber") or 1, d.get("trackNumber"),
                            (d.get("trackTimeMillis") or 0) / 1000 or None)
                  for d in rows if d.get("wrapperType") == "track"]
    return out


def _brainz(d: dict) -> AlbumFound:
    group = d.get("release-group") or {}
    credit = "".join(f"{c.get('name') or ''}{c.get('joinphrase') or ''}" for c in d.get("artist-credit") or [])
    genres = sorted(group.get("genres") or d.get("genres") or [], key=lambda g: -(g.get("count") or 0))
    count = d.get("track-count") or sum(m.get("track-count") or 0 for m in d.get("media") or []) or None
    art = f"https://coverartarchive.org/release-group/{group['id']}/front" if group.get("id") else None
    kind = group.get("primary-type")
    return AlbumFound("musicbrainz", d.get("id") or "", d.get("title") or "", credit,
                      _year(group.get("first-release-date")) or _year(d.get("date")),
                      genres[0]["name"].title() if genres else None, art and f"{art}-1200", art and f"{art}-250",
                      count, kind if kind in ("EP", "Single") else None, f"https://musicbrainz.org/release/{d.get('id')}")


def _quoted(text: str) -> str:
    return '"' + re.sub(r'["\\]', " ", text) + '"'


async def _brainz_search(title: str, artist: str | None) -> list[AlbumFound]:
    q = f"release:{_quoted(title)}" + (f" AND artist:{_quoted(artist)}" if artist else "")
    data = await _ask("musicbrainz", "https://musicbrainz.org/ws/2/release", query=q, fmt="json", limit=25)
    # One album was released many times over. One of each length is enough to choose from.
    out: dict[tuple, AlbumFound] = {}
    for d in data.get("releases") or []:
        found = _brainz(d)
        out.setdefault(((d.get("release-group") or {}).get("id"), found.songs), found)
    return list(out.values())


async def _brainz_get(ref: str) -> AlbumFound | None:
    data = await _ask("musicbrainz", f"https://musicbrainz.org/ws/2/release/{ref}",
                      inc="recordings+artist-credits+genres+release-groups", fmt="json")
    if not data.get("id"):
        return None
    out = _brainz(data)
    out.tracks = [SongFound(t.get("title") or "", m.get("position") or 1, t.get("position"), (t.get("length") or 0) / 1000 or None)
                  for m in data.get("media") or [] for t in m.get("tracks") or []]
    return out


SEARCH: dict[str, Callable[[str, str | None], Awaitable[list[AlbumFound]]]] = {
    "deezer": _deezer_search, "apple": _apple_search, "musicbrainz": _brainz_search}
GET: dict[str, Callable[[str], Awaitable[AlbumFound | None]]] = {
    "deezer": _deezer_get, "apple": _apple_get, "musicbrainz": _brainz_get}
REF = {"deezer": r"\d{1,20}", "apple": r"\d{1,20}", "musicbrainz": r"[0-9a-f-]{36}"}


async def get(source: str, ref: str) -> AlbumFound | None:
    if source not in GET or not re.fullmatch(REF[source], ref):
        return None
    return await GET[source](ref)


# -- choosing --------------------------------------------------------------------


def _close(a: str, b: str) -> float:
    return SequenceMatcher(None, key(a), key(b)).ratio()


def score(found: AlbumFound, title: str, artist: str | None, songs: int | None = None) -> float:
    """0 to 1: how surely this is that album."""
    name = _close(clean_title(found.title), clean_title(title)) * 0.9 + _close(found.title, title) * 0.1
    if artist and key(artist) != key(VARIOUS):
        name = name * 0.6 + _close(found.artist, artist) * 0.4
    if songs and found.songs:
        name -= min(0.1, abs(found.songs - songs) / max(found.songs, songs) * 0.2)
    return max(0.0, round(name, 3))


async def search(title: str, artist: str | None, songs: int | None = None,
                 sources: tuple[str, ...] = tuple(SEARCH)) -> tuple[list[AlbumFound], list[str]]:
    """Every album found, the likeliest first, and what couldn't be asked."""
    asked = await asyncio.gather(*(SEARCH[s](title, artist) for s in sources), return_exceptions=True)
    found: list[AlbumFound] = []
    problems: list[str] = []
    for source, got in zip(sources, asked, strict=True):
        if isinstance(got, Unreachable):
            problems.append(str(got))
        elif isinstance(got, BaseException):
            log.warning("music search on %s failed: %r", source, got)
            problems.append(f"{LABELS[source]} gave an answer Trove couldn't read.")
        else:
            found += got
    for f in found:
        f.score = score(f, title, artist, songs)
    return sorted((f for f in found if f.title and f.ref), key=lambda f: -f.score), problems


async def search_artists(name: str) -> list[ArtistFound]:
    data = await _ask("deezer", "https://api.deezer.com/search/artist", q=name[:200], limit=12)
    out = []
    for d in data.get("data") or []:
        big, small = _deezer_picture(d, "picture")
        n = d.get("nb_album") or 0
        out.append(ArtistFound("deezer", str(d.get("id")), d.get("name") or "", big, small,
                               f"{n:,} {'release' if n == 1 else 'releases'}" if n else None, _close(d.get("name") or "", name)))
    # Two people can have one name. The one more people follow comes first already.
    return sorted(out, key=lambda a: -a.score)


# -- using it --------------------------------------------------------------------


async def artist_called(session: AsyncSession, library_id: int, name: str) -> MusicArtist:
    """The artist with this name in this library, made when there is none."""
    k = key(name)[:512]
    here = select(MusicArtist).where(MusicArtist.library_id == library_id)
    row = (await session.scalar(here.where(MusicArtist.words == k).limit(1))
           or await session.scalar(here.where(MusicArtist.key == k)))
    if row is None:
        row = MusicArtist(library_id=library_id, name=name[:512], sort_name=sort_title_for(name)[:512], key=k)
        session.add(row)
        await session.flush()
    return row


async def belongs_to(session: AsyncSession, library_id: int, name: str) -> str:
    """The artist to put something under: for "Coco Jones & Leon Thomas" that's Coco Jones,
    once she's an artist here herself. Scans do the same."""
    if not (first := first_of(name)):
        return name
    known = await session.scalar(select(MusicArtist.name).where(
        MusicArtist.library_id == library_id, or_(MusicArtist.key == key(first[0])[:512], MusicArtist.words == key(first[0])[:512])).limit(1))
    return known or (first[0] if first[1] else name)


def _name_album(album: Album, title: str, artist: MusicArtist) -> None:
    album.title, album.sort_title = title[:1024], sort_title_for(title)[:1024]
    album.artist = artist
    album.artist_id = artist.id
    album.words = f"{key(artist.name)[:500]} {key(title)[:1000]}"


async def _songs(session: AsyncSession, album: Album) -> list[Track]:
    return list(await session.scalars(select(Track).where(Track.album_id == album.id)
                                      .order_by(Track.disc, Track.number.asc().nulls_last(), Track.path)))


async def set_album(session: AsyncSession, album: Album, *, title: str | None = None, artist: str | None = None) -> None:
    """Renames an album, and takes its artist's songs along to a new artist."""
    old = album.artist
    new = await artist_called(session, album.library_id, artist) if artist else old
    if new.id != old.id:
        for t in await _songs(session, album):
            if t.artist_id == old.id:
                t.artist_id, t.locked = new.id, True
                if key(t.artist_name) == key(old.name):
                    t.artist_name = new.name
    _name_album(album, title or album.title, new)
    album.locked = True


def pair_songs(mine: list[Track], theirs: list[SongFound]) -> list[tuple[Track, SongFound]]:
    """Which song is which: by name first, then by place when the length agrees."""

    def near(t: Track, s: SongFound, by: float) -> bool:
        return not s.duration or not t.duration or abs(s.duration - t.duration) <= by

    pairs, left = [], list(theirs)
    rest = []
    for t in mine:
        same = [s for s in left if title_key(s.title) == t.match_key and near(t, s, 15)]
        same.sort(key=lambda s: (s.disc != t.disc, s.number != t.number))
        if same:
            left.remove(same[0])
            pairs.append((t, same[0]))
        else:
            rest.append(t)
    for t in rest:
        hit = next((s for s in left if (s.disc, s.number) == (t.disc, t.number) and near(t, s, 5)), None)
        if hit is None:
            close = [(SequenceMatcher(None, title_key(s.title), t.match_key).ratio(), s) for s in left if near(t, s, 5)]
            best = max(close, key=lambda c: c[0], default=(0.0, None))
            hit = best[1] if best[0] >= 0.75 else None
        if hit is not None:
            left.remove(hit)
            pairs.append((t, hit))
    return pairs


async def apply(session: AsyncSession, album: Album, found: AlbumFound, picture: bytes | None,
                replace: bool, songs: bool = False) -> int:
    """Uses what was found. Without `replace` only what's missing. Returns how many songs changed."""
    changed = 0
    if replace:
        artist = await belongs_to(session, album.library_id, found.artist) if found.artist else None
        await set_album(session, album, title=found.title, artist=artist)
        album.year, album.genre = found.year or album.year, (found.genre or album.genre or "")[:128] or None
        if songs:
            for t, s in pair_songs(await _songs(session, album), found.tracks):
                now = (s.title[:1024], s.disc, s.number or t.number)
                if s.title and now != (t.title, t.disc, t.number):
                    t.title, t.disc, t.number = now
                    t.match_key, t.locked = title_key(s.title), True
                    changed += 1
    else:
        album.year = album.year or found.year
        album.genre = album.genre or (found.genre or "")[:128] or None
    if picture and (replace or not album.cover_path):
        await set_picture(album, picture)
    album.source = f"{found.source}:{found.ref}"
    album.checked_at = dt.datetime.now(dt.UTC)
    return changed


async def image(url: str | None) -> bytes | None:
    from trove.metadata.service import fetch_image

    return await fetch_image(url) if url else None


async def as_files_say(session: AsyncSession, album: Album) -> None:
    """Forgets what was chosen, and reads the album's own files again."""
    library = await session.get(Library, album.library_id)
    tracks = [t for t in await _songs(session, album) if not t.missing]
    scanner = MusicScanner(session, library, None, None, {}, set())

    def read() -> list:
        from trove.music import tags

        out = []
        for t in tracks:
            try:
                out.append((t, tags.read(Path(t.path), scanner.root)))
            except ValueError as exc:
                log.warning("can't read %s again: %s", t.path, exc)
        return out

    found = await asyncio.to_thread(read)
    if not found:
        raise Unreachable("None of this album's files can be read now. Is the drive connected?")
    owner = Counter(album_artists([s for _, s in found])).most_common(1)[0][0]
    title = Counter(s.album or NO_NAME for _, s in found).most_common(1)[0][0]
    folders = {Path(t.path).parent for t, _ in found}
    alone = len(folders) == 1 and await session.scalar(
        select(Track.id).where(Track.library_id == album.library_id, Track.album_id != album.id,
                               Track.path.startswith(f"{next(iter(folders))}/", autoescape=True)).limit(1)) is None
    picture = await scanner._picture(next(iter(folders)) if alone else None, Path(found[0][0].path))
    for t, song in found:
        t.locked = False
        whose = await belongs_to(session, album.library_id, song.main_artist)
        say_as_file(t, song, (await artist_called(session, album.library_id, whose)).id)
    _name_album(album, title, await artist_called(session, album.library_id, await belongs_to(session, album.library_id, owner)))
    years, genres = Counter(s.year for _, s in found if s.year), Counter(s.genre for _, s in found if s.genre)
    album.year = years.most_common(1)[0][0] if years else None
    album.genre = genres.most_common(1)[0][0] if genres else None
    album.locked, album.words, album.source, album.checked_at = False, None, None, None
    await set_picture(album, picture)


# -- a whole library -------------------------------------------------------------


async def _best(title: str, artist: str | None, songs: int) -> AlbumFound | None:
    """The album this surely is, or None. Apple is slow to ask, so only when Deezer doesn't know."""
    failed = 0
    for source in ("deezer", "apple"):
        found, problems = await search(title, artist, songs, (source,))
        failed += bool(problems)
        if found and found[0].score >= SURE and (not artist or _close(found[0].artist, artist) >= 0.8):
            return found[0]
    if failed == 2:
        raise Unreachable("Deezer and Apple Music can't be asked now.")
    return None


async def fill_library(session: AsyncSession, library: Library, again: bool = False, task: dict | None = None) -> int:
    """Finds missing covers, years, genres and pictures of artists. What has been looked
    for before is only looked for again with `again`."""
    from trove import activity

    lacking = or_(Album.cover_path.is_(None), Album.year.is_(None), Album.genre.is_(None))
    here = exists().where(Track.album_id == Album.id, Track.missing.is_(False))
    where = [Album.library_id == library.id, Album.locked.is_(False), Album.title != NO_NAME, lacking, here]
    whose = [MusicArtist.library_id == library.id, MusicArtist.picture_path.is_(None), MusicArtist.name != VARIOUS,
             exists().where(Album.artist_id == MusicArtist.id, here)]
    if not again:
        where.append(Album.checked_at.is_(None))
        whose.append(MusicArtist.checked_at.is_(None))
    albums = list(await session.scalars(select(Album.id).where(*where).order_by(Album.id)))
    people = list(await session.scalars(select(MusicArtist.id).where(*whose).order_by(MusicArtist.id)))
    done, failures = 0, 0
    for n, (table, row_id) in enumerate([*((Album, i) for i in albums), *((MusicArtist, i) for i in people)], 1):
        activity.check(task)
        if task is not None:
            task["progress"] = (n, len(albums) + len(people))
        row = await session.get(table, row_id, populate_existing=True)
        if row is None:
            continue
        # The answers can be slow, so nothing is held open in the database meanwhile.
        try:
            if table is Album:
                title, artist = row.title, None if row.artist.name == VARIOUS else row.artist.name
                count, bare = len(await _songs(session, row)), row.cover_path is None
                await session.commit()
                found = await _best(title, artist, count)
                if found and found.source == "deezer":  # its search has no year or genre
                    found = await get(found.source, found.ref) or found
                picture = await image(found.cover) if found and bare else None
                row = await session.get(Album, row_id, populate_existing=True)
                if row is None or row.locked:
                    continue
                if found:
                    await apply(session, row, found, picture, replace=False)
                    done += 1
                else:
                    row.checked_at = dt.datetime.now(dt.UTC)
            else:
                name = row.name
                await session.commit()
                who = next((a for a in await search_artists(name) if a.score >= 0.95), None)
                picture = await image(who.picture) if who else None
                row = await session.get(MusicArtist, row_id, populate_existing=True)
                if row is None:
                    continue
                if picture and not row.picture_path and await set_picture(row, picture):
                    row.source = f"{who.source}:{who.ref}"
                    done += 1
                row.checked_at = dt.datetime.now(dt.UTC)
            failures = 0
        except Unreachable as exc:
            failures += 1
            if failures == 5:
                log.warning("stopped looking up music: %s", exc)
                break
            await asyncio.sleep(min(30, 5 * failures) if transport is None else 0)
            continue
        await session.commit()
    return done
