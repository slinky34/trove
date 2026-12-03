"""Amazon book metadata (like Calibre's Amazon source and Grimmory/BookOrbit).

Off until enabled in Settings → Account & metadata. Reads Amazon's book search
and product pages for descriptions, high-resolution covers, ISBNs, publisher,
page counts and series. Indie and Kindle-only books are often only on Amazon.

Lookups are few and polite (one search, then one product page for the record
the user or enricher picks). If Amazon answers with a CAPTCHA / robot check,
the provider reports itself unavailable for now; Trove doesn't try to get
around it.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import html
import json
import re
from typing import Any
from urllib.parse import quote_plus

import httpx

from trove.metadata.base import MetadataMatch, ProviderUnavailable, score_match

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15"
TIMEOUT = httpx.Timeout(20.0)
DOMAINS = {"com", "co.uk", "ca", "com.au", "de", "fr", "es", "it", "in", "co.jp", "nl"}
TAG_RE = re.compile(r"<[^>]+>")

RESULT_RE = re.compile(
    r'<div[^>]+data-asin="([A-Z0-9]{10})"[^>]+data-component-type="s-search-result"(.*?)(?=<div[^>]+data-component-type="s-search-result"|$)',
    re.S,
)
RESULT_RE_ALT = re.compile(
    r'<div[^>]+data-component-type="s-search-result"[^>]+data-asin="([A-Z0-9]{10})"(.*?)(?=<div[^>]+data-component-type="s-search-result"|$)',
    re.S,
)


def _text(fragment: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", fragment or ""))).strip()


def _big_image(url: str | None) -> str | None:
    """Amazon image URLs carry a size directive (._SY300_.); drop it for the original."""
    if not url:
        return None
    return re.sub(r"\._[A-Z0-9_,]+_\.(jpg|jpeg|png)$", r".\1", url)


def _date(text: str) -> dt.datetime | None:
    text = text.strip().strip("()")
    for fmt in ("%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%d %b. %Y", "%d %b %Y", "%Y"):
        try:
            return dt.datetime.strptime(text, fmt).replace(tzinfo=dt.UTC)
        except ValueError:
            continue
    m = re.search(r"(\d{4})", text)
    return dt.datetime(int(m.group(1)), 1, 1, tzinfo=dt.UTC) if m else None


def _is_robot_check(page: str) -> bool:
    low = page[:20000].lower()
    return "validatecaptcha" in low or "enter the characters you see" in low or "robot check" in low


# Format links under a search result ("Kindle", "Paperback", "Audible Audiobook").
FORMAT_LINK_RE = re.compile(
    r'<a[^>]+href="[^"]*/dp/([A-Z0-9]{10})[^"]*"[^>]*>\s*(?:<span[^>]*>\s*)*'
    r'(Kindle(?: Edition)?|Paperback|Hardcover|Mass Market Paperback|Audible Audiobook|Audiobook|Audio CD|MP3 CD)\s*<',
    re.S,
)
PRINT_ORDER = ("Kindle", "Kindle Edition", "Paperback", "Hardcover", "Mass Market Paperback")
AUDIO_FORMATS = ("Audible Audiobook", "Audiobook", "Audio CD", "MP3 CD")


def _print_asin(block: str) -> tuple[str | None, bool]:
    """(the Kindle/print edition's ASIN in this result, whether it offers only audio)."""
    formats = {fmt: asin for asin, fmt in FORMAT_LINK_RE.findall(block)}
    for fmt in PRINT_ORDER:
        if fmt in formats:
            return formats[fmt], False
    only_audio = bool(formats) and all(f in AUDIO_FORMATS for f in formats)
    return None, only_audio


def is_audible_page(page: str) -> bool:
    head = page[:400000]
    return ('id="audibleProductDetails"' in head or "Listening Length" in head
            or 'id="audibleproductdetails_feature_div"' in head.lower())


def print_edition_on_page(page: str) -> str | None:
    """On an audiobook's page, the ASIN of its Kindle or print edition (the format swatches)."""
    region = page
    m = re.search(r'id="tmmSwatches"(.{0,60000})', page, re.S)
    if m:
        region = m.group(1)
    found = {fmt: asin for asin, fmt in FORMAT_LINK_RE.findall(region)}
    for fmt in PRINT_ORDER:
        if fmt in found:
            return found[fmt]
    m = re.search(r'/dp/([A-Z0-9]{10})[^"]*"[^>]*>.{0,600}?(?:Kindle|Paperback|Hardcover)', region, re.S)
    return m.group(1) if m else None


def parse_search(page: str, domain: str, query_title: str, author: str | None,
                 want_print: bool = False) -> list[MetadataMatch]:
    """Search results. With want_print (books), each result points at its Kindle or
    print edition, and audiobook-only results go last: an Audible page fills a
    book with narrators, "Audible Studios" and listening times."""
    out = []
    audio_only: list[MetadataMatch] = []
    seen: set[str] = set()
    blocks = RESULT_RE.findall(page) or RESULT_RE_ALT.findall(page)
    for asin, block in blocks:
        if asin in seen:
            continue
        seen.add(asin)
        only_audio = False
        if want_print:
            printed, only_audio = _print_asin(block)
            if printed:
                asin = printed
        title_m = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S)
        title = _text(title_m.group(1)) if title_m else ""
        if not title:
            continue
        img = re.search(r'<img[^>]+class="s-image"[^>]+src="([^"]+)"', block) or re.search(
            r'<img[^>]+src="([^"]+)"[^>]+class="s-image"', block)
        authors: list[str] = []
        by = re.search(r">\s*by\s*</span>(.*?)</div>", block, re.S)
        if by:
            authors = [a for a in (_text(x) for x in re.findall(r"<(?:a|span)[^>]*>(.*?)</(?:a|span)>", by.group(1), re.S))
                       if a and a not in (",", "and", "|") and not re.match(r"^\d", a) and len(a) < 80][:3]
        author_hit = bool(author and any(author.lower() in a.lower() or a.lower() in author.lower() for a in authors))
        match = MetadataMatch(
            provider="amazon",
            remote_id=asin,
            title=title,
            authors=authors,
            cover_url=_big_image(img.group(1)) if img else None,
            confidence=score_match(query_title, title, author_hit) * (0.6 if only_audio else 1),
            extra={"domain": domain},
        )
        (audio_only if only_audio else out).append(match)
    return out + audio_only


def _detail(page: str, label: str) -> str | None:
    """Value from the product details (new 'rpi' carousel or the old bullets)."""
    key = label.lower().replace(" ", "_").replace("-", "")
    m = re.search(rf'id="rpi-attribute-book_details-{key}".{{0,3000}}?class="rpi-attribute-value"[^>]*>(.*?)</div>', page, re.S)
    if m:
        return _text(m.group(1)) or None
    m = re.search(rf"{re.escape(label)}\s*(?:&rlm;|\u200f)?\s*:?\s*(?:&lrm;|\u200e)?\s*</span>\s*<span[^>]*>(.*?)</span>", page, re.S | re.I)
    return _text(m.group(1)) or None if m else None


def parse_product(page: str, asin: str, domain: str) -> MetadataMatch | None:
    title_m = re.search(r'id="productTitle"[^>]*>(.*?)</span>', page, re.S)
    if not title_m:
        return None
    title = _text(title_m.group(1))
    subtitle_m = re.search(r'id="productSubtitle"[^>]*>(.*?)</span>', page, re.S)

    authors: list[str] = []
    narrators: list[str] = []
    for m in re.finditer(r'<span class="author[^"]*"[^>]*>(.{0,3000}?)</span>\s*</span>', page, re.S):
        block = m.group(1)
        name_m = re.search(r"<a[^>]*>(.*?)</a>", block, re.S)
        role_m = re.search(r'class="contribution"[^>]*>(.*?)</span>', block, re.S)
        name = _text(name_m.group(1)) if name_m else ""
        role = _text(role_m.group(1)).lower() if role_m else "(author)"
        if name and "author" in role and name not in authors:
            authors.append(name)
        elif name and "narrator" in role and name not in narrators:
            narrators.append(name)
    # (Narrators used to be found with one regex over the whole page; on a real
    # product page that took minutes and froze the server.)
    narrators = narrators[:3]

    desc = None
    for pattern in (
        r'id="bookDescription_feature_div".{0,5000}?<noscript>(.{0,20000}?)</noscript>',
        r'data-a-expander-name="book_description_expander".{0,2000}?<div[^>]*>(.{0,20000}?)</div>\s*</div>',
        r'id="bookDescription_feature_div"[^>]*>(.{0,20000}?)</div>\s*</div>',
    ):
        m = re.search(pattern, page, re.S)
        if m:
            text = html.unescape(TAG_RE.sub("\n", m.group(1)))
            desc = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip() or None
            if desc:
                break

    cover = None
    m = re.search(r'data-a-dynamic-image="([^"]+)"', page)
    if m:
        try:
            images = json.loads(html.unescape(m.group(1)))
            cover = max(images.items(), key=lambda kv: (kv[1][0] if isinstance(kv[1], list) else 0))[0]
        except (ValueError, TypeError):
            cover = None
    if not cover:
        m = re.search(r'data-old-hires="([^"]+)"', page) or re.search(r'id="(?:imgBlkFront|landingImage|ebooksImgBlkFront)"[^>]+src="([^"]+)"', page)
        cover = m.group(1) if m else None

    publisher = _detail(page, "Publisher")
    published = None
    date_text = _detail(page, "Publication date")
    if date_text:
        published = _date(date_text)
    elif publisher and "(" in publisher:
        published = _date(publisher[publisher.rfind("(") + 1:].rstrip(")"))
    if publisher:
        publisher = re.sub(r";.*$|\(.*\)$", "", publisher).strip() or None
    isbn13 = None
    raw_isbn = _detail(page, "ISBN-13") or ""
    digits = re.sub(r"[^0-9]", "", raw_isbn)
    if len(digits) == 13:
        isbn13 = digits
    pages = None
    m = re.search(r"(\d[\d,]*)\s*pages", _detail(page, "Print length") or _detail(page, "Paperback") or _detail(page, "Hardcover") or "")
    if m:
        pages = int(m.group(1).replace(",", ""))
    language = (_detail(page, "Language") or "").lower() or None

    series_name, series_index = None, None
    m = re.search(r'id="(?:seriesBulletWidget_feature_div|rpi-attribute-book_details-series)".{0,3000}?(?:Book|Part)\s+([\d.]+)\s+of\s+[\d.]+\s*:?\s*(.*?)</', page, re.S)
    if m:
        series_index = float(m.group(1))
        series_name = _text(m.group(2)) or None

    tags = []
    for m in re.finditer(r'class="a-link-normal a-color-tertiary"[^>]*>(.{0,300}?)</a>', page, re.S):
        t = _text(m.group(1))
        if t and t not in tags and t.lower() not in ("books", "kindle store", "kindle ebooks"):
            tags.append(t)

    rating = None
    m = re.search(r"([0-9.]+) out of 5 stars", page)
    if m:
        try:
            rating = float(m.group(1))
        except ValueError:
            rating = None

    return MetadataMatch(
        provider="amazon",
        remote_id=asin,
        title=title,
        subtitle=_text(subtitle_m.group(1)) if subtitle_m else None,
        description=desc,
        authors=authors,
        narrators=narrators,
        series_name=series_name,
        series_index=series_index,
        publisher=publisher,
        published_at=published,
        language=language,
        isbn13=isbn13,
        page_count=pages,
        tags=tags[:10],
        cover_url=_big_image(cover),
        rating=rating,
        confidence=1.0,
        extra={"domain": domain, "url": f"https://www.amazon.{domain}/dp/{asin}"},
    )


class AmazonClient:
    name = "amazon"

    def __init__(self, domain: str | None = None, audiobook: bool = False) -> None:
        # Books want Kindle/print pages; audiobooks are fine with Audible's.
        self.want_print = not audiobook
        d = (domain or "com").strip().lower().lstrip(".").removeprefix("amazon.").removeprefix("www.amazon.")
        self.domain = d if d in DOMAINS else "com"
        self.base = f"https://www.amazon.{self.domain}"

    async def __aenter__(self):
        self._http = httpx.AsyncClient(
            timeout=TIMEOUT, follow_redirects=True,
            headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9",
                     "Accept": "text/html,application/xhtml+xml"},
        )
        return self

    async def __aexit__(self, *exc) -> None:
        await self._http.aclose()

    async def _page(self, url: str) -> str | None:
        try:
            r = await self._http.get(url)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"amazon: {exc}") from exc
        if r.status_code == 404:
            return None
        if r.status_code in (429, 503) or _is_robot_check(r.text):
            raise ProviderUnavailable("Amazon asked for a robot check; try again later")
        if r.status_code >= 400:
            raise ProviderUnavailable(f"amazon said {r.status_code}")
        return r.text

    async def search(self, title: str, author: str | None = None, limit: int = 8) -> list[MetadataMatch]:
        q = " ".join(x for x in (title, author) if x)
        page = await self._page(f"{self.base}/s?k={quote_plus(q[:200])}&i=stripbooks")
        if not page:
            return []
        # Parsing runs off the event loop: a big page must never stall the server.
        return (await asyncio.to_thread(parse_search, page, self.domain, title, author, self.want_print))[:limit]

    async def get(self, remote_id: str) -> MetadataMatch | None:
        if not re.fullmatch(r"[A-Z0-9]{10}", remote_id or ""):
            return None
        page = await self._page(f"{self.base}/dp/{remote_id}")
        if not page:
            return None
        if self.want_print and is_audible_page(page):
            # A book matched to its audiobook: use the Kindle/print edition instead.
            other = print_edition_on_page(page)
            if other and other != remote_id:
                printed = await self._page(f"{self.base}/dp/{other}")
                if printed and not is_audible_page(printed):
                    return await asyncio.to_thread(parse_product, printed, other, self.domain)
            match = await asyncio.to_thread(parse_product, page, remote_id, self.domain)
            if match:
                # No print edition to be found: keep the book facts, drop the audio ones.
                match.narrators = []
                if match.publisher and re.search(r"audible|audio|podium|tantor|brilliance", match.publisher, re.I):
                    match.publisher = None
            return match
        return await asyncio.to_thread(parse_product, page, remote_id, self.domain)

    async def get_by_isbn(self, isbn13: str) -> MetadataMatch | None:
        hits = await self.search(isbn13)
        return await self.get(hits[0].remote_id) if hits else None


__all__ = ["AmazonClient", "parse_product", "parse_search", "Any"]
