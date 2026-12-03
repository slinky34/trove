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
