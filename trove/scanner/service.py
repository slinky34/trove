"""Library scanning: walk a mounted folder and reconcile it into the catalog.

Design notes:

* Parsing is CPU/IO bound and synchronous, so each file is parsed in a worker
  thread while the event loop keeps serving requests.
* Files are considered unchanged when (mtime, size) match. Hashing every file on
  every pass is unaffordable on a large library; mtime+size catches every real
  edit short of a deliberately timestamp-preserving rewrite.
* The library folder is never written to. Covers and derived data go to the data
  dir, so Trove works against a read-only mount.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import re
import uuid as uuidlib
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.config import get_settings
from trove.covers import delete_cover, store_cover
from trove.models import (
    Author,
    Item,
    ItemCredit,
    Library,
    MediaFile,
    MediaType,
    ScanJob,
    ScanStatus,
    Series,
    Tag,
)
from trove.scanner.parsers import ParsedMedia, ParseError, parser_for
from trove.scanner.parsers.base import sort_title_for
from trove.scanner.walker import Candidate, walk

log = logging.getLogger(__name__)


def _fmt(path: Path) -> str:
    """File format id: `.kepub.epub` is "kepub", otherwise the extension."""
    return "kepub" if path.name.lower().endswith(".kepub.epub") else path.suffix.lower().lstrip(".")


# Seconds allowed to read one file before it is skipped (filename metadata).
PARSE_TIMEOUT = 90
# library id -> file being read right now (for the Activity panel).
CURRENT: dict[int, str] = {}
# Library ids whose scan should stop at the next file.
CANCEL: set[int] = set()


class ScanCancelled(Exception):
    pass


@dataclass
class ScanStats:
    files_seen: int = 0
    added: int = 0
    updated: int = 0
    removed: int = 0
    errors: int = 0


class LibraryScanner:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()

    async def scan(self, library: Library, job: ScanJob | None = None) -> ScanStats:
        stats = ScanStats()
        job = job or ScanJob(library_id=library.id)
        job.status = ScanStatus.RUNNING
        job.started_at = dt.datetime.now(dt.UTC)
        self.session.add(job)
        await self.session.commit()

        try:
            if library.media_type == MediaType.MUSIC:
                from trove.music.scan import MusicScanner, NothingThere

                try:
                    await MusicScanner(self.session, library, job, stats, CURRENT, CANCEL).run()
                except NothingThere as exc:
                    log.warning("scan of library %s stopped: %s", library.name, exc)
                    job.status, job.message = ScanStatus.FAILED, str(exc)
                else:
                    job.status, job.message = ScanStatus.SUCCEEDED, None
                    if stats.added or stats.updated:
                        from trove.music.playlists import fill_waiting

                        await fill_waiting(self.session)
                return stats
            known = await self._known_files(library.id)
            seen: set[str] = set()
            extra = _parse_extension_override(library.extensions)

            root = Path(library.path)
            from trove import calibre

            self.calibre = None
            if library.media_type == MediaType.BOOK and calibre.is_calibre_library(root):
                try:
                    self.calibre = await asyncio.to_thread(calibre.CalibreLibrary.load, root)
                except Exception as exc:  # noqa: BLE001 - fall back to reading the files
                    log.warning("couldn't read Calibre's metadata.db in %s: %s", root, exc)
            candidates = await asyncio.to_thread(
                lambda: list(walk(root, library.media_type, extra))
            )
            log.info("scan %s: %d candidate(s) under %s", library.name, len(candidates), root)
            job.message = f"of {len(candidates)}"  # read by the Activity panel
            self.session.add(job)
            await self.session.commit()

            semaphore = asyncio.Semaphore(max(1, self.settings.scan_workers))
            for candidate in candidates:
                stats.files_seen += 1
                try:
                    await self._process(library, candidate, known, seen, stats, semaphore)
                except Exception as exc:  # noqa: BLE001 - one bad file must not stop a scan
                    stats.errors += 1
                    log.warning("scan error on %s: %s", candidate.primary, exc)
                # Commit after every file: SQLite has one writer, and holding the
                # lock while the next file is parsed blocked the rest of the app.
                job.files_seen = stats.files_seen
                self.session.add(job)
                await self.session.commit()
                if library.id in CANCEL:
                    raise ScanCancelled()

            await self.session.commit()
            stats.removed = await self._reap_missing(library.id, known, seen)
            await self.session.commit()

            job.status = ScanStatus.SUCCEEDED
            job.message = None
        except ScanCancelled:
            log.info("scan of library %s cancelled after %d files", library.name, stats.files_seen)
            job.status = ScanStatus.FAILED
            job.message = f"Cancelled after {stats.files_seen} files"
        except Exception as exc:  # noqa: BLE001
            log.exception("scan of library %s failed", library.name)
            job.status = ScanStatus.FAILED
            job.message = str(exc)[:2000]
            raise
        finally:
            CURRENT.pop(library.id, None)
            CANCEL.discard(library.id)
            job.finished_at = dt.datetime.now(dt.UTC)
            job.files_seen = stats.files_seen
            job.items_added = stats.added
            job.items_updated = stats.updated
            job.items_removed = stats.removed
            job.errors = stats.errors
            library.last_scan_at = job.finished_at
            self.session.add_all([job, library])
            await self.session.commit()

        return stats

    # -- reconciliation ----------------------------------------------------

    async def _known_files(self, library_id: int) -> dict[str, MediaFile]:
        rows = await self.session.execute(
            select(MediaFile).join(Item).where(Item.library_id == library_id)
        )
        return {f.path: f for f in rows.scalars()}

    async def _process(
        self,
        library: Library,
        candidate: Candidate,
        known: dict[str, MediaFile],
        seen: set[str],
        stats: ScanStats,
        semaphore: asyncio.Semaphore,
    ) -> None:
        primary = candidate.primary
        try:
            stat = await asyncio.to_thread(primary.stat)
        except OSError as exc:
            stats.errors += 1
            log.warning("cannot stat %s: %s", primary, exc)
            return

        key = str(primary)
        seen.add(key)
        # Multi-file audiobooks: every track is present, not just the first.
        # (Before 0.8.0 only the primary was recorded, so tracks 2+ were flagged
        # missing on every rescan.)
        for track in candidate.files or ():
            track_key = str(track)
            seen.add(track_key)
            other = known.get(track_key)
            if other is not None and other.missing and track_key != key:
                other.missing = False
                self.session.add(other)
        CURRENT[library.id] = primary.name
        existing = known.get(key)
        # Tracks added to an existing audiobook folder (or whose rows were lost)
        # force a re-parse so they get attached below.
        new_tracks = [t for t in candidate.files if str(t) not in known] if existing is not None else []
        cal_book = self.calibre.book_for(primary) if getattr(self, "calibre", None) else None
        # A Calibre book edited in Calibre since the last scan is re-read.
        cal_newer = bool(
            cal_book and cal_book.last_modified and existing is not None and existing.updated_at
            and cal_book.last_modified > (existing.updated_at if existing.updated_at.tzinfo
                                          else existing.updated_at.replace(tzinfo=dt.UTC))
        )
        if existing is not None and _unchanged(existing, stat) and not new_tracks and not cal_newer:
            if existing.missing:
                existing.missing = False
                self.session.add(existing)
            if primary.suffix.lower() == ".pdf":
                await self._backfill_pdf_cover(existing.item_id, primary)
            if library.media_type == MediaType.PODCAST:
                await self._backfill_episode_date(existing.item_id, primary)
            if existing.koreader_hash is None and koreader_readable(primary):
                existing.koreader_hash = await asyncio.to_thread(koreader_hash_for, primary)
                self.session.add(existing)
            return

        parser = parser_for(library.media_type, primary)
        if parser is None:
            return

        async with semaphore:
            try:
                if library.media_type == MediaType.AUDIOBOOK and hasattr(parser, "parse_group"):
                    job = asyncio.to_thread(parser.parse_group, candidate.files)
                elif library.media_type == MediaType.PODCAST and hasattr(parser, "parse_episode"):
                    job = asyncio.to_thread(parser.parse_episode, primary)
                else:
                    job = asyncio.to_thread(parser.parse, primary)
                # A damaged or enormous file must not stall the whole scan
                # (reported as "scan stops at 150 books").
                parsed = await asyncio.wait_for(job, timeout=PARSE_TIMEOUT)
            except TimeoutError:
                stats.errors += 1
                log.warning("gave up reading %s after %ss; using the file name", primary, PARSE_TIMEOUT)
                parsed = _fallback_metadata(primary, library.media_type)
            except ParseError as exc:
                stats.errors += 1
                log.info("unparsed, using filename: %s", exc)
                parsed = _fallback_metadata(primary, library.media_type)

        # Manga downloads (and most hand-made libraries) keep one folder per
        # series: "Series/Chapter 12.cbz". There the folder names the series far
        # more reliably than a chapter filename like "GroupName_Ch. 12".
        if (
            library.media_type == MediaType.COMIC
            and parsed.series_from_filename
            and candidate.parent is not None
            and candidate.parent != Path(library.path)
        ):
            parsed.series_name = candidate.parent.name
            if parsed.series_index is None or parsed.title == parsed.series_name:
                parsed.series_index = _chapter_number(primary.stem)

        if cal_book is not None:
            from trove import calibre

            calibre.overlay(cal_book, parsed, primary.parent)

        if parsed.cover_bytes is None and candidate.sidecar_cover is not None:
            try:
                parsed.cover_bytes = await asyncio.to_thread(candidate.sidecar_cover.read_bytes)
                parsed.cover_ext = candidate.sidecar_cover.suffix.lower()
            except OSError:
                pass

        if existing is not None:
            await self._update_item(existing, parsed, stat, candidate)
            if cal_book is not None:
                existing.updated_at = dt.datetime.now(dt.UTC)
                self.session.add(existing)
                if cal_newer and parsed.cover_bytes:
                    # The cover may have been changed in Calibre.
                    item = await self.session.get(Item, existing.item_id)
                    if item is not None and not item.metadata_locked:
                        item.cover_path = await asyncio.to_thread(
                            store_cover, f"{item.uuid}-{len(parsed.cover_bytes)}", parsed.cover_bytes, parsed.cover_ext
                        ) or item.cover_path
            if new_tracks:
                await self._attach_tracks(existing.item_id, candidate, parsed, set(map(str, new_tracks)))
            stats.updated += 1
        else:
            await self._create_item(library, parsed, stat, candidate)
            stats.added += 1

    async def _create_item(
        self, library: Library, parsed: ParsedMedia, stat, candidate: Candidate
    ) -> Item:
        item = Item(
            library_id=library.id,
            media_type=library.media_type,
            uuid=str(uuidlib.uuid4()),
            title=parsed.title,
            sort_title=parsed.sort_title or sort_title_for(parsed.title),
            subtitle=parsed.subtitle,
            description=parsed.description,
            language=parsed.language,
            publisher=parsed.publisher,
            published_at=parsed.published_at,
            isbn13=parsed.isbn13,
            asin=parsed.asin,
            custom_fields=json.dumps(parsed.custom_fields) if parsed.custom_fields else None,
            series_index=parsed.series_index,
            page_count=parsed.page_count,
            duration_seconds=parsed.duration_seconds,
            chapters=json.dumps(parsed.chapters) if parsed.chapters else None,
            added_at=dt.datetime.now(dt.UTC),
            # Initialise the collections explicitly. Without this, the first
            # access after flush() triggers a lazy load, which raises
            # "greenlet_spawn has not been called" under the async session.
            credits=[],
            tags=[],
            files=[],
        )
        if parsed.series_name:
            item.series_id = (await self._get_series(library, parsed.series_name, candidate)).id
        if parsed.cover_bytes:
            item.cover_path = await asyncio.to_thread(store_cover, item.uuid, parsed.cover_bytes, parsed.cover_ext)

        self.session.add(item)
        await self.session.flush()  # need item.id for credits and files

        await self._sync_credits(item, parsed)
        await self._sync_tags(item, parsed)
        await self._attach_files(item, candidate, stat, parsed)
        return item

    async def _update_item(
        self, existing_file: MediaFile, parsed: ParsedMedia, stat, candidate: Candidate
    ) -> None:
        item = await self.session.get(
            Item,
            existing_file.item_id,
            options=[selectinload(Item.credits), selectinload(Item.tags)],
        )
        if item is None:
            return

        existing_file.size_bytes = stat.st_size
        existing_file.mtime = stat.st_mtime
        existing_file.missing = False
        existing_file.page_count = parsed.page_count
        existing_file.duration_seconds = (
            parsed.file_durations[0] if parsed.file_durations else parsed.duration_seconds
        )
        existing_file.koreader_hash = await asyncio.to_thread(
            koreader_hash_for, Path(existing_file.path)
        )
        self.session.add(existing_file)

        # A user's edits (or a provider match) win over what the file says. Without
        # this, every rescan would clobber corrections the user made in the UI.
        if item.metadata_locked:
            return

        item.title = parsed.title or item.title
        item.sort_title = parsed.sort_title or sort_title_for(item.title)
        item.description = parsed.description or item.description
        item.language = parsed.language or item.language
        item.publisher = parsed.publisher or item.publisher
        item.published_at = _keep_finer_date(item.published_at, parsed.published_at)
        item.isbn13 = parsed.isbn13 or item.isbn13
        item.page_count = parsed.page_count or item.page_count
        item.duration_seconds = parsed.duration_seconds or item.duration_seconds
        if parsed.chapters:
            item.chapters = json.dumps(parsed.chapters)
        if parsed.series_index is not None:
            item.series_index = parsed.series_index
        if parsed.custom_fields:
            item.custom_fields = merge_custom_fields(item.custom_fields, parsed.custom_fields)
        if parsed.cover_bytes and not item.cover_path:
            item.cover_path = await asyncio.to_thread(store_cover, item.uuid, parsed.cover_bytes, parsed.cover_ext)

        await self._sync_credits(item, parsed)
        await self._sync_tags(item, parsed)
        self.session.add(item)

    async def _attach_files(self, item: Item, candidate: Candidate, stat, parsed: ParsedMedia) -> None:
        for index, path in enumerate(candidate.files):
            try:
                fstat = await asyncio.to_thread(path.stat) if path != candidate.primary else stat
            except OSError:
                continue
            durations = parsed.file_durations
            self.session.add(
                MediaFile(
                    item_id=item.id,
                    path=str(path),
                    fmt=_fmt(path),
                    size_bytes=fstat.st_size,
                    mtime=fstat.st_mtime,
                    sequence=index,
                    page_count=parsed.page_count if index == 0 else None,
                    duration_seconds=(
                        durations[index]
                        if index < len(durations)
                        else (parsed.duration_seconds if len(candidate.files) == 1 else None)
                    ),
                    koreader_hash=await asyncio.to_thread(koreader_hash_for, path),
                )
            )

    async def _backfill_episode_date(self, item_id: int, path: Path) -> None:
        """Episodes scanned before release dates were read get one on the next scan."""
        item = await self.session.get(Item, item_id)
        if item is None or item.published_at or item.metadata_locked:
            return
        parser = parser_for(MediaType.PODCAST, path)
        if parser is None or not hasattr(parser, "episode_date"):
            return
        try:
            item.published_at = await asyncio.wait_for(
                asyncio.to_thread(parser.episode_date, path), timeout=PARSE_TIMEOUT)
        except (TimeoutError, ParseError):
            return
        self.session.add(item)

    async def _backfill_pdf_cover(self, item_id: int, path: Path) -> None:
        """PDFs scanned before covers were rendered get one on the next scan."""
        item = await self.session.get(Item, item_id)
        if item is None or item.cover_path or item.metadata_locked:
            return
        from trove.scanner.parsers.pdf import render_cover

        try:
            data = await asyncio.wait_for(asyncio.to_thread(render_cover, path), timeout=PARSE_TIMEOUT)
        except TimeoutError:
            return
        if data:
            item.cover_path = await asyncio.to_thread(store_cover, item.uuid, data, ".jpg")
            self.session.add(item)

    async def _attach_tracks(self, item_id: int, candidate: Candidate, parsed: ParsedMedia, only: set[str]) -> None:
        """Add MediaFile rows for the given track paths of an existing item."""
        durations = parsed.file_durations
        for index, path in enumerate(candidate.files):
            if str(path) not in only:
                continue
            try:
                fstat = await asyncio.to_thread(path.stat)
            except OSError:
                continue
            self.session.add(
                MediaFile(
                    item_id=item_id,
                    path=str(path),
                    fmt=_fmt(path),
                    size_bytes=fstat.st_size,
                    mtime=fstat.st_mtime,
                    sequence=index,
                    duration_seconds=durations[index] if index < len(durations) else None,
                    koreader_hash=await asyncio.to_thread(koreader_hash_for, path),
                )
            )

    async def _reap_missing(
        self, library_id: int, known: dict[str, MediaFile], seen: set[str]
    ) -> int:
        """Flag vanished files, and drop items that have no files left.

        Marking before deleting matters: an unmounted NFS share makes an entire
        library look empty, and silently deleting the catalog (and everyone's
        reading progress with it) would be unrecoverable.
        """
        gone = [f for path, f in known.items() if path not in seen]
        if not gone:
            return 0
        for media_file in gone:
            media_file.missing = True
            self.session.add(media_file)
        await self.session.flush()

        removed = 0
        item_ids = {f.item_id for f in gone}
        for item_id in item_ids:
            item = await self.session.get(Item, item_id, options=[selectinload(Item.files)])
            if item is None:
                continue
            if all(f.missing for f in item.files):
                if item.media_type == MediaType.PODCAST and item.enclosure_url:
                    # A feed episode whose download was deleted is still an
                    # episode: drop the file and let it stream again.
                    for f in list(item.files):
                        await self.session.delete(f)
                    continue
                delete_cover(item.cover_path)
                await self.session.delete(item)
                removed += 1
        return removed

    # -- related entities --------------------------------------------------

    async def _get_series(self, library: Library, name: str, candidate: Candidate) -> Series:
        found = await self.session.scalar(
            select(Series).where(Series.library_id == library.id, Series.name == name)
        )
        if found is None and candidate.parent is not None and candidate.parent != Path(library.path):
            # A series renamed (e.g. to its metadata title) is still the series
            # for files in its folder.
            found = await self.session.scalar(
                select(Series).where(Series.library_id == library.id,
                                     Series.folder_path == str(candidate.parent)).limit(1)
            )
        if found is None:
            # "Pumpkin Spice (Official)" on disk vs "Pumpkin Spice" followed online:
            # the same series. Match on the name without case, punctuation or tags.
            key = series_key(name)
            if key:
                rows = (await self.session.execute(
                    select(Series).where(Series.library_id == library.id))).scalars()
                found = next((s for s in rows if series_key(s.name) == key), None)
            if found is not None and not found.folder_path and candidate.parent is not None:
                found.folder_path = str(candidate.parent)
        if found is not None:
            return found
        series = Series(
            library_id=library.id,
            name=name,
            sort_name=sort_title_for(name),
            folder_path=str(candidate.parent) if candidate.parent else None,
        )
        self.session.add(series)
        await self.session.flush()
        return series

    async def _sync_credits(self, item: Item, parsed: ParsedMedia) -> None:
        if not parsed.credits:
            return
        existing = {(c.author_id, c.role) for c in item.credits}
        for position, credit in enumerate(parsed.credits):
            author = await self._get_author(credit.name)
            if (author.id, credit.role) in existing:
                continue
            self.session.add(
                ItemCredit(
                    item_id=item.id, author_id=author.id, role=credit.role, position=position
                )
            )
            existing.add((author.id, credit.role))

    async def _get_author(self, name: str) -> Author:
        name = name.strip()[:255]
        found = await self.session.scalar(select(Author).where(Author.name == name))
        if found is not None:
            return found
        author = Author(name=name, sort_name=_author_sort(name))
        self.session.add(author)
        await self.session.flush()
        return author

    async def _sync_tags(self, item: Item, parsed: ParsedMedia) -> None:
        if not parsed.tags:
            return
        current = {t.name for t in item.tags}
        for raw in parsed.tags[:40]:  # a few EPUBs carry hundreds of junk subjects
            name = raw.strip()[:128]
            if not name or name in current:
                continue
            tag = await self.session.scalar(
                select(Tag).where(Tag.kind == "genre", Tag.name == name)
            )
            if tag is None:
                tag = Tag(name=name, kind="genre")
                self.session.add(tag)
                await self.session.flush()
            item.tags.append(tag)
            current.add(name)


# Formats KOReader opens, and so can sync progress for.
KOREADER_FORMATS = {".epub", ".kepub", ".pdf", ".cbz", ".cbr", ".cb7", ".mobi", ".azw3", ".fb2", ".djvu"}


def koreader_hash(path: Path) -> str:
    """KOReader's partial MD5 ("binary" document matching in kosync).

    Mirrors util.partialMD5 in KOReader: 1 KiB read at offsets 0 and
    1024 << (2*i) for i in 0..10, skipping offsets past the end of the file.
    """
    md5 = hashlib.md5()  # noqa: S324 - protocol-defined, not used for security
    step, size = 1024, 1024
    with path.open("rb") as fh:
        for i in range(-1, 11):
            offset = step << (2 * i) if i >= 0 else 0
            fh.seek(offset)
            chunk = fh.read(size)
            if not chunk:
                break
            md5.update(chunk)
    return md5.hexdigest()


def koreader_readable(path: Path) -> bool:
    name = path.name.lower()
    suffix = ".kepub" if name.endswith(".kepub.epub") else path.suffix.lower()
    return suffix in KOREADER_FORMATS


def koreader_hash_for(path: Path) -> str | None:
    if not koreader_readable(path):
        return None
    try:
        return koreader_hash(path)
    except OSError:
        return None


def _unchanged(media_file: MediaFile, stat) -> bool:
    return (
        media_file.size_bytes == stat.st_size
        # Filesystems disagree on mtime resolution; a 1s tolerance avoids
        # re-parsing an entire library after copying it to a FAT/SMB share.
        and abs(media_file.mtime - stat.st_mtime) < 1.0
    )


def _chapter_number(stem: str) -> float | None:
    import re

    match = re.search(r"(?:ch(?:apter)?\.?|#|ep(?:isode)?\.?)\s*(\d+(?:\.\d+)?)", stem, re.I)
    if not match:
        numbers = re.findall(r"\d+(?:\.\d+)?", stem)
        return float(numbers[-1]) if numbers else None
    return float(match.group(1))


def _fallback_metadata(path: Path, media_type: MediaType) -> ParsedMedia:
    """Filename-derived metadata for files we could not parse."""
    from trove.scanner.parsers import guess_series_from_name

    stem = path.stem
    parsed = ParsedMedia(title=stem, sort_title=sort_title_for(stem))
    if media_type == MediaType.COMIC:
        series, index = guess_series_from_name(stem)
        parsed.series_name, parsed.series_index = series, index
        parsed.series_from_filename = True
    return parsed


def _author_sort(name: str) -> str:
    parts = name.split()
    if len(parts) < 2:
        return name
    return f"{parts[-1]}, {' '.join(parts[:-1])}"


def _parse_extension_override(value: str | None) -> set[str]:
    if not value:
        return set()
    out = set()
    for raw in value.split(","):
        ext = raw.strip().lower()
        if ext:
            out.add(ext if ext.startswith(".") else f".{ext}")
    return out


def _keep_finer_date(current, parsed):
    """A file's date wins, unless it is only a month ("2026-11-01") and the
    item already has an exact day in that month (e.g. a chapter's release date
    looked up from MangaDex or MangaUpdates)."""
    if parsed is None:
        return current
    if (
        current is not None
        and parsed.day == 1
        and (current.year, current.month) == (parsed.year, parsed.month)
    ):
        return current
    return parsed


def merge_custom_fields(current: str | None, incoming: dict[str, str]) -> str:
    """Calibre's columns refresh on every scan; fields added in Trove stay."""
    try:
        data = json.loads(current) if current else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.update(incoming)
    return json.dumps(data)


_TAGS = re.compile(r"[\[(](?:official|webtoon|manhwa|manga|comic|uncensored|uncut|raw|eng(?:lish)?|"
                   r"complete|completed|ongoing|digital|color(?:ed)?|colour(?:ed)?|\d{4})[\])]", re.I)


def series_key(name: str | None) -> str:
    """A series name boiled down for matching: no case, accents, punctuation
    or tags like "(Official)" or "[Webtoon]"."""
    import unicodedata

    text = unicodedata.normalize("NFKD", _TAGS.sub(" ", name or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return re.sub(r"[^0-9a-z\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]+", "", text)
