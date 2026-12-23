"""Following and downloading manga/manhwa/comic series from built-in sources.

The Suwayomi replacement: follow a series, every chapter in your language is
downloaded as a CBZ into `<manga library>/<Series>/`, the library is rescanned,
and followed series are checked for new chapters on a schedule.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.extensions.client import ExtensionError
from trove.extensions.runtime import EngineUnavailable
from trove.models import Library, MediaRequest, MediaType, Series, SourceFollow
from trove.sources import mangadex

log = logging.getLogger(__name__)

# One download worker per process: MangaDex rate limits per IP anyway, and a
# single queue keeps progress easy to reason about.
_worker_lock = asyncio.Lock()
_wake = asyncio.Event()


class MangaError(Exception):
    pass


def safe_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name).strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:150] or "Untitled"


def _chapter_filename(series: str, ch: dict) -> str:
    num = ch.get("chapter")
    if num:
        try:
            whole, _, frac = str(num).partition(".")
            label = f"{int(whole):04d}" + (f".{frac}" if frac else "")
        except ValueError:
            label = str(num)
        name = f"{series} Ch. {label}"
    else:
        name = f"{series} - {ch.get('title') or 'Oneshot'}"
    if ch.get("volume"):
        name += f" (Vol. {ch['volume']})"
    return safe_name(name) + ".cbz"


def downloaded_count(row: SourceFollow) -> int:
    """MangaDex rows keep a list of chapter ids; extension rows keep a count."""
    try:
        value = json.loads(row.downloaded or "[]")
    except json.JSONDecodeError:
        return 0
    return len(value) if isinstance(value, list) else int(value or 0)


async def follow(
    session: AsyncSession,
    library: Library,
    manga_id: str,
    language: str,
    request_id: int | None = None,
    source: str = "mangadex",
    title: str | None = None,
    download_mode: str = "all",
) -> SourceFollow:
    if download_mode not in ("all", "new", "none"):
        download_mode = "all"
    if source == "mangadex":
        download_mode = "all"  # MangaDex chapters are read from downloads only
    if library.media_type != MediaType.COMIC:
        raise MangaError("Manga downloads need a Comics / manga library as their destination")
    existing = await session.scalar(
        select(SourceFollow).where(
            SourceFollow.source == source,
            SourceFollow.source_id == manga_id,
            SourceFollow.language == language,
        )
    )
    if existing:
        existing.auto_update = True
        existing.download_mode = download_mode
        if request_id and not existing.request_id:
            existing.request_id = request_id
        existing.state = "queued"
        kick()
        return existing
    if source == "mangadex":
        try:
            info = await mangadex.manga(manga_id)
        except mangadex.MangaDexError as exc:
            raise MangaError(str(exc)) from exc
        # Same layout as extension sources: <library>/<Source (LANG)>/<Series>/.
        folder = Path(library.path) / f"MangaDex ({language.upper()})" / safe_name(info["title"])
    else:
        # Extension downloads are staged under /data and moved into
        # <library>/<Source (LANG)>/<Title>/ when complete (extensions.staging).
        info = {"title": title or "Untitled", "cover": f"/api/v1/sources/extensions/thumbnail/{manga_id}"}
        folder = Path(library.path)
    row = SourceFollow(
        library_id=library.id,
        source=source,
        source_id=manga_id,
        language=language,
        title=info["title"][:512],
        cover_url=info.get("cover"),
        folder=str(folder),
        downloaded="[]",
        state="queued",
        request_id=request_id,
        download_mode=download_mode,
    )
    session.add(row)
    await session.flush()
    kick()
    return row


def kick() -> None:
    """Wake the download worker."""
    _wake.set()


async def _sync_one(session: AsyncSession, row: SourceFollow, data_saver: bool) -> int:
    info = await mangadex.manga(row.source_id)
    chapters = await mangadex.chapters(row.source_id, row.language)
    row.total_chapters = len(chapters)
    done: set[str] = set(json.loads(row.downloaded or "[]"))
    folder = Path(row.folder)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise MangaError(f"Can't write to {folder}. Mount the manga library read-write.") from exc

    cover = folder / "cover.jpg"
    if info.get("cover") and not cover.exists():
        data = await mangadex.cover_bytes(info["cover"])
        if data:
            cover.write_bytes(data)

    added = 0
    for ch in chapters:
        if ch["id"] in done:
            continue
        target = folder / _chapter_filename(safe_name(info["title"]), ch)
        if not target.exists():
            data = await mangadex.download_chapter(info, ch, row.language, data_saver)
            tmp = target.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(target)
            added += 1
        done.add(ch["id"])
        row.downloaded = json.dumps(sorted(done))
        # Commit per chapter: progress is visible in the UI, and a restart
        # resumes rather than starting over.
        await session.commit()
    return added


async def run_queue() -> None:
    """Download everything queued. Safe to call repeatedly; one runs at a time."""
    from trove.api.v1.libraries import run_scan
    from trove.db import session_scope
    from trove.sources import settings as source_settings

    if _worker_lock.locked():
        return
    async with _worker_lock:
        while True:
            _wake.clear()
            async with session_scope() as session:
                cfg = await source_settings.load(session)
                row = await session.scalar(
                    select(SourceFollow).where(SourceFollow.state == "queued").limit(1)
                )
                if row is None:
                    return
                row.state = "downloading"
                await session.commit()
                try:
                    if row.source.startswith("suwayomi:"):
                        added = await _sync_extension(session, row)
                    else:
                        added = await _sync_one(session, row, bool(cfg.get("manga_data_saver")))
                        row.state, row.last_error = "idle", None
                except (MangaError, mangadex.MangaDexError, OSError, ExtensionError, EngineUnavailable) as exc:
                    row.state, row.last_error = "error", str(exc)[:1000]
                    added = 0
                except Exception as exc:  # noqa: BLE001
                    log.exception("manga download for %s failed", row.title)
                    row.state, row.last_error = "error", f"Unexpected error: {exc}"[:1000]
                    added = 0
                row.last_checked_at = dt.datetime.now(dt.UTC)
                if row.request_id:
                    req = await session.get(MediaRequest, row.request_id)
                    if req and req.status in ("approved", "processing"):
                        done = downloaded_count(row)
                        req.note = f"{done}/{row.total_chapters} chapters downloaded"
                        if row.download_mode == "none" and row.total_chapters and row.state != "error":
                            req.status = "available"
                            req.note = f"In your library: {row.total_chapters} chapters to read online"
                        if row.state == "error":
                            req.status, req.note = "failed", row.last_error
                        elif row.total_chapters == 0:
                            req.status = "failed"
                            req.note = (
                                f"No readable {row.language} chapters on this source "
                                "(often because it's licensed). Still following it."
                                if row.source == "mangadex"
                                else "This source lists no chapters for it. Still following it."
                            )
                library_id = row.library_id
                title, series_id = row.title, row.series_id
                await session.commit()
            if added:
                await run_scan(library_id)
                from trove.notify import notify

                notify("chapters", f"{added} new chapter{'s' if added != 1 else ''}: {title}",
                       f"{title} has {added} new chapter{'s' if added != 1 else ''} ready to read.",
                       f"/series/{series_id}" if series_id else None)


async def _sync_extension(session: AsyncSession, row: SourceFollow) -> int:
    """Put the series in the library and download what its mode asks for.

    Chapters that aren't downloaded still appear in the library: they are
    "virtual" items (guid ext:<chapter id>) read straight from the source.
    """
    from trove.extensions import client
    from trove.extensions.runtime import ensure_running

    await ensure_running(session)
    mid = int(row.source_id)
    await client.add_to_library(mid)
    chapters = await client.chapters(mid, refresh=True)

    # Chapters already in the library (moved out of the engine's staging
    # folder) aren't downloaded again, whatever the engine thinks.
    have = await _library_numbers(session, row)

    def missing(c: dict) -> bool:
        n = c.get("chapterNumber")
        return not c.get("isDownloaded") and not (n is not None and n >= 0 and float(n) in have)

    want: list[int] = []
    if row.download_mode == "all":
        want = [c["id"] for c in chapters if missing(c)]
    elif row.download_mode == "new":
        if row.known_chapters is None:
            row.known_chapters = json.dumps([c["id"] for c in chapters])
        known = set(json.loads(row.known_chapters or "[]"))
        want = [c["id"] for c in chapters if c["id"] not in known and missing(c)]
    await client.download(want)

    before = downloaded_count(row)
    done = sum(1 for c in chapters if c.get("isDownloaded"))
    row.downloaded, row.total_chapters = json.dumps(done), len(chapters)
    row.state, row.last_error = ("downloading" if want else "idle"), None
    await reconcile_extension(session, row, chapters)
    return max(0, done - before)


async def _library_numbers(session: AsyncSession, row: SourceFollow) -> set[float]:
    from trove.models import Item

    if not row.series_id:
        return set()
    rows = await session.execute(select(Item.series_index, Item.guid).where(Item.series_id == row.series_id))
    return {float(i) for i, guid in rows if i is not None and not (guid or "").startswith("ext:")}


async def _ext_series(session: AsyncSession, row: SourceFollow) -> Series:
    from trove.scanner.parsers.base import sort_title_for

    series = await session.get(Series, row.series_id) if row.series_id else None
    if series is None:
        series = await session.scalar(
            select(Series).where(Series.library_id == row.library_id, Series.name == row.title)
        )
    if series is None:
        # Already downloaded into this library under a slightly different name.
        from trove.scanner.service import series_key

        key = series_key(row.title)
        rows = (await session.execute(select(Series).where(Series.library_id == row.library_id))).scalars()
        series = next((s for s in rows if key and series_key(s.name) == key), None)
    if series is None:
        series = Series(library_id=row.library_id, name=row.title, sort_name=sort_title_for(row.title))
        session.add(series)
        await session.flush()
    row.series_id = series.id
    if not series.cover_path:
        await session.commit()  # don't hold the database while the picture comes
        from trove.covers import store_cover
        from trove.extensions import client

        try:
            data, _ = await client.thumbnail(int(row.source_id))
            series.cover_path = store_cover(f"ext-series-{series.id}", data, ".jpg")
        except Exception:  # noqa: BLE001 - a cover isn't worth failing over
            pass
    return series


async def reconcile_extension(session: AsyncSession, row: SourceFollow, chapters: list[dict]) -> None:
    """Keep one library item per chapter: the downloaded file when there is
    one, otherwise a virtual item that streams from the source."""
    import uuid as uuidlib

    from trove.models import Item, ReadingProgress

    series = await _ext_series(session, row)
    items = list((await session.execute(select(Item).where(Item.series_id == series.id))).scalars())
    virtual = {it.guid: it for it in items if (it.guid or "").startswith("ext:")}
    real_by_number: dict[float, Item] = {}
    for it in items:
        if not (it.guid or "").startswith("ext:") and it.series_index is not None:
            real_by_number.setdefault(float(it.series_index), it)

    live = set()
    for ch in chapters:
        guid = f"ext:{ch['id']}"
        live.add(guid)
        number = ch.get("chapterNumber")
        real = real_by_number.get(float(number)) if number is not None and number >= 0 else None
        existing = virtual.get(guid)
        if real is not None:
            if real.published_at is None and (when := _upload_date(ch)):
                real.published_at = when
            if existing is not None:
                # Downloaded and scanned: move reading progress to the file, drop the stand-in.
                progress = list((await session.execute(
                    select(ReadingProgress).where(ReadingProgress.item_id == existing.id)
                )).scalars())
                for p in progress:
                    has = await session.scalar(select(ReadingProgress).where(
                        ReadingProgress.item_id == real.id, ReadingProgress.user_id == p.user_id))
                    if has is None:
                        p.item_id = real.id
                    else:
                        await session.delete(p)
                await session.delete(existing)
            continue
        if existing is not None and existing.published_at is None:
            existing.published_at = _upload_date(ch)
        if existing is None:
            title = ch.get("name") or (f"Chapter {number:g}" if number is not None else "Chapter")
            uploaded = _upload_date(ch)
            session.add(Item(
                library_id=row.library_id, series_id=series.id, media_type=MediaType.COMIC,
                uuid=str(uuidlib.uuid4()), title=str(title)[:1024], sort_title=str(title)[:1024],
                series_index=float(number) if number is not None and number >= 0 else None,
                guid=guid, cover_path=series.cover_path, published_at=uploaded,
                added_at=uploaded or dt.datetime.now(dt.UTC),
                credits=[], tags=[], files=[],
            ))
    # Chapters the source no longer lists (and that were never downloaded).
    for guid, it in virtual.items():
        if guid not in live:
            await session.delete(it)
    await session.flush()


def _upload_date(ch: dict) -> dt.datetime | None:
    """An extension chapter's upload date (ms since epoch), if it's a real one."""
    try:
        ms = int(ch.get("uploadDate") or 0)
    except (TypeError, ValueError):
        return None
    if ms <= 946684800000:  # 2000-01-01: sources use 0 or tiny values for "unknown"
        return None
    return dt.datetime.fromtimestamp(ms / 1000, dt.UTC)


async def remove_virtual(session: AsyncSession, row: SourceFollow) -> None:
    from sqlalchemy import delete

    from trove.models import Item

    if row.series_id:
        await session.execute(
            delete(Item).where(Item.series_id == row.series_id, Item.guid.like("ext:%"))
        )


async def poll_extensions() -> None:
    """Scheduled: follow extension downloads, rescan as chapters arrive."""
    from trove.api.v1.libraries import run_scan
    from trove.db import session_scope
    from trove.extensions import client
    from trove.extensions.runtime import runtime

    if not runtime.running:
        return
    rescan: set[int] = set()
    async with session_scope() as session:
        from trove.extensions.staging import collect

        try:
            rescan |= await collect(session)
        except Exception as exc:  # noqa: BLE001 - keep polling progress regardless
            log.warning("moving finished downloads failed: %s", exc)
        rows = await session.execute(
            select(SourceFollow).where(
                SourceFollow.source.like("suwayomi:%"), SourceFollow.state == "downloading"
            )
        )
        for row in list(rows.scalars()):
            try:
                done, total = await client.progress(int(row.source_id))
            except Exception as exc:  # noqa: BLE001
                row.last_error = str(exc)[:500]
                continue
            if done > downloaded_count(row):
                rescan.add(row.library_id)
                row.state = "reconcile"
            row.downloaded, row.total_chapters = json.dumps(done), total
            if done >= total and row.state != "reconcile":
                row.state = "idle"
            if row.request_id:
                req = await session.get(MediaRequest, row.request_id)
                if req and req.status == "processing":
                    req.note = f"{done}/{total} chapters downloaded"
    for library_id in rescan:
        await run_scan(library_id)
    if rescan:
        # Swap newly downloaded chapters in for their streamed stand-ins.
        async with session_scope() as session:
            rows = await session.execute(
                select(SourceFollow).where(SourceFollow.source.like("suwayomi:%"))
            )
            for row in list(rows.scalars()):
                if row.library_id not in rescan:
                    continue
                try:
                    chapters = await client.chapters(int(row.source_id), refresh=False)
                    await reconcile_extension(session, row, chapters)
                    done = sum(1 for c in chapters if c.get("isDownloaded"))
                    row.state = "downloading" if done < row.total_chapters and row.download_mode == "all" else "idle"
                except Exception as exc:  # noqa: BLE001
                    row.last_error = str(exc)[:500]


async def check_updates() -> None:
    """Scheduled: queue every followed series to look for new chapters."""
    from trove.db import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(SourceFollow).where(
                SourceFollow.auto_update.is_(True), SourceFollow.state != "downloading"
            )
        )
        for row in rows.scalars():
            row.state = "queued"
    await run_queue()
