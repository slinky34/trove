"""Bookdrop & uploads, send to e-reader, backups."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove import bookdrop, tools
from trove.api.deps import current_admin, current_user
from trove.db import get_session
from trove.models import Item, User
from trove.sources import settings as source_settings

log = logging.getLogger(__name__)

router = APIRouter(tags=["tools"])
UPLOAD_LIMIT = 2 * 1024 * 1024 * 1024  # 2 GB per file


# -- bookdrop & upload ----------------------------------------------------------------


@router.get("/bookdrop")
async def bookdrop_list(session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)) -> dict[str, Any]:
    from sqlalchemy import select

    from trove.models import Library

    root = bookdrop.drop_dir()
    entries = await bookdrop.waiting(session)

    def describe_all() -> list[dict[str, Any]]:
        return [{**bookdrop.describe(p), "key": key, "library_id": lib.id if lib else None,
                 "library_name": lib.name if lib else None} for key, p, lib in entries]

    items = await asyncio.to_thread(describe_all)
    libs = (await session.scalars(select(Library).where(Library.bookdrop_path.is_not(None)).order_by(Library.name))).all()
    folders = [{"library_id": lib.id, "name": lib.name, "media_type": lib.media_type.value, "path": lib.bookdrop_path}
               for lib in libs]
    return {"path": str(root), "exists": root.is_dir(), "items": items, "folders": folders}


@router.post("/bookdrop/upload")
async def bookdrop_upload(request: Request, background: BackgroundTasks,
                          session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """Upload one file (raw body, name in the X-Filename header) into the Bookdrop.

    X-Library picks a library's own drop folder instead of the shared one."""
    from trove.api.access import require
    from trove.models import Library

    require(user, "upload")
    raw = request.headers.get("x-filename", "")
    from urllib.parse import unquote

    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", unquote(raw)).strip(" .")[:200]
    if not name or bookdrop.kind_of(Path(name)) is None and not name.lower().endswith(".zip"):
        raise HTTPException(400, "Upload an ebook, audiobook or comic file")
    root, library_id = bookdrop.drop_dir(), None
    wanted = request.headers.get("x-library", "").strip()
    if wanted:
        lib = await session.get(Library, int(wanted)) if wanted.isdigit() else None
        if lib is None or not lib.bookdrop_path:
            raise HTTPException(400, "That library has no Bookdrop folder")
        root, library_id = Path(lib.bookdrop_path), lib.id
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(500, f"Can't create {root}: {exc}") from exc
    tmp = root / f".{name}.part"
    size = 0
    with tmp.open("wb") as fh:
        async for chunk in request.stream():
            size += len(chunk)
            if size > UPLOAD_LIMIT:
                fh.close()
                tmp.unlink(missing_ok=True)
                raise HTTPException(413, "File too large (2 GB max)")
            fh.write(chunk)
    final = root / name
    n = 2
    while final.exists():
        final = root / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    tmp.replace(final)
    cfg = await source_settings.load(session)
    key = bookdrop.key_for(final, library_id)
    if not cfg.get("bookdrop_review"):
        background.add_task(bookdrop.process, [key])
    return {"name": final.name, "key": key, "size": size, "queued": not cfg.get("bookdrop_review")}


class ImportIn(BaseModel):
    names: list[str] | None = None
    overrides: dict[str, dict[str, Any]] | None = None


@router.post("/bookdrop/import")
async def bookdrop_import(body: ImportIn, _: User = Depends(current_admin)) -> dict:
    return {"results": await bookdrop.process(body.names, body.overrides)}


@router.delete("/bookdrop/{key:path}", status_code=204)
async def bookdrop_delete(key: str, session: AsyncSession = Depends(get_session),
                          _: User = Depends(current_admin)) -> None:
    target = next((p for k, p, _lib in await bookdrop.waiting(session) if k == key), None)
    if target is None or not target.exists():
        raise HTTPException(404)
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()


# -- import from another app ------------------------------------------------------------


class ImportIn_(BaseModel):
    fields: dict[str, str] = {}
    # Whose reading state it becomes (default: you).
    user_id: int | None = None
    dry_run: bool = True


@router.post("/tools/import/{source}")
async def import_from(source: str, body: ImportIn_, session: AsyncSession = Depends(get_session),
                      admin: User = Depends(current_admin)) -> dict:
    """Bring reading state over from Calibre-Web, Audiobookshelf or Kavita. A dry run
    (the default) only reports what would match."""
    from trove import imports

    importer = imports.IMPORTERS.get(source)
    if importer is None:
        raise HTTPException(404, "Unknown app")
    target = admin.id
    if body.user_id and body.user_id != admin.id:
        if await session.get(User, body.user_id) is None:
            raise HTTPException(404, "No such user")
        target = body.user_id
    try:
        report = await importer(session, target, body.fields, body.dry_run)
    except imports.ImportError_ as exc:
        raise HTTPException(400, str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Couldn't reach it: {exc}") from exc
    return report.out()


# -- send to e-reader -------------------------------------------------------------------


class SendIn(BaseModel):
    email: str | None = None
    fmt: str | None = None


@router.post("/items/{item_id}/send")
async def send_item(item_id: int, body: SendIn, session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict:
    item = await session.get(Item, item_id, options=[selectinload(Item.files)], populate_existing=True)
    from trove.api.access import check_item_async, require

    await check_item_async(session, user, item)
    # Emailing a file is a download.
    require(user, "download")
    require(user, "send_email")
    prefs = json.loads(user.preferences or "{}") if user.preferences else {}
    to = (body.email or prefs.get("ereader_email") or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
        raise HTTPException(400, "Add your e-reader's email address first (Settings → KOReader & Kobo → Send to device)")
    files = [f for f in item.files if not f.missing]
    order = [body.fmt] if body.fmt else list(tools.SEND_ORDER)
    chosen = next((f for fmt in order for f in files if f.fmt == fmt), None)
    if chosen is None:
        raise HTTPException(400, "No file in a format e-readers accept")
    cfg = await source_settings.load(session)
    try:
        await asyncio.to_thread(tools.send_file, cfg, to, Path(chosen.path), item.title)
    except tools.SendError as exc:
        raise HTTPException(400, str(exc)) from exc
    if body.email and body.email != prefs.get("ereader_email"):
        prefs["ereader_email"] = body.email
        db_user = await session.get(User, user.id)
        db_user.preferences = json.dumps(prefs)
        await session.commit()
    return {"sent_to": to, "format": chosen.fmt}


@router.post("/email/test")
async def email_test(session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)) -> dict:
    cfg = await source_settings.load(session)
    try:
        return {"ok": True, "detail": await asyncio.to_thread(tools.test_smtp, cfg)}
    except tools.SendError as exc:
        return {"ok": False, "detail": str(exc)}


# -- notifications --------------------------------------------------------------------------


@router.post("/notifications/test")
async def notifications_test(session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)) -> dict:
    from trove import notify

    cfg = await source_settings.load(session)
    urls = notify._targets(str(cfg.get("notify_urls") or ""))
    if not urls:
        return {"ok": False, "detail": "Add at least one notification URL first"}
    errors = await notify.deliver(urls, "test", "Trove test notification", "If you can read this, notifications work.",
                                  notify._app_link("/"))
    return {"ok": not errors, "detail": "; ".join(errors) or f"Sent to {len(urls)} target(s)"}


# -- backups --------------------------------------------------------------------------------


@router.get("/backups")
async def backups(_: User = Depends(current_admin)) -> list[dict]:
    return await asyncio.to_thread(tools.list_backups)


@router.post("/backups", status_code=201)
async def create_backup(_: User = Depends(current_admin)) -> dict:
    try:
        path = await asyncio.to_thread(tools.make_backup, "manual")
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"name": path.name, "size": path.stat().st_size}


def _backup(name: str) -> Path:
    root = tools.backup_dir().resolve()
    target = (root / name).resolve()
    if target.parent != root or not target.is_file() or not name.startswith("trove-"):
        raise HTTPException(404)
    return target


@router.get("/backups/{name}")
async def download_backup(name: str, _: User = Depends(current_admin)) -> FileResponse:
    return FileResponse(_backup(name), media_type="application/zip", filename=name)


@router.delete("/backups/{name}", status_code=204)
async def delete_backup(name: str, _: User = Depends(current_admin)) -> None:
    _backup(name).unlink()


# -- format conversion ------------------------------------------------------------------


@router.get("/items/{item_id}/convert")
async def convert_options(item_id: int, session: AsyncSession = Depends(get_session),
                          user: User = Depends(current_user)) -> dict:
    from trove import convert
    from trove.api.access import check_item_async

    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    await check_item_async(session, user, item)
    formats = [f.fmt for f in item.files if not f.missing]
    return {"targets": convert.targets(formats), "capabilities": convert.capabilities()}


async def _convert_bg(item_id: int, to: str) -> None:
    import datetime as dt

    from sqlalchemy import func, select

    from trove import activity, convert
    from trove.db import session_scope
    from trove.models import ItemCredit, MediaFile
    from trove.scanner.service import koreader_hash_for

    async with session_scope() as session:
        item = await session.get(
            Item, item_id, options=[selectinload(Item.files), selectinload(Item.credits).selectinload(ItemCredit.author)]
        )
        if item is None:
            return
        files = [(f.fmt, Path(f.path)) for f in item.files if not f.missing]
        author = next((c.author.name for c in item.credits if c.role in ("author", "writer")), None)
        with activity.task("convert", f"Converting to {to.upper()}",
                           await activity.label(session, item.library_id, item.title)):
            try:
                made = await convert.convert(files, to, item.title, author)
            except convert.ConvertError as exc:
                log.warning("conversion of %s failed: %s", item.title, exc)
                raise
        # Record every new file (a KEPUB from a non-EPUB also leaves an EPUB).
        known = {Path(f.path) for f in item.files}
        candidates = [made]
        if to == "kepub":
            sibling = made.with_name(made.name[: -len(".kepub.epub")] + ".epub")
            candidates.append(sibling)
        seq = (await session.scalar(select(func.max(MediaFile.sequence)).where(MediaFile.item_id == item.id))) or 0
        for path in candidates:
            if path in known or not path.is_file():
                continue
            seq += 1
            st = path.stat()
            session.add(MediaFile(
                item_id=item.id, path=str(path),
                fmt="kepub" if path.name.lower().endswith(".kepub.epub") else path.suffix.lower().lstrip("."),
                size_bytes=st.st_size, mtime=st.st_mtime, sequence=seq,
                koreader_hash=await asyncio.to_thread(koreader_hash_for, path),
            ))
        item.updated_at = dt.datetime.now(dt.UTC)
        await session.commit()


@router.post("/items/{item_id}/convert", status_code=202)
async def convert_item(item_id: int, body: dict, background: BackgroundTasks,
                       session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    from trove import convert
    from trove.api.access import check_item_async, require

    if not user.is_admin:
        require(user, "upload")
    to = str(body.get("to") or "").lower()
    item = await session.get(Item, item_id, options=[selectinload(Item.files)])
    await check_item_async(session, user, item)
    if to not in convert.targets([f.fmt for f in item.files if not f.missing]):
        raise HTTPException(400, f"Can't convert this item to {to or '?'} here")
    background.add_task(_convert_bg, item_id, to)
    return {"started": True, "to": to}
