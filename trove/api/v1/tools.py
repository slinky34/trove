"""Bookdrop & uploads, send to e-reader, backups."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from pathlib import Path
from typing import Any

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

router = APIRouter(tags=["tools"])
UPLOAD_LIMIT = 2 * 1024 * 1024 * 1024  # 2 GB per file


# -- bookdrop & upload ----------------------------------------------------------------


@router.get("/bookdrop")
async def bookdrop_list(_: User = Depends(current_admin)) -> dict[str, Any]:
    root = bookdrop.drop_dir()
    items = await asyncio.to_thread(lambda: [bookdrop.describe(p) for p in bookdrop.pending(root)])
    return {"path": str(root), "exists": root.is_dir(), "items": items}


@router.post("/bookdrop/upload")
async def bookdrop_upload(request: Request, background: BackgroundTasks,
                          session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    from trove.api.access import require

    require(user, "upload")
    """Upload one file (raw body, name in the X-Filename header) into the Bookdrop."""
    raw = request.headers.get("x-filename", "")
    from urllib.parse import unquote

    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", unquote(raw)).strip(" .")[:200]
    if not name or bookdrop.kind_of(Path(name)) is None and not name.lower().endswith(".zip"):
        raise HTTPException(400, "Upload an ebook, audiobook or comic file")
    root = bookdrop.drop_dir()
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
    if not cfg.get("bookdrop_review"):
        background.add_task(bookdrop.process, [final.name])
    return {"name": final.name, "size": size, "queued": not cfg.get("bookdrop_review")}


class ImportIn(BaseModel):
    names: list[str] | None = None
    overrides: dict[str, dict[str, Any]] | None = None


@router.post("/bookdrop/import")
async def bookdrop_import(body: ImportIn, _: User = Depends(current_admin)) -> dict:
    return {"results": await bookdrop.process(body.names, body.overrides)}


@router.delete("/bookdrop/{name}", status_code=204)
async def bookdrop_delete(name: str, _: User = Depends(current_admin)) -> None:
    root = bookdrop.drop_dir().resolve()
    target = (root / name).resolve()
    if target.parent != root or not target.exists():
        raise HTTPException(404)
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()


# -- send to e-reader -------------------------------------------------------------------


class SendIn(BaseModel):
    email: str | None = None
    fmt: str | None = None


@router.post("/items/{item_id}/send")
async def send_item(item_id: int, body: SendIn, session: AsyncSession = Depends(get_session),
                    user: User = Depends(current_user)) -> dict:
    item = await session.get(Item, item_id, options=[selectinload(Item.files)], populate_existing=True)
    if item is None:
        raise HTTPException(404)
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
