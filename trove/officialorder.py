"""A series' official chapter order, read from the publisher's public chapter
list, so side stories, specials and season breaks sit where the publisher put
them. Supported: WEBTOON and Tapas (public lists). Lezhin, Tappytoon, Manta and
Mr.Blue only show their lists to signed-in apps, so they aren't supported yet.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

import httpx

from trove import __version__

UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"
SITES = {"webtoons.com": "WEBTOON", "tapas.io": "Tapas", "lezhin.com": "Lezhin", "tappytoon.com": "Tappytoon",
         "manta.net": "Manta", "mrblue.com": "Mr.Blue"}
_SIDE = re.compile(r"\b(side[\s\-]?stor(?:y|ies)|side(?=[\s._\-]*\d)|extra|special|bonus|epilogue|prologue|"
                   r"afterword|announcement|notice|hiatus|q\s*&\s*a)\b", re.I)
_NUM = re.compile(r"(?:ep(?:isode)?\.?|ch(?:apter)?\.?|#)\s*(\d+(?:\.\d+)?)", re.I)


class OrderError(Exception):
    pass


@dataclass
class Official:
    position: int
    title: str
    number: float | None  # the main-story number, when it has one
    side: bool


def _main_numbers(out: list[Official]) -> list[Official]:
    """Some lists restart numbering each season ("[Season 2] Ep. 1"). Chapter
    files are usually numbered straight through, so when the titles' numbers
    don't keep rising, count the main-story episodes instead."""
    mains = [o for o in out if not o.side]
    nums = [o.number for o in mains]
    if all(n is not None for n in nums) and all(b > a for a, b in zip(nums, nums[1:], strict=False)):
        return out
    start = next((n for n in nums if n is not None), 1.0)
    for i, o in enumerate(mains):
        o.number = float(start + i)
    return out


def site_of(url: str) -> str | None:
    host = re.sub(r"^https?://", "", url.strip().lower()).split("/", 1)[0]
    return next((name for dom, name in SITES.items() if host.endswith(dom)), None)


def _classify(label: str, title: str) -> tuple[float | None, bool]:
    text = f"{label} {title}"
    side = bool(_SIDE.search(text))
    m = _NUM.search(label) or _NUM.search(title)
    return (float(m.group(1)) if m else None), side


async def fetch(url: str) -> list[Official]:
    site = site_of(url)
    if site is None:
        raise OrderError("That isn't a link Trove knows (WEBTOON or Tapas)")
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": UA}, follow_redirects=True) as c:
        if site == "WEBTOON":
            m = re.search(r"title_no=(\d+)", url)
            if not m:
                raise OrderError("Use the series page link (it has title_no= in it)")
            eps: list[dict] = []
            cursor = None
            for _ in range(200):  # 30 a page; a cap for safety
                params = {"pageSize": 30} | ({"cursor": cursor} if cursor else {})
                r = await c.get(f"https://m.webtoons.com/api/v1/webtoon/{m.group(1)}/episodes", params=params)
                if r.status_code != 200:
                    raise OrderError(f"WEBTOON said {r.status_code}")
                result = r.json().get("result") or {}
                page = result.get("episodeList") or []
                eps.extend(page)
                nxt = result.get("nextCursor")
                if not page or not nxt or nxt == cursor or len(page) < 30:
                    break
                cursor = nxt
            out = []
            seen: set = set()
            eps = [e for e in eps if not (e.get("episodeNo") in seen or seen.add(e.get("episodeNo")))]
            for i, e in enumerate(sorted(eps, key=lambda e: e.get("episodeNo") or 0), 1):
                title = html.unescape(e.get("episodeTitle") or "")
                num, side = _classify("", title)
                out.append(Official(i, title, num, side))
            return _main_numbers(out)
        if site == "Tapas":
            page = await c.get(url)
            # The page lists other series too; the app link names this one.
            sid = (re.search(r"tapastic://series/(\d+)", page.text) or re.search(r"/series/(\d+)/", url)
                   or re.search(r'series-id="(\d+)', page.text))
            if not sid:
                raise OrderError("Couldn't find that series on Tapas")
            series_id = sid.group(1)
            out, n = [], 0
            for page_no in range(1, 200):
                r = await c.get(f"https://tapas.io/series/{series_id}/episodes",
                                params={"page": page_no, "sort": "OLDEST", "max_limit": 20},
                                headers={"X-Requested-With": "XMLHttpRequest"})
                if r.status_code != 200:
                    raise OrderError(f"Tapas said {r.status_code}")
                data = r.json().get("data") or {}
                body = data.get("body") or ""
                for m in re.finditer(r'class="info__label">([^<]*)</a>\s*<a class="info__title">([^<]*)</a>', body):
                    n += 1
                    label, title = html.unescape(m.group(1).strip()), html.unescape(m.group(2).strip())
                    num, side = _classify(label, title)
                    out.append(Official(n, title or label, num, side))
                if not (data.get("pagination") or {}).get("has_next"):
                    break
            return _main_numbers(out)
    raise OrderError(f"{site} only shows its chapter list to signed-in apps, so Trove can't read it yet. "
                     "Use Edit chapters to set the order by hand.")


def match(official: list[Official], local: list[dict]) -> dict[int, Official]:
    """Local entries ({id, kind, number, side, title}) → their official entry.
    Main chapters match by number; side stories by their own running count."""
    mains = {o.number: o for o in official if o.number is not None and not o.side}
    sides = [o for o in official if o.side]
    out: dict[int, Official] = {}
    side_local = sorted((e for e in local if e.get("side") or e["kind"] == "special"),
                        key=lambda e: (e["number"] if e["number"] is not None else 1e9, e["title"]))
    for e in local:
        if e in side_local:
            continue
        if e["number"] is not None and e["number"] in mains:
            out[e["id"]] = mains[e["number"]]
    # Side stories: by their own number when the publisher numbers them, else in turn.
    by_num = {o.number: o for o in sides if o.number is not None}
    remaining = list(sides)
    for e in side_local:
        hit = by_num.get(e["number"]) if e["number"] is not None else None
        if hit is None and remaining:
            hit = remaining[0]
        if hit is not None:
            out[e["id"]] = hit
            if hit in remaining:
                remaining.remove(hit)
    return out
