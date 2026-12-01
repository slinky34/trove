"""Format conversion: EPUB → KEPUB (kepubify) and other formats → EPUB.

* KEPUB: kepubify, bundled in the image. Kobo e-readers report per-chapter
  progress and page counts with KEPUBs.
* EPUB: Calibre's `ebook-convert` when it is installed (the `-calibre` image
  variant, or build with WITH_CALIBRE=true) handles MOBI, AZW3, FB2, PDF, DOCX,
  RTF and more. Plain .txt files are converted without Calibre.

Converted files are written next to the source as `<name>.epub` /
`<name>.kepub.epub` and added to the same item as an extra format; the
original is never touched.
"""

from __future__ import annotations

import asyncio
import html
import os
import shutil
import uuid
import zipfile
from pathlib import Path

from trove.config import get_settings

CALIBRE_INPUTS = {"mobi", "azw3", "azw", "fb2", "pdf", "docx", "rtf", "txt", "djvu", "htmlz", "lit", "odt", "cbz"}
TIMEOUT = 900  # seconds; big PDFs take a while in Calibre


class ConvertError(Exception):
    pass


def _which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidate = Path(name)
    return str(candidate) if candidate.is_file() and os.access(candidate, os.X_OK) else None


def kepubify_bin() -> str | None:
    return _which(get_settings().kepubify_path or "kepubify")


def calibre_bin() -> str | None:
    return _which(os.environ.get("TROVE_EBOOK_CONVERT", "ebook-convert"))


def targets(formats: list[str]) -> list[str]:
    """Conversions possible for an item with these formats."""
    have = {f.lower() for f in formats}
    out = []
    if "epub" not in have and (
        "txt" in have or (calibre_bin() and have & CALIBRE_INPUTS)
    ):
        out.append("epub")
    if "kepub" not in have and kepubify_bin() and ("epub" in have or "epub" in out):
        out.append("kepub")
    return out


def capabilities() -> dict[str, bool]:
    return {"kepub": bool(kepubify_bin()), "epub": bool(calibre_bin()), "txt_to_epub": True}


async def _run(*args: str) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=TIMEOUT)
    except TimeoutError:
        proc.kill()
        raise ConvertError(f"{Path(args[0]).name} took longer than {TIMEOUT // 60} minutes") from None
    if proc.returncode != 0:
        tail = (out or b"").decode(errors="replace").strip().splitlines()[-3:]
        raise ConvertError(f"{Path(args[0]).name} failed: {' / '.join(tail) or proc.returncode}")


def txt_to_epub(src: Path, dest: Path, title: str, author: str | None) -> None:
    """A small, valid EPUB 3 from a plain-text file (paragraphs on blank lines)."""
    raw = src.read_bytes()
    for enc in ("utf-8", "utf-16", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    paras = [p.strip() for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]
    body = "\n".join(f"<p>{html.escape(p).replace(chr(10), '<br/>')}</p>" for p in paras)
    t, a = html.escape(title), html.escape(author or "Unknown")
    book_id = f"urn:uuid:{uuid.uuid4()}"
    with zipfile.ZipFile(dest, "w") as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("META-INF/container.xml",
                    '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                    '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                    "</rootfiles></container>")
        zf.writestr("OEBPS/content.opf",
                    f'<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
                    f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">{book_id}</dc:identifier>'
                    f"<dc:title>{t}</dc:title><dc:creator>{a}</dc:creator><dc:language>en</dc:language>"
                    '<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta></metadata>'
                    '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                    '<item id="text" href="text.xhtml" media-type="application/xhtml+xml"/></manifest>'
                    '<spine><itemref idref="text"/></spine></package>')
        zf.writestr("OEBPS/nav.xhtml",
                    '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
                    f'<head><title>{t}</title></head><body><nav epub:type="toc"><ol><li><a href="text.xhtml">{t}</a></li></ol></nav></body></html>')
        zf.writestr("OEBPS/text.xhtml",
                    '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
                    f"<head><title>{t}</title></head><body><h1>{t}</h1>{body}</body></html>")


def _source_for(files: list[tuple[str, Path]], to: str) -> tuple[str, Path]:
    by_fmt = {fmt: path for fmt, path in files}
    if to == "kepub":
        if "epub" in by_fmt:
            return "epub", by_fmt["epub"]
        raise ConvertError("Convert to EPUB first")
    for fmt in ("azw3", "mobi", "azw", "fb2", "docx", "rtf", "htmlz", "odt", "lit", "txt", "pdf", "djvu", "cbz"):
        if fmt in by_fmt:
            return fmt, by_fmt[fmt]
    raise ConvertError("No format to convert from")


def _stem(path: Path) -> Path:
    name = path.name
    if name.lower().endswith(".kepub.epub"):
        return path.with_name(name[: -len(".kepub.epub")])
    return path.with_suffix("")


async def convert(files: list[tuple[str, Path]], to: str, title: str, author: str | None) -> Path:
    """Convert; returns the new file's path (next to the source)."""
    if to not in ("epub", "kepub"):
        raise ConvertError("Convert to epub or kepub")
    if to == "kepub" and not any(f == "epub" for f, _ in files):
        # Chain: make the EPUB first, then KEPUB from it.
        epub = await convert(files, "epub", title, author)
        files = [*files, ("epub", epub)]
    fmt, src = _source_for(files, to)
    if not src.is_file():
        raise ConvertError(f"{src.name} is missing on disk")
    dest = _stem(src).with_name(_stem(src).name + (".kepub.epub" if to == "kepub" else ".epub"))
    if dest.exists():
        return dest
    tmp = dest.with_name(f".{dest.name}.part")
    try:
        if to == "kepub":
            tool = kepubify_bin()
            if not tool:
                raise ConvertError("kepubify isn't installed in this image")
            out_dir = dest.parent / f".kepubify-{uuid.uuid4().hex[:8]}"
            out_dir.mkdir()
            try:
                await _run(tool, "-o", str(out_dir), str(src))
                made = next(out_dir.glob("*.kepub.epub"), None)
                if made is None:
                    raise ConvertError("kepubify produced no file")
                made.replace(tmp)
            finally:
                shutil.rmtree(out_dir, ignore_errors=True)
        elif fmt == "txt" and not calibre_bin():
            await asyncio.to_thread(txt_to_epub, src, tmp, title, author)
        else:
            tool = calibre_bin()
            if not tool:
                raise ConvertError(
                    "Converting to EPUB needs Calibre. Use the ghcr.io/slinky34/trove:latest-calibre "
                    "image (or build with WITH_CALIBRE=true)."
                )
            calibre_tmp = tmp.with_name(tmp.name[: -len(".part")] + ".tmp.epub")
            await _run(tool, str(src), str(calibre_tmp))
            calibre_tmp.replace(tmp)
        tmp.replace(dest)
    except PermissionError as exc:
        raise ConvertError(f"Can't write to {dest.parent}. Mount the library read-write.") from exc
    finally:
        tmp.unlink(missing_ok=True)
    return dest
