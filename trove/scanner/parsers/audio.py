"""Audiobook parser (stub).

TODO — the shape of the work, so this is a fill-in rather than a design task:

1. Tags. mutagen (already a dependency) reads MP3/M4B/FLAC/OGG uniformly via
   `mutagen.File(path, easy=True)`. Map: title <- album (NOT title, which is the
   chapter), author <- artist/albumartist, narrator <- composer (the de-facto
   convention Audible and Audiobookshelf both use), series <- the `series`/
   `MVNM` freeform atom.
2. Duration. `mutagen.File(path).info.length`, summed across parts for the item's
   `duration_seconds`, and stored per-file so the player can seek across parts.
3. Chapters. M4B carries a real chapter atom (`mutagen.mp4.MP4.chapters`); a
   folder of MP3s uses one file per chapter instead. Both need to end up in the
   same chapter list, which is why MediaFile has `sequence` and `duration_seconds`.
4. Cover. Embedded art: APIC frame (MP3) or `covr` atom (MP4). Fall back to
   cover.jpg / folder.jpg beside the files.
5. Grouping. Unlike ebooks, one audiobook is usually a *folder* of files, so the
   scanner must group by directory before parsing — see scanner/walker.py, which
   already yields grouped candidates for AUDIOBOOK libraries.
"""

from __future__ import annotations

from pathlib import Path

from trove.scanner.parsers.base import ParsedMedia, ParseError


class AudioParser:
    extensions = (".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus")

    def parse(self, path: Path) -> ParsedMedia:
        raise ParseError(f"{path.name}: audiobook parsing is not implemented yet")
