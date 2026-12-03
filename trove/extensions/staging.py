"""Move finished extension downloads from the staging folder into the library.

The engine (Suwayomi) writes each chapter to /data/manga-downloads/mangas/
<Source>/<Series>/<chapter>.cbz. Writing straight into the library meant other
servers reading the same folder (Kavita, Komga...) picked up half-written
archives and Suwayomi's file names ("nanachi_Episode 12.cbz"), which they
parse as separate series.

Here, once an archive is complete, it gets a clean name
("<Series> Ch. 0012.cbz"), a ComicInfo.xml (series and chapter number, which
every comic server reads), and is moved to <library>/<Source>/<Series>/.
Files already in the library with engine names are renamed the same way, with
their database paths updated so reading progress is kept.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from sqlalchemy import select, update

from trove.models import MediaFile, SourceFollow

log = logging.getLogger(__name__)

SETTLE_SECONDS = 20  # an archive untouched this long, and readable, is finished
_tidied: set[int] = set()  # follows whose existing files were renamed this run


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", (text or "").lower())


def engine_names(ch: dict) -> set[str]:
    """The names Suwayomi gives a chapter's file, normalised."""
    name = ch.get("name") or ""
    names = {_norm(name)}
    if ch.get("scanlator"):
        names.add(_norm(f"{ch['scanlator']}_{name}"))
    return {n for n in names if n}


def clean_name(series: str, ch: dict) -> str:
    from trove.sources.manga import _chapter_filename, safe_name

    number = ch.get("chapterNumber")
    if number is not None and number >= 0:
        return _chapter_filename(safe_name(series), {"chapter": f"{float(number):g}"})
    return _chapter_filename(safe_name(series), {"title": ch.get("name")})


def match_chapter(stem: str, chapters: list[dict]) -> dict | None:
    key = _norm(stem)
    for ch in chapters:
        if key in engine_names(ch):
            return ch
    return None


def is_finished(path: Path, now: float | None = None) -> bool:
    try:
        if (now or time.time()) - path.stat().st_mtime < SETTLE_SECONDS:
            return False
        if path.with_suffix("").is_dir():  # still downloading as a folder
            return False
        with zipfile.ZipFile(path) as zf:
            return bool(zf.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def add_comicinfo(path: Path, series: str, ch: dict | None) -> None:
    """Append a ComicInfo.xml if the archive has none (append keeps the pages as-is)."""
    try:
        with zipfile.ZipFile(path) as zf:
            if any(n.lower().endswith("comicinfo.xml") for n in zf.namelist()):
                return
        parts = [f"<Series>{escape(series)}</Series>"]
        if ch:
            number = ch.get("chapterNumber")
            if number is not None and number >= 0:
                parts.append(f"<Number>{float(number):g}</Number>")
            if ch.get("name"):
                parts.append(f"<Title>{escape(str(ch['name']))}</Title>")
            try:
                ms = int(ch.get("uploadDate") or 0)
            except (TypeError, ValueError):
                ms = 0
            if ms > 946684800000:  # after 2000: a real upload date, not a placeholder
                d = dt.datetime.fromtimestamp(ms / 1000, dt.UTC)
                parts.append(f"<Year>{d.year}</Year><Month>{d.month}</Month><Day>{d.day}</Day>")
            if ch.get("scanlator"):
                parts.append(f"<Translator>{escape(str(ch['scanlator']))}</Translator>")
        xml = ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
               'xmlns:xsd="http://www.w3.org/2001/XMLSchema">' + "".join(parts) + "</ComicInfo>\n")
        with zipfile.ZipFile(path, "a") as zf:
            zf.writestr("ComicInfo.xml", xml)
    except (OSError, zipfile.BadZipFile) as exc:
        log.info("couldn't add ComicInfo to %s: %s", path, exc)


def _move(src: Path, dest: Path) -> None:
    """Copy under a name comic servers ignore, then rename into place."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(src, part)
    os.replace(part, dest)
    src.unlink()


def _prune(folder: Path, stop: Path) -> None:
    while folder != stop and folder.is_dir():
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


def _row_for(folder_name: str, rows: list[SourceFollow]) -> SourceFollow | None:
    from trove.sources.manga import safe_name

    key = _norm(folder_name)
    for row in rows:
        if _norm(row.title) == key or _norm(safe_name(row.title)) == key:
            return row
    return None


async def _chapters(row: SourceFollow | None, cache: dict[int, list[dict]]) -> list[dict]:
    from trove.extensions import client

    if row is None:
        return []
    if row.id not in cache:
        try:
            cache[row.id] = await client.chapters(int(row.source_id), refresh=False)
        except Exception:  # noqa: BLE001 - names are a nicety; the move still happens
            cache[row.id] = []
    return cache[row.id]


async def _tidy_existing(session, root: Path, row: SourceFollow, chapters: list[dict]) -> int:
    """Rename engine-named files already in the library, keeping progress."""
    renamed = 0
    if not chapters:
        return 0
    for source_dir in [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]:
        series_dir = next((d for d in source_dir.iterdir() if d.is_dir() and _row_for(d.name, [row])), None)
        if series_dir is None:
            continue
        for f in sorted(series_dir.glob("*.cbz")):
            ch = match_chapter(f.stem, chapters)
            if ch is None:
                continue
            target = series_dir / clean_name(row.title, ch)
            if target == f or target.exists():
                continue
            await asyncio.to_thread(add_comicinfo, f, row.title, ch)
            f.rename(target)
            await session.execute(update(MediaFile).where(MediaFile.path == str(f)).values(path=str(target)))
            renamed += 1
    return renamed


async def collect(session) -> set[int]:
    """Move finished downloads into the manga library. Returns the library ids
    that changed (so they can be rescanned)."""
    from trove.extensions.runtime import staging_dir
    from trove.sources import settings as source_settings

    library = await source_settings.manga_library(session)
    if library is None:
        return set()
    root = Path(library.path)
    rows = list((await session.execute(
        select(SourceFollow).where(SourceFollow.source.like("suwayomi:%"), SourceFollow.library_id == library.id)
    )).scalars())
    cache: dict[int, list[dict]] = {}
    changed = 0

    base = staging_dir() / "mangas"
    if base.is_dir():
        now = time.time()
        for f in sorted(base.glob("*/*/*.cbz")):
            if not is_finished(f, now):
                continue
            source_dir, series_dir = f.parent.parent.name, f.parent.name
            row = _row_for(series_dir, rows)
            ch = match_chapter(f.stem, await _chapters(row, cache))
            series = row.title if row else series_dir
            dest_dir = root / source_dir / series_dir
            dest = dest_dir / (clean_name(series, ch) if ch else f.name)
            if dest.exists():
                dest = dest_dir / f.name
            try:
                if dest.exists():
                    f.unlink()  # already in the library
                else:
                    await asyncio.to_thread(add_comicinfo, f, series, ch)
                    await asyncio.to_thread(_move, f, dest)
                    changed += 1
            except OSError as exc:
                log.warning("couldn't move %s into the library: %s", f, exc)
                continue
            _prune(f.parent, base)

    for row in rows:
        if row.id in _tidied:
            continue
        chapters = await _chapters(row, cache)
        if not chapters:
            continue
        _tidied.add(row.id)
        try:
            changed += await _tidy_existing(session, root, row, chapters)
        except OSError as exc:
            log.warning("couldn't tidy %s: %s", row.title, exc)
    if changed:
        await session.commit()
        log.info("moved/renamed %d downloaded chapter(s) into %s", changed, root)
        return {library.id}
    return set()
