"""Comic chapters made light for e-readers.

Webtoon pages are often 800–1600 px wide colour images several thousand pixels
tall. An e-reader has to decode and scale every one, which is what makes page
turns crawl on a Kobo. This re-packs a CBZ/ZIP with each page no wider than
the device's screen, as a plain JPEG: grayscale for black-and-white screens,
in colour for colour ones. Results are cached on disk.
"""

from __future__ import annotations

import io
import logging
import zipfile
from pathlib import Path

from trove.config import get_settings

log = logging.getLogger(__name__)
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif")
SIZES = (600, 758, 1072, 1264, 1404, 1680, 1860)  # common e-reader widths


def pick_width(requested: int) -> int:
    """Snap to a known screen width (so the cache isn't one file per pixel)."""
    return min(SIZES, key=lambda w: (abs(w - requested), w)) if requested > 0 else 1264


def cached_path(item_id: int, src: Path, width: int, color: bool = False) -> Path:
    stamp = int(src.stat().st_mtime)
    d = get_settings().cache_dir / "eink"
    d.mkdir(parents=True, exist_ok=True)
    # "w2": pages narrower than the screen are widened too (copies made before
    # that are rebuilt on the next download).
    return d / f"{item_id}-{width}{'c' if color else ''}-w2-{stamp}.cbz"


_gate = None  # asyncio.Semaphore, made on first use (needs the running loop)
_building: dict[str, object] = {}


async def build_once(src: Path, dest: Path, width: int, color: bool = False) -> Path:
    """Make the copy unless it's there, one chapter at a time.

    Downloading a long series asks for chapter after chapter; an e-reader that
    gives up on a slow request asks again. Without this, each request started
    its own conversion in parallel, and a few big webtoon chapters at once
    could take the whole server down. Now conversions queue up, and a second
    request for the same chapter waits for the first instead of starting over."""
    import asyncio

    global _gate
    if _gate is None:
        _gate = asyncio.Semaphore(1)
    key = str(dest)
    running = _building.get(key)
    if running is not None:
        await asyncio.shield(running)  # type: ignore[arg-type]
        return dest

    async def work() -> Path:
        async with _gate:
            if not dest.is_file():
                await asyncio.to_thread(build, src, dest, width, color)
        return dest

    task = asyncio.ensure_future(work())
    _building[key] = task
    try:
        return await asyncio.shield(task)
    finally:
        if task.done():
            _building.pop(key, None)
        else:
            task.add_done_callback(lambda _t: _building.pop(key, None))


def build(src: Path, dest: Path, width: int, color: bool = False) -> Path:
    """Shrink every page to `width`. Grayscale for black-and-white screens;
    `color` keeps the colours for colour e-readers (Kobo Libra/Clara Colour)."""
    from PIL import Image

    tmp = dest.with_suffix(".part")
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zout:
        for info in sorted(zin.infolist(), key=lambda i: i.filename):
            if info.is_dir():
                continue
            name = info.filename
            data = zin.read(info)
            if not name.lower().endswith(IMAGE_EXT):
                if name.lower().endswith(".xml"):  # ComicInfo.xml
                    zout.writestr(name, data)
                continue
            try:
                with Image.open(io.BytesIO(data)) as im:
                    if im.width > width and im.format == "JPEG":
                        # Decode a JPEG at reduced size straight away: a long
                        # webtoon strip decoded at full size is what eats
                        # memory and CPU on the server.
                        im.draft("RGB" if color else "L", (width, max(1, im.height * width // im.width)))
                    im = im.convert("RGB" if color else "L")
                    if im.width != width:
                        # Every page exactly the screen width, narrower ones too:
                        # webtoon strips often mix widths (720 and 800 px), and
                        # in continuous scroll a panel split across two pages
                        # of different widths shows up shifted.
                        im = im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS,
                                       reducing_gap=2.0 if im.width > width else None)
                    buf = io.BytesIO()
                    im.save(buf, "JPEG", quality=80, optimize=True)
                zout.writestr(Path(name).with_suffix(".jpg").as_posix(), buf.getvalue())
            except Exception:  # noqa: BLE001 - keep a page we can't convert as it was
                zout.writestr(name, data)
    tmp.replace(dest)
    # Old sizes/versions of this chapter: keep the cache small.
    for old in dest.parent.glob(f"{dest.name.split('-')[0]}-*.cbz"):
        if old != dest and old.stat().st_mtime < dest.stat().st_mtime - 7 * 86400:
            old.unlink(missing_ok=True)
    return dest


async def remember_cached_copies() -> int:
    """Record the KOReader hash of every screen-sized copy already in the cache.

    Copies sent before Trove kept these hashes are still on people's e-readers;
    this lets their progress, status and highlights match the chapter too.
    Cheap: KOReader's hash reads a few KB of each file. Returns how many were added."""
    import asyncio

    from sqlalchemy import select

    from trove.db import session_scope
    from trove.models import Item, KoreaderAlias
    from trove.scanner.service import koreader_hash

    folder = get_settings().cache_dir / "eink"
    if not folder.is_dir():
        return 0
    found: dict[str, int] = {}
    for f in folder.glob("*.cbz"):
        head = f.name.split("-", 1)[0]
        if not head.isdigit():
            continue
        try:
            found[await asyncio.to_thread(koreader_hash, f)] = int(head)
        except OSError:
            continue
    if not found:
        return 0
    added = 0
    async with session_scope() as session:
        known = set((await session.execute(
            select(KoreaderAlias.hash).where(KoreaderAlias.hash.in_(list(found))))).scalars())
        items = set((await session.execute(
            select(Item.id).where(Item.id.in_(set(found.values()))))).scalars())
        for digest, item_id in found.items():
            if digest not in known and item_id in items:
                session.add(KoreaderAlias(hash=digest, item_id=item_id))
                added += 1
        await session.commit()
    if added:
        log.info("matched %d e-reader comic copies for KOReader sync", added)
    return added
