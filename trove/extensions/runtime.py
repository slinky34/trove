"""The embedded extension engine: a private, headless Suwayomi-Server.

Mihon/Tachiyomi extensions are Android APKs that only run on a JVM, so Trove
ships Suwayomi-Server inside its image and runs it as a child process bound to
127.0.0.1. It is never exposed; Trove is its only client. It starts only once
extensions are switched on (Settings → Sources), so installs that don't use
them pay nothing for the JVM.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
from pathlib import Path

import httpx

from trove.config import get_settings

log = logging.getLogger(__name__)

JAR = Path(os.environ.get("TROVE_SUWAYOMI_JAR", "/opt/suwayomi/Suwayomi-Server.jar"))
PORT = int(os.environ.get("TROVE_EXTENSIONS_PORT", "4567"))
BASE = f"http://127.0.0.1:{PORT}"
JAVA_OPTS = os.environ.get("TROVE_EXTENSIONS_JAVA_OPTS", "-Xmx768m")


class EngineUnavailable(Exception):
    pass


class _Runtime:
    def __init__(self) -> None:
        self.proc: asyncio.subprocess.Process | None = None
        self.downloads: Path | None = None
        self.last_error: str | None = None
        self._lock = asyncio.Lock()
        self._log_task: asyncio.Task | None = None

    @property
    def installed(self) -> bool:
        return JAR.is_file() and shutil.which("java") is not None

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def ready(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                r = await client.post(f"{BASE}/api/graphql", json={"query": "{ __typename }"})
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def start(self, downloads: Path) -> None:
        """Start (or restart, if the downloads folder changed) and wait until ready."""
        async with self._lock:
            if self.running and self.downloads == downloads:
                return
            if not self.installed:
                raise EngineUnavailable(
                    "This Trove image doesn't include the extension engine (Java + Suwayomi). "
                    "Use the official image, or build with WITH_EXTENSIONS=true."
                )
            await self._stop()
            root = get_settings().data_dir / "suwayomi"
            root.mkdir(parents=True, exist_ok=True)
            try:
                downloads.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise EngineUnavailable(f"Can't create {downloads}: {exc}") from exc
            prop = "-Dsuwayomi.tachidesk.config.server."
            args = [
                *JAVA_OPTS.split(),
                f"{prop}rootDir={root}",
                f"{prop}ip=127.0.0.1",
                f"{prop}port={PORT}",
                f"{prop}downloadsPath={downloads}",
                f"{prop}downloadAsCbz=true",
                f"{prop}webUIEnabled=false",
                f"{prop}initialOpenInBrowserEnabled=false",
                f"{prop}systemTrayEnabled=false",
                f"{prop}webUIUpdateCheckInterval=0",
                f"{prop}kcefEnabled=false",
                "-jar",
                str(JAR),
            ]
            log.info("starting extension engine (downloads → %s)", downloads)
            env = {**os.environ, "MALLOC_ARENA_MAX": "2"}
            self.proc = await asyncio.create_subprocess_exec(
                "java", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env=env, cwd=str(root),
            )
            self._log_task = asyncio.create_task(self._pump(self.proc))
            self.downloads = downloads
            for _ in range(120):  # first start unpacks and migrates; allow ~2 min
                if self.proc.returncode is not None:
                    self.last_error = f"Extension engine exited with code {self.proc.returncode}"
                    raise EngineUnavailable(self.last_error + " (see the Trove logs)")
                if await self.ready():
                    self.last_error = None
                    log.info("extension engine ready")
                    return
                await asyncio.sleep(1)
            self.last_error = "Extension engine didn't come up within 2 minutes"
            raise EngineUnavailable(self.last_error)

    async def _pump(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        engine_log = logging.getLogger("trove.extensions.engine")
        async for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if " ERROR " in line or "Exception" in line:
                engine_log.warning(line[:500])
            else:
                engine_log.debug(line[:500])

    async def _stop(self) -> None:
        if self.proc is None:
            return
        if self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), timeout=20)
            except TimeoutError:
                self.proc.kill()
        if self._log_task:
            self._log_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._log_task
        self.proc = None

    async def stop(self) -> None:
        async with self._lock:
            await self._stop()


runtime = _Runtime()


async def ensure_running(session) -> None:
    """Start the engine if extensions are on, pointed at the manga library."""
    from trove.sources import settings as source_settings

    cfg = await source_settings.load(session)
    if not cfg.get("extensions_enabled"):
        raise EngineUnavailable("Manga extensions are switched off (Settings → Sources)")
    library = await source_settings.manga_library(session)
    if library is None:
        raise EngineUnavailable(
            "No comics/manga library to download into. Add one in Settings → Libraries "
            "(Quick setup creates /library/manga)."
        )
    await session.commit()
    root = Path(library.path)
    downloads = await prepare_layout(session, library.id, root)
    await runtime.start(downloads)


ENGINE_DIR = ".trove-engine"


def _link_layout(root: Path) -> Path | None:
    """Make <root>/.trove-engine/mangas a link to <root>, so the engine's
    <downloads>/mangas/<Source>/<Series>/ is really <root>/<Source>/<Series>/.
    Returns the downloads path to give the engine, or None if links can't be
    made on this filesystem."""
    engine = root / ENGINE_DIR
    link = engine / "mangas"
    try:
        engine.mkdir(parents=True, exist_ok=True)
        if link.is_symlink():
            if link.resolve() == root.resolve():
                return engine
            link.unlink()
        elif link.exists():
            return None  # a real folder in the way; leave it alone
        link.symlink_to("..", target_is_directory=True)
        if link.resolve() != root.resolve():
            link.unlink()
            return None
        return engine
    except OSError as exc:
        log.info("can't use the <Source>/<Series> layout here (%s); keeping mangas/", exc)
        return None


async def prepare_layout(session, library_id: int, root: Path) -> Path:
    """Downloads go to <library>/<Source (LANG)>/<Series>/<chapter>.cbz (no
    'mangas' level). Older downloads under <library>/mangas/ are moved up, and
    their database paths rewritten, so reading progress is kept."""

    from sqlalchemy import update

    from trove.models import MediaFile, SourceFollow

    engine = await asyncio.to_thread(_link_layout, root)
    if engine is None:
        return root
    old = root / "mangas"
    if old.is_dir() and not old.is_symlink():
        await runtime._stop()  # the engine must not be writing while files move
        moved = 0
        for src in sorted(old.iterdir()):
            dest = root / src.name
            try:
                if dest.exists():
                    # Merge series folders into an existing source folder.
                    for child in src.iterdir():
                        target = dest / child.name
                        if not target.exists():
                            shutil.move(str(child), str(target))
                    if not any(src.iterdir()):
                        src.rmdir()
                else:
                    shutil.move(str(src), str(dest))
                moved += 1
            except OSError as exc:
                log.warning("couldn't move %s: %s", src, exc)
        old_prefix, new_prefix = f"{old}/", f"{root}/"
        rows = (await session.execute(
            MediaFile.__table__.select().where(MediaFile.path.like(f"{old_prefix}%"))
        )).all()
        for r in rows:
            new_path = new_prefix + r.path[len(old_prefix):]
            if Path(new_path).exists():
                await session.execute(
                    update(MediaFile).where(MediaFile.id == r.id).values(path=new_path)
                )
        await session.execute(
            update(SourceFollow).where(SourceFollow.folder == str(old)).values(folder=str(root))
        )
        await session.commit()
        try:
            if not any(old.iterdir()):
                old.rmdir()
        except OSError:
            pass
        log.info("moved %d manga source folder(s) out of %s", moved, old)
    return engine


async def start_if_enabled() -> None:
    """Called at Trove startup."""
    from trove.db import session_scope

    try:
        async with session_scope() as session:
            await ensure_running(session)
    except EngineUnavailable as exc:
        log.info("extension engine not started: %s", exc)
    except Exception:  # noqa: BLE001
        log.exception("extension engine failed to start")
