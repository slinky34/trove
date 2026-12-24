"""Personal libraries: folders Trove makes for people's own books, comics and audiobooks.

Each is an ordinary library with an owner, in a folder of its own under one root, so
scanning, watching, reading and syncing work as they do everywhere else. Who may see
it is decided in trove/api/access.py. Unlike the server's libraries, which are only
ever added to, a personal library's files belong to Trove: the owner can delete them.
"""

from __future__ import annotations

import asyncio
import filecmp
import logging
import os
import re
import shutil
from pathlib import Path

from sqlalchemy import func, select

from trove.bookdrop import kind_of, read_metadata, safe
from trove.config import get_settings
from trove.models import Item, Library, MediaFile, MediaType, User

log = logging.getLogger(__name__)

TYPES = (MediaType.BOOK, MediaType.COMIC, MediaType.AUDIOBOOK)
HOLDS = {MediaType.BOOK: "books", MediaType.COMIC: "comics", MediaType.AUDIOBOOK: "audiobooks"}
SPARE_BYTES = 1024**3  # never fill the disk to the brim


class UserLibraryError(Exception):
    """Something to tell the person, in their words."""


def root() -> Path:
    settings = get_settings()
    if settings.user_libraries_path:
        return Path(settings.user_libraries_path)
    folder = Path("/library/personal-libraries")
    # Once made it stays the place, even if the mount turns read-only for a while.
    if folder.is_dir() or os.access(folder.parent, os.W_OK):
        return folder
    return settings.data_dir / "libraries"


def make_folder(user: User, name: str) -> Path:
    """A new, empty folder. Never an existing one, which could hold the files of a
    deleted account or library."""
    base = root() / safe(user.username)
    folder, n = base / safe(name), 2
    try:
        base.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                folder.mkdir()
                return folder.resolve()
            except FileExistsError:
                folder = base / f"{safe(name)} ({n})"
                n += 1
    except OSError as exc:
        log.warning("can't create %s: %s", folder, exc)
        raise UserLibraryError("The server can't create a folder for your library. Ask its admin to check that "
                               f"Trove can write to {root()}.") from exc


def inside(library: Library, path: Path) -> bool:
    """Whether a file is truly in the library's folder, and that is one Trove made."""
    folder = Path(library.path).resolve()
    return root().resolve() in folder.parents and folder in path.resolve().parents


def accepts(library: Library, name: str) -> bool:
    from trove.scanner.parsers import extensions_for

    path = Path(name)
    suffix = ".kepub" if name.lower().endswith(".kepub.epub") else path.suffix.lower()
    return kind_of(path) == library.media_type.value or suffix in extensions_for(library.media_type)


async def used_bytes(session, user_id: int) -> int:
    return int(await session.scalar(
        select(func.coalesce(func.sum(MediaFile.size_bytes), 0))
        .join(Item, Item.id == MediaFile.item_id).join(Library, Library.id == Item.library_id)
        .where(Library.owner_id == user_id)
    ) or 0)


async def room(session, library: Library) -> int:
    """How many more bytes this library may take now."""
    from trove.sources import settings as source_settings

    free = (await asyncio.to_thread(shutil.disk_usage, library.path)).free - SPARE_BYTES
    try:
        limit = float((await source_settings.load(session)).get("own_library_limit_gb") or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit > 0:
        free = min(free, int(limit * 1024**3) - await used_bytes(session, library.owner_id))
    return max(0, free)


def clean_name(raw: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", raw).strip(" .")[:200]


def _free_name(dest: Path) -> Path:
    final, n = dest, 2
    while final.exists():
        final = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
        n += 1
    return final


def file_away(library: Library, src: Path, name: str, group: str | None = None) -> Path:
    """Move an uploaded file to where it belongs in the library: Author/Title.epub,
    Series/Chapter 1.cbz, Author/Audiobook/part 1.mp3. `group` is the series or
    audiobook the person said the file is part of."""
    kind = library.media_type.value
    named = src.with_name(name)
    src.replace(named)  # its type and any title come from the name
    meta = read_metadata(named, kind)
    base = Path(library.path)
    if kind == "comic":
        dest = base / safe(group or meta.get("series") or meta.get("title") or named.stem) / name
    elif kind == "audiobook":
        # A name given by hand holds the parts together even when their tags disagree.
        dest = base / safe(group) / name if group else (
            base / safe(meta.get("author") or "Unknown Author") / safe(meta.get("title") or named.stem) / name)
    else:
        dest = base / safe(meta.get("author") or "Unknown Author") / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    # The same file again, such as a folder sent a second time: keep the one that's there.
    if dest.is_file() and filecmp.cmp(named, dest, shallow=False):
        return dest
    final = _free_name(dest)
    shutil.move(str(named), str(final))
    return final


_waiting: set[int] = set()


async def scan_soon(library_id: int) -> None:
    """Scan once whatever is running now has finished: a scan already under way may
    have passed the folder a new file went into."""
    from trove.api.v1.libraries import ACTIVE_SCANS, run_scan

    if library_id in _waiting:
        return
    _waiting.add(library_id)
    try:
        while library_id in ACTIVE_SCANS:
            await asyncio.sleep(0.5)
    finally:
        _waiting.discard(library_id)
    await run_scan(library_id)


def remove_files(library: Library, paths: list[str]) -> None:
    """Delete an item's files, and the folders left empty by it."""
    _unlink(Path(library.path).resolve(), [p for p in map(Path, paths) if inside(library, p)])


class CantDelete(Exception):
    """Says why, for the person who asked."""


def delete_files(library: Library, paths: list[str]) -> None:
    """The same for any library, for an admin. Raises CantDelete instead of leaving a file behind unsaid."""
    folder = Path(library.path).resolve()
    if not folder.is_dir():
        raise CantDelete(f"Trove can't reach the library's folder ({library.path}) right now, so nothing was deleted.")
    files = [Path(p) for p in paths]
    for path in files:
        if folder not in path.resolve().parents:
            raise CantDelete(f"{path} isn't in the library's folder, so nothing was deleted.")
    try:
        _unlink(folder, files)
    except OSError as exc:
        raise CantDelete(f"The server couldn't delete the file: {exc.strerror or 'disk error'}. If the library is "
                         f"mounted read-only (:ro), make it writable. It's in {exc.filename or library.path}") from exc


def _unlink(folder: Path, files: list[Path]) -> None:
    for path in files:
        path.unlink(missing_ok=True)
        for parent in path.resolve().parents:
            if parent == folder or folder not in parent.parents:
                break
            try:
                parent.rmdir()
            except OSError:
                break  # something else is in there


def remove_folder(path: str) -> None:
    folder = Path(path).resolve()
    if root().resolve() in folder.parents:
        shutil.rmtree(folder, ignore_errors=True)
