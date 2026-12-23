"""Songs a player can't play as they are, converted once and kept for next time."""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

from trove.config import get_settings
from trove.models import Track

log = logging.getLogger(__name__)

# ending, content type, ffmpeg's settings
FORMATS = {
    "mp3": (".mp3", "audio/mpeg", ("-c:a", "libmp3lame", "-b:a", "320k")),
    "aac": (".m4a", "audio/mp4", ("-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart")),
    "flac": (".flac", "audio/flac", ("-c:a", "flac")),
}
KEEP_BYTES = 4 * 1024**3
_locks: dict[str, asyncio.Lock] = {}
_running = asyncio.Semaphore(2)


class CantConvert(Exception):
    pass


def _folder() -> Path:
    return get_settings().cache_dir / "music"


def _prune(folder: Path, keep: Path) -> None:
    """Drop the copies least recently made once they take up too much."""
    files = sorted(((f.stat().st_mtime, f.stat().st_size, f) for f in folder.iterdir() if f.is_file()), reverse=True)
    total = 0
    for _, size, f in files:
        total += size
        if total > KEEP_BYTES and f != keep and not f.name.startswith("tmp-"):
            f.unlink(missing_ok=True)


async def converted(track: Track, to: str) -> Path:
    ext, _, args = FORMATS[to]
    folder = _folder()
    out = folder / f"{track.id}-{int(track.mtime)}-{track.size_bytes}{ext}"
    if out.is_file():
        return out
    if not shutil.which("ffmpeg"):
        raise CantConvert("ffmpeg isn't installed")
    lock = _locks.setdefault(out.name, asyncio.Lock())
    try:
        async with lock, _running:
            if out.is_file():
                return out
            folder.mkdir(parents=True, exist_ok=True)
            tmp = folder / f"tmp-{out.name}"
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", track.path,
                "-map", "0:a:0", "-vn", "-map_metadata", "-1", *args, str(tmp),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            try:
                _, err = await asyncio.wait_for(proc.communicate(), 300)
            except BaseException:
                proc.kill()
                await proc.wait()
                tmp.unlink(missing_ok=True)
                raise
            if proc.returncode:
                tmp.unlink(missing_ok=True)
                raise CantConvert(err.decode(errors="replace")[-300:])
            tmp.replace(out)
            await asyncio.to_thread(_prune, folder, out)
            return out
    except TimeoutError as exc:
        raise CantConvert("it took too long") from exc
    finally:
        if not lock.locked():
            _locks.pop(out.name, None)
