"""Personal libraries: people's own, private until shared. See trove/userlibs.py."""

from __future__ import annotations

import asyncio
import secrets
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import booklog, drive, userlibs
from trove.api.access import INCLUDE_PRIVATE, allowed_libraries, bind_viewer, permissions
from trove.api.deps import current_admin, current_user
from trove.db import get_session
from trove.models import DriveFile, DriveFolder, Item, Library, MediaFile, MediaType, Series, User

router = APIRouter(tags=["personal libraries"])
UPLOAD_LIMIT = 2 * 1024**3  # per file


class NewLibrary(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    media_type: MediaType
    icon: str | None = Field(default=None, max_length=16)
    shared: bool = False


class LibraryEdit(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    icon: str | None = Field(default=None, max_length=16)
    shared: bool | None = None


class FolderIn(BaseModel):
    folder_id: str = Field(min_length=1, max_length=256)
    watch: bool = True


class WatchIn(BaseModel):
    watch: bool


async def _mine(session: AsyncSession, user: User, library_id: int) -> Library:
    library = await session.get(Library, library_id)
    allowed = allowed_libraries(user)
    if library is None or library.owner_id != user.id or (allowed is not None and library_id not in allowed):
        raise HTTPException(404, "Library not found")
    return library


def _may(user: User) -> None:
    if not permissions(user)["own_libraries"]:
        raise HTTPException(403, "Your account isn't allowed to have libraries of its own")


def _name(raw: str) -> str:
    name = raw.strip()
    if not name:
        raise HTTPException(400, "Give the library a name")
    return name


async def _sizes(session: AsyncSession, ids: list[int]) -> dict[int, tuple[int, int]]:
    """library id -> (items, bytes)"""
    if not ids:
        return {}
    items = dict((await session.execute(
        select(Item.library_id, func.count(Item.id)).where(Item.library_id.in_(ids)).group_by(Item.library_id),
        execution_options=INCLUDE_PRIVATE)).all())
    size = dict((await session.execute(
        select(Item.library_id, func.sum(MediaFile.size_bytes)).join(MediaFile, MediaFile.item_id == Item.id)
        .where(Item.library_id.in_(ids)).group_by(Item.library_id),
        execution_options=INCLUDE_PRIVATE)).all())
    return {i: (items.get(i, 0), int(size.get(i) or 0)) for i in ids}


def _drive_out(link: DriveFolder | None) -> dict[str, Any] | None:
    if link is None:
        return None
    return {"folder_id": link.folder_id, "folder_name": link.folder_name, "watch": link.watch,
            "last_sync_at": link.last_sync_at, "last_error": link.last_error,
            "syncing": drive.syncing(link.library_id)}


async def _out(session: AsyncSession, libraries: list[Library]) -> list[dict[str, Any]]:
    from trove.api.v1.libraries import ACTIVE_SCANS

    ids = [lib.id for lib in libraries]
    sizes = await _sizes(session, ids)
    links = {link.library_id: link for link in (await session.scalars(
        select(DriveFolder).where(DriveFolder.library_id.in_(ids)))).all()}
    return [{"id": lib.id, "name": lib.name, "media_type": lib.media_type.value, "icon": lib.icon,
             "shared": lib.shared, "item_count": sizes[lib.id][0], "size_bytes": sizes[lib.id][1],
             "scanning": lib.id in ACTIVE_SCANS, "last_scan_at": lib.last_scan_at,
             "drive": _drive_out(links.get(lib.id))} for lib in libraries]


@router.get("/my/libraries")
async def my_libraries(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    from trove.sources import settings as source_settings

    allowed = allowed_libraries(user)
    rows = [lib for lib in (await session.scalars(
        select(Library).where(Library.owner_id == user.id).order_by(func.lower(Library.name)))).all()
        if allowed is None or lib.id in allowed]
    limit = (await source_settings.load(session)).get("own_library_limit_gb") or 0
    return {"allowed": permissions(user)["own_libraries"], "libraries": await _out(session, rows),
            "used_bytes": await userlibs.used_bytes(session, user.id),
            "limit_bytes": int(float(limit) * 1024**3) or None}


@router.post("/my/libraries", status_code=201)
async def create(body: NewLibrary, session: AsyncSession = Depends(get_session),
                 user: User = Depends(current_user)) -> dict:
    _may(user)
    if getattr(user, "_key_libraries", None) is not None:
        raise HTTPException(403, "This API key is limited to some libraries, so it can't make new ones")
    if body.media_type not in userlibs.TYPES:
        raise HTTPException(400, "A library of your own can hold books, comics or audiobooks")
    name = _name(body.name)
    try:
        folder = await asyncio.to_thread(userlibs.make_folder, user, name)
    except userlibs.UserLibraryError as exc:
        raise HTTPException(503, str(exc)) from exc
    library = Library(name=name, path=str(folder), media_type=body.media_type, icon=body.icon,
                      fetch_metadata=True, owner_id=user.id, shared=body.shared)
    session.add(library)
    await session.commit()
    await bind_viewer(session, user)
    return (await _out(session, [library]))[0]


@router.patch("/my/libraries/{library_id}")
async def edit(library_id: int, body: LibraryEdit, session: AsyncSession = Depends(get_session),
               user: User = Depends(current_user)) -> dict:
    library = await _mine(session, user, library_id)
    fields = body.model_dump(exclude_unset=True)
    if fields.get("name") is not None:
        library.name = _name(fields["name"])
    if "icon" in fields:
        library.icon = fields["icon"] or None
    if fields.get("shared") is not None:
        if fields["shared"]:
            _may(user)
        library.shared = fields["shared"]
    await session.commit()
    return (await _out(session, [library]))[0]


async def _delete(session: AsyncSession, library: Library) -> None:
    """The library, its record of what was read, and its files."""
    from trove.api.v1.libraries import ACTIVE_SCANS
    from trove.scanner.service import CANCEL
    from trove.sources import settings as source_settings

    library_id, folder = library.id, library.path
    if library_id in ACTIVE_SCANS:
        CANCEL.add(library_id)
        for _ in range(100):
            if library_id not in ACTIVE_SCANS:
                break
            await asyncio.sleep(0.1)
    cfg = await source_settings.load(session)
    stale = {k: None for k in ("book_library_id", "audiobook_library_id", "manga_library_id")
             if cfg.get(k) == library_id}
    if stale:
        await source_settings.save(session, stale)
    await booklog.before_delete(session, Item.library_id == library_id)
    await session.execute(Library.__table__.delete().where(Library.id == library_id))
    await session.commit()
    await asyncio.to_thread(userlibs.remove_folder, folder)


@router.delete("/my/libraries/{library_id}", status_code=204)
async def delete(library_id: int, session: AsyncSession = Depends(get_session),
                 user: User = Depends(current_user)) -> None:
    await _delete(session, await _mine(session, user, library_id))


@router.post("/my/libraries/{library_id}/scan", status_code=202)
async def scan(library_id: int, background: BackgroundTasks, session: AsyncSession = Depends(get_session),
               user: User = Depends(current_user)) -> dict:
    library = await _mine(session, user, library_id)
    background.add_task(userlibs.scan_soon, library.id)
    return {"scanning": True}


@router.post("/my/libraries/{library_id}/upload", status_code=201)
async def upload(library_id: int, request: Request, background: BackgroundTasks,
                 session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """One file: the raw body, its name in X-Filename and, for the parts of an audiobook
    or the chapters of a series, what they belong to in X-Group (both percent-encoded)."""
    _may(user)
    library = await _mine(session, user, library_id)
    name = userlibs.clean_name(unquote(request.headers.get("x-filename", "")))
    group = userlibs.clean_name(unquote(request.headers.get("x-group", ""))) or None
    if not name or not userlibs.accepts(library, name):
        raise HTTPException(400, f"{name or 'That'} can't go in {library.name}, which holds "
                                 f"{userlibs.HOLDS[library.media_type]}")
    room = await userlibs.room(session, library)
    full = HTTPException(413, "There's no room left for this file")
    too_big = HTTPException(413, "That file is too big (2 GB at most)")
    declared = int(request.headers.get("content-length") or 0)
    if declared > UPLOAD_LIMIT:
        raise too_big
    if declared > room:
        raise full
    # A hidden folder in the library itself: scans pass it by, and moving out is instant.
    holding = Path(library.path) / f".upload-{secrets.token_hex(8)}"
    size = 0
    try:
        await asyncio.to_thread(holding.mkdir)
        with (holding / "file").open("wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > UPLOAD_LIMIT:
                    raise too_big
                if size > room:
                    raise full
                await asyncio.to_thread(fh.write, chunk)
        if not size:
            raise HTTPException(400, f"{name} is empty")
        final = await asyncio.to_thread(userlibs.file_away, library, holding / "file", name, group)
    except OSError as exc:
        raise HTTPException(500, f"The server couldn't save {name}: {exc.strerror or 'disk error'}") from exc
    finally:
        await asyncio.to_thread(shutil.rmtree, holding, True)
    background.add_task(userlibs.scan_soon, library.id)
    return {"name": final.name, "size": size}


@router.delete("/my/items/{item_id}", status_code=204)
async def delete_item(item_id: int, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> None:
    """Take a book, comic or audiobook out of one of your libraries, files and all."""
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    if item is None:
        raise HTTPException(404, "Item not found")
    library = await _mine(session, user, item.library_id)
    paths = [f.path for f in item.files]
    await asyncio.to_thread(userlibs.remove_files, library, paths)
    await booklog.before_delete(session, Item.id == item_id)
    await session.execute(Item.__table__.delete().where(Item.id == item_id))
    await session.commit()


@router.delete("/my/series/{series_id}", status_code=204)
async def delete_series(series_id: int, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_user)) -> None:
    """The same for a whole series: every volume and chapter in it."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(404, "Series not found")
    library = await _mine(session, user, series.library_id)
    paths = list((await session.scalars(
        select(MediaFile.path).join(Item, Item.id == MediaFile.item_id).where(Item.series_id == series_id))).all())
    await asyncio.to_thread(userlibs.remove_files, library, paths)
    await booklog.before_delete(session, Item.series_id == series_id)
    await session.execute(Item.__table__.delete().where(Item.series_id == series_id))
    await session.execute(Series.__table__.delete().where(Series.id == series_id))
    await session.commit()


# -- the Google Drive folder ---------------------------------------------------------


async def _link(session: AsyncSession, library_id: int) -> DriveFolder:
    link = await session.scalar(select(DriveFolder).where(DriveFolder.library_id == library_id))
    if link is None:
        raise HTTPException(404, "This library has no Google Drive folder")
    return link


@router.put("/my/libraries/{library_id}/drive")
async def set_folder(library_id: int, body: FolderIn, background: BackgroundTasks,
                     session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    _may(user)
    library = await _mine(session, user, library_id)
    from trove.api.v1.drive import telling

    async with telling():
        name = await drive.folder_name(session, user.id, body.folder_id)
    link = await session.scalar(select(DriveFolder).where(DriveFolder.library_id == library_id))
    if link is None:
        link = DriveFolder(library_id=library_id)
        session.add(link)
    link.folder_id, link.folder_name, link.watch = body.folder_id, name[:512], body.watch
    link.last_error = None
    await session.commit()
    background.add_task(drive.sync, library_id)
    return (await _out(session, [library]))[0]


@router.patch("/my/libraries/{library_id}/drive")
async def set_watch(library_id: int, body: WatchIn, session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict:
    library = await _mine(session, user, library_id)
    (await _link(session, library_id)).watch = body.watch
    await session.commit()
    return (await _out(session, [library]))[0]


@router.post("/my/libraries/{library_id}/drive/sync", status_code=202)
async def sync_now(library_id: int, background: BackgroundTasks, session: AsyncSession = Depends(get_session),
                   user: User = Depends(current_user)) -> dict:
    await _mine(session, user, library_id)
    await _link(session, library_id)
    background.add_task(drive.sync, library_id)
    return {"syncing": True}


@router.delete("/my/libraries/{library_id}/drive", status_code=204)
async def remove_folder(library_id: int, session: AsyncSession = Depends(get_session),
                        user: User = Depends(current_user)) -> None:
    """Stop following the folder. What was copied stays."""
    await _mine(session, user, library_id)
    await session.delete(await _link(session, library_id))
    await session.execute(DriveFile.__table__.delete().where(DriveFile.library_id == library_id))
    await session.commit()


# -- for admins: who keeps how much, never what ---------------------------------------


@router.get("/personal-libraries")
async def everyones(session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)) -> list[dict]:
    rows = (await session.execute(
        select(Library, func.coalesce(User.display_name, User.username))
        .join(User, User.id == Library.owner_id).order_by(User.username, Library.name),
        execution_options=INCLUDE_PRIVATE)).all()
    sizes = await _sizes(session, [lib.id for lib, _ in rows])
    return [{"id": lib.id, "name": lib.name, "owner": owner, "media_type": lib.media_type.value,
             "shared": lib.shared, "item_count": sizes[lib.id][0], "size_bytes": sizes[lib.id][1]}
            for lib, owner in rows]


@router.delete("/personal-libraries/{library_id}", status_code=204)
async def delete_someones(library_id: int, session: AsyncSession = Depends(get_session),
                          _: User = Depends(current_admin)) -> None:
    library = await session.scalar(
        select(Library).where(Library.id == library_id, Library.owner_id.is_not(None)),
        execution_options=INCLUDE_PRIVATE)
    if library is None:
        raise HTTPException(404, "Library not found")
    await _delete(session, library)
