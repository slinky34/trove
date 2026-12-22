"""Audiobook and podcast-episode parser (mutagen).

Conventions follow Audiobookshelf's, since that is how most libraries are tagged:

* title    <- album (the track title is the chapter), falling back to the folder
* author   <- albumartist / artist
* narrator <- composer
* series   <- the `series` / `MVNM` (iTunes movement name) freeform tag
* chapters <- M4B chapter atoms, else one chapter per file

An audiobook is usually a folder of files, so `parse_group` reads all of them to
total the duration and build a chapter list that spans files.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from pathlib import Path
from typing import Any

from trove.scanner.parsers.base import Credit, ParsedMedia, ParseError, sort_title_for

log = logging.getLogger(__name__)

_SERIES_FROM_FOLDER = re.compile(
    r"^(?P<series>.+?)\s*(?:[-–,]\s*)?(?:book|vol(?:ume)?|#)\s*(?P<index>\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)


def _first(tags: Any, *keys: str) -> str | None:
    if not tags:
        return None
    for key in keys:
        try:
            value = tags.get(key)
        except Exception:  # noqa: BLE001 - some tag types raise on odd keys
            value = None
        if value is None:
            continue
        if isinstance(value, list | tuple):
            value = value[0] if value else None
        if value is None:
            continue
        if hasattr(value, "text"):  # ID3 frame
            text = value.text
            value = text[0] if isinstance(text, list) and text else text
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        value = str(value).strip()
        if value:
            return value
    return None


_DAY = re.compile(r"(?<!\d)((?:19|20)\d\d)([-._/]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])(?!\d)")
_YEAR = re.compile(r"^\s*((?:19|20)\d\d)(?:-(0[1-9]|1[0-2]))?(?!\d)")
_CLOCK = re.compile(r"[T ](\d\d):(\d\d)(?::(\d\d))?")


def _day_in(text: str) -> dt.datetime | None:
    """The first whole date in some text: 2024-05-01, 2024.05.01 or 20240501.
    With no time it means noon UTC, so it's the same day in nearly every time zone."""
    if not (m := _DAY.search(text)):
        return None
    clock = _CLOCK.match(text[m.end():])
    hour, minute, second = (int(x or 0) for x in clock.groups()) if clock else (0, 0, 0)
    if not (hour or minute or second):
        hour = 12
    try:
        return dt.datetime(int(m[1]), int(m[3]), int(m[4]), hour, minute, second, tzinfo=dt.UTC)
    except ValueError:  # 31 February, 25:00
        return None


def release_date(path: Path, *tags: Any) -> dt.datetime | None:
    """When an episode came out: a whole date in its tags, else one in its file
    name, else the year (and month) its tags give."""
    found = [v for t in tags for k in ("TDRL", "TDRC", "releasedate", "date", "\xa9day", "year")
             if (v := _first(t, k))]
    for text in (*found, path.stem):
        if day := _day_in(text):
            return day
    for text in found:
        if m := _YEAR.match(text):
            return dt.datetime(int(m[1]), int(m[2] or 1), 1, 12, tzinfo=dt.UTC)
    return None


def _cover_from(audio: Any) -> tuple[bytes | None, str]:
    tags = getattr(audio, "tags", None)
    if tags is None:
        return None, ".jpg"
    # MP4 / M4B
    covr = None
    try:
        covr = tags.get("covr")
    except Exception:  # noqa: BLE001
        covr = None
    if covr:
        data = bytes(covr[0])
        return data, ".png" if data[:4] == b"\x89PNG" else ".jpg"
    # ID3 APIC
    try:
        for key in tags.keys():
            if str(key).startswith("APIC"):
                frame = tags[key]
                mime = getattr(frame, "mime", "image/jpeg")
                return frame.data, ".png" if "png" in mime else ".jpg"
    except Exception:  # noqa: BLE001
        pass
    # FLAC / Vorbis pictures
    pictures = getattr(audio, "pictures", None)
    if pictures:
        pic = pictures[0]
        return pic.data, ".png" if "png" in (pic.mime or "") else ".jpg"
    return None, ".jpg"


def _mp4_chapters(audio: Any) -> list[dict]:
    chapters = getattr(audio, "chapters", None)
    if not chapters:
        return []
    out = []
    try:
        for chapter in chapters:
            out.append(
                {"title": chapter.title or f"Chapter {len(out) + 1}", "start": float(chapter.start)}
            )
    except Exception:  # noqa: BLE001
        return []
    return out


class AudioParser:
    extensions = (".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac", ".wav")

    def _open(self, path: Path):
        try:
            import mutagen
        except ImportError as exc:  # pragma: no cover
            raise ParseError("mutagen is not installed") from exc
        try:
            audio = mutagen.File(path)
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"{path.name}: {exc}") from exc
        if audio is None:
            raise ParseError(f"{path.name}: not a recognised audio file")
        return audio

    def _easy(self, path: Path):
        import mutagen

        try:
            return mutagen.File(path, easy=True)
        except Exception:  # noqa: BLE001
            return None

    def parse(self, path: Path) -> ParsedMedia:
        return self.parse_group([path])

    def episode_date(self, path: Path) -> dt.datetime | None:
        """Just the release date, for episodes scanned before it was read."""
        return release_date(path, getattr(self._open(path), "tags", None))

    def parse_episode(self, path: Path) -> ParsedMedia:
        """A podcast episode: the track title is the episode, the album (or the
        folder) is the show."""
        media = self.parse_group([path])
        easy = self._easy(path)
        etags = getattr(easy, "tags", None) if easy is not None else None
        title = _first(etags, "title") or path.stem
        show = _first(etags, "album") or path.parent.name
        media.title, media.sort_title = title, title
        media.series_name = show
        media.series_index = None
        media.published_at = self.episode_date(path)
        media.chapters = media.chapters if len(media.chapters) > 1 else []
        return media

    def parse_group(self, paths: list[Path]) -> ParsedMedia:
        if not paths:
            raise ParseError("no files")
        first = paths[0]
        audio = self._open(first)
        easy = self._easy(first)
        etags = getattr(easy, "tags", None) if easy is not None else None
        raw = getattr(audio, "tags", None)

        folder = first.parent.name if len(paths) > 1 else first.stem
        title = (
            _first(etags, "album")
            or _first(raw, "\xa9alb", "TALB")
            or (folder if len(paths) > 1 else _first(etags, "title"))
            or folder
        )
        media = ParsedMedia(title=title, sort_title=sort_title_for(title))

        author = _first(etags, "albumartist", "artist") or _first(
            raw, "aART", "\xa9ART", "TPE2", "TPE1"
        )
        if author:
            for name in re.split(r"\s*(?:;|,|&| and )\s*", author):
                if name:
                    media.credits.append(Credit(name=name, role="author"))
        narrator = _first(etags, "composer") or _first(raw, "\xa9wrt", "TCOM")
        if narrator:
            for name in re.split(r"\s*(?:;|,|&| and )\s*", narrator):
                if name:
                    media.credits.append(Credit(name=name, role="narrator"))

        media.description = _first(raw, "desc", "ldes", "\xa9cmt", "COMM::eng", "COMM") or _first(
            etags, "comment", "description"
        )
        media.publisher = _first(etags, "organization", "publisher") or _first(raw, "TPUB")
        genre = _first(etags, "genre")
        if genre:
            media.tags = [g.strip() for g in re.split(r"[;,/]", genre) if g.strip()]
        asin = _first(raw, "----:com.apple.iTunes:ASIN", "TXXX:ASIN", "asin") or _first(
            etags, "asin"
        )
        if asin:
            media.asin = asin[:20]
        series = _first(
            raw, "----:com.apple.iTunes:SERIES", "TXXX:SERIES", "\xa9mvn", "MVNM", "series"
        )
        if series:
            media.series_name = series
            part = _first(
                raw, "----:com.apple.iTunes:SERIES-PART", "TXXX:SERIES-PART", "\xa9mvi", "MVIN"
            )
            try:
                media.series_index = float(part) if part else None
            except ValueError:
                media.series_index = None
        elif len(paths) > 1:
            match = _SERIES_FROM_FOLDER.match(first.parent.name)
            if match:
                media.series_name = match.group("series").strip(" -_,")
                media.series_index = float(match.group("index"))

        media.cover_bytes, media.cover_ext = _cover_from(audio)

        durations: list[float] = []
        chapters: list[dict] = []
        offset = 0.0
        for index, path in enumerate(paths):
            file_audio = audio if index == 0 else None
            if file_audio is None:
                try:
                    file_audio = self._open(path)
                except ParseError as exc:
                    log.info("skipping unreadable part %s", exc)
                    durations.append(0.0)
                    continue
            length = float(getattr(getattr(file_audio, "info", None), "length", 0.0) or 0.0)
            durations.append(length)
            embedded = _mp4_chapters(file_audio)
            if not embedded and path.suffix.lower() in (".m4b", ".m4a", ".mp4", ".mp3", ".ogg", ".opus", ".flac"):
                # Chapter tracks mutagen can't read (most Audible-style M4Bs).
                from trove.audiotools import probe_chapters

                embedded = probe_chapters(path)
            if embedded:
                chapters.extend(
                    {"title": c["title"], "start": offset + c["start"]} for c in embedded
                )
            elif len(paths) > 1:
                ftags = getattr(self._easy(path), "tags", None) if index else etags
                chapters.append({"title": _first(ftags, "title") or path.stem, "start": offset})
            offset += length

        media.duration_seconds = offset or None
        media.file_durations = durations
        media.chapters = chapters
        return media
