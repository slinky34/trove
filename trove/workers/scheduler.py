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


def start(app_state) -> None:
    app_state.scheduler_task = asyncio.create_task(periodic_scan_loop())


async def stop(app_state) -> None:
    task = getattr(app_state, "scheduler_task", None)
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
