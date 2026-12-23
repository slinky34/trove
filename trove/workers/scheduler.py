"""Periodic background jobs.

An asyncio task rather than Celery/APScheduler: the only recurring work is a
rescan and a cache purge, and a single-container deployment is the whole point of
this project. Adding a broker would be a real operational cost for no benefit.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from trove.config import get_settings
from trove.db import session_scope
from trove.metadata import cache

log = logging.getLogger(__name__)


async def periodic_scan_loop() -> None:
    settings = get_settings()
    interval = settings.scan_interval_minutes
    if interval <= 0:
        log.info("periodic scanning disabled")
        return

    from trove.api.v1.libraries import scan_all_enabled

    while True:
        await asyncio.sleep(interval * 60)
        try:
            log.info("starting periodic rescan")
            await scan_all_enabled()
            async with session_scope() as session:
                purged = await cache.purge_expired(session)
            if purged:
                log.info("purged %d expired metadata cache entries", purged)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failing rescan must not kill the loop, or scanning silently stops
            # until the container is restarted.
            log.exception("periodic rescan failed; will retry next interval")


async def _every(minutes: float, fn, name: str, initial_delay: float = 60) -> None:
    if minutes <= 0:
        return
    await asyncio.sleep(initial_delay)
    while True:
        try:
            await fn()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("%s failed; will retry next interval", name)
        await asyncio.sleep(minutes * 60)


async def _podcasts() -> None:
    from trove.podcasts import refresh_all

    await refresh_all()


async def _requests() -> None:
    from trove.services.dispatch import check_requests

    await check_requests()


async def _manga_worker() -> None:
    """Runs queued manga downloads as soon as they're queued (or every minute)."""
    from trove.sources import manga

    await asyncio.sleep(10)
    while True:
        try:
            await manga.run_queue()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("manga download worker failed")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(manga._wake.wait(), timeout=60)


async def _manga_updates() -> None:
    from trove.sources import manga

    await manga.check_updates()


async def _release_dates() -> None:
    from trove.sources import releases

    await releases.refresh_release_dates()


async def _watch() -> None:
    from trove import watcher

    try:
        await watcher.watch_forever()
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("folder watcher crashed")


async def _people() -> None:
    from trove import people

    await people.enrich_missing()


async def _series_links() -> None:
    from trove import serieslinks

    await serieslinks.backfill()


async def _extension_downloads() -> None:
    from trove.sources import manga

    await manga.poll_extensions()


async def _book_downloads() -> None:
    from trove.sources import books

    await books.poll_clients()


async def _start_extensions() -> None:
    from trove.extensions.runtime import start_if_enabled

    await asyncio.sleep(5)
    await start_if_enabled()


async def _bookdrop() -> None:
    from trove import bookdrop

    await bookdrop.scheduled()


async def _drive() -> None:
    from trove import drive

    await drive.sync_watched()


async def _backup() -> None:
    from trove import tools

    await tools.scheduled_backup()


async def _playlists() -> None:
    from trove.music import bringing

    await bringing.check_followed()


async def _plays() -> None:
    from trove.music import lastfm

    await lastfm.worker()


def start(app_state) -> None:
    settings = get_settings()
    app_state.scheduler_tasks = [
        asyncio.create_task(_every(1, _bookdrop, "bookdrop", 45)),
        asyncio.create_task(_every(settings.drive_check_minutes, _drive, "Google Drive folders", 150)),
        asyncio.create_task(_every(30, _backup, "backup", 600)),
        asyncio.create_task(_manga_worker()),
        asyncio.create_task(_every(30, _playlists, "followed playlists", 200)),
        asyncio.create_task(_plays()),
        asyncio.create_task(
            _every(settings.manga_update_minutes, _manga_updates, "manga updates", 300)
        ),
        asyncio.create_task(_every(60, _release_dates, "chapter release dates", 240)),
        asyncio.create_task(_every(30, _people, "author photos and bios", 420)),
        asyncio.create_task(_every(60, _series_links, "series relationships", 900)),
        asyncio.create_task(_every(2, _book_downloads, "download-client poll", 90)),
        asyncio.create_task(_every(1, _extension_downloads, "extension download poll", 60)),
        asyncio.create_task(_start_extensions()),
        asyncio.create_task(periodic_scan_loop()),
        asyncio.create_task(_watch()),
        asyncio.create_task(_every(settings.podcast_refresh_minutes, _podcasts, "podcast refresh")),
        asyncio.create_task(
            _every(settings.request_check_minutes, _requests, "request check", 120)
        ),
    ]


async def stop(app_state) -> None:
    from trove.extensions.runtime import runtime

    await runtime.stop()
    for task in getattr(app_state, "scheduler_tasks", []):
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
