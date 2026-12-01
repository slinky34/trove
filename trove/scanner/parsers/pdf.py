"""PDF parser: document info, page count and a cover rendered from page 1.

PDFs carry little reliable bibliographic metadata, so the useful path for a PDF
is provider lookup by title, which the scanner handles. pdfium (via pypdfium2,
a self-contained wheel) reads even damaged files quickly and renders the first
page as the cover; pypdf is the fallback when pdfium isn't available.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

from trove.scanner.parsers.base import ParsedMedia, ParseError, sort_title_for

log = logging.getLogger(__name__)
COVER_HEIGHT = 900


def render_cover(path: Path) -> bytes | None:
    """First page as a JPEG, or None if it can't be rendered."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    try:
        pdf = pdfium.PdfDocument(str(path))
        try:
            if len(pdf) == 0:
                return None
            page = pdf[0]
            height = page.get_height() or 792
            bitmap = page.render(scale=max(0.2, min(4.0, COVER_HEIGHT / height)))
            image = bitmap.to_pil().convert("RGB")
            out = io.BytesIO()
            image.save(out, "JPEG", quality=85, optimize=True)
            return out.getvalue()
        finally:
            pdf.close()
    except Exception as exc:  # noqa: BLE001 - a missing cover is fine
        log.info("couldn't render a cover for %s: %s", path.name, exc)
        return None


class PdfParser:
    extensions = (".pdf",)

    def parse(self, path: Path) -> ParsedMedia:
        title = author = ""
        pages = None
        try:
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(str(path))
            try:
                meta = pdf.get_metadata_dict() or {}
                title = (meta.get("Title") or "").strip()
                author = (meta.get("Author") or "").strip()
                pages = len(pdf) or None
            finally:
                pdf.close()
        except ImportError:
            try:
                from pypdf import PdfReader

                reader = PdfReader(str(path), strict=False)
                info = reader.metadata or {}
                title = (info.get("/Title") or "").strip() if info else ""
                author = (info.get("/Author") or "").strip() if info else ""
                pages = len(reader.pages) or None
            except Exception as exc:  # noqa: BLE001
                raise ParseError(f"{path.name}: {exc}") from exc
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"{path.name}: {exc}") from exc

        # Many PDFs carry junk titles ("Microsoft Word - doc1.docx", "untitled").
        if title.lower().startswith(("microsoft word", "untitled")) or title.lower().endswith((".doc", ".docx", ".pdf")):
            title = ""
        media = ParsedMedia(title=title or path.stem)
        media.page_count = pages
        if author:
            from trove.scanner.parsers.base import Credit

            media.credits = [Credit(name=a.strip()) for a in author.split(";") if a.strip()]
        media.sort_title = sort_title_for(media.title)
        cover = render_cover(path)
        if cover:
            media.cover_bytes, media.cover_ext = cover, ".jpg"
        return media
