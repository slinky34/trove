"""Cover storage.

Covers are written under the data dir, never back into the library folder — the
library mount is treated as read-only so Trove can run against a share it does
not own.
"""

from __future__ import annotations

import logging
from io import BytesIO
from pathlib import Path

from trove.config import get_settings

log = logging.getLogger(__name__)

# Roughly 2x a grid tile on a HiDPI screen. Full-resolution scans of a manga cover
# are often 3-5 MB, which makes a library grid unusable over a slow link.
MAX_WIDTH = 800
MAX_HEIGHT = 1200
JPEG_QUALITY = 85


def store_cover(uuid: str, data: bytes, ext: str = ".jpg") -> str | None:
    """Write a cover and return its path relative to the covers dir, or None.

    Sharding by the first two characters of the UUID keeps directory sizes sane;
    ext4 and especially SMB shares degrade badly with 100k entries in one folder.
    """
    if not data:
        return None
    settings = get_settings()
    settings.ensure_dirs()

    shard = uuid[:2]
    out_dir = settings.covers_dir / shard
    out_dir.mkdir(parents=True, exist_ok=True)

    normalized = _normalize(data)
    if normalized is None:
        # Not an image Pillow can read: never store it. Keeping raw bytes would
        # let any fetched response (an internal page, say) be served back as a
        # "cover".
        return None
    data, ext = normalized, ".jpg"

    rel = f"{shard}/{uuid}{ext}"
    (settings.covers_dir / rel).write_bytes(data)
    return rel


def _normalize(data: bytes) -> bytes | None:
    """Downscale to JPEG. Returns None if Pillow cannot read it, in which case the
    original bytes are stored untouched rather than losing the cover."""
    try:
        from PIL import Image

        with Image.open(BytesIO(data)) as img:
            img = img.convert("RGB")
            img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.LANCZOS)
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - never fail a scan over a cover
        log.debug("cover normalize failed, storing original: %s", exc)
        return None


def cover_path(rel: str | None) -> Path | None:
    if not rel:
        return None
    settings = get_settings()
    candidate = (settings.covers_dir / rel).resolve()
    # Guard against a crafted DB value escaping the covers dir.
    if not candidate.is_relative_to(settings.covers_dir.resolve()):
        return None
    return candidate if candidate.is_file() else None


def delete_cover(rel: str | None) -> None:
    path = cover_path(rel)
    if path:
        path.unlink(missing_ok=True)
