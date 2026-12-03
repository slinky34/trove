"""Comic/manga archive parser.

CBZ is implemented (it is just a zip, and covers the large majority of libraries).
CBR/CB7 are recognised but not yet extracted — see the TODOs below.
"""

from __future__ import annotations

import datetime as dt
import re
import zipfile
from pathlib import Path

from defusedxml import ElementTree as DefusedET

from trove.scanner.parsers.base import Credit, ParsedMedia, ParseError, sort_title_for

MAX_ENTRY_BYTES = 64 * 1024 * 1024

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp"}

# Volume/chapter detection runs in two passes, because one regex cannot get both
# "Area 51 v2" (series contains a number) and "One Piece - Chapter 1044" right.
#
# Pass 1 requires an explicit marker (v/vol/ch/chapter/#...), which anchors where
# the series name ends. Pass 2 is the fallback for bare trailing numbers like
# "Vinland Saga 005 (2019)".
_MARKER = r"(?:v|vol|volume|c|ch|chapter|ep|episode|#)"
_INDEX = r"(?P<index>\d{1,5}(?:\.\d+)?)"
_TRAILER = r"(?:\s*[\(\[].*)?$"

_VOLUME_MARKED_RE = re.compile(
    rf"^(?P<series>.+?)[\s_\-]+{_MARKER}\.?\s*{_INDEX}{_TRAILER}", re.IGNORECASE
)
_VOLUME_BARE_RE = re.compile(rf"^(?P<series>.+?)[\s_\-]+{_INDEX}{_TRAILER}", re.IGNORECASE)

# ComicInfo.xml credit fields -> our roles.
_COMICINFO_CREDITS = {
    "Writer": "writer",
    "Penciller": "artist",
    "Inker": "artist",
    "Colorist": "artist",
    "CoverArtist": "artist",
    "Letterer": "artist",
    "Translator": "translator",
}


class ComicParser:
    extensions = (".cbz", ".zip")

    def parse(self, path: Path) -> ParsedMedia:
        try:
            with zipfile.ZipFile(path) as zf:
                pages = self._page_names(zf)
                media = self._read_comicinfo(zf) or ParsedMedia(title="")
                media.page_count = len(pages) or None
                if pages:
                    data = zf.read(pages[0]) if zf.getinfo(pages[0]).file_size <= MAX_ENTRY_BYTES else None
                    media.cover_bytes = data
                    media.cover_ext = Path(pages[0]).suffix.lower() or ".jpg"
        except zipfile.BadZipFile as exc:
            raise ParseError(f"{path.name}: not a valid CBZ archive") from exc
        except ParseError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"{path.name}: {exc}") from exc

        if not media.title:
            media.title = path.stem
        if not media.series_name:
            series, index = guess_series_from_name(path.stem)
            media.series_name = series
            media.series_from_filename = True
            if media.series_index is None:
                media.series_index = index
        media.sort_title = media.sort_title or sort_title_for(media.title)
        return media

    @staticmethod
    def _page_names(zf: zipfile.ZipFile) -> list[str]:
        # Natural sort, because "page10" must not precede "page2".
        names = [
            n
            for n in zf.namelist()
            if Path(n).suffix.lower() in IMAGE_EXTS and not n.startswith("__MACOSX")
        ]
        return sorted(names, key=_natural_key)

    def _read_comicinfo(self, zf: zipfile.ZipFile) -> ParsedMedia | None:
        name = next((n for n in zf.namelist() if n.lower().endswith("comicinfo.xml")), None)
        if name is None:
            return None
        if zf.getinfo(name).file_size > 1024 * 1024:
            return None
        return self._comicinfo_from_bytes(zf.read(name))

    @staticmethod
    def _comicinfo_from_bytes(data: bytes) -> ParsedMedia | None:
        try:
            root = DefusedET.fromstring(data)
        except Exception:  # noqa: BLE001 - a broken ComicInfo is not a broken comic
            return None

        def text(tag: str) -> str | None:
            el = root.find(tag)
            return el.text.strip() if el is not None and el.text else None

        series = text("Series")
        number = text("Number")
        title = text("Title") or (f"{series} #{number}" if series and number else series) or ""
        media = ParsedMedia(title=title)
        media.series_name = series
        media.series_index = _to_float(number)
        media.description = text("Summary")
        media.publisher = text("Publisher")
        media.language = text("LanguageISO")
        year, month, day = text("Year"), text("Month"), text("Day")
        if year and year.isdigit():
            try:
                media.published_at = dt.datetime(
                    int(year),
                    int(month) if month and month.isdigit() else 1,
                    int(day) if day and day.isdigit() else 1,
                    tzinfo=dt.UTC,
                )
            except ValueError:
                media.published_at = None
        for field, role in _COMICINFO_CREDITS.items():
            value = text(field)
            if not value:
                continue
            for person in re.split(r"\s*,\s*", value):
                if person:
                    media.credits.append(Credit(name=person, role=role))
        genres = text("Genre")
        if genres:
            media.tags = [g.strip() for g in genres.split(",") if g.strip()]
        return media


class RarComicParser:
    """CBR/CB7 (and misnamed archives), via trove.comics.

    RAR extraction uses the static 7-Zip (`7zz`) installed in the image; 7z uses py7zr.
    """

    extensions = (".cbr", ".rar", ".cb7", ".7z")

    def parse(self, path: Path) -> ParsedMedia:
        from trove import comics

        try:
            names = comics.pages(path)
            media = None
            info = comics.comicinfo(path)
            if info:
                media = ComicParser._comicinfo_from_bytes(info)
            media = media or ParsedMedia(title="")
            media.page_count = len(names) or None
            if names:
                media.cover_bytes, _ = comics.page(path, 0)
                media.cover_ext = Path(names[0]).suffix.lower() or ".jpg"
        except comics.ArchiveError as exc:
            raise ParseError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"{path.name}: {exc}") from exc

        if not media.title:
            media.title = path.stem
        if not media.series_name:
            series, index = guess_series_from_name(path.stem)
            media.series_name = series
            media.series_from_filename = True
            if media.series_index is None:
                media.series_index = index
        media.sort_title = media.sort_title or sort_title_for(media.title)
        return media


def guess_series_from_name(stem: str) -> tuple[str | None, float | None]:
    """Derive "Series, volume" from a filename when no ComicInfo.xml exists."""
    cleaned = stem.strip()
    for pattern in (_VOLUME_MARKED_RE, _VOLUME_BARE_RE):
        match = pattern.match(cleaned)
        if match is None:
            continue
        series = match.group("series").strip(" -_")
        if series:
            return series, _to_float(match.group("index"))
    return cleaned or None, None


def _natural_key(name: str) -> list:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def _to_float(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None
