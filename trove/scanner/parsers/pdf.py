"""PDF parser: document info dictionary plus a page count.

Deliberately shallow. PDFs carry almost no reliable bibliographic metadata, so the
useful path for a PDF is provider lookup by title, which the scanner handles.
Cover rendering (first page -> JPEG) needs a rasteriser and is left as a TODO.
"""

from __future__ import annotations

from pathlib import Path

from trove.scanner.parsers.base import ParsedMedia, ParseError, sort_title_for


class PdfParser:
    extensions = (".pdf",)

    def parse(self, path: Path) -> ParsedMedia:
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover - dependency is pinned
            raise ParseError("pypdf is not installed") from exc

        try:
            reader = PdfReader(str(path))
            info = reader.metadata or {}
            title = (info.get("/Title") or "").strip() if info else ""
            author = (info.get("/Author") or "").strip() if info else ""
            media = ParsedMedia(title=title or path.stem)
            media.page_count = len(reader.pages) or None
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"{path.name}: {exc}") from exc

        if author:
            from trove.scanner.parsers.base import Credit

            media.credits = [Credit(name=a.strip()) for a in author.split(";") if a.strip()]
        media.sort_title = sort_title_for(media.title)
        # TODO: render page 1 to a cover. pypdf cannot rasterise; this needs
        # pdftoppm (poppler-utils) or pymupdf. Left out to keep the image small.
        return media
