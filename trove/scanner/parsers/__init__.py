"""Parser registry: extension -> parser, scoped by the library's media type."""

from __future__ import annotations

from pathlib import Path

from trove.models.base import MediaType
from trove.scanner.parsers.audio import AudioParser
from trove.scanner.parsers.base import Credit, ParsedMedia, ParseError, Parser
from trove.scanner.parsers.comic import ComicParser, RarComicParser, guess_series_from_name
from trove.scanner.parsers.ebook import OtherEbookParser
from trove.scanner.parsers.epub import EpubParser
from trove.scanner.parsers.pdf import PdfParser

_BY_TYPE: dict[MediaType, tuple[Parser, ...]] = {
    MediaType.BOOK: (EpubParser(), PdfParser(), OtherEbookParser()),
    MediaType.COMIC: (ComicParser(), RarComicParser(), PdfParser()),
    MediaType.AUDIOBOOK: (AudioParser(),),
    MediaType.PODCAST: (AudioParser(),),
}


def extensions_for(media_type: MediaType) -> set[str]:
    exts: set[str] = set()
    for parser in _BY_TYPE.get(media_type, ()):
        exts.update(parser.extensions)
    # .zip is a valid CBZ but must not make every zip in a book library a book.
    if media_type == MediaType.BOOK:
        exts.discard(".zip")
    return exts


def parser_for(media_type: MediaType, path: Path) -> Parser | None:
    suffix = path.suffix.lower()
    for parser in _BY_TYPE.get(media_type, ()):
        if suffix in parser.extensions:
            return parser
    return None


__all__ = [
    "Credit",
    "ParseError",
    "ParsedMedia",
    "Parser",
    "extensions_for",
    "guess_series_from_name",
    "parser_for",
]
