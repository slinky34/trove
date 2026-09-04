"""Hardcover provider.

Hardcover exposes a Hasura GraphQL API at /v1/graphql, authenticated with a
per-user Personal Access Token. Two things shape this client:

* Quotas are tight (free plan: 5,000/day, burst 10, 60/min) and a single request
  may contain at most 5 top-level fields, so batching beyond that is pointless.
* Reading status is per-user, so progress sync uses the *user's* token, never a
  server-wide one. The server token is only a fallback for catalog lookups.

The API is documented as beta and in flux; every query lives in this module so a
schema change is a one-file fix.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import httpx

from trove.config import get_settings
from trove.metadata.base import MetadataMatch, ProviderError, ProviderUnavailable, score_match
from trove.metadata.ratelimit import DailyQuotaExceeded, TokenBucket

log = logging.getLogger(__name__)

PROVIDER = "hardcover"

# From the API docs. Mapped both ways so we can read and write reading state.
STATUS_WANT_TO_READ = 1
STATUS_CURRENTLY_READING = 2
STATUS_READ = 3
STATUS_PAUSED = 4
STATUS_DID_NOT_FINISH = 5
STATUS_IGNORED = 6

_ME = """
query Me {
  me { id username }
}
"""

# `search` is Hardcover's own relevance-ranked endpoint and counts as one
# top-level query. It returns a JSON blob rather than typed fields.
_SEARCH = """
query Search($query: String!, $perPage: Int!) {
  search(query: $query, query_type: "Book", per_page: $perPage, page: 1) {
    results
  }
}
"""

_BOOK_FIELDS = """
  id
  title
  subtitle
  description
  pages
  release_date
  rating
  cached_image
  cached_contributors
  cached_tags
  book_series { position series { id name } }
"""

_BOOK_BY_PK = f"""
query Book($id: Int!) {{
  books_by_pk(id: $id) {{
{_BOOK_FIELDS}
  }}
}}
"""

_BOOK_BY_ISBN = f"""
query BookByIsbn($isbn: String!) {{
  editions(where: {{isbn_13: {{_eq: $isbn}}}}, limit: 1) {{
    id
    isbn_13
    pages
    book {{
{_BOOK_FIELDS}
    }}
  }}
}}
"""

_USER_BOOKS = """
query UserBooks($userId: Int!, $limit: Int!, $offset: Int!) {
  user_books(
    where: {user_id: {_eq: $userId}}
    limit: $limit
    offset: $offset
    order_by: {updated_at: desc}
  ) {
    id
    book_id
    status_id
    rating
    updated_at
    book { id title }
  }
}
"""

_FIND_USER_BOOK = """
query FindUserBook($userId: Int!, $bookId: Int!) {
  user_books(where: {user_id: {_eq: $userId}, book_id: {_eq: $bookId}}, limit: 1) {
    id
    status_id
  }
}
"""

_INSERT_USER_BOOK = """
mutation AddUserBook($bookId: Int!, $statusId: Int!) {
  insert_user_book(object: {book_id: $bookId, status_id: $statusId}) {
    id
  }
}
"""

_UPDATE_USER_BOOK = """
mutation UpdateUserBook($id: Int!, $statusId: Int!) {
  update_user_book(id: $id, object: {status_id: $statusId}) {
    id
  }
}
"""


class HardcoverClient:
    """Thin transport: auth, throttling, error mapping. No caching (see service.py)."""

    name = PROVIDER

    def __init__(
        self,
        token: str,
        *,
        client: httpx.AsyncClient | None = None,
        bucket: TokenBucket | None = None,
    ) -> None:
        settings = get_settings()
        if not token:
            raise ProviderUnavailable("no Hardcover token configured")
        self.token = token
        self.url = settings.hardcover_api_url
        self._client = client
        self._owns_client = client is None
        self._bucket = bucket or TokenBucket(
            settings.hardcover_rate_per_minute,
            settings.hardcover_burst,
            settings.hardcover_daily_limit,
            name="hardcover",
        )

    async def __aenter__(self) -> HardcoverClient:
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(30.0),
                headers={
                    "authorization": f"Bearer {self.token}",
                    "content-type": "application/json",
                    "user-agent": "Trove/0.1 (+https://github.com/trove)",
                },
            )
        return self._client

    async def execute(self, query: str, variables: dict[str, Any] | None = None) -> dict:
        try:
            await self._bucket.acquire()
        except DailyQuotaExceeded as exc:
            raise ProviderUnavailable(str(exc)) from exc

        try:
            response = await self.client.post(
                self.url, json={"query": query, "variables": variables or {}}
            )
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"hardcover request failed: {exc}") from exc

        if response.status_code == 401:
            raise ProviderUnavailable("hardcover token is invalid or expired")
        if response.status_code == 403:
            raise ProviderUnavailable(f"hardcover rejected the request: {response.text[:200]}")
        if response.status_code == 429:
            # The bucket should prevent this; if it happens the daily cap is hit.
            raise ProviderUnavailable("hardcover rate limit exceeded")
        if response.status_code >= 500:
            raise ProviderUnavailable(f"hardcover server error {response.status_code}")
        if response.status_code != 200:
            raise ProviderError(f"hardcover HTTP {response.status_code}: {response.text[:200]}")

        payload = response.json()
        if payload.get("errors"):
            message = "; ".join(e.get("message", "?") for e in payload["errors"])
            raise ProviderError(f"hardcover GraphQL error: {message}")
        return payload.get("data") or {}

    # -- catalog -----------------------------------------------------------

    async def me(self) -> dict | None:
        data = await self.execute(_ME)
        rows = data.get("me") or []
        # `me` is a list in the Hasura schema even though it returns one row.
        if isinstance(rows, list):
            return rows[0] if rows else None
        return rows

    async def search(
        self, title: str, author: str | None = None, limit: int = 5
    ) -> list[MetadataMatch]:
        query = f"{title} {author}".strip() if author else title
        data = await self.execute(_SEARCH, {"query": query, "perPage": min(limit, 25)})
        results = ((data.get("search") or {}).get("results")) or {}
        hits = results.get("hits") if isinstance(results, dict) else None
        if hits is None and isinstance(results, list):
            hits = results
        matches = []
        for hit in hits or []:
            doc = hit.get("document", hit) if isinstance(hit, dict) else {}
            match = _match_from_search_doc(doc)
            if match is None:
                continue
            match.confidence = score_match(
                title, match.title, author_hit=bool(author and _author_hit(author, match.authors))
            )
            matches.append(match)
        matches.sort(key=lambda m: m.confidence, reverse=True)
        return matches[:limit]

    async def get(self, remote_id: str) -> MetadataMatch | None:
        try:
            book_id = int(remote_id)
        except (TypeError, ValueError):
            return None
        data = await self.execute(_BOOK_BY_PK, {"id": book_id})
        book = data.get("books_by_pk")
        return _match_from_book(book) if book else None

    async def get_by_isbn(self, isbn13: str) -> MetadataMatch | None:
        """The highest-confidence lookup available: an ISBN identifies an edition."""
        data = await self.execute(_BOOK_BY_ISBN, {"isbn": isbn13})
        editions = data.get("editions") or []
        if not editions:
            return None
        edition = editions[0]
        match = _match_from_book(edition.get("book") or {})
        if match is None:
            return None
        match.isbn13 = edition.get("isbn_13") or isbn13
        match.page_count = edition.get("pages") or match.page_count
        match.extra["edition_id"] = edition.get("id")
        match.confidence = 1.0
        return match

    # -- reading state -----------------------------------------------------

    async def list_user_books(self, user_id: int, limit: int = 100, offset: int = 0) -> list[dict]:
        data = await self.execute(
            _USER_BOOKS, {"userId": user_id, "limit": limit, "offset": offset}
        )
        return data.get("user_books") or []

    async def set_reading_status(self, user_id: int, book_id: int, status_id: int) -> bool:
        """Create or move a book in the user's Hardcover library.

        Two calls, not one: Hardcover has no upsert for user_books, so we look up
        the existing row first. Callers should skip this entirely when the status
        has not changed — see ReadingProgress.synced_percent.
        """
        found = await self.execute(_FIND_USER_BOOK, {"userId": user_id, "bookId": book_id})
        rows = found.get("user_books") or []
        if rows:
            if rows[0].get("status_id") == status_id:
                return False
            await self.execute(_UPDATE_USER_BOOK, {"id": rows[0]["id"], "statusId": status_id})
            return True
        await self.execute(_INSERT_USER_BOOK, {"bookId": book_id, "statusId": status_id})
        return True


# -- normalisation ---------------------------------------------------------


def _match_from_book(book: dict | None) -> MetadataMatch | None:
    if not book or not book.get("id"):
        return None
    match = MetadataMatch(
        provider=PROVIDER,
        remote_id=str(book["id"]),
        title=book.get("title") or "",
        subtitle=book.get("subtitle"),
        description=book.get("description"),
        page_count=book.get("pages"),
        rating=book.get("rating"),
        published_at=_parse_date(book.get("release_date")),
        cover_url=_image_url(book.get("cached_image")),
    )
    match.authors, match.artists, match.narrators = _contributors(book.get("cached_contributors"))
    match.tags = _tags(book.get("cached_tags"))
    for entry in book.get("book_series") or []:
        series = entry.get("series") or {}
        if series.get("name"):
            match.series_name = series["name"]
            match.series_index = _to_float(entry.get("position"))
            break
    return match


def _match_from_search_doc(doc: dict) -> MetadataMatch | None:
    """Normalise a Typesense-style search hit.

    The search index is a denormalised document, not the `books` row, so field
    names differ from the GraphQL schema and are read defensively.
    """
    if not isinstance(doc, dict):
        return None
    remote_id = doc.get("id") or doc.get("book_id")
    title = doc.get("title") or doc.get("name")
    if not remote_id or not title:
        return None
    match = MetadataMatch(
        provider=PROVIDER,
        remote_id=str(remote_id),
        title=title,
        description=doc.get("description"),
        page_count=doc.get("pages"),
        rating=doc.get("rating"),
        cover_url=_image_url(doc.get("image")),
    )
    contributions = doc.get("author_names") or doc.get("contributions") or []
    if isinstance(contributions, list):
        match.authors = [c for c in (_person_name(c) for c in contributions) if c]
    release_year = doc.get("release_year")
    if isinstance(release_year, int) and release_year > 0:
        match.published_at = dt.datetime(release_year, 1, 1, tzinfo=dt.UTC)
    series = doc.get("featured_series") or doc.get("series_names")
    if isinstance(series, list) and series:
        match.series_name = str(series[0])
    elif isinstance(series, str):
        match.series_name = series
    return match


def _contributors(cached: Any) -> tuple[list[str], list[str], list[str]]:
    authors: list[str] = []
    artists: list[str] = []
    narrators: list[str] = []
    if not isinstance(cached, list):
        return authors, artists, narrators
    for entry in cached:
        name = _person_name(entry)
        if not name:
            continue
        role = ""
        if isinstance(entry, dict):
            role = str(entry.get("contribution") or entry.get("role") or "").lower()
        if "narrat" in role:
            narrators.append(name)
        elif "illustrat" in role or "artist" in role:
            artists.append(name)
        else:
            authors.append(name)
    return authors, artists, narrators


def _person_name(entry: Any) -> str | None:
    if isinstance(entry, str):
        return entry.strip() or None
    if isinstance(entry, dict):
        author = entry.get("author")
        if isinstance(author, dict):
            return (author.get("name") or "").strip() or None
        return (entry.get("name") or "").strip() or None
    return None


def _tags(cached: Any) -> list[str]:
    """cached_tags is a dict of category -> [tag]; flatten to plain names."""
    out: list[str] = []
    if isinstance(cached, dict):
        for values in cached.values():
            if isinstance(values, list):
                for value in values:
                    name = _person_name(value) if not isinstance(value, str) else value
                    if name:
                        out.append(name)
    elif isinstance(cached, list):
        out = [n for n in (_person_name(v) for v in cached) if n]
    return out[:25]


def _image_url(cached: Any) -> str | None:
    if isinstance(cached, dict):
        return cached.get("url") or None
    if isinstance(cached, str) and cached.startswith("http"):
        return cached
    return None


def _parse_date(value: Any) -> dt.datetime | None:
    if not value or not isinstance(value, str):
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return dt.datetime.strptime(value, fmt).replace(tzinfo=dt.UTC)
        except ValueError:
            continue
    return None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _author_hit(author: str, candidates: list[str]) -> bool:
    needle = author.lower()
    return any(needle in c.lower() or c.lower() in needle for c in candidates)
