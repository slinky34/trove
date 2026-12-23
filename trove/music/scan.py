"""Scanning a music folder into artists, albums and songs.

* Works a folder at a time. When any song in a folder is new or changed, all of it is
  read again, because one song alone can't say whether its album is a compilation.
* An album is its artist and its title, wherever its files are, so discs in folders of
  their own come together.
* A file that moved keeps its favourites and plays: it is recognised by its song, album
  and length.
* "Coco Jones; COLORS" and "Coco Jones & Leon Thomas" go under Coco Jones, once she is
  an artist here herself. Each song still says who is on it.
* Details someone chose or fixed (`locked`) stay when their files are read again.
* A file that is gone is marked missing and forgotten a month later. A folder that is
  suddenly empty is taken for a drive that isn't connected, and nothing is changed.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import logging
import os
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import delete, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trove.config import get_settings
from trove.covers import delete_cover, store_cover
from trove.models import Album, Library, MusicArtist, ScanJob, Track, TrackLove
from trove.music import tags as songtags
from trove.music.matching import first_of, key, title_key
from trove.scanner.parsers.base import sort_title_for
from trove.scanner.walker import _find_sidecar_cover, _keep_file, _people_root, _subdirs

log = logging.getLogger(__name__)

VARIOUS = "Various Artists"
_VARIOUS = {"various artists", "various", "va", "v a"}
KEEP_MISSING = dt.timedelta(days=30)
READ_TIMEOUT = 60  # seconds for one file
# Files that couldn't be read, as they were then: one of them mustn't get its whole folder
# read again on every scan.
_broken: dict[str, tuple[float, int]] = {}


class NothingThere(Exception):
    """The folder is empty but the library isn't."""


def _walk(root: Path) -> dict[Path, list[Path]]:
    people = _people_root()
    found: dict[Path, list[Path]] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(_subdirs(dirpath, dirnames, people))
        here = Path(dirpath)
        songs = [here / n for n in sorted(filenames)
                 if _keep_file(n) and Path(n).suffix.lower() in songtags.EXTENSIONS]
        if songs:
            found[here] = songs
    return found


def _stat(path: Path) -> tuple[float, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime, st.st_size


def _sidecar(folder: Path, root: Path) -> Path | None:
    """cover.jpg beside the songs, or above them when they're in a disc's folder."""
    look = [folder]
    if songtags.DISC_FOLDER.match(folder.name) and folder != root and folder.parent != root:
        look.append(folder.parent)
    for place in look:
        try:
            if hit := _find_sidecar_cover(place, os.listdir(place)):
                return hit
            fronts = [n for n in os.listdir(place) if n.lower().rsplit(".", 1)[0] in ("front", "album", "albumart")
                      and n.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
            if fronts:
                return place / sorted(fronts)[0]
        except OSError:
            continue
    return None


def album_artists(songs: list[songtags.SongTags]) -> list[str]:
    """Whose album each song in one folder is on, for those whose tags don't say."""
    groups: dict[str, list[songtags.SongTags]] = defaultdict(list)
    for s in songs:
        groups[key(s.album)].append(s)
    named: dict[str, str] = {}
    for album, group in groups.items():
        given = Counter(s.album_artist for s in group if s.album_artist)
        if given:
            named[album] = given.most_common(1)[0][0]
            continue
        main = Counter(key(s.main_artist) for s in group)
        top, count = main.most_common(1)[0]
        if any(s.compilation for s in group) or (len(main) > 1 and count * 2 <= len(group)):
            named[album] = VARIOUS
        else:
            named[album] = next(s.main_artist for s in group if key(s.main_artist) == top)
    out = []
    for s in songs:
        # Songs with no album at all belong to whoever sings them.
        name = s.album_artist or (named[key(s.album)] if s.album else s.main_artist)
        out.append(VARIOUS if key(name) in _VARIOUS else name)
    return out


def say_as_file(track: Track, song: songtags.SongTags, singer: int) -> None:
    """The details in the file itself. `singer` is the artist's id."""
    track.artist_id = singer
    track.artist_name, track.title, track.match_key = song.artist, song.title, title_key(song.title)
    track.disc, track.number, track.year, track.genre = song.disc, song.number, song.year, song.genre


async def set_picture(row: Album | MusicArtist, data: bytes | None) -> bool:
    """Gives an album its cover, or an artist their picture. False when it isn't an image."""
    if not data:
        return False
    column, kind = ("cover_path", "") if isinstance(row, Album) else ("picture_path", "artist ")
    old = getattr(row, column)
    # Named after what's in it, so a changed cover has a new address and isn't cached.
    name = hashlib.sha1(f"{kind}{row.id}:".encode() + data).hexdigest()
    if old and Path(old).stem == name:
        return True
    stored = await asyncio.to_thread(store_cover, name, data)
    if not stored:
        return False
    delete_cover(old)
    setattr(row, column, stored)
    return True


class MusicScanner:
    def __init__(self, session: AsyncSession, library: Library, job: ScanJob, stats, current: dict, cancel: set) -> None:
        self.session, self.library, self.job, self.stats = session, library, job, stats
        self.current, self.cancel = current, cancel
        self.root = Path(library.path)
        self.artists: dict[str, int] = {}
        self.albums: dict[str, Album] = {}

    async def run(self) -> None:
        from trove.scanner.service import ScanCancelled

        session, library = self.session, self.library
        folders = await asyncio.to_thread(_walk, self.root)
        known = {t.path: t for t in await session.scalars(
            select(Track).where(Track.library_id == library.id).execution_options(populate_existing=True))}
        if known and not folders and any(not t.missing for t in known.values()):
            raise NothingThere(f"No music found in {self.root}. Is the drive connected? Nothing was changed.")
        total = sum(len(f) for f in folders.values())
        log.info("scan %s: %d song(s) under %s", library.name, total, self.root)
        self.job.message = f"of {total}"
        await session.commit()

        there = {str(p) for songs in folders.values() for p in songs}
        self.moved: dict[tuple, list[Track]] = defaultdict(list)
        gone = [t for path, t in known.items() if path not in there]
        self.sizes: dict[tuple, list[Track]] = defaultdict(list)
        for t in gone:
            self.moved[(t.match_key, key(t.album.title))].append(t)
            self.sizes[(t.size_bytes, round(t.duration, 1))].append(t)
        self.artists = {k: i for i, k in (await session.execute(
            select(MusicArtist.id, MusicArtist.key).where(MusicArtist.library_id == library.id))).all()}
        self.renamed = dict((await session.execute(select(MusicArtist.id, MusicArtist.name).where(
            MusicArtist.library_id == library.id, MusicArtist.locked.is_(True)))).all())
        self.albums = {a.key: a for a in await session.scalars(select(Album).where(Album.library_id == library.id))}

        todo = list(folders.items())
        step = max(1, get_settings().scan_workers)
        for i in range(0, len(todo), step):
            batch = todo[i:i + step]
            # Files are read several folders at once; the database is written one at a time.
            read = await asyncio.gather(*(self._read(folder, songs, known) for folder, songs in batch))
            for (folder, songs), found in zip(batch, read, strict=True):
                self.current[library.id] = folder.name
                if found:
                    await self._store(folder, found, known)
                self.stats.files_seen += len(songs)
                self.job.files_seen = self.stats.files_seen
                await session.commit()
                if library.id in self.cancel:
                    raise ScanCancelled()
        await self._forget([t for t in gone if t.path not in there])
        await self._join()
        await self._tidy()

    async def _read(self, folder: Path, songs: list[Path], known: dict[str, Track]) -> list[tuple]:
        """(path, stat, tags) for every song in a folder with something new in it."""
        stats = await asyncio.to_thread(lambda: [_stat(p) for p in songs])
        same = []
        for path, st in zip(songs, stats, strict=True):
            old = known.get(str(path))
            if old is None and st is not None and _broken.get(str(path)) == st:
                same.append(True)
                continue
            same.append(old is not None and st is not None and not old.missing
                        and abs(old.mtime - st[0]) <= 2 and old.size_bytes == st[1])
        if all(same):
            albums = {t.album_id: t.album for p in songs if (t := known.get(str(p)))}
            bare = [a for a in albums.values() if not a.cover_path]
            # A cover.jpg added since the last scan.
            if len(albums) != 1 or not bare or not await asyncio.to_thread(_sidecar, folder, self.root):
                return []
        out = []
        for path, st in zip(songs, stats, strict=True):
            if st is None:
                self.stats.errors += 1
                continue
            try:
                found = await asyncio.wait_for(asyncio.to_thread(songtags.read, path, self.root), READ_TIMEOUT)
            except (ValueError, TimeoutError) as exc:
                self.stats.errors += 1
                _broken[str(path)] = st
                log.warning("skipped %s: %s", path, exc or "it took too long to read")
                continue
            out.append((path, st, found))
        return out

    async def _artist(self, name: str) -> int:
        k = key(name)[:512]
        if k not in self.artists:
            row = MusicArtist(library_id=self.library.id, name=name[:512], sort_name=sort_title_for(name)[:512], key=k)
            self.session.add(row)
            await self.session.flush()
            self.artists[k] = row.id
        return self.artists[k]

    async def _album(self, title: str, artist: str) -> Album:
        k = f"{key(artist)[:500]}|{key(title)[:500]}"
        if k not in self.albums:
            row = Album(library_id=self.library.id, artist_id=await self._artist(artist), title=title[:1024],
                        sort_title=sort_title_for(title)[:1024], key=k)
            self.session.add(row)
            await self.session.flush()
            self.albums[k] = row
        return self.albums[k]

    def _was_elsewhere(self, song: songtags.SongTags, title: str, size: int) -> Track | None:
        """The song this new file was before it was moved or renamed."""
        for t in self.moved.get((title_key(song.title), key(title)), []):
            if abs(t.duration - song.duration) <= 2 and t.disc == song.disc and t.number == song.number:
                self.moved[(t.match_key, key(title))].remove(t)
                if t in (same := self.sizes[(t.size_bytes, round(t.duration, 1))]):
                    same.remove(t)
                return t
        # One whose name here was changed isn't called what its file says: it is the same
        # file when it is exactly as big and as long.
        for t in self.sizes.get((size, round(song.duration, 1)), []):
            if t.locked or t.album.locked:
                self.sizes[(size, round(song.duration, 1))].remove(t)
                if t in (same := self.moved[(t.match_key, key(t.album.title))]):
                    same.remove(t)
                return t
        return None

    async def _store(self, folder: Path, found: list[tuple], known: dict[str, Track]) -> None:
        songs = [s for _, _, s in found]
        owners = album_artists(songs)
        # Pictures are read before anything is written: reading them can be slow, and
        # nothing else can save while this holds the database.
        firsts: dict[tuple[str, str], Path] = {}
        for (path, _, song), whose in zip(found, owners, strict=True):
            firsts.setdefault((key(whose), key(song.album or "Unknown Album")), path)
        beside = folder if len(firsts) == 1 else None
        pictures = {k: await self._picture(beside, p) for k, p in firsts.items()}
        touched: dict[int, tuple[Album, bytes | None]] = {}
        for (path, st, song), whose in zip(found, owners, strict=True):
            title = song.album or "Unknown Album"
            album, singer = await self._album(title, whose), await self._artist(song.main_artist)
            track = known.get(str(path)) or self._was_elsewhere(song, title, st[1])
            if track is None:
                track = Track(library_id=self.library.id)
                self.session.add(track)
                self.stats.added += 1
            elif track.missing or track.path != str(path) or abs(track.mtime - st[0]) > 2 or track.size_bytes != st[1]:
                self.stats.updated += 1
            track.album_id = album.id
            if not track.locked:
                say_as_file(track, song, singer)
                if singer in self.renamed and key(song.artist) == key(song.main_artist):
                    track.artist_name = self.renamed[singer]
            track.duration, track.path, track.fmt = song.duration, str(path), song.codec
            track.mtime, track.size_bytes, track.missing = st[0], st[1], False
            track.bitrate, track.sample_rate, track.bit_depth = song.bitrate, song.sample_rate, song.bit_depth
            track.track_gain, track.album_gain = song.track_gain, song.album_gain
            known[str(path)] = track
            touched.setdefault(album.id, (album, pictures[(key(whose), key(title))]))
        await self.session.flush()
        for album, picture in touched.values():
            if album.locked:
                continue
            years = Counter(s.year for s in songs if s.year and key(s.album) == key(album.title))
            genres = Counter(s.genre for s in songs if s.genre and key(s.album) == key(album.title))
            album.year = years.most_common(1)[0][0] if years else album.year
            album.genre = genres.most_common(1)[0][0] if genres else album.genre
            await set_picture(album, picture)

    async def _picture(self, folder: Path | None, song: Path) -> bytes | None:
        """A picture beside the songs wins, when the folder is that one album's, over the
        one inside them."""

        def find() -> bytes | None:
            beside = _sidecar(folder, self.root) if folder else None
            if beside:
                try:
                    return beside.read_bytes()
                except OSError:
                    pass
            return songtags.picture(song)

        try:
            return await asyncio.wait_for(asyncio.to_thread(find), READ_TIMEOUT)
        except TimeoutError:
            return None

    async def _forget(self, gone: list[Track]) -> None:
        for t in gone:
            if not t.missing:
                t.missing = True
                self.stats.removed += 1
        await self.session.commit()

    async def _join(self) -> None:
        """Puts what an artist made together with others under that artist."""
        s, lib = self.session, self.library.id
        rows = (await s.execute(select(MusicArtist.id, MusicArtist.name).where(
            MusicArtist.library_id == lib, MusicArtist.locked.is_(False)))).all()
        for artist_id, name in rows:
            if not (first := first_of(name)) or key(first[0]) == key(name) or key(first[0]) in _VARIOUS:
                continue
            main = await self._artist(first[0]) if first[1] else self.artists.get(key(first[0])[:512])
            if main is None or main == artist_id:
                continue
            for table in (Album, Track):
                await s.execute(update(table).where(table.artist_id == artist_id, table.locked.is_(False))
                                .values(artist_id=main).execution_options(synchronize_session=False))
        await s.commit()

    async def _tidy(self) -> None:
        """Drop songs gone for a month that nobody marked, then empty albums and artists."""
        s, lib = self.session, self.library.id
        before = dt.datetime.now(dt.UTC) - KEEP_MISSING
        await s.execute(delete(Track).where(
            Track.library_id == lib, Track.missing.is_(True), Track.updated_at < before,
            ~exists().where(TrackLove.track_id == Track.id)).execution_options(synchronize_session=False))
        empty = (await s.execute(select(Album.id, Album.cover_path).where(
            Album.library_id == lib, ~exists().where(Track.album_id == Album.id)))).all()
        for album_id, cover in empty:
            delete_cover(cover)
            await s.execute(delete(Album).where(Album.id == album_id).execution_options(synchronize_session=False))
        unheard = (await s.execute(select(MusicArtist.id, MusicArtist.picture_path).where(
            MusicArtist.library_id == lib, ~exists().where(Album.artist_id == MusicArtist.id),
            ~exists().where(Track.artist_id == MusicArtist.id)))).all()
        for i in range(0, len(unheard), 500):
            await s.execute(delete(MusicArtist).where(MusicArtist.id.in_([a for a, _ in unheard[i:i + 500]]))
                            .execution_options(synchronize_session=False))
        for _, picture in unheard:
            delete_cover(picture)
        await s.commit()


async def cover_files(session: AsyncSession, library_id: int) -> list[str]:
    covers = await session.scalars(select(Album.cover_path).where(Album.library_id == library_id))
    pictures = await session.scalars(select(MusicArtist.picture_path).where(MusicArtist.library_id == library_id))
    return [c for c in (*covers, *pictures) if c]
