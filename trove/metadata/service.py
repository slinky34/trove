"""Metadata enrichment: match a catalog item to a provider record and apply it.

Providers are opt-in per instance. Every path in here goes through
ProviderRegistry first and raises ProviderNotConnected if the operator has not
plugged the provider in — enrichment is only ever started by an explicit user
action, never by a scan, so an un-configured Trove makes no third-party requests
at all.

Provider choice follows the media type — Hardcover for books and audiobooks,
MangaUpdates for comics/manga — because each is authoritative for its domain and
neither has good coverage of the other.

Everything goes through the cache first. On a cold library the number of provider
calls is the binding constraint, not the number of items.
"""

from __future__ import annotations

import datetime as dt
import logging

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.config import get_settings
from trove.covers import store_cover
from trove.metadata import cache
from trove.metadata.base import MetadataMatch, ProviderError, ProviderUnavailable
from trove.metadata.hardcover import HardcoverClient
from trove.metadata.mangaupdates import MangaUpdatesClient
from trove.metadata.providers import (
    HARDCOVER,
    MANGAUPDATES,
    ProviderNotConnected,
    ProviderRegistry,
    spec_for_media,
)
from trove.models import Author, Item, ItemCredit, MediaType, Series, Tag

log = logging.getLogger(__name__)

# Below this, a match is offered to the user but never applied automatically.
AUTO_APPLY_THRESHOLD = 0.75
COVER_MAX_BYTES = 12 * 1024 * 1024


class EnrichmentService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()
        self.registry = ProviderRegistry(session)

    # -- providers ---------------------------------------------------------

    async def provider_for(self, media_type: MediaType, user_id: int | None = None) -> str:
        """Name of the connected provider for a media type.

        Raises ProviderNotConnected when this instance has not plugged one in,
        which the API turns into a 409 telling the user where to go.
        """
        spec = spec_for_media(media_type)
        if spec is None:
            raise ProviderNotConnected(f"No metadata provider covers {media_type.value}.")
        await self.registry.require_usable(spec.name, user_id)
        return spec.name

    # -- search ------------------------------------------------------------

    async def search(
        self,
        media_type: MediaType,
        title: str,
        author: str | None = None,
        limit: int = 5,
        user_id: int | None = None,
    ) -> list[MetadataMatch]:
        # Resolve the provider first: this raises if the instance has not
        # connected one, so we never fall through to an anonymous request.
        provider = await self.provider_for(media_type, user_id)

        key = cache.make_key("search", title.lower(), (author or "").lower(), limit)
        cached = await cache.get(self.session, provider, key)
        if not cache.is_miss(cached):
            return [_from_dict(m) for m in cached] if cached else []

        try:
            if provider == MANGAUPDATES.name:
                async with MangaUpdatesClient() as client:
                    matches = await client.search(title, author, limit)
            else:
                token = await self.registry.hardcover_token(user_id)
                async with HardcoverClient(token) as client:
                    matches = await client.search(title, author, limit)
        except ProviderNotConnected:
            raise
        except ProviderUnavailable as exc:
            # Do not cache: the provider may be back in a minute and caching a
            # transport failure as "no such book" would poison the library.
            log.warning("%s unavailable: %s", provider, exc)
            await self.registry.record_error(provider, str(exc))
            return []
        except ProviderError as exc:
            log.warning("%s error: %s", provider, exc)
            await self.registry.record_error(provider, str(exc))
            return []

        await cache.put(
            self.session, provider, key, [_as_dict(m) for m in matches] if matches else None
        )
        return matches

    async def match_item(self, item: Item, user_id: int | None = None) -> MetadataMatch | None:
        """Find the best provider record for an item, ISBN first when available."""
        if item.media_type != MediaType.COMIC and item.isbn13:
            match = await self._by_isbn(item.isbn13, user_id)
            if match:
                return match

        title = (
            item.series.name if (item.series and item.media_type == MediaType.COMIC) else item.title
        )
        author = next((a.name for a in item.authors), None)
        matches = await self.search(item.media_type, title, author, limit=5, user_id=user_id)
        return matches[0] if matches else None

    async def _by_isbn(self, isbn13: str, user_id: int | None) -> MetadataMatch | None:
        key = cache.make_key("isbn", isbn13)
        cached = await cache.get(self.session, HARDCOVER.name, key)
        if not cache.is_miss(cached):
            return _from_dict(cached) if cached else None

        try:
            token = await self.registry.hardcover_token(user_id)
            async with HardcoverClient(token) as client:
                match = await client.get_by_isbn(isbn13)
        except ProviderNotConnected:
            # Callers fall back to a title search, which reports the same problem
            # once, rather than failing twice for the same reason.
            return None
        except ProviderUnavailable as exc:
            log.warning("hardcover unavailable: %s", exc)
            await self.registry.record_error(HARDCOVER.name, str(exc))
            return None
        except ProviderError as exc:
            log.warning("hardcover error: %s", exc)
            await self.registry.record_error(HARDCOVER.name, str(exc))
            return None

        await cache.put(self.session, HARDCOVER.name, key, _as_dict(match) if match else None)
        return match

    # -- apply -------------------------------------------------------------

    async def apply(
        self, item: Item, match: MetadataMatch, *, force: bool = False, fetch_cover: bool = True
    ) -> bool:
        """Merge a provider match into an item.

        Provider values fill gaps rather than overwriting: a scan already read the
        file, and the file is usually right about its own title. The exception is
        `force`, used when a user picks a match by hand in the UI.
        """
        if item.metadata_locked and not force:
            return False
        if match.confidence < AUTO_APPLY_THRESHOLD and not force:
            log.debug("skipping low-confidence match for %r (%.2f)", item.title, match.confidence)
            return False

        def fill(field: str, value) -> None:
            if value is None or value == "":
                return
            if force or getattr(item, field, None) in (None, ""):
                setattr(item, field, value)

        fill("description", match.description)
        fill("subtitle", match.subtitle)
        fill("publisher", match.publisher)
        fill("published_at", match.published_at)
        fill("language", match.language)
        fill("isbn13", match.isbn13)
        fill("page_count", match.page_count)
        fill("duration_seconds", match.duration_seconds)
        if force and match.title:
            item.title = match.title

        if match.provider == HARDCOVER.name:
            item.hardcover_id = match.remote_id
            edition_id = match.extra.get("edition_id")
            if edition_id:
                item.hardcover_edition_id = str(edition_id)
        elif match.provider == MANGAUPDATES.name:
            item.mangaupdates_id = match.remote_id

        await self._apply_credits(item, match)
        await self._apply_tags(item, match)
        await self._apply_series(item, match)

        if fetch_cover and match.cover_url and (force or not item.cover_path):
            data = await fetch_image(match.cover_url)
            if data:
                item.cover_path = store_cover(item.uuid, data, ".jpg")

        item.metadata_fetched_at = dt.datetime.now(dt.UTC)
        self.session.add(item)
        return True

    async def _apply_credits(self, item: Item, match: MetadataMatch) -> None:
        wanted = (
            [(n, "author") for n in match.authors]
            + [(n, "artist") for n in match.artists]
            + [(n, "narrator") for n in match.narrators]
        )
        if not wanted:
            return
        existing = {(c.author_id, c.role) for c in item.credits}
        for position, (name, role) in enumerate(wanted):
            author = await self._get_author(name)
            if (author.id, role) in existing:
                continue
            self.session.add(
                ItemCredit(item_id=item.id, author_id=author.id, role=role, position=position)
            )
            existing.add((author.id, role))

    async def _get_author(self, name: str) -> Author:
        name = name.strip()[:255]
        found = await self.session.scalar(select(Author).where(Author.name == name))
        if found is not None:
            return found
        author = Author(name=name)
        self.session.add(author)
        await self.session.flush()
        return author

    async def _apply_tags(self, item: Item, match: MetadataMatch) -> None:
        if not match.tags:
            return
        current = {t.name for t in item.tags}
        for raw in match.tags[:25]:
            name = raw.strip()[:128]
            if not name or name in current:
                continue
            tag = await self.session.scalar(
                select(Tag).where(Tag.kind == "genre", Tag.name == name)
            )
            if tag is None:
                tag = Tag(name=name, kind="genre")
                self.session.add(tag)
                await self.session.flush()
            item.tags.append(tag)
            current.add(name)

    async def _apply_series(self, item: Item, match: MetadataMatch) -> None:
        """Enrich the series a comic belongs to; MangaUpdates describes series,
        not individual volumes, so its data belongs on Series rather than Item."""
        if item.series_id is None:
            if not match.series_name:
                return
            series = await self.session.scalar(
                select(Series).where(
                    Series.library_id == item.library_id, Series.name == match.series_name
                )
            )
            if series is None:
                series = Series(library_id=item.library_id, name=match.series_name)
                self.session.add(series)
                await self.session.flush()
            item.series_id = series.id
        else:
            series = await self.session.get(Series, item.series_id)
            if series is None:
                return

        if match.provider == MANGAUPDATES.name:
            series.mangaupdates_id = match.remote_id
            series.status = match.status or series.status
            series.description = series.description or match.description
            if match.cover_url and not series.cover_path:
                data = await fetch_image(match.cover_url)
                if data:
                    series.cover_path = store_cover(f"series-{series.id}", data, ".jpg")
        elif match.provider == HARDCOVER.name and not series.hardcover_id:
            series.hardcover_id = match.remote_id
        if match.series_index is not None and item.series_index is None:
            item.series_index = match.series_index
        self.session.add(series)

    # -- bulk --------------------------------------------------------------

    async def enrich_library(
        self, library_id: int, user_id: int | None = None, limit: int = 200
    ) -> int:
        """Enrich items that have never been matched. Bounded per run so one call
        cannot consume a whole day's provider quota."""
        rows = await self.session.execute(
            select(Item)
            .where(Item.library_id == library_id, Item.metadata_fetched_at.is_(None))
            # credits -> author must be chained: Item.authors walks each credit's
            # author, and a bare selectinload(Item.credits) leaves that a lazy
            # load, which raises MissingGreenlet under the async session.
            .options(
                selectinload(Item.credits).selectinload(ItemCredit.author),
                selectinload(Item.tags),
                selectinload(Item.series),
            )
            .limit(limit)
        )
        applied = 0
        for item in rows.scalars():
            try:
                match = await self.match_item(item, user_id)
            except ProviderNotConnected:
                # Nothing to do until the operator connects a provider; surface
                # it to the caller rather than stamping every item as "tried".
                raise
            except ProviderUnavailable as exc:
                log.warning("stopping enrichment early: %s", exc)
                break
            if match and await self.apply(item, match):
                applied += 1
            else:
                # Stamp it either way so the next run does not retry forever.
                item.metadata_fetched_at = dt.datetime.now(dt.UTC)
                self.session.add(item)
            await self.session.commit()
        return applied


async def fetch_image(url: str, timeout: float = 20.0) -> bytes | None:
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            response = await client.get(url)
            if response.status_code != 200:
                return None
            data = response.content
            if len(data) > COVER_MAX_BYTES:
                log.warning("cover at %s is %d bytes; skipping", url, len(data))
                return None
            return data
    except (TimeoutError, httpx.HTTPError) as exc:
        log.debug("cover fetch failed for %s: %s", url, exc)
        return None


def _from_dict(data: dict) -> MetadataMatch:
    """Inverse of _as_dict. Datetimes survive the cache as ISO strings, so they
    have to be revived or every cached hit would carry a str where the rest of
    the code expects a datetime."""
    data = dict(data)
    published = data.get("published_at")
    if isinstance(published, str):
        try:
            data["published_at"] = dt.datetime.fromisoformat(published)
        except ValueError:
            data["published_at"] = None
    return MetadataMatch(**data)


def _as_dict(match: MetadataMatch) -> dict:
    from dataclasses import asdict

    data = asdict(match)
    published = data.get("published_at")
    if isinstance(published, dt.datetime):
        data["published_at"] = published.isoformat()
    return data
