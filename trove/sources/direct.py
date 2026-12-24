"""Direct ebook downloads: Library Genesis search, with Anna's Archive fast
downloads for members.

Mirrors are configured by the operator (Settings → Sources), as in Shelfmark,
which ships none. Notes from Shelfmark's implementation:

* Libgen (libgen.li style): search `index.php?req=`, results in
  `table#tablelibgen`; `ads.php?md5=` (with a same-origin Referer) carries the
  keyed `get.php?md5=&key=` link to the file.
* Anna's Archive: search and /md5 pages sit behind a DDoS-Guard challenge,
  which Trove does not try to get around. Members can still download any MD5
  through the fast_download JSON API with their key; Libgen MD5s are AA MD5s.
"""

from __future__ import annotations

import contextlib
import html
import logging
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from trove import activity

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = httpx.Timeout(30.0, read=180.0)
MD5_RE = re.compile(r"md5=([0-9a-fA-F]{32})")
GET_RE = re.compile(
    r"""href=["']([^"']*get\.php\?md5=[^"']+&(?:amp;)?key=[^"']+)["']""", re.IGNORECASE
)
ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)


LANG_NAMES = {
    "en": "english",
    "de": "german",
    "fr": "french",
    "es": "spanish",
    "it": "italian",
    "pt": "portuguese",
    "ru": "russian",
    "nl": "dutch",
    "pl": "polish",
    "ja": "japanese",
    "zh": "chinese",
    "ko": "korean",
    "sv": "swedish",
    "tr": "turkish",
    "ar": "arabic",
}


class DirectError(Exception):
    pass


def _mirrors(cfg: dict[str, Any]) -> list[str]:
    return [
        m.strip().rstrip("/") for m in (cfg.get("libgen_mirrors") or "").split(",") if m.strip()
    ]


def _text(cell: str) -> str:
    # Libgen nests edition/series info in <font>/<i>; the first line is the title.
    # A real parser, since its tooltips have tags of their own inside an attribute.
    lines = _Lines()
    lines.feed(cell)
    lines.close()
    for line in "".join(lines.out).split("\n"):
        if text := " ".join(line.split()):
            return text
    return ""


class _Lines(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.out: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        self.out.append("\n" if tag == "br" else " ")

    def handle_endtag(self, tag: str) -> None:
        self.out.append(" ")

    def handle_data(self, data: str) -> None:
        self.out.append(re.sub(r"\s+", " ", data))


def _client(referer: str | None = None) -> httpx.AsyncClient:
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    return httpx.AsyncClient(timeout=TIMEOUT, headers=headers, follow_redirects=True)


def parse_libgen(page: str) -> list[dict[str, Any]]:
    table = re.search(r'<table[^>]*id=["\']tablelibgen["\'][^>]*>(.*?)</table>', page, re.S | re.I)
    if not table:
        raise DirectError("Unexpected Libgen page (no results table)")
    rows = []
    for raw in ROW_RE.findall(table.group(1))[1:]:
        cells = CELL_RE.findall(raw)
        if len(cells) < 5:
            continue
        md5 = MD5_RE.search(cells[-1])
        if not md5:
            continue
        nine = len(cells) >= 9
        rows.append(
            {
                "md5": md5.group(1).lower(),
                "title": _text(cells[0]),
                "author": _text(cells[1]) if nine else "",
                "year": _text(cells[3]) if nine else "",
                "language": _text(cells[4]) if nine else "",
                "size": _text(cells[-3]),
                "format": _text(cells[-2]).lower(),
            }
        )
    return rows


async def libgen_search(
    cfg: dict[str, Any], q: str, formats: list[str], languages: list[str]
) -> list[dict]:
    mirrors = _mirrors(cfg)
    if not mirrors:
        raise DirectError("No Libgen mirror is set (Settings → Sources)")
    last: Exception | None = None
    for mirror in mirrors:
        try:
            async with _client() as client:
                r = await client.get(f"{mirror}/index.php", params={"req": q[:200], "res": 50})
            r.raise_for_status()
            rows = parse_libgen(r.text)
            break
        except (httpx.HTTPError, DirectError) as exc:
            last = exc
            continue
    else:
        raise DirectError(f"No Libgen mirror answered: {last}")

    out = []
    for row in rows:
        if formats and row["format"] not in formats:
            continue
        lang = row["language"].lower()
        # Libgen spells languages out ("English"); settings use ISO codes.
        wanted = {LANG_NAMES.get(code, code) for code in languages}
        if wanted and lang and not any(w in lang for w in wanted):
            continue
        out.append(
            {
                "id": f"md5:{row['md5']}",
                "title": row["title"],
                "creator": row["author"],
                "year": row["year"] or None,
                "cover": None,
                "subtitle": " · ".join(
                    x for x in (row["format"], row["size"], row["language"], "Libgen") if x
                ),
                "payload": {
                    "source": "libgen",
                    "md5": row["md5"],
                    "format": row["format"],
                    "author": row["author"],
                    "title": row["title"],
                    "language": row["language"],
                },
            }
        )
    return out


async def _annas_url(cfg: dict[str, Any], md5: str) -> str | None:
    base = (cfg.get("annas_base_url") or "").rstrip("/")
    key = cfg.get("annas_key")
    if not base or not key:
        return None
    async with _client() as client:
        r = await client.get(f"{base}/dyn/api/fast_download.json", params={"md5": md5, "key": key})
    try:
        data = r.json()
    except ValueError:
        raise DirectError(f"Anna's Archive answered {r.status_code} without JSON") from None
    if not data.get("download_url"):
        raise DirectError(f"Anna's Archive: {data.get('error') or r.status_code}")
    return urljoin(base + "/", data["download_url"])


async def _libgen_url(cfg: dict[str, Any], md5: str) -> str:
    last: Exception | None = None
    for mirror in _mirrors(cfg):
        host = urlparse(mirror)
        referer = f"{host.scheme}://{host.netloc}/"
        try:
            async with _client(referer) as client:
                r = await client.get(f"{mirror}/ads.php", params={"md5": md5})
            r.raise_for_status()
            match = GET_RE.search(r.text)
            if not match:
                raise DirectError("no download link on the page")
            link = html.unescape(match.group(1))
            return link if link.startswith("http") else f"{mirror}/{link.lstrip('/')}"
        except (httpx.HTTPError, DirectError) as exc:
            last = exc
    raise DirectError(f"Couldn't get a Libgen download link: {last}")


def _safe(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name or "").strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:150] or "Unknown"


async def download(
    cfg: dict[str, Any], payload: dict[str, Any], library_root: Path, author: str | None, title: str,
    entry: dict[str, Any] | None = None,
) -> Path:
    """`entry` is how it's stopped halfway (trove.activity.check). It's marked "saved" once the
    book is in place, after which stopping is too late."""
    md5 = payload.get("md5")
    if not md5 or not re.fullmatch(r"[0-9a-f]{32}", md5):
        raise DirectError("This result has no file id")
    fmt = re.sub(r"[^a-z0-9]", "", (payload.get("format") or "epub").lower())[:8] or "epub"
    from trove.sources.books import source_on, source_order

    url = None
    errors = []
    resolvers = {"annas_fast": _annas_url, "libgen": _libgen_url}
    for sid in source_order(cfg):
        if url is not None:
            break
        if sid not in resolvers or not source_on(cfg, sid):
            continue
        try:
            url = await resolvers[sid](cfg, md5)
        except (httpx.HTTPError, DirectError) as exc:
            errors.append(f"{sid}: {exc}")
    if url is None:
        raise DirectError("; ".join(errors) or "No source could provide this file")

    activity.check(entry)
    folder = library_root / _safe(author or payload.get("author") or "Unknown Author")
    target = folder / f"{_safe(title)}.{fmt}"
    if target.exists():
        return target
    tmp = target.with_suffix(target.suffix + ".part")
    new_folder = not folder.exists()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        origin = urlparse(url)
        async with _client(f"{origin.scheme}://{origin.netloc}/") as client:
            async with client.stream("GET", url) as r:
                r.raise_for_status()
                ctype = r.headers.get("content-type", "")
                if "text/html" in ctype:
                    raise DirectError(
                        "The mirror returned a web page instead of the book (it may be "
                        "rate-limiting or need a challenge); try again later or another mirror"
                    )
                with tmp.open("wb") as fh:
                    async for chunk in r.aiter_bytes():
                        activity.check(entry)
                        fh.write(chunk)
        activity.check(entry)
        tmp.replace(target)
        if entry is not None:
            entry["saved"] = True
    except PermissionError as exc:
        raise DirectError(f"Can't write to {folder}. Mount the ebook library read-write.") from exc
    except httpx.HTTPError as exc:
        raise DirectError(f"Download failed: {exc}") from exc
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
            if new_folder and not target.exists():
                folder.rmdir()
    return target


__all__ = ["DirectError", "download", "libgen_search", "parse_libgen"]
