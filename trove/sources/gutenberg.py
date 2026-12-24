"""Project Gutenberg: free ebooks, out of copyright in the USA. No account or key.

Its website turns automated visitors away, but its OPDS catalogue is there for apps, on these
terms (gutenberg.org/policy/terms_of_use): say who you are with a contact address, and ask for no
more than a person browsing would. So a search is one request, and a download is two.
"""

from __future__ import annotations

import contextlib
import re
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from trove import __version__, activity
from trove.sources.direct import _safe

SITE = "https://www.gutenberg.org"
UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"
TIMEOUT = httpx.Timeout(20.0, read=120.0)
ATOM = "{http://www.w3.org/2005/Atom}"
BOOK = re.compile(r"/ebooks/(\d+)\.opds$")
MOST = 100 << 20


class GutenbergError(Exception):
    pass


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True)


async def _feed(client: httpx.AsyncClient, path: str, **params: str) -> ET.Element:
    try:
        r = await client.get(SITE + path, params=params or None)
        r.raise_for_status()
        # The feed has no DTD; anything with one isn't it.
        if b"<!DOCTYPE" in r.content[:2000] or b"<!ENTITY" in r.content:
            raise GutenbergError("Project Gutenberg sent a web page instead of its catalogue")
        return ET.fromstring(r.content)
    except httpx.HTTPError as exc:
        raise GutenbergError(f"Couldn't reach Project Gutenberg: {exc}") from exc
    except ET.ParseError as exc:
        raise GutenbergError("Project Gutenberg's catalogue couldn't be read") from exc


async def search(q: str, languages: list[str]) -> list[dict[str, Any]]:
    # Its search takes one language at a time, and the results don't say which they are in.
    if len(languages) == 1 and re.fullmatch(r"[a-z]{2,3}", languages[0]):
        q = f"{q} l.{languages[0]}"
    async with _client() as client:
        feed = await _feed(client, "/ebooks/search.opds/", query=q[:200])
    out = []
    for e in feed.iter(f"{ATOM}entry"):
        # Authors, subjects and "next page" are entries too.
        found = BOOK.search(e.findtext(f"{ATOM}id") or "")
        title = " ".join((e.findtext(f"{ATOM}title") or "").split())
        if not found or not title:
            continue
        number, author = found.group(1), " ".join((e.findtext(f"{ATOM}content") or "").split())
        if re.fullmatch(r"[\d,]+ downloads?", author):  # What it says when there is no author.
            author = ""
        out.append({
            "id": f"gutenberg:{number}", "title": title, "creator": author, "year": None,
            "cover": f"{SITE}/cache/epub/{number}/pg{number}.cover.medium.jpg",
            "subtitle": "Project Gutenberg · epub · free",
            "payload": {"source": "gutenberg", "number": int(number), "format": "epub", "title": title, "author": author},
        })
    return out


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", plain.replace("'", ""))


def is_book(result: dict[str, Any], title: str, author: str | None) -> bool:
    """Whether a result is the book asked for: every search here finds something, often another book."""
    def main(t: str) -> list[str]:
        words = _words(re.split(r"[:;(]", t or "", maxsplit=1)[0])
        return words[1:] if words[:1] in (["the"], ["a"], ["an"]) else words
    if not main(title) or main(title) != main(result["title"]):
        return False
    return bool(author) and bool({w for w in _words(author) if len(w) > 2} & set(_words(result["creator"])))


async def download(payload: dict[str, Any], library_root: Path, author: str | None, title: str,
                   entry: dict[str, Any] | None = None) -> Path:
    """`entry`: as in direct.download."""
    try:
        number = int(payload.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        raise GutenbergError("This result has no book number")
    folder = library_root / _safe(author or str(payload.get("author") or "") or "Unknown Author")
    target = folder / f"{_safe(title)}.epub"
    if target.exists():
        return target
    async with _client() as client:
        feed = await _feed(client, f"/ebooks/{number}.opds")
        links = [link.get("href") or "" for link in feed.iter(f"{ATOM}link")
                 if link.get("type") == "application/epub+zip" and "acquisition" in (link.get("rel") or "")]
        links = [u for u in links if urlparse(u).scheme == "https" and urlparse(u).hostname == "www.gutenberg.org"]
        if not links:
            raise GutenbergError("Project Gutenberg has no EPUB of this one")
        # The newer kind with pictures first, the kind for old readers last.
        best = min(links, key=lambda u: (".noimages" in u, ".epub3" not in u))
        part = target.with_suffix(".epub.part")
        new_folder = not folder.exists()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            async with client.stream("GET", best) as r:
                r.raise_for_status()
                size = 0
                with part.open("wb") as fh:
                    async for chunk in r.aiter_bytes():
                        activity.check(entry)
                        size += len(chunk)
                        if size > MOST:
                            raise GutenbergError("That file is too large")
                        fh.write(chunk)
            with part.open("rb") as fh:
                if fh.read(2) != b"PK":
                    raise GutenbergError("Project Gutenberg sent a web page instead of the book; try again later")
            activity.check(entry)
            part.replace(target)
            if entry is not None:
                entry["saved"] = True
        except PermissionError as exc:
            raise GutenbergError(f"Can't write to {folder}. Mount the ebook library read-write.") from exc
        except httpx.HTTPError as exc:
            raise GutenbergError(f"Download failed: {exc}") from exc
        finally:
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
                if new_folder and not target.exists():
                    folder.rmdir()
    return target
