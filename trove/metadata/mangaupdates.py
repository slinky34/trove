"""MangaUpdates provider — series metadata for manga/manhwa/manhua/comics.

Public REST API, no authentication needed for series lookups. Two quirks worth
knowing, both verified against the live API:

* Series IDs are large integers (e.g. 15180124327). The short legacy IDs from old
  mangaupdates.com URLs 404 against v1.
* /series/search ignores `perpage` and `per_page` and always returns 25 results,
  so the limit is applied client-side. Do not "fix" this by adding the parameter.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from typing import Any

import httpx

from trove.config import get_settings
from trove.metadata.base import MetadataMatch, ProviderError, ProviderUnavailable, score_match
from trove.metadata.ratelimit import TokenBucket

log = logging.getLogger(__name__)

PROVIDER = "mangaupdates"
_TAG_RE = re.compile(r"<[^>]+>")


class MangaUpdatesClient:
    name = PROVIDER

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        bucket: TokenBucket | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = settings.mangaupdates_api_url.rstrip("/")
        self._client = client
        self._owns_client = client is None
        self._bucket = bucket or TokenBucket(
            settings.mangaupdates_rate_per_minute, burst=10, name="mangaupdates"
        )

    async def __aenter__(self) -> MangaUpdatesClient:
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
                    "content-type": "application/json",
                    "user-agent": "Trove/0.1 (+https://github.com/trove)",
                },
            )
        return self._client

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        await self._bucket.acquire()
        url = f"{self.base_url}{path}"
        try:
            response = await self.client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"mangaupdates request failed: {exc}") from exc

        if response.status_code == 404:
            return None
        if response.status_code == 429:
            raise ProviderUnavailable("mangaupdates rate limit exceeded")
        if response.status_code >= 500:
            raise ProviderUnavailable(f"mangaupdates server error {response.status_code}")
        if response.status_code != 200:
            raise ProviderError(f"mangaupdates HTTP {response.status_code}: {response.text[:200]}")
        return response.json()

    async def search(
        self, title: str, author: str | None = None, limit: int = 5
    ) -> list[MetadataMatch]:
        payload: dict[str, Any] = {"search": title, "page": 1}
        data = await self._request("POST", "/series/search", json=payload)
        results = (data or {}).get("results") or []
        matches: list[MetadataMatch] = []
        for hit in results:
            record = hit.get("record") if isinstance(hit, dict) else None
            match = _match_from_record(record)
            if match is None:
                continue
            match.confidence = score_match(title, match.title)
            # An alternate-title hit is still a real hit; take the better score.
            for alt in (record or {}).get("associated") or []:
                alt_title = alt.get("title") if isinstance(alt, dict) else None
                if alt_title:
                    match.confidence = max(match.confidence, score_match(title, alt_title))
            matches.append(match)
        matches.sort(key=lambda m: m.confidence, reverse=True)
        return matches[:limit]  # server-side paging is ignored; see module docstring

    async def get(self, remote_id: str) -> MetadataMatch | None:
        if not str(remote_id).isdigit():
            return None
        data = await self._request("GET", f"/series/{remote_id}")
        return _match_from_record(data) if data else None


def _match_from_record(record: dict | None) -> MetadataMatch | None:
    if not isinstance(record, dict) or not record.get("series_id"):
        return None
    match = MetadataMatch(
        provider=PROVIDER,
        remote_id=str(record["series_id"]),
        title=(record.get("title") or "").strip(),
        description=_strip_html(record.get("description")),
        rating=record.get("bayesian_rating"),
        cover_url=_cover_url(record.get("image")),
    )
    if not match.title:
        return None

    year = record.get("year")
    if year and str(year).isdigit():
        match.published_at = dt.datetime(int(year), 1, 1, tzinfo=dt.UTC)

    for entry in record.get("authors") or []:
        name = (entry.get("name") or "").strip()
        if not name:
            continue
        if (entry.get("type") or "").lower() == "artist":
            match.artists.append(name)
        else:
            match.authors.append(name)

    publishers = record.get("publishers") or []
    original = next((p for p in publishers if (p.get("type") or "").lower() == "original"), None)
    if original:
        match.publisher = original.get("publisher_name")
    elif publishers:
        match.publisher = publishers[0].get("publisher_name")

    match.tags = [
        g["genre"] for g in record.get("genres") or [] if isinstance(g, dict) and g.get("genre")
    ]
    # `status` is free-form prose ("200 Chapters + Prologue (Complete)..."), not an
    # enum, so the boolean is the only reliable completion signal.
    match.status = "completed" if record.get("completed") else "ongoing"
    match.extra = {
        "type": record.get("type"),  # Manga | Manhwa | Manhua | Novel
        "latest_chapter": record.get("latest_chapter"),
        "url": record.get("url"),
        "status_text": (record.get("status") or "").strip() or None,
    }
    return match


def _cover_url(image: Any) -> str | None:
    if not isinstance(image, dict):
        return None
    url = image.get("url")
    if isinstance(url, dict):
        return url.get("original") or url.get("thumb")
    return url if isinstance(url, str) else None


def _strip_html(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return _TAG_RE.sub("", value).strip() or None
