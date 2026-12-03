"""Uniform page access for comic archives: CBZ (zip), CBR (rar), CB7 (7z).

Used by the scanner (cover + page count) and by the page endpoint the web
reader uses, so the browser never has to download and unpack a whole archive.
"""

from __future__ import annotations

import re
import threading
import zipfile
from collections import OrderedDict
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp", ".jxl"}
MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".jxl": "image/jxl",
}


class ArchiveError(Exception):
    pass


def natural_key(name: str) -> list:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def _is_page(name: str) -> bool:
    lowered = name.lower()
    return (
        Path(lowered).suffix in IMAGE_EXTS
        and not lowered.startswith("__macosx")
        and not Path(lowered).name.startswith(".")
    )


def _kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".cbz", ".zip"):
        return "zip"
    if suffix in (".cbr", ".rar"):
        return "rar"
    if suffix in (".cb7", ".7z"):
        return "7z"
    # Misnamed archives are common; sniff the magic bytes.
    with path.open("rb") as fh:
        head = fh.read(8)
    if head.startswith(b"PK"):
        return "zip"
    if head.startswith(b"Rar!"):
        return "rar"
    if head.startswith(b"7z\xbc\xaf"):
        return "7z"
    raise ArchiveError(f"{path.name}: unknown archive type")


def list_names(path: Path) -> list[str]:
    """Every entry name in the archive (not only pages)."""
    kind = _kind(path)
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as zf:
                return zf.namelist()
        if kind == "rar":
            import rarfile

            with rarfile.RarFile(path) as rf:
                return rf.namelist()
        import py7zr

        with py7zr.SevenZipFile(path, "r") as sz:
            return sz.getnames()
    except ArchiveError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ArchiveError(f"{path.name}: {exc}") from exc


# Largest single page/entry read into memory. Real comic pages are a few MB;
# this stops a crafted archive ("zip bomb") from exhausting memory.
MAX_ENTRY_BYTES = 64 * 1024 * 1024


def read_entry(path: Path, name: str) -> bytes:
    kind = _kind(path)
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as zf:
                if zf.getinfo(name).file_size > MAX_ENTRY_BYTES:
                    raise ArchiveError(f"{path.name}: {name} is too large")
                return zf.read(name)
        if kind == "rar":
            import rarfile

            with rarfile.RarFile(path) as rf:
                if rf.getinfo(name).file_size > MAX_ENTRY_BYTES:
                    raise ArchiveError(f"{path.name}: {name} is too large")
                return rf.read(name)
        import py7zr

        with py7zr.SevenZipFile(path, "r") as sz:
            sizes = {i.filename: i.uncompressed for i in sz.list()}
            if (sizes.get(name) or 0) > MAX_ENTRY_BYTES:
                raise ArchiveError(f"{path.name}: {name} is too large")
            sz.reset()
            data = sz.read([name])
        return data[name].read()
    except Exception as exc:  # noqa: BLE001
        raise ArchiveError(f"{path.name}: cannot read {name}: {exc}") from exc


# (path, mtime) -> sorted page names. Listing a big CBR shells out to 7-Zip, so
# the reader turning pages must not repeat it for every page.
_cache: OrderedDict[tuple[str, float], list[str]] = OrderedDict()
_lock = threading.Lock()
_CACHE_SIZE = 64


def pages(path: Path) -> list[str]:
    key = (str(path), path.stat().st_mtime)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    names = sorted((n for n in list_names(path) if _is_page(n)), key=natural_key)
    with _lock:
        _cache[key] = names
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return names


def page(path: Path, index: int) -> tuple[bytes, str]:
    names = pages(path)
    if index < 0 or index >= len(names):
        raise IndexError(index)
    name = names[index]
    return read_entry(path, name), MIME.get(Path(name).suffix.lower(), "application/octet-stream")


def comicinfo(path: Path) -> bytes | None:
    name = next((n for n in list_names(path) if n.lower().endswith("comicinfo.xml")), None)
    return read_entry(path, name) if name else None
