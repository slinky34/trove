"""Watch library folders and scan when files appear, change or go (Audiobookshelf's
"auto-detect library updates"). The periodic scan stays as a safety net.

A burst of changes (a download writing a dozen files) waits until things have
been quiet for a while, then scans that library once.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from sqlalchemy import select

from trove.config import get_settings

log = logging.getLogger(__name__)
QUIET_SECONDS = 45
RELOAD_SECONDS = 300  # pick up libraries added or removed


async def _libraries() -> dict[str, int]:
    from trove.db import session_scope
    from trove.models import Library

    async with session_scope() as session:
        rows = await session.execute(select(Library.id, Library.path).where(Library.enabled.is_(True)))
        return {path: lid for lid, path in rows.all() if Path(path).is_dir()}


def _library_for(changed: str, libs: dict[str, int]) -> int | None:
    best = None
    for path, lid in libs.items():
        if changed == path or changed.startswith(path.rstrip("/") + "/"):
            if best is None or len(path) > len(best[0]):
                best = (path, lid)
    return best[1] if best else None


def _interesting(path: str) -> bool:
    name = Path(path).name
    return not (name.startswith(".") or name.endswith((".part", ".tmp", ".crdownload", "~")) or "/.originals/" in path)


async def watch_forever() -> None:
    settings = get_settings()
    if not settings.watch_folders:
        log.info("folder watching is off")
        return
    from watchfiles import awatch

    from trove.api.v1.libraries import run_scan

    await asyncio.sleep(20)
    while True:
        libs = await _libraries()
        if not libs:
            await asyncio.sleep(RELOAD_SECONDS)
            continue
        log.info("watching %d library folder(s) for changes%s", len(libs),
                 " (polling)" if settings.watch_polling else "")
        stop = asyncio.Event()
        reload = asyncio.get_running_loop().call_later(RELOAD_SECONDS, stop.set)
        pending: dict[int, asyncio.TimerHandle] = {}
        loop = asyncio.get_running_loop()

        def due(lid: int, pending=pending, loop=loop) -> None:
            pending.pop(lid, None)
            log.info("files changed in library %s; scanning", lid)
            loop.create_task(run_scan(lid))

        try:
            async for changes in awatch(*libs.keys(), stop_event=stop, recursive=True,
                                        force_polling=settings.watch_polling, poll_delay_ms=10_000,
                                        rust_timeout=5_000, yield_on_timeout=False):
                for _, changed in changes:
                    if not _interesting(changed):
                        continue
                    lid = _library_for(changed, libs)
                    if lid is None:
                        continue
                    if lid in pending:
                        pending[lid].cancel()
                    pending[lid] = loop.call_later(QUIET_SECONDS, due, lid)
        except Exception as exc:  # noqa: BLE001 - e.g. a folder vanished; try again later
            log.warning("folder watching stopped: %s; retrying", exc)
            await asyncio.sleep(60)
        finally:
            reload.cancel()
