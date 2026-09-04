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
import logging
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
            known = await self._known_files(library.id)
            seen: set[str] = set()
            extra = _parse_extension_override(library.extensions)

            root = Path(library.path)
            candidates = await asyncio.to_thread(
                lambda: list(walk(root, library.media_type, extra))
            )
            log.info("scan %s: %d candidate(s) under %s", library.name, len(candidates), root)

            semaphore = asyncio.Semaphore(max(1, self.settings.scan_workers))
            for candidate in candidates:
                stats.files_seen += 1
                try:
                    await self._process(library, candidate, known, seen, stats, semaphore)
                except Exception as exc:  # noqa: BLE001 - one bad file must not stop a scan
                    stats.errors += 1
                    log.warning("scan error on %s: %s", candidate.primary, exc)
                # Commit in batches so a long scan is visible in the UI as it runs
                # and a crash does not discard everything.
                if stats.files_seen % 50 == 0:
                    await self.session.commit()

            await self.session.commit()
            stats.removed = await self._reap_missing(library.id, known, seen)
            await self.session.commit()

            job.status = ScanStatus.SUCCEEDED
        except Exception as exc:  # noqa: BLE001
            log.exception("scan of library %s failed", library.name)
            job.status = ScanStatus.FAILED
            job.message = str(exc)[:2000]
            raise
        finally:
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
            stat = primary.stat()
        except OSError as exc:
            stats.errors += 1
            log.warning("cannot stat %s: %s", primary, exc)
            return

        key = str(primary)
        seen.add(key)
        existing = known.get(key)
        if existing is not None and _unchanged(existing, stat):
            if existing.missing:
                existing.missing = False
                self.session.add(existing)
            return

        parser = parser_for(library.media_type, primary)
        if parser is None:
            return

        async with semaphore:
            try:
                parsed = await asyncio.to_thread(parser.parse, primary)
            except ParseError as exc:
                stats.errors += 1
                log.info("unparsed, using filename: %s", exc)
                parsed = _fallback_metadata(primary, library.media_type)

        if parsed.cover_bytes is None and candidate.sidecar_cover is not None:
            try:
                parsed.cover_bytes = candidate.sidecar_cover.read_bytes()
                parsed.cover_ext = candidate.sidecar_cover.suffix.lower()
            except OSError:
                pass

        if existing is not None:
            await self._update_item(existing, parsed, stat, candidate)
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
            series_index=parsed.series_index,
            page_count=parsed.page_count,
            duration_seconds=parsed.duration_seconds,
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
            item.cover_path = store_cover(item.uuid, parsed.cover_bytes, parsed.cover_ext)

        self.session.add(item)
        await self.session.flush()  # need item.id for credits and files

        await self._sync_credits(item, parsed)
        await self._sync_tags(item, parsed)
        self._attach_files(item, candidate, stat, parsed)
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
        existing_file.duration_seconds = parsed.duration_seconds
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
        item.published_at = parsed.published_at or item.published_at
        item.isbn13 = parsed.isbn13 or item.isbn13
        item.page_count = parsed.page_count or item.page_count
        item.duration_seconds = parsed.duration_seconds or item.duration_seconds
        if parsed.series_index is not None:
            item.series_index = parsed.series_index
        if parsed.cover_bytes and not item.cover_path:
            item.cover_path = store_cover(item.uuid, parsed.cover_bytes, parsed.cover_ext)

        await self._sync_credits(item, parsed)
        await self._sync_tags(item, parsed)
        self.session.add(item)

    def _attach_files(self, item: Item, candidate: Candidate, stat, parsed: ParsedMedia) -> None:
        for index, path in enumerate(candidate.files):
            try:
                fstat = path.stat() if path != candidate.primary else stat
            except OSError:
                continue
            self.session.add(
                MediaFile(
                    item_id=item.id,
                    path=str(path),
                    fmt=path.suffix.lower().lstrip("."),
                    size_bytes=fstat.st_size,
                    mtime=fstat.st_mtime,
                    sequence=index,
                    page_count=parsed.page_count if index == 0 else None,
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
                delete_cover(item.cover_path)
                await self.session.delete(item)
                removed += 1
        return removed

    # -- related entities --------------------------------------------------

    async def _get_series(self, library: Library, name: str, candidate: Candidate) -> Series:
        found = await self.session.scalar(
            select(Series).where(Series.library_id == library.id, Series.name == name)
        )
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


def _unchanged(media_file: MediaFile, stat) -> bool:
    return (
        media_file.size_bytes == stat.st_size
        # Filesystems disagree on mtime resolution; a 1s tolerance avoids
        # re-parsing an entire library after copying it to a FAT/SMB share.
        and abs(media_file.mtime - stat.st_mtime) < 1.0
    )


def _fallback_metadata(path: Path, media_type: MediaType) -> ParsedMedia:
    """Filename-derived metadata for files we could not parse."""
    from trove.scanner.parsers import guess_series_from_name

    stem = path.stem
    parsed = ParsedMedia(title=stem, sort_title=sort_title_for(stem))
    if media_type == MediaType.COMIC:
        series, index = guess_series_from_name(stem)
        parsed.series_name, parsed.series_index = series, index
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
