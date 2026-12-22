"""Filesystem traversal for a library folder.

Two grouping modes, because the media types are shaped differently on disk:

* books and comics: one file is one item.
* audiobooks: one *folder* is usually one item, split into per-chapter files.

The walker yields `Candidate` objects so the scanner never has to care which.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from trove.models.base import MediaType
from trove.scanner.parsers import extensions_for

log = logging.getLogger(__name__)

# Junk that shows up on shares and in downloads; skipping it avoids phantom items.
IGNORED_DIRS = {
    "@eaDir",
    ".git",
    ".svn",
    "__MACOSX",
    ".stfolder",
    ".stversions",
    "#recycle",
    "$RECYCLE.BIN",
    ".Trash-1000",
    "lost+found",
}
IGNORED_PREFIXES = ("._", ".~")
SIDECAR_COVER_NAMES = ("cover", "folder", "poster", "default")
SIDECAR_COVER_EXTS = (".jpg", ".jpeg", ".png", ".webp")


@dataclass(slots=True)
class Candidate:
    """One prospective item and the files that make it up."""

    primary: Path
    files: list[Path] = field(default_factory=list)
    # Folder the item was found in; used to derive series names for comics.
    parent: Path | None = None
    sidecar_cover: Path | None = None

    def __post_init__(self) -> None:
        if not self.files:
            self.files = [self.primary]
        if self.parent is None:
            self.parent = self.primary.parent


def walk(
    root: Path, media_type: MediaType, extra_extensions: set[str] | None = None
) -> Iterator[Candidate]:
    """Yield candidates under `root`. Symlinks are not followed, to avoid loops."""
    if not root.is_dir():
        log.warning("library path is not a directory: %s", root)
        return

    exts = extensions_for(media_type) | (extra_extensions or set())
    if media_type == MediaType.AUDIOBOOK:
        yield from _walk_grouped(root, exts)
    elif media_type == MediaType.BOOK:
        yield from _walk_books(root, exts)
    else:
        yield from _walk_flat(root, exts)


def _subdirs(here: str, names: list[str], people: str) -> list[str]:
    """Folders to go into. Never the one holding people's personal libraries: a server
    library mounted above it would otherwise show everyone their private files."""
    return [d for d in names if _keep_dir(d) and os.path.join(here, d) != people]


def _people_root() -> str:
    from trove.userlibs import root

    return str(root().resolve())


# Which file is read for metadata when one book has several formats.
BOOK_PREFERENCE = (".epub", ".kepub", ".azw3", ".mobi", ".azw", ".fb2", ".pdf", ".docx", ".rtf", ".txt", ".djvu", ".cbz")


def _walk_books(root: Path, exts: set[str]) -> Iterator[Candidate]:
    """Like Calibre: `Title.epub`, `Title.kepub.epub` and `Title.pdf` side by side
    are one book with three formats, not three books."""
    people = _people_root()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = _subdirs(dirpath, dirnames, people)
        here = Path(dirpath)
        sidecar = _find_sidecar_cover(here, filenames)
        groups: dict[str, list[Path]] = {}
        for name in sorted(filenames):
            if not _keep_file(name):
                continue
            path = here / name
            suffix = _suffix_of(path)
            if suffix not in exts:
                continue
            stem = name[: -len(".kepub.epub")] if name.lower().endswith(".kepub.epub") else path.stem
            groups.setdefault(stem.casefold(), []).append(path)
        for files in groups.values():
            files.sort(key=lambda f: BOOK_PREFERENCE.index(_suffix_of(f)) if _suffix_of(f) in BOOK_PREFERENCE else 99)
            yield Candidate(primary=files[0], files=files, parent=here, sidecar_cover=sidecar)


def _walk_flat(root: Path, exts: set[str]) -> Iterator[Candidate]:
    people = _people_root()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = _subdirs(dirpath, dirnames, people)
        here = Path(dirpath)
        sidecar = _find_sidecar_cover(here, filenames)
        for name in sorted(filenames):
            if not _keep_file(name):
                continue
            path = here / name
            if _suffix_of(path) not in exts:
                continue
            yield Candidate(primary=path, parent=here, sidecar_cover=sidecar)


def _walk_grouped(root: Path, exts: set[str]) -> Iterator[Candidate]:
    """One item per folder that directly contains audio files.

    A single loose file in the library root is still an item — that is the common
    case for a standalone .m4b.
    """
    people = _people_root()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = _subdirs(dirpath, dirnames, people)
        here = Path(dirpath)
        audio = sorted(
            here / n for n in filenames if _keep_file(n) and _suffix_of(here / n) in exts
        )
        if not audio:
            continue
        sidecar = _find_sidecar_cover(here, filenames)
        if here == root:
            # Loose files at the top level are each their own item.
            for path in audio:
                yield Candidate(primary=path, parent=here, sidecar_cover=sidecar)
        else:
            yield Candidate(primary=audio[0], files=audio, parent=here, sidecar_cover=sidecar)


def _find_sidecar_cover(directory: Path, filenames: list[str]) -> Path | None:
    lowered = {n.lower(): n for n in filenames}
    for base in SIDECAR_COVER_NAMES:
        for ext in SIDECAR_COVER_EXTS:
            actual = lowered.get(f"{base}{ext}")
            if actual:
                return directory / actual
    return None


def _keep_dir(name: str) -> bool:
    return name not in IGNORED_DIRS and not name.startswith(".")


def _keep_file(name: str) -> bool:
    return not name.startswith(IGNORED_PREFIXES) and not name.startswith(".")


def _suffix_of(path: Path) -> str:
    """Lowercased suffix, with `.kepub.epub` collapsed to `.kepub`."""
    name = path.name.lower()
    if name.endswith(".kepub.epub"):
        return ".kepub"
    return path.suffix.lower()
