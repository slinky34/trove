"""Library management: create, browse the filesystem, scan."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_admin, current_user
from trove.db import get_session, session_scope
from trove.models import Item, Library, MediaType, ScanJob, ScanStatus, Track, User
from trove.scanner import LibraryScanner
from trove.schemas import (
    LibraryCreate,
    LibraryOut,
    LibraryUpdate,
    PathEntry,
    PathListing,
    ScanJobOut,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/libraries", tags=["libraries"])

# Extensions counted when previewing a folder in the browser, so the admin can
# see at a glance whether they picked the right directory.
_PREVIEW_EXTS = {
    ".epub",
    ".kepub",
    ".pdf",
    ".mobi",
    ".azw3",
    ".cbz",
    ".cbr",
    ".cb7",
    ".m4b",
    ".m4a",
    ".mp3",
    ".flac",
    ".ogg",
    ".opus",
    ".aac",
    ".wma",
    ".wav",
    ".aiff",
}


@router.get("", response_model=list[LibraryOut])
async def list_libraries(
    # Apps from before the music library can't read a list with one in it, so it has to be asked for.
    music: bool = False,
    session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[LibraryOut]:
    from trove.api.access import allowed_libraries

    rows = await session.execute(select(Library).order_by(Library.name))
    allowed = allowed_libraries(user)
    libraries = [lib for lib in rows.scalars() if (allowed is None or lib.id in allowed)
                 and (music or lib.media_type != MediaType.MUSIC)]
    counts = dict(
        (
            await session.execute(
                select(Item.library_id, func.count(Item.id)).group_by(Item.library_id)
            )
        ).all()
    )
    if music:
        counts.update((await session.execute(
            select(Track.library_id, func.count(Track.id)).where(Track.missing.is_(False)).group_by(Track.library_id)
        )).all())
    names = dict((await session.execute(
        select(User.id, func.coalesce(User.display_name, User.username))
        .where(User.id.in_([lib.owner_id for lib in libraries if lib.owner_id]))
    )).all()) if any(lib.owner_id for lib in libraries) else {}
    return [
        LibraryOut.model_validate(lib).model_copy(
            update={"item_count": counts.get(lib.id, 0), "scanning": lib.id in ACTIVE_SCANS,
                    "owner": names.get(lib.owner_id), "mine": lib.owner_id == user.id,
                    # Where a personal library sits on the server is nobody's business.
                    **({"path": ""} if lib.owner_id else {})}
        )
        for lib in libraries
    ]


@router.post("", response_model=LibraryOut, status_code=status.HTTP_201_CREATED)
async def create_library(
    payload: LibraryCreate,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> LibraryOut:
    path = Path(payload.path).expanduser()
    if not path.is_dir():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"{path} is not a directory inside the container. Check that the host "
                f"folder is bind-mounted in docker-compose.yml."
            ),
        )
    if not os.access(path, os.R_OK):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{path} is not readable. Check PUID/PGID and host permissions.",
        )

    resolved = str(path.resolve())
    from trove import userlibs

    people = userlibs.root().resolve()
    if Path(resolved) == people or people in Path(resolved).parents:
        raise HTTPException(400, "That folder holds people's personal libraries. Pick another one.")
    clash = await session.scalar(select(Library).where(Library.path == resolved))
    if clash is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Library {clash.name!r} already covers that path",
        )

    library = Library(
        name=payload.name,
        path=resolved,
        media_type=payload.media_type,
        fetch_metadata=payload.fetch_metadata and payload.media_type != MediaType.MUSIC,
        extensions=payload.extensions,
    )
    session.add(library)
    await session.commit()
    await session.refresh(library)

    background.add_task(run_scan, library.id)
    return LibraryOut.model_validate(library)


@router.patch("/{library_id}", response_model=LibraryOut)
async def update_library(
    library_id: int,
    payload: LibraryUpdate,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> LibraryOut:
    library = await session.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=404, detail="Library not found")
    changes = payload.model_dump(exclude_unset=True)
    if "bookdrop_path" in changes:
        changes["bookdrop_path"] = await _check_drop_folder(session, library, changes["bookdrop_path"])
    for field, value in changes.items():
        setattr(library, field, value)
    session.add(library)
    await session.commit()
    await session.refresh(library)
    return LibraryOut.model_validate(library)


async def _check_drop_folder(session: AsyncSession, library: Library, raw: str | None) -> str | None:
    """A library's own Bookdrop folder: absolute, outside every library, and creatable."""
    text = (raw or "").strip()
    if not text:
        return None
    if library.media_type.value not in ("book", "audiobook", "comic"):
        raise HTTPException(400, "Bookdrop works for ebook, audiobook and comic libraries")
    folder = Path(text)
    if not folder.is_absolute():
        raise HTTPException(400, "Use a full path, like /library/bookdrop/Manga")
    folder = folder.resolve()
    for other in (await session.scalars(select(Library))).all():
        root = Path(other.path).resolve()
        if folder == root or root in folder.parents:
            raise HTTPException(400, f"That folder is inside the {other.name} library, so its scans would pick files up "
                                     "before they're sorted. Use a folder outside your libraries.")
        if other.id != library.id and other.bookdrop_path and Path(other.bookdrop_path).resolve() == folder:
            raise HTTPException(400, f"{other.name} already uses that folder")
    from trove.bookdrop import drop_dir

    if folder == drop_dir().resolve():
        raise HTTPException(400, "That's the shared Bookdrop folder. Use a folder of its own, like "
                                 f"{drop_dir() / library.name}")
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(400, f"Trove can't create {folder}: {exc.strerror or exc}") from exc
    return str(folder)


class SourcesIn(BaseModel):
    # Provider names, best first; null = the default order for this library's type.
    order: list[str] | None = None
    fill_gaps: bool = True


@router.get("/{library_id}/metadata-sources")
async def get_metadata_sources(
    library_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> dict:
    """This library's metadata sources: every provider for its media type, in the
    library's order, with whether each is used and switched on server-wide."""
    from trove.metadata.providers import ORDER, ProviderRegistry, list_specs
    from trove.metadata.service import metadata_config

    library = await session.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=404, detail="Library not found")
    cfg = metadata_config(library)
    specs = [sp for sp in list_specs() if library.media_type in sp.media_types]
    default = [n for n in ORDER.get(library.media_type, ()) if any(sp.name == n for sp in specs)]
    order = cfg.get("order")
    chosen = order if order is not None else default
    rest = [sp.name for sp in specs if sp.name not in chosen]
    registry = ProviderRegistry(session)
    sources = []
    for name in [*chosen, *rest]:
        spec = next((sp for sp in specs if sp.name == name), None)
        if spec is None:
            continue
        state = await registry.state(name)
        sources.append({
            "name": name, "label": spec.label, "summary": spec.summary,
            "used": name in chosen, "available": state.usable,
        })
    return {"custom": order is not None, "fill_gaps": bool(cfg.get("fill_gaps", True)), "sources": sources,
            "default": default}


@router.put("/{library_id}/metadata-sources")
async def set_metadata_sources(
    library_id: int, body: SourcesIn, session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> dict:
    import json

    from trove.metadata.providers import list_specs

    library = await session.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=404, detail="Library not found")
    known = {sp.name for sp in list_specs() if library.media_type in sp.media_types}
    order = None if body.order is None else [n for n in dict.fromkeys(body.order) if n in known]
    library.metadata_sources = json.dumps({"order": order, "fill_gaps": body.fill_gaps})
    await session.commit()
    return await get_metadata_sources(library_id, session, _)


@router.delete("/{library_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_library(
    library_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> None:
    """Removes the library from the catalog. Files on disk are never touched."""
    from trove.sources import settings as source_settings

    library = await session.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=404, detail="Library not found")
    if library_id in ACTIVE_SCANS:
        # Stop the scan first; it would otherwise keep writing into a library
        # that no longer exists.
        from trove.scanner.service import CANCEL

        CANCEL.add(library_id)
        for _ in range(100):
            if library_id not in ACTIVE_SCANS:
                break
            await asyncio.sleep(0.1)
    if library.media_type == MediaType.MUSIC:
        from trove.covers import delete_cover
        from trove.music.scan import cover_files

        for cover in await cover_files(session, library_id):
            delete_cover(cover)
    await session.delete(library)
    # Don't leave download destinations pointing at a library that's gone.
    cfg = await source_settings.load(session)
    stale = {k: None for k in ("book_library_id", "audiobook_library_id", "manga_library_id")
             if cfg.get(k) == library_id}
    if stale:
        await source_settings.save(session, stale)
    await session.commit()


@router.post("/{library_id}/scan/cancel")
async def cancel_scan(library_id: int, session: AsyncSession = Depends(get_session),
                      _: User = Depends(current_admin)) -> dict:
    """Stop a running scan after the file it is on. Items already found stay."""
    from trove.scanner.service import CANCEL

    if library_id in ACTIVE_SCANS:
        CANCEL.add(library_id)
        return {"cancelling": True}
    # Nothing running here: close any leftover "running" record.
    running = await session.scalar(
        select(ScanJob).where(ScanJob.library_id == library_id, ScanJob.status.in_(("queued", "running")))
    )
    if running is not None:
        running.status = ScanStatus.FAILED
        running.message = "Cancelled"
        running.finished_at = dt.datetime.now(dt.UTC)
        await session.commit()
    return {"cancelling": False}


@router.post("/{library_id}/scan", response_model=ScanJobOut, status_code=status.HTTP_202_ACCEPTED)
async def trigger_scan(
    library_id: int,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> ScanJobOut:
    library = await session.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=404, detail="Library not found")

    running = await session.scalar(
        select(ScanJob).where(
            ScanJob.library_id == library_id, ScanJob.status.in_(("queued", "running"))
        )
    )
    if running is not None and library_id in ACTIVE_SCANS:
        # Returning the in-flight job rather than 409 keeps the UI's poll loop simple.
        return ScanJobOut.model_validate(running)
    if running is not None:
        # A "running" record with no scan behind it (hung, or cut off by a
        # restart): close it, otherwise this button would do nothing forever.
        running.status = ScanStatus.FAILED
        running.message = "Abandoned (no scan was running); started a new one"
        running.finished_at = dt.datetime.now(dt.UTC)

    job = ScanJob(library_id=library_id)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    background.add_task(run_scan, library_id, job.id)
    return ScanJobOut.model_validate(job)


@router.get("/{library_id}/scans", response_model=list[ScanJobOut])
async def list_scans(
    library_id: int,
    limit: int = Query(default=10, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> list[ScanJobOut]:
    from trove.api.access import allowed_libraries

    allowed = allowed_libraries(user)
    if allowed is not None and library_id not in allowed:
        return []
    rows = await session.execute(
        select(ScanJob)
        .where(ScanJob.library_id == library_id)
        .order_by(ScanJob.id.desc())
        .limit(limit)
    )
    return [ScanJobOut.model_validate(j) for j in rows.scalars()]


@router.get("/browse/paths", response_model=PathListing)
async def browse(
    path: str = Query(default="/"),
    _: User = Depends(current_admin),
) -> PathListing:
    """Folder picker for the "add library" flow.

    Admin-only, and read-only: it lists directories so an operator can find their
    bind-mount without guessing container paths. It never reveals file contents.
    """
    target = Path(path).expanduser()
    if not target.is_dir():
        raise HTTPException(status_code=404, detail=f"{target} is not a directory")

    entries: list[PathEntry] = []
    try:
        with os.scandir(target) as it:
            for entry in it:
                if entry.name.startswith("."):
                    continue
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                entries.append(
                    PathEntry(
                        name=entry.name,
                        path=str(Path(entry.path)),
                        is_dir=True,
                        media_file_count=_count_media(Path(entry.path)),
                    )
                )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=f"{target} is not readable"
        ) from exc

    entries.sort(key=lambda e: e.name.lower())
    resolved = target.resolve()
    return PathListing(
        path=str(resolved),
        parent=str(resolved.parent) if resolved.parent != resolved else None,
        entries=entries,
    )


def _count_media(directory: Path, cap: int = 200) -> int:
    """Shallow, bounded count. A full recursive walk of a big share would make the
    folder picker take minutes."""
    count = 0
    try:
        with os.scandir(directory) as it:
            for entry in it:
                if count >= cap:
                    break
                if entry.is_file(follow_symlinks=False):
                    if Path(entry.name).suffix.lower() in _PREVIEW_EXTS:
                        count += 1
    except OSError:
        return 0
    return count


# Library ids with a scan actually running in this process.
ACTIVE_SCANS: set[int] = set()


async def run_scan(library_id: int, job_id: int | None = None) -> None:
    """Background entry point. Owns its own session — the request's is long gone."""
    if library_id in ACTIVE_SCANS:
        return
    ACTIVE_SCANS.add(library_id)
    try:
        await _run_scan(library_id, job_id)
    finally:
        ACTIVE_SCANS.discard(library_id)


async def _run_scan(library_id: int, job_id: int | None = None) -> None:
    async with session_scope() as session:
        library = await session.get(Library, library_id)
        if library is None or not library.enabled:
            return
        auto_metadata = library.fetch_metadata
        job = await session.get(ScanJob, job_id) if job_id else None
        scanner = LibraryScanner(session)
        try:
            stats = await scanner.scan(library, job)
        except Exception:
            log.exception("scan failed for library %s", library_id)
            return

    # Libraries with "auto-fetch metadata" on get new items matched right away —
    # in the background, so the next library's scan doesn't wait for hundreds
    # of provider lookups (that made later libraries look like they never scanned).
    if auto_metadata and stats.added:
        _start_enrichment(library_id)

    log.info(
        "scan of %s complete: +%d ~%d -%d (%d errors)",
        library_id,
        stats.added,
        stats.updated,
        stats.removed,
        stats.errors,
    )
    # The scan itself reads files only. Metadata is fetched afterwards, and only
    # for libraries with "auto-fetch metadata" switched on.


_enrich_tasks: set[asyncio.Task] = set()
_enrich_lock = asyncio.Lock()


def _start_enrichment(library_id: int) -> None:
    from trove.api.v1.metadata import enrich_in_background

    async def one_at_a_time() -> None:
        # One library's metadata at a time: providers rate-limit per server.
        async with _enrich_lock:
            await enrich_in_background(library_id)

    task = asyncio.create_task(one_at_a_time())
    _enrich_tasks.add(task)
    task.add_done_callback(_enrich_tasks.discard)


async def scan_all_enabled() -> None:
    """Used by startup and the periodic scheduler."""
    async with session_scope() as session:
        rows = await session.execute(select(Library).where(Library.enabled.is_(True)))
        library_ids = [lib.id for lib in rows.scalars()]
    for library_id in library_ids:
        await run_scan(library_id)
        await asyncio.sleep(0)


# -- quick setup ---------------------------------------------------------------

# (folder, display name, media type, source-settings key it becomes the default for)
STANDARD_LIBRARIES = (
    ("books", "Books", MediaType.BOOK, "book_library_id"),
    ("audiobooks", "Audiobooks", MediaType.AUDIOBOOK, "audiobook_library_id"),
    ("comics", "Comics", MediaType.COMIC, None),
    ("manga", "Manga & Manhwa", MediaType.COMIC, "manga_library_id"),
    ("podcasts", "Podcasts", MediaType.PODCAST, None),
    ("music", "Music", MediaType.MUSIC, None),
)


class QuickSetupIn(BaseModel):
    root: str = "/library"
    folders: list[str] = [f for f, *_ in STANDARD_LIBRARIES]


@router.get("/quick-setup")
async def quick_setup_info(_: User = Depends(current_admin)) -> dict:
    root = Path("/library")
    return {
        "root": str(root),
        "root_exists": root.is_dir(),
        "writable": root.is_dir() and os.access(root, os.W_OK),
        "folders": [
            {"folder": f, "name": n, "media_type": t.value, "exists": (root / f).is_dir()}
            for f, n, t, _ in STANDARD_LIBRARIES
        ],
    }


@router.post("/quick-setup")
async def quick_setup(
    payload: QuickSetupIn,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> dict:
    """Create the standard sub-folders under one parent folder, add each as a
    library, and make them the default download destinations."""
    from trove.sources import settings as source_settings

    root = Path(payload.root).expanduser()
    if not root.is_dir():
        raise HTTPException(
            400,
            f"{root} isn't mounted in the container. Set LIBRARY_PATH in .env "
            "(it's mounted at /library) and restart.",
        )
    cfg = await source_settings.load(session)
    defaults: dict = {}
    created, existing, problems = [], [], []
    for folder, name, media_type, setting in STANDARD_LIBRARIES:
        if folder not in payload.folders:
            continue
        path = root / folder
        try:
            path.mkdir(exist_ok=True)
        except OSError as exc:
            problems.append(f"{path}: {exc.strerror or exc}")
            continue
        resolved = str(path.resolve())
        library = await session.scalar(select(Library).where(Library.path == resolved))
        if library is None:
            library = Library(
                name=name, path=resolved, media_type=media_type,
                fetch_metadata=media_type not in (MediaType.PODCAST, MediaType.MUSIC),
            )
            session.add(library)
            await session.flush()
            created.append(name)
        else:
            existing.append(library.name)
        if setting and not cfg.get(setting):
            defaults[setting] = library.id
    if defaults:
        await source_settings.save(session, defaults)
    await session.commit()
    background.add_task(scan_all_enabled)
    return {"created": created, "existing": existing, "problems": problems}
