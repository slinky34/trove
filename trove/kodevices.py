"""KOReader devices: who synced from where, with which plugin version."""

from __future__ import annotations

import datetime as dt
import json
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import KoreaderDevice, User

DEFAULT_PREFS = {"hide_audiobooks": True, "folder": "series", "file": "title", "library_folders": {}}
FOLDERS = ("flat", "author", "series")
FILES = ("title", "index_title", "author_title")


async def seen(session: AsyncSession, user_id: int, device_id: str | None, *, model: str | None = None,
               plugin_version: str | None = None, item_id: int | None = None) -> KoreaderDevice | None:
    device_id = (device_id or "").strip()[:128]
    if not device_id:
        return None
    row = await session.scalar(select(KoreaderDevice).where(
        KoreaderDevice.user_id == user_id, KoreaderDevice.device_id == device_id))
    if row is None:
        row = KoreaderDevice(user_id=user_id, device_id=device_id)
        session.add(row)
    if model:
        row.model = model[:128]
    if plugin_version:
        row.plugin_version = plugin_version[:32]
    if item_id:
        row.last_item_id = item_id
    row.last_seen_at = dt.datetime.now(dt.UTC)
    row.retired = False if plugin_version or item_id else row.retired
    return row


def prefs(user: User) -> dict:
    try:
        data = json.loads(user.preferences or "{}") or {}
    except ValueError:
        data = {}
    mine = data.get("koreader") if isinstance(data.get("koreader"), dict) else {}
    out = dict(DEFAULT_PREFS)
    out.update({k: v for k, v in mine.items() if k in DEFAULT_PREFS})
    if out["folder"] not in FOLDERS:
        out["folder"] = "series"
    if out["file"] not in FILES:
        out["file"] = "title"
    out["hide_audiobooks"] = bool(out["hide_audiobooks"])
    out["library_folders"] = clean_library_folders(out.get("library_folders"))
    return out


def clean_folder(path: str | None) -> str:
    """A folder under the device's download folder (its storage), as typed in Trove:
    "Manhwa" or "Books/Fiction". No absolute paths and no "..", so a setting
    made on the web can never point a download outside that folder."""
    parts = []
    for part in re.split(r"[\\/]+", (path or "").strip()):
        part = re.sub(r'[\x00-\x1f<>:"|?*]', "", part).strip().strip(".").strip()
        if part:
            parts.append(part[:80])
    return "/".join(parts[:4])


def clean_library_folders(value) -> dict[str, str]:
    """{library id: folder}; empty folders mean "the usual place"."""
    out: dict[str, str] = {}
    if isinstance(value, dict):
        for k, v in list(value.items())[:200]:
            if str(k).isdigit() and isinstance(v, str) and (folder := clean_folder(v)):
                out[str(int(k))] = folder
    return out


async def count(session: AsyncSession, user_id: int) -> int:
    return await session.scalar(select(func.count()).select_from(KoreaderDevice).where(
        KoreaderDevice.user_id == user_id, KoreaderDevice.retired.is_(False))) or 0
