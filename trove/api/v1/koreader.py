"""KOReader plugin download and per-item highlights."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_user
from trove.db import get_session
from trove.models import Bookmark, User

router = APIRouter(tags=["koreader"])
PLUGIN_DIR = Path(__file__).resolve().parents[2] / "koreader_plugin" / "trove.koplugin"


@router.get("/koreader/plugin.zip")
async def plugin_zip() -> Response:
    """The plugin folder, zipped. Unzip into KOReader's `plugins/` directory."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(PLUGIN_DIR.rglob("*")):
            if path.is_file():
                zf.write(path, f"trove.koplugin/{path.relative_to(PLUGIN_DIR)}")
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="trove.koplugin.zip"'},
    )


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
            "source": "koreader" if (b.color or "").startswith("koreader") else "web",
            "created_at": b.created_at,
        }
        for b in rows.scalars()
    ]
