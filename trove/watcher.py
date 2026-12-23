"""Watch library folders and scan when files appear, change or go (Audiobookshelf's
"auto-detect library updates"). The periodic scan stays as a safety net.

A burst of changes (a download writing a dozen files) waits until things have
been quiet for a while, then scans that library once.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import select

from trove.config import get_settings

log = logging.getLogger(__name__)
START_SECONDS = 20
QUIET_SECONDS = 45
RELOAD_SECONDS = 300  # pick up libraries added or removed


async def _libraries() -> dict[str, int]:
    from trove.db import session_scope
    from trove.models import Library

    async with session_scope() as session:
        rows = await session.execute(select(Library.id, Library.path).where(Library.enabled.is_(True)))
        found = {path: lid for lid, path in rows.all()}
    # A drive that is asleep or gone can take its time to say so.
    return await asyncio.to_thread(lambda: {p: i for p, i in found.items() if Path(p).is_dir()})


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


async def _changes(paths: list[str], polling: bool) -> AsyncIterator[list[str]]:
    """What changes under these folders, seen by a process of its own: see watchproc."""
    script = str(Path(__file__).with_name("watchproc.py"))
    # -P keeps this package's own folder, with modules like calibre.py, off its import path.
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-P", script, json.dumps(paths), "polling" if polling else "native",
        stdout=asyncio.subprocess.PIPE, limit=4 * 1024 * 1024)
    try:
        while line := await proc.stdout.readline():
            yield json.loads(line)
        raise RuntimeError(f"its process ended ({await proc.wait()})")
    finally:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()


async def watch_forever() -> None:
    settings = get_settings()
    if not settings.watch_folders:
        log.info("folder watching is off")
        return
    from trove.api.v1.libraries import run_scan

    loop = asyncio.get_running_loop()
    pending: dict[int, asyncio.TimerHandle] = {}
    scans: set[asyncio.Task] = set()

    def due(lid: int) -> None:
        pending.pop(lid, None)
        log.info("files changed in library %s; scanning", lid)
        task = loop.create_task(run_scan(lid))
        scans.add(task)
        task.add_done_callback(scans.discard)

    await asyncio.sleep(START_SECONDS)
    while True:
        libs = await _libraries()
        if not libs:
            await asyncio.sleep(RELOAD_SECONDS)
            continue
        log.info("watching %d library folder(s) for changes%s", len(libs),
                 " (polling)" if settings.watch_polling else "")
        look = loop.time() + RELOAD_SECONDS
        try:
            async with contextlib.aclosing(_changes(list(libs), settings.watch_polling)) as found:
                async for changes in found:
                    for changed in filter(_interesting, changes):
                        lid = _library_for(changed, libs)
                        if lid is None:
                            continue
                        if lid in pending:
                            pending[lid].cancel()
                        pending[lid] = loop.call_later(QUIET_SECONDS, due, lid)
                    if loop.time() >= look:
                        # Starting over goes through every folder again, so only when
                        # there's something else to watch.
                        if await _libraries() != libs:
                            break
                        look = loop.time() + RELOAD_SECONDS
        except Exception as exc:  # noqa: BLE001 - e.g. a folder vanished; try again later
            log.warning("folder watching stopped: %s; trying again in %d minutes", exc, RELOAD_SECONDS // 60)
            await asyncio.sleep(RELOAD_SECONDS)
