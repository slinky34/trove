"""Deciding whether two songs are the same one. Ported from Jukebox.

Titles differ in small ways between services ("Song (feat. X)", "Song - Remastered 2011",
"Song [From the Movie]"), so both sides are normalised before comparing. A match needs a
close title, a matching artist, and (when both sides know it) a similar length.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# Bits of a title that services add or leave out.
_EXTRA = re.compile(
    r"""\s*[\(\[]\s*(feat\.?|ft\.?|featuring|with|from|prod\.?)\b[^\)\]]*[\)\]]   # (feat. X), [From Y]
      | \s+-\s+.*\b(remaster(ed)?|version|edit|mix|mono|stereo|live|single|radio)\b.*$  # - Remastered 2011
      | \s*[\(\[][^\)\]]*\b(remaster(ed)?|version|edit|mono|stereo|deluxe|bonus)\b[^\)\]]*[\)\]]
      | \s+(feat\.?|ft\.?|featuring)\s.*$                                  # Song feat. X
    """, re.I | re.X)
_FEATURING = re.compile(r"\s*[\(\[]?\s*\b(?:feat\.?|ft\.?|featuring)\s.*$", re.I)
_ARTIST_SPLIT = re.compile(r"\s*(?:,|&|\band\b|\bx\b|\bfeat\.?|\bft\.?|\bfeaturing\b|\bwith\b|;|/|\+)\s*", re.I)

MATCH = 0.82  # anything below this counts as not the same song


def fold(text: str | None) -> str:
    """Lowercase, no accents, no punctuation, single spaces."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("&", " and ").replace("’", "'")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def key(text: str | None) -> str:
    """`fold`, but never empty for a name made of symbols, like the band "!!!"."""
    return fold(text) or (text or "").strip().lower()


def clean_title(title: str | None) -> str:
    """The title without feat./remaster/version decorations (for searching and comparing)."""
    prev, t = None, title or ""
    while prev != t:  # strip repeatedly: "Song (feat. X) - Remastered"
        prev, t = t, _EXTRA.sub("", t).strip()
    return t or (title or "")


def title_key(title: str | None) -> str:
    return key(clean_title(title))[:1024]


def main_artist(text: str) -> str:
    """"Dua Lipa feat. DaBaby" is Dua Lipa. "Simon & Garfunkel" stays whole."""
    return _FEATURING.sub("", text).strip() or text.strip()


_TOGETHER = re.compile(r"\s*,\s+|\s+(?:&|and|x|\+|/|with|vs\.?)\s+", re.I)
_ONE_ACT = re.compile(r"(?:the|his|her|their|friends|company|co\.?)\b", re.I)  # Florence and the Machine


def first_of(name: str) -> tuple[str, bool] | None:
    """Who comes first in "Coco Jones; COLORS" or "Coco Jones & Leon Thomas", and whether
    that is certain. "&" can also be one act's name (Simon & Garfunkel), so there it takes
    knowing the first one as an artist of their own."""
    name = main_artist(name)
    first, semicolon, _ = name.partition(";")
    if semicolon and first.strip():
        return first.strip(), True
    m = _TOGETHER.search(name)
    if not m or not m.start() or _ONE_ACT.match(name, m.end()):
        return None
    return name[:m.start()].strip(), False


def artists(text: str | None) -> set[str]:
    return {fold(a) for a in _ARTIST_SPLIT.split(text or "") if fold(a)}


def similar(a: str | None, b: str | None) -> float:
    a, b = key(a), key(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def score(want: dict, have: dict, loose: bool = False) -> float:
    """0..1: how sure we are that `have` (a song here) is `want` (one from elsewhere).
    Both have title, artist and duration (seconds). `loose` never rules anything out,
    for ranking suggestions a person picks from."""
    t = max(similar(clean_title(want["title"]), clean_title(have["title"])), similar(want["title"], have["title"]))
    if t < 0.8 and not loose:
        return 0.0
    wa, ha = artists(want.get("artist")), artists(have.get("artist"))
    if wa and ha:
        a = 1.0 if wa & ha else max(similar(x, y) for x in wa for y in ha)
        if a < 0.75 and not loose:
            return 0.0
    else:
        a = 0.6  # one side has no artist: rely on the title
    d = 0.5
    wd, hd = want.get("duration") or 0, have.get("duration") or 0
    if wd and hd:
        gap = abs(wd - hd)
        if gap > 45 and not loose:  # a live, extended or different recording
            return 0.0
        d = 1.0 if gap <= 3 else 0.7 if gap <= 10 else 0.3 if gap <= 45 else 0.0
    return 0.55 * t + 0.3 * a + 0.15 * d


def best_match(want: dict, candidates: list[dict]) -> dict | None:
    scored = [(score(want, c), i) for i, c in enumerate(candidates)]
    top = max(scored, key=lambda s: (s[0], -s[1]), default=(0, 0))
    return candidates[top[1]] if top[0] >= MATCH else None
