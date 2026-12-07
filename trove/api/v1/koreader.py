"""KOReader plugin download and per-item highlights."""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_session_user, current_user
from trove.db import get_session
from trove.models import Bookmark, User

router = APIRouter(tags=["koreader"])
PLUGIN_DIR = Path(__file__).resolve().parents[2] / "koreader_plugin" / "trove.koplugin"


def _plugin_files() -> list[Path]:
    return [
        p for p in sorted(PLUGIN_DIR.rglob("*"))
        if p.is_file()
        and not any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(PLUGIN_DIR).parts)
    ]


def plugin_version() -> str:
    m = re.search(r'version\s*=\s*"([^"]+)"', (PLUGIN_DIR / "_meta.lua").read_text())
    return m.group(1) if m else "0"


def _plugin_notes(version: str) -> str:
    """The plugin's own changelog section for `version`."""
    path = PLUGIN_DIR / "CHANGES.md"
    if not path.is_file():
        return ""
    text = path.read_text()
    m = re.search(rf"^## {re.escape(version)}\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    return (m.group(1) if m else "").strip()


def _zip(extra: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in _plugin_files():
            zf.write(path, f"trove.koplugin/{path.relative_to(PLUGIN_DIR)}")
        for name, body in (extra or {}).items():
            zf.writestr(f"trove.koplugin/{name}", body)
    return buf.getvalue()


@router.get("/koreader/plugin.zip")
async def plugin_zip() -> Response:
    """The plugin folder, zipped. Unzip into KOReader's `plugins/` directory."""
    return Response(
        _zip(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="trove.koplugin.zip"'},
    )


@router.get("/koreader/plugin/latest")
async def plugin_latest() -> dict:
    """What the plugin's updater compares itself with: the version this server
    ships, its release notes, and every file with a checksum."""
    version = plugin_version()
    return {
        "version": version,
        "notes": _plugin_notes(version),
        "files": [
            {
                "path": str(p.relative_to(PLUGIN_DIR)),
                "size": p.stat().st_size,
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
            }
            for p in _plugin_files()
        ],
    }


@router.get("/koreader/plugin/file")
async def plugin_file(path: str = Query(..., max_length=200)) -> FileResponse:
    """One plugin file, for the updater (no unzip needed on the e-reader)."""
    target = (PLUGIN_DIR / path).resolve()
    if PLUGIN_DIR.resolve() not in target.parents or target not in [p.resolve() for p in _plugin_files()]:
        raise HTTPException(404, "No such plugin file")
    return FileResponse(target, media_type="application/octet-stream")


class DeviceIn(BaseModel):
    name: str = Field(default="e-reader", min_length=1, max_length=60)


@router.post("/koreader/plugin/device")
async def plugin_for_device(
    body: DeviceIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(current_session_user),
) -> Response:
    """The plugin, already signed in: makes an API key for this device and
    puts it, with this server's address, in the zip. Nothing to type on the
    e-reader; the key shows up (and can be revoked) under API keys."""
    from trove import apikeys
    from trove.config import get_settings

    row, key = await apikeys.create(session, user, f"KOReader · {body.name.strip()}")
    await session.commit()
    server = get_settings().external_url.rstrip("/")
    if any(h in server for h in ("://localhost", "://127.0.0.1", "://0.0.0.0")) or "://" not in server:
        # TROVE_EXTERNAL_URL was left at its default: an e-reader can't reach
        # "localhost", so use the address this browser reached Trove on.
        server = str(request.base_url).rstrip("/")

    def lua(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    config = (
        "-- Written by Trove when you downloaded the plugin. Read once, then removed.\n"
        f"return {{ server = {lua(server)}, api_key = {lua(key)}, username = {lua(user.username)}, "
        f"device = {lua(body.name.strip())} }}\n"
    )
    return Response(
        _zip({"trove_config.lua": config}),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="trove.koplugin.zip"'},
    )


@router.get("/koreader/whoami")
async def whoami(user: User = Depends(current_user)) -> dict:
    """For the plugin to check its key, and learn the name to sync as."""
    return {"username": user.username, "display_name": user.display_name, "plugin_version": plugin_version()}


class HelloIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=128)
    model: str | None = Field(default=None, max_length=128)
    version: str | None = Field(default=None, max_length=32)


@router.post("/koreader/hello")
async def hello(body: HelloIn, session: AsyncSession = Depends(get_session),
                user: User = Depends(current_user)) -> dict:
    """The plugin says which device and version it is, and gets this user's
    plugin settings (file naming, hiding audiobooks) back."""
    from trove import kodevices

    await kodevices.seen(session, user.id, body.device_id, model=body.model, plugin_version=body.version)
    await session.commit()
    return {"settings": kodevices.prefs(user), "plugin_version": plugin_version()}


@router.get("/koreader/overview")
async def overview(session: AsyncSession = Depends(get_session), user: User = Depends(current_user)) -> dict:
    """BookOrbit-style status: sync login, devices, and what's been synced."""
    from sqlalchemy import func

    from trove import kodevices
    from trove.models import (
        Item,
        KoreaderAlias,
        KoreaderDevice,
        KosyncDocument,
        ListeningSession,
        MediaFile,
    )

    docs = (await session.execute(select(KosyncDocument).where(KosyncDocument.user_id == user.id))).scalars().all()
    hashes = [d.document for d in docs]
    matched = set()
    if hashes:
        matched = set((await session.execute(
            select(MediaFile.koreader_hash).where(MediaFile.koreader_hash.in_(hashes)))).scalars())
        matched |= set((await session.execute(
            select(KoreaderAlias.hash).where(KoreaderAlias.hash.in_(hashes)))).scalars())
    last = max((d.timestamp for d in docs), default=0)
    highlights = await session.scalar(select(func.count()).select_from(Bookmark).where(
        Bookmark.user_id == user.id, Bookmark.color.like("koreader%"), Bookmark.highlight_text.is_not(None))) or 0
    events = await session.scalar(select(func.count()).select_from(ListeningSession).where(
        ListeningSession.user_id == user.id, ListeningSession.device.like("KOReader%"))) or 0
    devices = (await session.execute(select(KoreaderDevice).where(KoreaderDevice.user_id == user.id)
                                     .order_by(KoreaderDevice.last_seen_at.desc().nulls_last()))).scalars().all()
    titles = {}
    ids = [d.last_item_id for d in devices if d.last_item_id]
    if ids:
        titles = dict((await session.execute(select(Item.id, Item.title).where(Item.id.in_(ids)))).all())
    per_device_docs: dict[str, int] = {}
    for d in docs:
        if d.device_id:
            per_device_docs[d.device_id] = per_device_docs.get(d.device_id, 0) + 1
    latest = plugin_version()
    return {
        "username": user.kosync_username or user.username,
        "login_set": bool(user.kosync_key_hash),
        "last_sync": last or None,
        "synced_books": len(docs),
        "matched_books": sum(1 for h in hashes if h in matched),
        "unmatched_books": sum(1 for h in hashes if h not in matched),
        "highlights": highlights,
        "reading_events": events,
        "latest_plugin": latest,
        "settings": kodevices.prefs(user),
        "devices": [{
            "id": d.id, "name": d.name or d.model or "KOReader", "model": d.model, "plugin_version": d.plugin_version,
            "up_to_date": bool(d.plugin_version) and d.plugin_version == latest,
            "last_seen_at": d.last_seen_at, "last_book": titles.get(d.last_item_id), "retired": d.retired,
            "synced_books": per_device_docs.get(d.device_id, 0),
        } for d in devices],
    }


class DeviceEdit(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    retired: bool | None = None


@router.patch("/koreader/devices/{device_id}")
async def edit_device(device_id: int, body: DeviceEdit, session: AsyncSession = Depends(get_session),
                      user: User = Depends(current_user)) -> dict:
    from trove.models import KoreaderDevice

    d = await session.get(KoreaderDevice, device_id)
    if d is None or d.user_id != user.id:
        raise HTTPException(404, "No such device")
    if body.name is not None:
        d.name = body.name.strip() or None
    if body.retired is not None:
        d.retired = body.retired
    await session.commit()
    return {"ok": True}


class PluginPrefsIn(BaseModel):
    hide_audiobooks: bool | None = None
    folder: str | None = None
    file: str | None = None


@router.put("/koreader/settings")
async def save_plugin_settings(body: PluginPrefsIn, session: AsyncSession = Depends(get_session),
                               user: User = Depends(current_user)) -> dict:
    import json

    from trove import kodevices

    try:
        data = json.loads(user.preferences or "{}") or {}
    except ValueError:
        data = {}
    mine = kodevices.prefs(user)
    for k, v in body.model_dump(exclude_none=True).items():
        mine[k] = v
    data["koreader"] = mine
    u = await session.get(User, user.id)
    u.preferences = json.dumps(data)
    await session.commit()
    return kodevices.prefs(u)


from trove.highlights import color_of, source_of  # noqa: E402


@router.get("/items/{item_id}/highlights")
async def highlights(
    item_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(current_user)
) -> list[dict]:
    rows = await session.execute(
        select(Bookmark)
        .where(Bookmark.user_id == user.id, Bookmark.item_id == item_id)
        .order_by(Bookmark.created_at)
    )
    return [
        {
            "id": b.id,
            "text": b.highlight_text,
            "note": b.note,
            "chapter": b.title,
            "locator": b.locator,
            "source": source_of(b),
            "color": color_of(b),
            "percent": b.percent,
            "created_at": b.created_at,
        }
        for b in rows.scalars()
    ]
