"""A series' official chapter order, read from the publisher's public chapter
list, so side stories, specials and season breaks sit where the publisher put
them.

- WEBTOON, Tapas, Manta: the public chapter list.
- Lezhin (lezhinus.com, lezhin.com, lezhin.jp): the series page's own list.
  Adult titles are only shown to a signed-in, age-verified account, so those
  need the owner's Lezhin cookie (Settings → Sources).
- Mr.Blue: the series page's list; adult titles need a Mr.Blue cookie.
- Tappytoon: its series page lists the first 40 chapters; longer series keep
  Trove's own order after that.
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass

import httpx

from trove import __version__

log = logging.getLogger(__name__)
UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"
SITES = {"webtoons.com": "WEBTOON", "tapas.io": "Tapas", "lezhin.com": "Lezhin", "lezhinus.com": "Lezhin",
         "lezhin.jp": "Lezhin", "lezhin.es": "Lezhin", "tappytoon.com": "Tappytoon", "manta.net": "Manta",
         "mrblue.com": "Mr.Blue"}
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0 Safari/537.36")
# Query parameters a series link needs; everything else (utm_*, fbclid, share ids) is dropped.
_KEEP_PARAMS = {"title_no", "seriesId", "series_id"}
_SIDE = re.compile(r"\b(side[\s\-]?stor(?:y|ies)|side(?=[\s._\-]*\d)|extra|special|bonus|bounus|bouns|epilogue|prologue|"
                   r"afterword|announcement|notice|hiatus|q\s*&\s*a)\b", re.I)
_NUM = re.compile(r"(?:ep(?:isode)?\.?|ch(?:apter)?\.?|#)\s*(\d+(?:\.\d+)?)", re.I)


class OrderError(Exception):
    pass


class PartialList(Exception):
    """The site showed only the start of the list (Tappytoon: the first 40)."""

    def __init__(self, official: list, total: int):
        super().__init__(f"{len(official)} of {total}")
        self.official = official
        self.total = total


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


def clean_url(url: str) -> str:
    """A pasted link without the junk: spaces, a stray "#" or fragment, tracking
    parameters, trailing punctuation from a copied sentence."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    u = (url or "").strip().strip("<>\"'").rstrip(".,;)#").strip()
    if u and not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    parts = urlsplit(u)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k in _KEEP_PARAMS])
    path = parts.path.rstrip("/#") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, query, ""))


_COOKIE_NAME = re.compile(r"^[^\s=;,\"]+$")
_NOT_COOKIE = re.compile(r"SECRET-KEY|PRIVATE KEY|^\s*#", re.I)


def clean_cookie(raw: str) -> str:
    """A pasted Cookie header, tidied ("Cookie:" prefix, line breaks dropped).
    Raises ValueError for anything that isn't name=value pairs (a key file, a
    sentence). Values are left as the browser sent them."""
    text = re.sub(r"^\s*cookie\s*:\s*", "", raw or "", flags=re.I)
    if _NOT_COOKIE.search(text):
        raise ValueError("not a cookie header")
    text = text.replace("\r", "").replace("\n", "")
    pairs = [p.strip() for p in text.split(";") if p.strip()]
    if not pairs or not all("=" in p and _COOKIE_NAME.match(p.split("=", 1)[0].strip()) for p in pairs):
        raise ValueError("not a cookie header")
    return "; ".join(pairs)


def site_of(url: str) -> str | None:
    host = re.sub(r"^https?://", "", url.strip().lower()).split("/", 1)[0].split(":", 1)[0]
    return next((name for dom, name in SITES.items() if host == dom or host.endswith("." + dom)), None)


def _classify(label: str, title: str) -> tuple[float | None, bool]:
    text = f"{label} {title}"
    side = bool(_SIDE.search(text))
    m = _NUM.search(label) or _NUM.search(title)
    return (float(m.group(1)) if m else None), side


def _next_data(page: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    if not m:
        return {}
    import json

    try:
        return json.loads(m.group(1))
    except ValueError:
        return {}


def _rsc_text(page: str) -> str:
    """The data a Next.js app-router page streams in (self.__next_f.push)."""
    import json

    out = []
    for chunk in re.findall(r'self\.__next_f\.push\(\[\s*1\s*,\s*"((?:[^"\\]|\\.)*)"\s*\]\)', page, re.S):
        try:
            out.append(json.loads(f'"{chunk}"'))
        except ValueError:
            continue
    return "".join(out)


def _json_after(text: str, key: str):
    import json

    i = text.find(f'"{key}":')
    if i < 0:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text[i + len(key) + 3:])
    except ValueError:
        return None
    return value


def _lezhin_episodes(page: str) -> list[dict]:
    """The longest list of episodes anywhere on the page: in the streamed
    Next.js data, the page itself, or JSON nested inside a string."""
    import json

    rsc = _rsc_text(page)
    texts = [rsc, page, rsc.replace('\\"', '"'), html.unescape(page).replace('\\"', '"')]
    best: list[dict] = []
    for text in texts:
        for key in ("episodes", "episodeList", "allEpisodes"):
            for m in re.finditer(rf'"{key}"\s*:\s*(?=\[)', text):
                try:
                    value, _ = json.JSONDecoder().raw_decode(text[m.end():])
                except ValueError:
                    continue
                if not isinstance(value, list):
                    continue
                eps = [e for e in value if isinstance(e, dict) and e.get("seq") is not None]
                if len(eps) > len(best):
                    best = eps
    return best


def parse_lezhin(page: str) -> list[Official]:
    """Lezhin's series page: episodes with seq (reading order), name ("12", "x3",
    "e1"…) and display.type: g = main story, x = side story / special,
    e = epilogue / creator's note, p = prologue / notice."""
    eps = _lezhin_episodes(page)
    out = []
    for i, e in enumerate(sorted(eps, key=lambda e: e["seq"]), 1):
        disp = e.get("display") or {}
        title = (disp.get("title") or "").strip()
        label = (disp.get("displayName") or "").strip()
        main = disp.get("type") == "g"
        name = str(e.get("name") or "")
        num = float(name) if main and re.fullmatch(r"\d+(?:\.\d+)?", name) else _classify(label, title)[0] if main else None
        out.append(Official(i, title or label or f"Episode {name}", num, not main))
    return _main_numbers(out)


def parse_tappytoon(page: str) -> tuple[list[Official], int | None]:
    """Tappytoon's series page carries its first chapters (and the total)."""
    state = ((_next_data(page).get("props") or {}).get("initialState") or {})
    ents = state.get("entities") or {}
    chapters = list((ents.get("chapters") or {}).values())
    comic = next(iter((ents.get("comics") or {}).values()), {}) or {}
    chapters.sort(key=lambda c: (c.get("order") if c.get("order") is not None else 1e9))
    out = []
    for i, c in enumerate(chapters, 1):
        title = (c.get("title") or "").strip()
        sub = (c.get("subtitle") or "").strip()
        num, side = _classify("", title)
        out.append(Official(i, f"{title}: {sub}" if sub else title, num, side))
    return _main_numbers(out), comic.get("totalChaptersCount")


def parse_manta(page: str) -> list[Official]:
    """Manta's series page: every episode with its running number (ord)."""
    props = (_next_data(page).get("props") or {}).get("pageProps") or {}
    series = props.get("initialSeries") or props.get("series") or {}
    eps = [e for e in (series.get("episodes") or []) if isinstance(e, dict) and e.get("ord") is not None]
    eps.sort(key=lambda e: e["ord"])
    return [Official(i, f"Episode {e['ord']}", float(e["ord"]), False) for i, e in enumerate(eps, 1)]


_MRBLUE_SIDE = re.compile(r"외전|특별|번외|후기|프롤로그|에필로그|공지|휴재|예고|side|extra|special|prologue|epilogue", re.I)


def parse_mrblue(page: str) -> list[Official]:
    """Mr.Blue's series page: <li data-vol=N> … <strong class="vol-title">12화</strong>."""
    out = []
    for m in re.finditer(r'<li[^>]*\bdata-vol="(\d+)"(.*?)</li>', page, re.S):
        body = m.group(2)
        t = re.search(r'class="vol-title">([^<]*)<', body)
        sub = re.search(r'class="vol-sub-title">([^<]*)<', body)
        label = html.unescape((t.group(1) if t else "").strip())
        subtitle = html.unescape((sub.group(1) if sub else "").strip())
        n = re.search(r"(\d+(?:\.\d+)?)\s*(?:화|話)", label) or re.fullmatch(r"(\d+(?:\.\d+)?)", label)
        side = bool(_MRBLUE_SIDE.search(label)) or not n
        title = f"{label} {subtitle}".strip() or f"#{m.group(1)}"
        out.append((int(m.group(1)), Official(0, title, None if side else float(n.group(1)), side)))
    out.sort(key=lambda t: t[0])
    res = []
    for i, (_vol, o) in enumerate(out, 1):
        o.position = i
        res.append(o)
    return _main_numbers(res)


def _signed_out(r: httpx.Response) -> bool:
    final = str(r.url)
    return any(k in final for k in ("/login", "/content-mode", "auth/login")) or any(
        k in str(h.headers.get("location", "")) for h in r.history for k in ("login", "content-mode"))


async def fetch(url: str, cookies: dict[str, str] | None = None) -> list[Official]:
    """The official list for a series link. `cookies` holds a site's signed-in
    cookie by site name ("Lezhin", "Mr.Blue"), for adult titles."""
    url = clean_url(url)
    site = site_of(url)
    if site is None:
        raise OrderError("That isn't a link Trove knows (WEBTOON, Tapas, Lezhin, Tappytoon, Manta or Mr.Blue)")
    cookie = (cookies or {}).get(site) or ""
    if site in ("Lezhin", "Tappytoon", "Manta", "Mr.Blue"):
        headers = {"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"}
        if cookie:
            headers["Cookie"] = cookie
        async with httpx.AsyncClient(timeout=30, headers=headers, follow_redirects=True) as c:
            r = await c.get(url)
            if site in ("Lezhin", "Mr.Blue") and _signed_out(r):
                where = "Lezhin" if site == "Lezhin" else "Mr.Blue"
                if cookie:
                    raise OrderError(f"{where} didn't accept the saved sign-in (it may have expired). "
                                     f"Copy a fresh cookie into Settings → Sources → Publisher sign-ins.")
                raise OrderError(f"{where} only shows this series to a signed-in, age-verified account. "
                                 f"Add your {where} cookie in Settings → Sources → Publisher sign-ins, then try again.")
            if r.status_code != 200:
                raise OrderError(f"{site} said {r.status_code}")
            page = r.text
        if site == "Lezhin":
            out = parse_lezhin(page)
        elif site == "Manta":
            if "seriesId=" not in url and not re.search(r"/series/\d+", url):
                raise OrderError("Use the series page link from Manta (it has seriesId= in it)")
            out = parse_manta(page)
        elif site == "Mr.Blue":
            out = parse_mrblue(page)
        else:
            out, total = parse_tappytoon(page)
            if out and total and total > len(out):
                raise PartialList(out, total)
        if not out:
            if site == "Lezhin":
                log.warning("Lezhin page without an episode list: %s (%d bytes, %s cookie)",
                            str(r.url), len(page), "with" if cookie else "no")
                raise OrderError("Trove opened that Lezhin series page but the episode list wasn't in it. "
                                 "Lezhin usually leaves it out when the saved sign-in has expired or the account "
                                 "isn't age-verified: copy a fresh cookie into Settings → Sources → Publisher "
                                 "sign-ins and try again.")
            raise OrderError(f"Couldn't find the chapter list on that {site} page. Use the series page link.")
        return out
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
    raise OrderError(f"Trove can't read {site} chapter lists yet")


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
