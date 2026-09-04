"""EPUB 2/3 parser.

Implemented directly against the container + OPF spec rather than via a helper
library: EPUBs in the wild are frequently malformed, and reading the zip ourselves
lets us fall back gracefully instead of failing the whole file. XML is parsed with
defusedxml because library files are untrusted input.
"""

from __future__ import annotations

import datetime as dt
import posixpath
import re
import zipfile
from pathlib import Path

from defusedxml import ElementTree as DefusedET

from trove.scanner.parsers.base import Credit, ParsedMedia, ParseError, sort_title_for

CONTAINER_PATH = "META-INF/container.xml"
NS = {
    "cnt": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg"}
_ISBN_RE = re.compile(r"(?:97[89])?\d{9}[\dXx]")
_TAG_RE = re.compile(r"<[^>]+>")


class EpubParser:
    extensions = (".epub", ".kepub", ".kepub.epub")

    def parse(self, path: Path) -> ParsedMedia:
        try:
            with zipfile.ZipFile(path) as zf:
                opf_path = self._find_opf(zf)
                opf_root = self._read_xml(zf, opf_path)
                media = self._read_metadata(opf_root)
                media.page_count = self._spine_length(opf_root)
                cover = self._extract_cover(zf, opf_root, opf_path)
                if cover:
                    media.cover_bytes, media.cover_ext = cover
        except zipfile.BadZipFile as exc:
            raise ParseError(f"{path.name}: not a valid zip/EPUB container") from exc
        except ParseError:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad file must not kill a scan
            raise ParseError(f"{path.name}: {exc}") from exc

        if not media.title:
            media.title = path.stem
        media.sort_title = media.sort_title or sort_title_for(media.title)
        return media

    # -- container / OPF location -----------------------------------------

    def _find_opf(self, zf: zipfile.ZipFile) -> str:
        try:
            root = self._read_xml(zf, CONTAINER_PATH)
        except KeyError as exc:
            raise ParseError("missing META-INF/container.xml") from exc
        rootfile = root.find("cnt:rootfiles/cnt:rootfile", NS)
        if rootfile is None or not rootfile.get("full-path"):
            raise ParseError("container.xml declares no rootfile")
        return rootfile.get("full-path")

    def _read_xml(self, zf: zipfile.ZipFile, name: str):
        return DefusedET.fromstring(zf.read(name))

    # -- metadata ----------------------------------------------------------

    def _read_metadata(self, root) -> ParsedMedia:
        meta = root.find("opf:metadata", NS)
        if meta is None:
            raise ParseError("OPF has no <metadata>")

        def text(tag: str) -> str | None:
            el = meta.find(f"dc:{tag}", NS)
            if el is None or el.text is None:
                return None
            value = el.text.strip()
            return value or None

        media = ParsedMedia(title=text("title") or "")
        media.description = self._strip_html(text("description"))
        media.language = text("language")
        media.publisher = text("publisher")
        media.published_at = self._parse_date(text("date"))

        for creator in meta.findall("dc:creator", NS):
            name = (creator.text or "").strip()
            if not name:
                continue
            # EPUB2 puts the role in opf:role, EPUB3 in a linked <meta refines>.
            role = creator.get(f"{{{NS['opf']}}}role") or "aut"
            media.credits.append(Credit(name=name, role=_ROLE_MAP.get(role, "author")))
            file_as = creator.get(f"{{{NS['opf']}}}file-as")
            if file_as and not media.sort_title:
                pass  # file-as describes the author, not the title; ignored on purpose

        for contributor in meta.findall("dc:contributor", NS):
            name = (contributor.text or "").strip()
            role = contributor.get(f"{{{NS['opf']}}}role") or ""
            if name and role in _ROLE_MAP:
                media.credits.append(Credit(name=name, role=_ROLE_MAP[role]))

        for subject in meta.findall("dc:subject", NS):
            if subject.text and subject.text.strip():
                media.tags.append(subject.text.strip())

        self._read_identifiers(meta, media)
        self._read_opf_meta(meta, media)
        return media

    def _read_identifiers(self, meta, media: ParsedMedia) -> None:
        for ident in meta.findall("dc:identifier", NS):
            raw = (ident.text or "").strip()
            if not raw:
                continue
            scheme = (ident.get(f"{{{NS['opf']}}}scheme") or "").lower()
            lowered = raw.lower()
            if lowered.startswith("urn:isbn:"):
                scheme, raw = "isbn", raw[9:]
            elif lowered.startswith("urn:uuid:"):
                scheme, raw = "uuid", raw[9:]
            if scheme == "isbn" or (not scheme and _looks_like_isbn(raw)):
                digits = re.sub(r"[^0-9Xx]", "", raw)
                if len(digits) == 13:
                    media.isbn13 = digits
                elif len(digits) == 10:
                    media.identifiers["isbn10"] = digits
            elif scheme:
                media.identifiers[scheme] = raw

    def _read_opf_meta(self, meta, media: ParsedMedia) -> None:
        """Series lives in vendor extensions: Calibre's meta@name, or EPUB3 refines."""
        for el in meta.findall("opf:meta", NS):
            name = (el.get("name") or "").lower()
            content = el.get("content")
            prop = (el.get("property") or "").lower()
            value = (el.text or "").strip() if el.text else None

            if name == "calibre:series" and content:
                media.series_name = content.strip()
            elif name == "calibre:series_index" and content:
                media.series_index = _to_float(content)
            elif name == "calibre:title_sort" and content:
                media.sort_title = content.strip()
            elif prop == "belongs-to-collection" and value:
                media.series_name = value
            elif prop == "group-position" and value:
                media.series_index = _to_float(value)

    def _spine_length(self, root) -> int | None:
        spine = root.find("opf:spine", NS)
        if spine is None:
            return None
        count = len(spine.findall("opf:itemref", NS))
        # Spine length is chapters, not pages. It is still the only page-like number
        # an EPUB offers, and it gives the reader something to show before first open.
        return count or None

    # -- cover -------------------------------------------------------------

    def _extract_cover(self, zf, root, opf_path: str) -> tuple[bytes, str] | None:
        manifest = root.find("opf:manifest", NS)
        if manifest is None:
            return None
        items = manifest.findall("opf:item", NS)
        by_id = {i.get("id"): i for i in items if i.get("id")}

        candidate = None
        # 1. EPUB3: properties="cover-image"
        for item in items:
            if "cover-image" in (item.get("properties") or ""):
                candidate = item
                break
        # 2. EPUB2: <meta name="cover" content="manifest-id">
        if candidate is None:
            meta = root.find("opf:metadata", NS)
            if meta is not None:
                for el in meta.findall("opf:meta", NS):
                    if (el.get("name") or "").lower() == "cover":
                        candidate = by_id.get(el.get("content"))
                        if candidate is not None:
                            break
        # 3. Fall back to any image whose href looks like a cover.
        if candidate is None:
            for item in items:
                href = (item.get("href") or "").lower()
                if "cover" in href and Path(href).suffix in IMAGE_EXTS:
                    candidate = item
                    break
        if candidate is None or not candidate.get("href"):
            return None

        base = posixpath.dirname(opf_path)
        target = posixpath.normpath(posixpath.join(base, candidate.get("href")))
        try:
            data = zf.read(target)
        except KeyError:
            return None
        ext = Path(target).suffix.lower() or ".jpg"
        return data, ext if ext in IMAGE_EXTS else ".jpg"

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _strip_html(value: str | None) -> str | None:
        if not value:
            return None
        return _TAG_RE.sub("", value).strip() or None

    @staticmethod
    def _parse_date(value: str | None) -> dt.datetime | None:
        if not value:
            return None
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d", "%Y-%m", "%Y"):
            try:
                parsed = dt.datetime.strptime(value.strip(), fmt)
            except ValueError:
                continue
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.UTC)
            return parsed
        return None


_ROLE_MAP = {
    "aut": "author",
    "nrt": "narrator",
    "trl": "translator",
    "ill": "illustrator",
    "art": "artist",
    "edt": "editor",
}


def _to_float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _looks_like_isbn(value: str) -> bool:
    digits = re.sub(r"[^0-9Xx]", "", value)
    return len(digits) in (10, 13) and bool(_ISBN_RE.fullmatch(digits))
