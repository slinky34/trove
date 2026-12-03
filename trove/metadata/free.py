"""Metadata providers that need no account: Google Books, Open Library,
Audible (audiobooks) and AniList (manga / manhwa / manhua).

Each exposes `search(title, author, limit)` and `get(remote_id)` returning
MetadataMatch, like the Hardcover and MangaUpdates clients.
"""

from __future__ import annotations

import datetime as dt
import html
import re
from typing import Any

import httpx

from trove.metadata.base import MetadataMatch, ProviderUnavailable, score_match

TIMEOUT = httpx.Timeout(20.0)
UA = "Trove/0.2 (self-hosted media server)"
TAG_RE = re.compile(r"<[^>]+>")


def _clean(text: Any) -> str | None:
    if not text:
        return None
    if isinstance(text, dict):
        text = text.get("value")
    text = html.unescape(TAG_RE.sub("\n", str(text)))
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()
    return text or None


def _date(value: Any) -> dt.datetime | None:
    if not value:
        return None
    s = str(value)
    for fmt, n in (("%Y-%m-%d", 10), ("%Y-%m", 7), ("%Y", 4)):
        try:
            return dt.datetime.strptime(s[:n], fmt).replace(tzinfo=dt.UTC)
        except ValueError:
            continue
    match = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", s)
    return dt.datetime(int(match.group(1)), 1, 1, tzinfo=dt.UTC) if match else None


def _author_hit(author: str | None, names: list[str]) -> bool:
    if not author:
        return False
    a = author.lower()
    return any(a in n.lower() or n.lower() in a for n in names)


class _Client:
    name = ""

    async def __aenter__(self):
        self._http = httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True)
        return self

    async def __aexit__(self, *exc) -> None:
        await self._http.aclose()

    async def _get(self, url: str, **params) -> Any:
        try:
            r = await self._http.get(url, params={k: v for k, v in params.items() if v not in (None, "")})
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"{self.name}: {exc}") from exc
        if r.status_code == 404:
            return None
        if r.status_code == 429 or r.status_code >= 500:
            raise ProviderUnavailable(f"{self.name} said {r.status_code}")
        if r.status_code >= 400:
            return None
        return r.json()


# -- Google Books -------------------------------------------------------------------


class GoogleBooksClient(_Client):
    name = "googlebooks"
    BASE = "https://www.googleapis.com/books/v1/volumes"

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or None

    async def _get(self, url: str, **params) -> Any:
        return await super()._get(url, key=self.api_key, **params)

    def _match(self, v: dict, query: str = "", author: str | None = None) -> MetadataMatch:
        info = v.get("volumeInfo") or {}
        authors = info.get("authors") or []
        isbn = next(
            (i["identifier"] for i in info.get("industryIdentifiers") or [] if i.get("type") == "ISBN_13"),
            None,
        )
        images = info.get("imageLinks") or {}
        cover = images.get("extraLarge") or images.get("large") or images.get("medium") or images.get("thumbnail")
        if cover:
            cover = cover.replace("http://", "https://").replace("&edge=curl", "")
            if "zoom=" in cover and not images.get("large"):
                cover = re.sub(r"zoom=\d", "zoom=0", cover)
        return MetadataMatch(
            provider=self.name,
            remote_id=v.get("id", ""),
            title=info.get("title", ""),
            subtitle=info.get("subtitle"),
            description=_clean(info.get("description")),
            authors=authors,
            publisher=info.get("publisher"),
            published_at=_date(info.get("publishedDate")),
            language=info.get("language"),
            isbn13=isbn,
            page_count=info.get("pageCount"),
            tags=[c for cat in info.get("categories") or [] for c in cat.split(" / ")][:10],
            cover_url=cover,
            rating=info.get("averageRating"),
            confidence=score_match(query, info.get("title", ""), _author_hit(author, authors)) if query else 1.0,
        )

    async def search(self, title: str, author: str | None = None, limit: int = 8) -> list[MetadataMatch]:
        q = f'intitle:"{title}"' + (f' inauthor:"{author}"' if author else "")
        data = await self._get(self.BASE, q=q, maxResults=min(limit, 20), printType="books")
        items = (data or {}).get("items") or []
        if not items and author:
            data = await self._get(self.BASE, q=f"{title} {author}", maxResults=min(limit, 20))
            items = (data or {}).get("items") or []
        return [self._match(v, title, author) for v in items]

    async def get(self, remote_id: str) -> MetadataMatch | None:
        data = await self._get(f"{self.BASE}/{remote_id}")
        return self._match(data) if data else None

    async def get_by_isbn(self, isbn: str) -> MetadataMatch | None:
        data = await self._get(self.BASE, q=f"isbn:{isbn}", maxResults=1)
        items = (data or {}).get("items") or []
        return self._match(items[0]) if items else None


# -- Open Library ---------------------------------------------------------------------


class OpenLibraryClient(_Client):
    name = "openlibrary"
    BASE = "https://openlibrary.org"

    async def search(self, title: str, author: str | None = None, limit: int = 8) -> list[MetadataMatch]:
        data = await self._get(
            f"{self.BASE}/search.json", title=title, author=author, limit=limit,
            fields="key,title,subtitle,author_name,first_publish_year,cover_i,isbn,publisher,language,subject,number_of_pages_median",
        )
        out = []
        for d in (data or {}).get("docs") or []:
            authors = d.get("author_name") or []
            isbn = next((i for i in d.get("isbn") or [] if len(i) == 13), None)
            out.append(MetadataMatch(
                provider=self.name,
                remote_id=(d.get("key") or "").removeprefix("/works/"),
                title=d.get("title", ""),
                subtitle=d.get("subtitle"),
                authors=authors[:4],
                published_at=_date(d.get("first_publish_year")),
                publisher=(d.get("publisher") or [None])[0],
                isbn13=isbn,
                page_count=d.get("number_of_pages_median"),
                tags=(d.get("subject") or [])[:10],
                cover_url=f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg" if d.get("cover_i") else None,
                confidence=score_match(title, d.get("title", ""), _author_hit(author, authors)),
            ))
        return out

    async def get(self, remote_id: str) -> MetadataMatch | None:
        work = await self._get(f"{self.BASE}/works/{remote_id}.json")
        if not work:
            return None
        authors = []
        for entry in (work.get("authors") or [])[:4]:
            key = (entry.get("author") or {}).get("key")
            if key:
                a = await self._get(f"{self.BASE}{key}.json")
                if a and a.get("name"):
                    authors.append(a["name"])
        covers = [c for c in work.get("covers") or [] if isinstance(c, int) and c > 0]
        return MetadataMatch(
            provider=self.name,
            remote_id=remote_id,
            title=work.get("title", ""),
            subtitle=work.get("subtitle"),
            description=_clean(work.get("description")),
            authors=authors,
            published_at=_date(work.get("first_publish_date")),
            tags=(work.get("subjects") or [])[:10],
            cover_url=f"https://covers.openlibrary.org/b/id/{covers[0]}-L.jpg" if covers else None,
            confidence=1.0,
        )


# -- Audible ---------------------------------------------------------------------------


class AudibleClient(_Client):
    name = "audible"
    GROUPS = "contributors,product_desc,media,series,product_attrs,product_extended_attrs,category_ladders"

    def __init__(self, region: str = "com") -> None:
        self.base = f"https://api.audible.{region}/1.0/catalog/products"

    def _match(self, p: dict, query: str = "", author: str | None = None) -> MetadataMatch:
        authors = [a.get("name") for a in p.get("authors") or [] if a.get("name")]
        narrators = [n.get("name") for n in p.get("narrators") or [] if n.get("name")]
        series = (p.get("series") or [{}])[0] if p.get("series") else {}
        images = p.get("product_images") or {}
        cover = images.get("1024") or images.get("500") or next(iter(images.values()), None)
        index = None
        try:
            index = float(series.get("sequence")) if series.get("sequence") else None
        except (TypeError, ValueError):
            index = None
        genres = []
        for ladder in p.get("category_ladders") or []:
            genres.extend(c.get("name") for c in ladder.get("ladder") or [] if c.get("name"))
        return MetadataMatch(
            provider=self.name,
            remote_id=p.get("asin", ""),
            title=p.get("title", ""),
            subtitle=p.get("subtitle"),
            description=_clean(p.get("publisher_summary") or p.get("merchandising_summary")),
            authors=authors,
            narrators=narrators,
            series_name=series.get("title"),
            series_index=index,
            publisher=p.get("publisher_name"),
            published_at=_date(p.get("release_date")),
            language=(p.get("language") or "")[:2] or None,
            duration_seconds=(p.get("runtime_length_min") or 0) * 60 or None,
            tags=list(dict.fromkeys(genres))[:10],
            cover_url=cover,
            confidence=score_match(query, p.get("title", ""), _author_hit(author, authors)) if query else 1.0,
            extra={"asin": p.get("asin")},
        )

    async def search(self, title: str, author: str | None = None, limit: int = 8) -> list[MetadataMatch]:
        data = await self._get(
            self.base, title=title, author=author, num_results=min(limit, 25),
            products_sort_by="Relevance", response_groups=self.GROUPS,
        )
        return [self._match(p, title, author) for p in (data or {}).get("products") or []]

    async def get(self, remote_id: str) -> MetadataMatch | None:
        data = await self._get(f"{self.base}/{remote_id}", response_groups=self.GROUPS)
        product = (data or {}).get("product")
        return self._match(product) if product else None


# -- AniList -------------------------------------------------------------------------------


class AniListClient(_Client):
    name = "anilist"
    URL = "https://graphql.anilist.co"
    FIELDS = """id title { romaji english native } description(asHtml: false)
      coverImage { extraLarge large } genres tags { name rank } status countryOfOrigin
      startDate { year month day } volumes chapters averageScore synonyms
      staff(perPage: 8) { edges { role node { name { full } } } }"""

    async def _gql(self, query: str, variables: dict) -> dict:
        try:
            r = await self._http.post(self.URL, json={"query": query, "variables": variables})
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"anilist: {exc}") from exc
        if r.status_code == 429 or r.status_code >= 500:
            raise ProviderUnavailable(f"anilist said {r.status_code}")
        return (r.json() or {}).get("data") or {}

    def _match(self, m: dict, query: str = "") -> MetadataMatch:
        titles = m.get("title") or {}
        title = titles.get("english") or titles.get("romaji") or titles.get("native") or ""
        writers, artists = [], []
        for edge in (m.get("staff") or {}).get("edges") or []:
            name = ((edge.get("node") or {}).get("name") or {}).get("full")
            role = (edge.get("role") or "").lower()
            if not name:
                continue
            if "art" in role or "illustrat" in role:
                artists.append(name)
            if "story" in role or "original" in role or role == "":
                writers.append(name)
        start = m.get("startDate") or {}
        status = {"FINISHED": "completed", "RELEASING": "ongoing", "HIATUS": "hiatus",
                  "CANCELLED": "cancelled"}.get(m.get("status") or "")
        kind = {"KR": "Manhwa", "CN": "Manhua", "TW": "Manhua", "JP": "Manga"}.get(m.get("countryOfOrigin") or "")
        tags = list(m.get("genres") or []) + [t["name"] for t in m.get("tags") or [] if (t.get("rank") or 0) >= 60]
        if kind:
            tags.insert(0, kind)
        candidates = [x for x in (titles.get("english"), titles.get("romaji"), *(m.get("synonyms") or [])) if x]
        best = max((score_match(query, c) for c in candidates), default=0.0) if query else 1.0
        return MetadataMatch(
            provider=self.name,
            remote_id=str(m.get("id")),
            title=title,
            description=_clean(m.get("description")),
            authors=list(dict.fromkeys(writers)),
            artists=list(dict.fromkeys(a for a in artists if a not in writers)),
            series_name=title,
            published_at=_date(f"{start.get('year')}" if start.get("year") else None),
            tags=tags[:15],
            cover_url=(m.get("coverImage") or {}).get("extraLarge") or (m.get("coverImage") or {}).get("large"),
            rating=(m.get("averageScore") or 0) / 20 or None,
            status=status,
            confidence=best,
            extra={"volumes": m.get("volumes"), "chapters": m.get("chapters")},
        )

    async def search(self, title: str, author: str | None = None, limit: int = 8) -> list[MetadataMatch]:
        query = "query($q: String, $n: Int) { Page(perPage: $n) { media(search: $q, type: MANGA) { %s } } }" % self.FIELDS  # noqa: UP031
        data = await self._gql(query, {"q": title, "n": min(limit, 25)})
        return [self._match(m, title) for m in (data.get("Page") or {}).get("media") or []]

    async def get(self, remote_id: str) -> MetadataMatch | None:
        query = "query($id: Int) { Media(id: $id, type: MANGA) { %s } }" % self.FIELDS  # noqa: UP031
        data = await self._gql(query, {"id": int(remote_id)})
        return self._match(data["Media"]) if data.get("Media") else None


# -- Apple Books (iTunes Search API) -------------------------------------------------------


class ITunesClient(_Client):
    """Apple Books ebooks and audiobooks: public search, large covers, descriptions."""

    name = "itunes"
    BASE = "https://itunes.apple.com"

    def __init__(self, country: str | None = None, media: str = "ebook") -> None:
        self.country = (country or "us").lower()
        self.media = media

    def _match(self, r: dict, query: str = "", author: str | None = None) -> MetadataMatch:
        title = r.get("trackName") or r.get("collectionName") or ""
        title = re.sub(r"\s*\((Unabridged|Abridged)\)\s*$", "", title)
        authors = [a.strip() for a in re.split(r"\s*(?:,|&| and )\s*", r.get("artistName") or "") if a.strip()]
        art = r.get("artworkUrl100") or r.get("artworkUrl60")
        if art:
            art = re.sub(r"/\d+x\d+bb\.", "/1200x1200bb.", art)
        rid = r.get("trackId") or r.get("collectionId")
        return MetadataMatch(
            provider=self.name,
            remote_id=f"{self.media}:{rid}",
            title=title,
            description=_clean(r.get("description")),
            authors=authors,
            published_at=_date(r.get("releaseDate")),
            tags=[g for g in r.get("genres") or [] if isinstance(g, str) and g not in ("Books", "Audiobooks")][:8],
            cover_url=art,
            rating=r.get("averageUserRating"),
            confidence=score_match(query, title, _author_hit(author, authors)) if query else 1.0,
        )

    async def search(self, title: str, author: str | None = None, limit: int = 8) -> list[MetadataMatch]:
        term = f"{title} {author}" if author else title
        data = await self._get(f"{self.BASE}/search", term=term, media=self.media, country=self.country, limit=min(limit, 25))
        return [self._match(r, title, author) for r in (data or {}).get("results") or []]

    async def get(self, remote_id: str) -> MetadataMatch | None:
        media, _, rid = remote_id.partition(":")
        if media in ("ebook", "audiobook"):
            self.media = media
        data = await self._get(f"{self.BASE}/lookup", id=rid or remote_id, country=self.country)
        rows = (data or {}).get("results") or []
        return self._match(rows[0]) if rows else None


# -- ComicVine ------------------------------------------------------------------------------


class ComicVineClient(_Client):
    """Western comics: volumes (series) with publisher, start year, description, covers."""

    name = "comicvine"
    BASE = "https://comicvine.gamespot.com/api"

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key

    def _match(self, v: dict, query: str = "") -> MetadataMatch:
        year = v.get("start_year")
        image = v.get("image") or {}
        return MetadataMatch(
            provider=self.name,
            remote_id=str(v.get("id")),
            title=v.get("name") or "",
            description=_clean(v.get("description") or v.get("deck")),
            series_name=v.get("name"),
            publisher=(v.get("publisher") or {}).get("name"),
            published_at=_date(f"{year}-01-01") if year and str(year).isdigit() else None,
            cover_url=image.get("original_url") or image.get("medium_url"),
            confidence=score_match(query, v.get("name") or "") if query else 1.0,
            extra={"issues": v.get("count_of_issues")},
        )

    async def search(self, title: str, author: str | None = None, limit: int = 8) -> list[MetadataMatch]:
        if not self.api_key:
            raise ProviderUnavailable("ComicVine needs an API key")
        data = await self._get(f"{self.BASE}/search/", api_key=self.api_key, format="json", resources="volume",
                               query=title, limit=min(limit, 20),
                               field_list="id,name,start_year,publisher,image,description,deck,count_of_issues")
        return [self._match(v, title) for v in (data or {}).get("results") or []]

    async def get(self, remote_id: str) -> MetadataMatch | None:
        data = await self._get(f"{self.BASE}/volume/4050-{remote_id}/", api_key=self.api_key, format="json")
        v = (data or {}).get("results")
        return self._match(v) if isinstance(v, dict) and v else None


def client_for(name: str, credentials: dict | None = None, media_type: str | None = None):
    if name == "itunes":
        return ITunesClient((credentials or {}).get("country"), "audiobook" if media_type == "audiobook" else "ebook")
    if name == "comicvine":
        return ComicVineClient((credentials or {}).get("api_key"))
    if name == "googlebooks":
        return GoogleBooksClient((credentials or {}).get("api_key"))
    if name == "amazon":
        from trove.metadata.amazon import AmazonClient

        return AmazonClient((credentials or {}).get("domain"), audiobook=media_type == "audiobook")
    return {
        "openlibrary": OpenLibraryClient,
        "audible": AudibleClient,
        "anilist": AniListClient,
    }[name]()
