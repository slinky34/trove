"""AudiobookBay as an audiobook release source (Shelfmark style).

Search pages are read with plain HTTP; the chosen release's info hash is turned
into a magnet link and handed to qBittorrent, which then follows the same
pipeline as Prowlarr torrents (poll, copy into the audiobook library, rescan).

Settings: hostname (the operator picks the domain; none ships by default), max
result pages (1-10), exact-phrase search (quotes, retried without on no hits)
and a delay between page requests. If the site answers with a bot challenge
instead of a page, Trove reports it and does not try to get around it.
"""

from __future__ import annotations

import asyncio
import html
import re
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import httpx

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
TIMEOUT = httpx.Timeout(20.0, read=40.0)
TRACKERS = [
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
]

TITLE_RE = re.compile(r'<div class="postTitle">\s*<h2>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', re.S)
COVER_RE = re.compile(r'<img[^>]+src="([^"]+)"', re.S)
INFO_RE = re.compile(r'<div class="postInfo">(.*?)</div>', re.S)
CONTENT_RE = re.compile(r'<div class="postContent">(.*?)</div>', re.S)
HASH_RE = re.compile(r"Info Hash:\s*</td>\s*<td[^>]*>\s*([0-9a-fA-F]{40})", re.S)
TRACKER_RE = re.compile(r"<td>\s*((?:udp|http|https)://[^<\s]+)\s*</td>", re.S)
TAG_RE = re.compile(r"<[^>]+>")


class AbbError(Exception):
    pass


def _clean(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", fragment or ""))).strip()


def base_url(cfg: dict[str, Any]) -> str:
    host = (cfg.get("abb_hostname") or "").strip().rstrip("/")
    if not host:
        raise AbbError("Set the AudiobookBay hostname first (Settings → Sources)")
    if not host.startswith(("http://", "https://")):
        host = "https://" + host
    return host


def _looks_like_challenge(r: httpx.Response) -> bool:
    body = r.text[:4000].lower()
    return r.status_code in (403, 503) and (
        "cf-chl" in body or "challenge" in body or "just a moment" in body or "ddos" in body
    )


def parse_results(page: str, base: str) -> list[dict[str, Any]]:
    out = []
    for block in re.split(r'(?=<div class="post")', page):
        m = TITLE_RE.search(block)
        if not m:
            continue
        href, title = m.group(1), _clean(m.group(2))
        info = _clean(INFO_RE.search(block).group(1)) if INFO_RE.search(block) else ""
        content = _clean(CONTENT_RE.search(block).group(1)) if CONTENT_RE.search(block) else ""
        cover = COVER_RE.search(block)
        lang = re.search(r"Language:\s*([A-Za-z ]+?)(?:\s+Keywords|$|\s{2})", info)
        fmt = re.search(r"Format:\s*([A-Za-z0-9]+)", content)
        bitrate = re.search(r"Bitrate:\s*([0-9?]+\s*\w*)", content)
        size = re.search(r"File Size:\s*([0-9.]+\s*[KMGT]?Bs?)", content)
        posted = re.search(r"Posted:\s*([0-9]{1,2} \w+ [0-9]{4})", content)
        out.append({
            "detail_url": urljoin(base + "/", href),
            "title": title,
            "language": (lang.group(1).strip() if lang else ""),
            "format": (fmt.group(1).lower() if fmt else ""),
            "bitrate": bitrate.group(1).strip() if bitrate else "",
            "size": size.group(1).replace("Bs", "B").strip() if size else "",
            "posted": posted.group(1) if posted else "",
            "cover": urljoin(base + "/", cover.group(1)) if cover else None,
        })
    return out


async def search(cfg: dict[str, Any], q: str) -> list[dict[str, Any]]:
    base = base_url(cfg)
    pages = max(1, min(int(cfg.get("abb_max_pages") or 3), 10))
    delay = max(0.0, min(float(cfg.get("abb_rate_limit") or 1.0), 30.0))
    queries = [f'"{q}"', q] if cfg.get("abb_exact_phrase") else [q]
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True) as client:
        for query in queries:
            found: list[dict[str, Any]] = []
            for page in range(1, pages + 1):
                path = "/" if page == 1 else f"/page/{page}/"
                try:
                    r = await client.get(f"{base}{path}", params={"s": query.lower(), "tt": "1"})
                except httpx.HTTPError as exc:
                    raise AbbError(f"Couldn't reach AudiobookBay: {exc}") from exc
                if _looks_like_challenge(r):
                    raise AbbError("AudiobookBay answered with a bot challenge; try another hostname or use Prowlarr")
                if r.status_code == 404:
                    break
                if r.status_code >= 400:
                    raise AbbError(f"AudiobookBay said {r.status_code}")
                rows = parse_results(r.text, base)
                if not rows:
                    break
                found.extend(rows)
                if page < pages and delay:
                    await asyncio.sleep(delay)
            if found:
                return found
    return []


async def magnet_for(cfg: dict[str, Any], detail_url: str, title: str) -> str:
    base = base_url(cfg)
    if urlparse(detail_url).netloc != urlparse(base).netloc:
        raise AbbError("That release isn't on the configured AudiobookBay host")
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True) as client:
        try:
            r = await client.get(detail_url)
        except httpx.HTTPError as exc:
            raise AbbError(f"Couldn't open the release page: {exc}") from exc
    if _looks_like_challenge(r):
        raise AbbError("AudiobookBay answered with a bot challenge")
    m = HASH_RE.search(r.text)
    if not m:
        raise AbbError("No info hash on the release page")
    trackers = list(dict.fromkeys(TRACKER_RE.findall(r.text) + TRACKERS))[:20]
    tr = "".join(f"&tr={quote(t, safe='')}" for t in trackers)
    return f"magnet:?xt=urn:btih:{m.group(1).lower()}&dn={quote(title[:200])}{tr}"
