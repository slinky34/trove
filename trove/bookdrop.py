"""Bookdrop: drop files in a folder (or upload them) and Trove files them.

Like Grimmory's Bookdrop and Calibre-Web-Automated's ingest folder:

* Anything placed in `<library root>/bookdrop` (default `/library/bookdrop`), or
  uploaded in the web UI, is picked up.
* Its type decides the destination library (ebook, audiobook, comic), its own
  metadata decides the path: `Author/Title.ext`, `Author/Title/` for audio,
  `Series/` for comics.
* With "review first" on, files wait in a queue until an admin approves them
  (with a chance to fix title and author); otherwise they import straight away.

* A library can also have a Bookdrop folder of its own: whatever lands there goes
  into that library, whatever its file type says. Those items are keyed
  `lib<id>/<name>`; items in the shared folder are keyed by their name.

Files are moved, never copied, so the drop folder empties as it works.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

EBOOK = {".epub", ".kepub", ".pdf", ".mobi", ".azw3", ".azw", ".fb2", ".djvu", ".txt", ".rtf", ".docx"}
AUDIO = {".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac", ".wav"}
COMIC = {".cbz", ".cbr", ".cb7"}
IGNORED = {".part", ".crdownload", ".tmp", ".!qb", ".download"}


def drop_dir() -> Path:
    import os

    return Path(os.environ.get("TROVE_BOOKDROP_PATH", "/library/bookdrop"))


def safe(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name or "").strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:150] or "Unknown"


def kind_of(path: Path) -> str | None:
    if path.is_dir():
        files = [p for p in path.rglob("*") if p.is_file()]
        if any(p.suffix.lower() in AUDIO for p in files):
            return "audiobook"
        if any(p.suffix.lower() in COMIC for p in files):
            return "comic"
        if any(p.suffix.lower() in EBOOK for p in files):
            return "book"
        return None
    suffix = path.suffix.lower()
    if path.name.lower().endswith(".kepub.epub"):
        return "book"
    if suffix in EBOOK:
        return "book"
    if suffix in AUDIO:
        return "audiobook"
    if suffix in COMIC or suffix == ".zip" and _zip_is_comic(path):
        return "comic"
    return None


def _zip_is_comic(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n.lower() for n in zf.namelist()]
        return sum(n.endswith((".jpg", ".jpeg", ".png", ".webp")) for n in names) >= 3
    except (zipfile.BadZipFile, OSError):
        return False


def read_metadata(path: Path, kind: str) -> dict[str, Any]:
    """Title / author / series the file says about itself (no network)."""
    from trove.scanner.parsers import guess_series_from_name
    from trove.scanner.parsers.audio import AudioParser
    from trove.scanner.parsers.comic import ComicParser, RarComicParser
    from trove.scanner.parsers.epub import EpubParser
    from trove.scanner.parsers.pdf import PdfParser

    title, author, series, index = path.stem, None, None, None
    try:
        if kind == "book" and path.suffix.lower() in (".epub", ".kepub") or path.name.lower().endswith(".kepub.epub"):
            m = EpubParser().parse(path)
        elif kind == "book" and path.suffix.lower() == ".pdf":
            m = PdfParser().parse(path)
        elif kind == "audiobook":
            files = sorted(p for p in path.rglob("*") if p.suffix.lower() in AUDIO) if path.is_dir() else [path]
            m = AudioParser().parse_group(files)
        elif kind == "comic" and path.is_file():
            m = (ComicParser() if path.suffix.lower() in (".cbz", ".zip") else RarComicParser()).parse(path)
        else:
            m = None
        if m is not None:
            title = m.title or title
            people = [c.name for c in m.credits if c.role in ("author", "writer")]
            author = people[0] if people else None
            series, index = m.series_name, m.series_index
    except Exception as exc:  # noqa: BLE001 - fall back to the file name
        log.info("bookdrop: couldn't read %s: %s", path.name, exc)
    if kind == "comic" and not series:
        series, index = guess_series_from_name(path.stem if path.is_file() else path.name)
    if not author:
        # "Author - Title" is the most common hand-made naming.
        match = re.match(r"^(?P<a>[^-–]{3,60}?)\s+[-–]\s+(?P<t>.+)$", path.stem if path.is_file() else path.name)
        if match and kind != "comic":
            author, title = match.group("a").strip(), match.group("t").strip()
    return {"title": title, "author": author, "series": series, "index": index}


def destination(lib_root: Path, kind: str, src: Path, meta: dict[str, Any]) -> Path:
    author = safe(meta.get("author") or "Unknown Author")
    title = safe(meta.get("title") or src.stem)
    if kind == "audiobook":
        folder = lib_root / author / title
        return folder / src.name if src.is_file() else folder
    if kind == "comic":
        return lib_root / safe(meta.get("series") or title) / src.name
    ext = ".kepub.epub" if src.name.lower().endswith(".kepub.epub") else src.suffix.lower()
    return lib_root / author / f"{title}{ext}"


def move_into(src: Path, dest: Path) -> Path:
    """Move a file or folder to dest, never overwriting (adds ' (2)')."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    final = dest
    n = 2
    while final.exists():
        final = dest.with_name(f"{dest.stem} ({n}){dest.suffix}") if dest.suffix else dest.with_name(f"{dest.name} ({n})")
        n += 1
    if src.is_dir() and dest.suffix == "":
        shutil.move(str(src), str(final))
    elif src.is_dir():
        final.mkdir(parents=True, exist_ok=True)
        for p in src.iterdir():
            shutil.move(str(p), str(final / p.name))
        src.rmdir()
    else:
        shutil.move(str(src), str(final))
    return final


def pending(root: Path | None = None, skip: set[Path] | frozenset[Path] = frozenset()) -> list[Path]:
    """Top-level entries waiting in the drop folder (folders = one audiobook)."""
    root = root or drop_dir()
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.iterdir()):
        if p.name.startswith(".") or p.name == "_failed" or p.suffix.lower() in IGNORED:
            continue
        if skip and p.resolve() in skip:
            continue  # a library's own drop folder sitting inside the shared one
        out.append(p)
    return out


def key_for(path: Path, library_id: int | None) -> str:
    return f"lib{library_id}/{path.name}" if library_id else path.name


async def waiting(session) -> list[tuple[str, Path, Any]]:
    """(key, path, library or None) for everything in the shared folder and each library's own."""
    from sqlalchemy import select

    from trove.models import Library

    libs = (await session.scalars(select(Library).where(Library.bookdrop_path.is_not(None)))).all()
    own = [(Path(lib.bookdrop_path), lib) for lib in libs if lib.bookdrop_path]
    skip = {folder.resolve() for folder, _ in own}

    def scan() -> list[tuple[str, Path, Any]]:
        out = [(key_for(p, None), p, None) for p in pending(drop_dir(), skip)]
        for folder, lib in own:
            out += [(key_for(p, lib.id), p, lib) for p in pending(folder)]
        return out

    return await asyncio.to_thread(scan)


async def import_one(session, cfg: dict[str, Any], path: Path, overrides: dict[str, Any] | None = None,
                     target: Any = None) -> dict[str, Any]:
    from trove.models import Library

    kind = await asyncio.to_thread(kind_of, path)
    if kind is None:
        raise ValueError(f"{path.name}: not a book, audiobook or comic file")
    if target is not None:
        holds = getattr(target.media_type, "value", target.media_type)
        if holds != kind:
            raise ValueError(f"{path.name} is {'an' if kind[0] in 'aeiou' else 'a'} {kind} file, "
                             f"but {target.name} holds {holds}s")
    key = {"book": "book_library_id", "audiobook": "audiobook_library_id", "comic": "manga_library_id"}[kind]
    library = target or await session.get(Library, cfg.get(key) or 0)
    if library is None and kind == "comic":
        from trove.sources.settings import manga_library

        library = await manga_library(session)
    if library is None:
        raise ValueError(f"No {kind} library to import into. Pick one in Settings → Sources.")
    meta = await asyncio.to_thread(read_metadata, path, kind)
    meta.update({k: v for k, v in (overrides or {}).items() if v})
    dest = destination(Path(library.path), kind, path, meta)
    final = await asyncio.to_thread(move_into, path, dest)
    log.info("bookdrop: %s → %s", path.name, final)
    return {"file": path.name, "kind": kind, "library_id": library.id, "dest": str(final), **meta}


async def process(only: list[str] | None = None, overrides: dict[str, dict] | None = None) -> list[dict[str, Any]]:
    """Import pending drops (all, or the named keys), then rescan what changed."""
    from trove import activity
    from trove.db import session_scope

    async with session_scope() as session:
        count = len([k for k, _, _ in await waiting(session) if only is None or k in only])
    if not count:
        return []
    with activity.task("import", "Importing from Bookdrop", f"{count} file(s)") as t:
        return await _process(only, overrides, t, count)


async def _process(only, overrides, t, total) -> list[dict[str, Any]]:
    from trove.api.v1.libraries import run_scan
    from trove.db import session_scope
    from trove.sources import settings as source_settings

    done: list[dict[str, Any]] = []
    libraries: set[int] = set()
    async with session_scope() as session:
        cfg = await source_settings.load(session)
        for key, path, target in await waiting(session):
            if only is not None and key not in only:
                continue
            # Skip files still being written (size changing).
            try:
                size = path.stat().st_size if path.is_file() else -1
                await asyncio.sleep(0.2)
                if path.is_file() and path.stat().st_size != size:
                    continue
            except OSError:
                continue
            t["progress"] = (len(done), total)
            try:
                result = await import_one(session, cfg, path, (overrides or {}).get(key), target)
                done.append(result)
                libraries.add(result["library_id"])
            except Exception as exc:  # noqa: BLE001
                done.append({"file": path.name, "error": str(exc)})
                log.warning("bookdrop: %s", exc)
    for lib in libraries:
        await run_scan(lib)
    ok = [d for d in done if not d.get("error")]
    if ok:
        from trove.notify import notify

        names = ", ".join(str(d.get("title") or d.get("file")) for d in ok[:5])
        more = f" and {len(ok) - 5} more" if len(ok) > 5 else ""
        notify("import", f"Imported {len(ok)} item{'s' if len(ok) != 1 else ''}", f"{names}{more}", "/")
    return done


async def scheduled() -> None:
    """Periodic job: auto-import unless the admin wants to review first."""
    from trove.db import session_scope
    from trove.sources import settings as source_settings

    async with session_scope() as session:
        cfg = await source_settings.load(session)
        if cfg.get("bookdrop_review"):
            return
        anything = bool(await waiting(session))
    if anything:
        await process()


def describe(path: Path) -> dict[str, Any]:
    kind = kind_of(path)
    meta = read_metadata(path, kind) if kind else {}
    size = path.stat().st_size if path.is_file() else sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return {"name": path.name, "kind": kind, "size": size, "is_dir": path.is_dir(), **meta}


__all__ = ["describe", "drop_dir", "json", "key_for", "pending", "process", "scheduled", "waiting"]
