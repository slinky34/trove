"""Other ebook formats: MOBI / AZW3 / AZW (Kindle), FB2, and plain documents.

* MOBI/AZW3: title, author, publisher, description, ISBN, language and the
  embedded cover from the EXTH header (no external tools).
* FB2: title, authors, annotation, series and the embedded cover.
* TXT / RTF / DOCX / DJVU: the file name (provider lookup fills the rest).
"""

from __future__ import annotations

import base64
import re
import struct
from pathlib import Path

from defusedxml import ElementTree as ET

from trove.scanner.parsers.base import Credit, ParsedMedia, ParseError, sort_title_for


def _name_from_file(path: Path) -> tuple[str, str | None]:
    """'Author - Title' file names are common; otherwise the whole stem is the title."""
    m = re.match(r"^(?P<a>[^-–]{3,60}?)\s+[-–]\s+(?P<t>.+)$", path.stem)
    if m:
        return m.group("t").strip(), m.group("a").strip()
    return path.stem, None


def parse_mobi(data: bytes) -> dict:
    if len(data) < 78 or data[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
        raise ValueError("not a MOBI/AZW file")
    count = struct.unpack(">H", data[76:78])[0]
    offsets = [struct.unpack(">I", data[78 + i * 8: 82 + i * 8])[0] for i in range(count)]
    rec0 = offsets[0]
    out: dict = {}
    if data[rec0 + 16: rec0 + 20] != b"MOBI":
        return out
    header_len = struct.unpack(">I", data[rec0 + 20: rec0 + 24])[0]
    name_off, name_len = struct.unpack(">II", data[rec0 + 84: rec0 + 92])
    if name_len:
        out["title"] = data[rec0 + name_off: rec0 + name_off + name_len].decode("utf-8", "replace")
    first_image = struct.unpack(">I", data[rec0 + 108: rec0 + 112])[0]
    exth_flags = struct.unpack(">I", data[rec0 + 128: rec0 + 132])[0]
    if exth_flags & 0x40:
        pos = rec0 + 16 + header_len
        if data[pos: pos + 4] == b"EXTH":
            n = struct.unpack(">I", data[pos + 8: pos + 12])[0]
            p = pos + 12
            authors = []
            for _ in range(min(n, 500)):
                kind, length = struct.unpack(">II", data[p: p + 8])
                value = data[p + 8: p + length]
                p += length
                if length < 8:
                    break
                text = lambda v=value: v.decode("utf-8", "replace").strip()  # noqa: E731
                if kind == 100:
                    authors.append(text())
                elif kind == 101:
                    out["publisher"] = text()
                elif kind == 103:
                    out["description"] = re.sub(r"<[^>]+>", "\n", text()).strip()
                elif kind == 104:
                    out["isbn"] = re.sub(r"[^0-9X]", "", text())
                elif kind == 106:
                    out["date"] = text()
                elif kind == 503:
                    out["title"] = text()
                elif kind == 524:
                    out["language"] = text()
                elif kind == 201 and len(value) >= 4:
                    out["cover_index"] = struct.unpack(">I", value[:4])[0]
            if authors:
                out["authors"] = authors
    if "cover_index" in out and first_image and first_image != 0xFFFFFFFF:
        idx = first_image + out.pop("cover_index")
        if idx < len(offsets):
            end = offsets[idx + 1] if idx + 1 < len(offsets) else len(data)
            img = data[offsets[idx]: end]
            if img[:3] == b"\xff\xd8\xff" or img[:8] == b"\x89PNG\r\n\x1a\n" or img[:3] == b"GIF":
                out["cover"] = img
    return out


def parse_fb2(data: bytes) -> dict:
    root = ET.fromstring(data)
    ns = {"fb": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {"fb": ""}

    prefix = f"{{{ns['fb']}}}" if ns["fb"] else ""

    def find(el, path):
        return el.find(path.replace("fb:", prefix)) if el is not None else None

    out: dict = {}
    info = find(root, "fb:description/fb:title-info")
    if info is None:
        return out
    title = find(info, "fb:book-title")
    if title is not None and title.text:
        out["title"] = title.text.strip()
    authors = []
    tag = f"{prefix}author"
    for a in info.findall(tag):
        parts = [find(a, f"fb:{p}") for p in ("first-name", "middle-name", "last-name")]
        name = " ".join(p.text.strip() for p in parts if p is not None and p.text)
        if name:
            authors.append(name)
    if authors:
        out["authors"] = authors
    ann = find(info, "fb:annotation")
    if ann is not None:
        out["description"] = "\n\n".join(" ".join(t.strip() for t in p.itertext()) for p in ann).strip() or None
    seq = find(info, "fb:sequence")
    if seq is not None and seq.get("name"):
        out["series"] = seq.get("name")
        try:
            out["series_index"] = float(seq.get("number")) if seq.get("number") else None
        except ValueError:
            pass
    lang = find(info, "fb:lang")
    if lang is not None and lang.text:
        out["language"] = lang.text.strip()
    cover = find(info, "fb:coverpage/fb:image")
    if cover is not None:
        href = next((v for k, v in cover.attrib.items() if k.endswith("href")), "").lstrip("#")
        btag = f"{prefix}binary"
        for b in root.findall(btag):
            if b.get("id") == href and b.text:
                try:
                    out["cover"] = base64.b64decode(b.text)
                except ValueError:
                    pass
    return out


class OtherEbookParser:
    extensions = (".mobi", ".azw3", ".azw", ".fb2", ".txt", ".rtf", ".docx", ".djvu")

    def parse(self, path: Path) -> ParsedMedia:
        suffix = path.suffix.lower()
        meta: dict = {}
        try:
            if suffix in (".mobi", ".azw3", ".azw"):
                meta = parse_mobi(path.read_bytes())
            elif suffix == ".fb2":
                meta = parse_fb2(path.read_bytes())
        except Exception as exc:  # noqa: BLE001 - fall back to the file name
            raise ParseError(f"{path.name}: {exc}") from exc
        file_title, file_author = _name_from_file(path)
        title = (meta.get("title") or "").strip() or file_title
        media = ParsedMedia(title=title)
        media.sort_title = sort_title_for(title)
        authors = meta.get("authors") or ([file_author] if file_author else [])
        media.credits = [Credit(name=a) for a in authors if a]
        media.description = meta.get("description") or None
        media.publisher = meta.get("publisher") or None
        media.language = (meta.get("language") or "")[:16] or None
        isbn = meta.get("isbn") or ""
        if len(isbn) == 13:
            media.isbn13 = isbn
        if meta.get("series"):
            media.series_name = meta["series"]
            media.series_index = meta.get("series_index")
        if meta.get("cover"):
            media.cover_bytes = meta["cover"]
            media.cover_ext = ".png" if meta["cover"][:4] == b"\x89PNG" else ".jpg"
        return media
