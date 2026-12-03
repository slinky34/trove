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

import asyncio
import datetime as dt
import logging
import re

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from trove.config import get_settings
from trove.covers import store_cover
from trove.metadata import cache
from trove.metadata.base import MetadataMatch, ProviderError, ProviderUnavailable, score_match
from trove.metadata.free import client_for
from trove.metadata.hardcover import HardcoverClient
from trove.metadata.mangaupdates import MangaUpdatesClient
from trove.metadata.providers import (
    HARDCOVER,
    MANGAUPDATES,
    ProviderNotConnected,
    ProviderRegistry,
    list_specs,
    specs_for_media,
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
        # Provider failures during the last searches, for the UI ("Google Books
        # is rate-limiting: add an API key") instead of a silent "no matches".
        self.errors: list[str] = []

    # -- providers ---------------------------------------------------------

    async def library_sources(self, library_id: int | None) -> tuple[list[str] | None, bool]:
        """A library's own source order (None = the default for its type) and
        whether gaps are filled from the other sources."""
        if not library_id:
            return None, True
        from trove.models import Library

        lib = await self.session.get(Library, library_id)
        cfg = metadata_config(lib)
        return cfg.get("order"), bool(cfg.get("fill_gaps", True))

    async def providers_for(self, media_type: MediaType, user_id: int | None = None,
                            library_id: int | None = None) -> list[str]:
        """Usable providers for a media type, best first (the library's own
        order when it has one).

        Raises ProviderNotConnected only when none at all is usable, which the
        API turns into a 409 telling the user where to go.
        """
        usable = []
        order, _ = await self.library_sources(library_id)
        specs = specs_for_media(media_type)
        if order is not None:
            by_name = {sp.name: sp for sp in list_specs() if media_type in sp.media_types}
            specs = [by_name[n] for n in order if n in by_name]
        for spec in specs:
            try:
                await self.registry.require_usable(spec.name, user_id)
            except ProviderNotConnected:
                continue
            usable.append(spec.name)
        if not usable:
            raise ProviderNotConnected(
                f"No metadata provider is switched on for {media_type.value}s "
                "(Settings → Account & metadata)."
            )
        return usable

    async def provider_for(self, media_type: MediaType, user_id: int | None = None) -> str:
        return (await self.providers_for(media_type, user_id))[0]

    async def _search_one(self, provider: str, title: str, author: str | None, limit: int,
                          user_id: int | None, media_type: MediaType | None = None) -> list[MetadataMatch]:
        kind = media_type.value if media_type is not None and provider in ("itunes", "amazon") else ""
        key = cache.make_key("search", title.lower(), (author or "").lower(), limit, kind)
        cached = await cache.get(self.session, provider, key)
        if not cache.is_miss(cached):
            return [_from_dict(m) for m in cached] if cached else []
        try:
            if provider == MANGAUPDATES.name:
                async with MangaUpdatesClient() as client:
                    matches = await client.search(title, author, limit)
            elif provider == HARDCOVER.name:
                token = await self.registry.hardcover_token(user_id)
                async with HardcoverClient(token) as client:
                    matches = await client.search(title, author, limit)
            else:
                async with client_for(provider, await self.registry.credentials(provider), kind or None) as client:
                    matches = await client.search(title, author, limit)
        except ProviderNotConnected:
            return []
        except ProviderUnavailable as exc:
            # Not cached: the provider may be back in a minute, and caching a
            # transport failure as "no such book" would poison the library.
            log.warning("%s unavailable: %s", provider, exc)
            await self.registry.record_error(provider, str(exc))
            self.errors.append(_friendly(provider, str(exc)))
            return []
        except ProviderError as exc:
            log.warning("%s error: %s", provider, exc)
            await self.registry.record_error(provider, str(exc))
            self.errors.append(_friendly(provider, str(exc)))
            return []
        await cache.put(
            self.session, provider, key, [_as_dict(m) for m in matches] if matches else None
        )
        # Commit now: holding SQLite's write lock across the next provider's
        # network call blocked every other write (adding/removing libraries,
        # other searches) for as long as the lookups took.
        await self.session.commit()
        return matches

    async def get(self, provider: str, remote_id: str, user_id: int | None = None,
                  media_type: MediaType | None = None) -> MetadataMatch | None:
        await self.registry.require_usable(provider, user_id)
        if provider == MANGAUPDATES.name:
            async with MangaUpdatesClient() as client:
                return await client.get(remote_id)
        if provider == HARDCOVER.name:
            token = await self.registry.hardcover_token(user_id)
            async with HardcoverClient(token) as client:
                return await client.get(remote_id)
        kind = media_type.value if media_type is not None else None
        async with client_for(provider, await self.registry.credentials(provider), kind) as client:
            return await client.get(remote_id)

    # -- search ------------------------------------------------------------

    async def search(
        self,
        media_type: MediaType,
        title: str,
        author: str | None = None,
        limit: int = 5,
        user_id: int | None = None,
        provider: str | None = None,
        library_id: int | None = None,
        providers: list[str] | None = None,
        isbn: str | None = None,
    ) -> list[MetadataMatch]:
        """Results from every usable provider (or just `provider` / `providers`),
        best first. An ISBN is looked up exactly first."""
        names = await self.providers_for(media_type, user_id, library_id)
        if provider:
            names = [n for n in names if n == provider]
        if providers is not None:
            names = [n for n in names if n in providers]
        exact: list[MetadataMatch] = []
        clean_isbn = re.sub(r"[^0-9Xx]", "", isbn or "")
        if len(clean_isbn) == 13 and media_type != MediaType.COMIC:
            try:
                hit = await self._by_isbn(clean_isbn, user_id)
            except Exception:  # noqa: BLE001
                hit = None
            if hit and (providers is None or hit.provider in providers):
                exact.append(hit)
        query = search_title(title)
        await self.session.commit()  # release SQLite before the providers run side by side

        async def one(name: str) -> tuple[list[MetadataMatch], list[str]]:
            """Each provider with its own session, so they can run at the same time."""
            from trove.db import session_scope

            async with session_scope() as s:
                svc = EnrichmentService(s)
                try:
                    found = await asyncio.wait_for(
                        svc._search_one(name, query, author, limit, user_id, media_type), SEARCH_TIMEOUT)
                except TimeoutError:
                    return [], [f"{_PROVIDER_NAMES.get(name, name)} didn't answer within {SEARCH_TIMEOUT}s"]
                except Exception as exc:  # noqa: BLE001 - one provider never sinks the search
                    log.warning("%s search failed: %s", name, exc)
                    return [], [_friendly(name, str(exc))]
                return found, svc.errors

        out: list[MetadataMatch] = []
        for found, errors in await asyncio.gather(*(one(n) for n in names)):
            out.extend(found)
            self.errors.extend(errors)
        if not out and ":" in query and len(query.split(":", 1)[0].strip()) >= 3:
            # "Orc's Craving: Monster Mate Hunt": the part after the colon is
            # often the series, which stores don't have in the title. Try without.
            query = query.split(":", 1)[0].strip()
            for found, errors in await asyncio.gather(*(one(n) for n in names)):
                out.extend(found)
                self.errors.extend(errors)
        if query != title:
            for m in out:  # score against what the user typed, not the shortened query
                m.confidence = max(m.confidence, score_match(title, m.title))
        # Stable sort keeps provider priority among equally good matches.
        order = {n: i for i, n in enumerate(names)}
        ranked = sorted(out, key=lambda m: (-round(m.confidence, 2), order.get(m.provider, 99)))
        seen = {(m.provider, m.remote_id) for m in exact}
        return exact + [m for m in ranked if (m.provider, m.remote_id) not in seen]

    async def match_item(self, item: Item, user_id: int | None = None) -> MetadataMatch | None:
        """Best record for an item: ISBN first, then each provider in priority
        order until one gives a confident match."""
        if item.media_type != MediaType.COMIC and item.isbn13:
            match = await self._by_isbn(item.isbn13, user_id)
            if match:
                return match

        title = (
            item.series.name if (item.series and item.media_type == MediaType.COMIC) else item.title
        )
        author = next((a.name for a in item.authors), None)
        best: MetadataMatch | None = None
        names = await self.providers_for(item.media_type, user_id, item.library_id)
        _, fill_gaps = await self.library_sources(item.library_id)
        for i, name in enumerate(names):
            matches = await self._search_one(name, title, author, 5, user_id, item.media_type)
            if not matches:
                continue
            top = max(matches, key=lambda m: m.confidence)
            if top.confidence >= AUTO_APPLY_THRESHOLD:
                # A confident hit from a higher-priority provider wins; fetch the
                # full record where the search result is thin.
                if name in ("openlibrary", "amazon"):
                    full = await self.get(name, top.remote_id, user_id, item.media_type)
                    if full:
                        full.confidence = top.confidence
                        top = full
                if fill_gaps:
                    await self._fill_gaps(top, names[i + 1:], title, author, user_id, item.media_type)
                return top
            if best is None or top.confidence > best.confidence:
                best = top
        return best

    async def _fill_gaps(self, match: MetadataMatch, others: list[str], title: str, author: str | None,
                         user_id: int | None, media_type: MediaType) -> None:
        """Fill what the chosen match lacks (cover, description, publisher…) from
        the next sources in order, taking only their confident matches."""
        fields = ("description", "cover_url", "publisher", "published_at", "page_count", "isbn13",
                  "language", "series_name", "series_index", "duration_seconds")
        for name in others:
            missing = [f for f in fields if getattr(match, f) in (None, "", 0)] + (["tags"] if not match.tags else [])
            if not missing:
                return
            try:
                matches = await self._search_one(name, title, author, 5, user_id, media_type)
            except (ProviderNotConnected, ProviderUnavailable):
                continue
            hits = [m for m in matches or [] if m.confidence >= AUTO_APPLY_THRESHOLD]
            if not hits:
                continue
            other = max(hits, key=lambda m: m.confidence)
            for f in missing:
                value = getattr(other, f)
                if value not in (None, "", 0, []):
                    setattr(match, f, value)
                    match.extra.setdefault("filled_from", {})[f] = name

    async def _by_isbn(self, isbn13: str, user_id: int | None) -> MetadataMatch | None:
        for provider in (HARDCOVER.name, "googlebooks"):
            key = cache.make_key("isbn", isbn13)
            cached = await cache.get(self.session, provider, key)
            if not cache.is_miss(cached):
                if cached:
                    return _from_dict(cached)
                continue
            try:
                await self.registry.require_usable(provider, user_id)
                if provider == HARDCOVER.name:
                    token = await self.registry.hardcover_token(user_id)
                    async with HardcoverClient(token) as client:
                        match = await client.get_by_isbn(isbn13)
                else:
                    async with client_for(provider, await self.registry.credentials(provider)) as client:
                        match = await client.get_by_isbn(isbn13)
            except ProviderNotConnected:
                continue
            except ProviderError as exc:
                log.warning("%s isbn lookup failed: %s", provider, exc)
                await self.registry.record_error(provider, str(exc))
                continue
            await cache.put(self.session, provider, key, _as_dict(match) if match else None)
            await self.session.commit()
            if match:
                match.confidence = 1.0
                return match
        return None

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
            from trove.scanner.parsers.base import sort_title_for

            item.title = match.title
            item.sort_title = sort_title_for(match.title)

        if match.provider == HARDCOVER.name:
            item.hardcover_id = match.remote_id
            edition_id = match.extra.get("edition_id")
            if edition_id:
                item.hardcover_edition_id = str(edition_id)
        elif match.provider == MANGAUPDATES.name:
            item.mangaupdates_id = match.remote_id
        elif match.provider == "audible":
            item.asin = match.remote_id[:20]
        item.metadata_source = f"{match.provider}:{match.remote_id}"[:128]

        await self._apply_credits(item, match, replace=force)
        await self._apply_tags(item, match)
        await self._apply_series(item, match)

        if fetch_cover and match.cover_url and (force or not item.cover_path):
            data = await fetch_image(match.cover_url)
            if data:
                item.cover_path = store_cover(item.uuid, data, ".jpg")
        if fetch_cover and not item.cover_path:
            # The best match often has no artwork (common with Google Books and
            # Open Library); look elsewhere rather than leave a blank card.
            await self.find_cover(item, exclude=match.provider)

        item.metadata_fetched_at = dt.datetime.now(dt.UTC)
        self.session.add(item)
        return True

    async def find_cover(self, item: Item, user_id: int | None = None, exclude: str | None = None) -> bool:
        """Give an item without a cover one: Open Library by ISBN first (free,
        exact), then a confident match from any other provider that has artwork."""
        if item.cover_path:
            return True
        isbn = item.isbn13
        if isbn and item.media_type != MediaType.COMIC:
            data = await fetch_image(f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg?default=false")
            if data:
                item.cover_path = store_cover(item.uuid, data, ".jpg")
                self.session.add(item)
                return True
        title = item.series.name if (item.series and item.media_type == MediaType.COMIC) else item.title
        author = next((a.name for a in item.authors), None)
        try:
            providers = await self.providers_for(item.media_type, user_id, item.library_id)
        except ProviderNotConnected:
            return False
        for name in providers:
            if name == exclude:
                continue
            try:
                matches = await self._search_one(name, title, author, 5, user_id, item.media_type)
            except (ProviderNotConnected, ProviderUnavailable):
                continue
            for m in sorted(matches or [], key=lambda m: m.confidence, reverse=True):
                if m.confidence < AUTO_APPLY_THRESHOLD or not m.cover_url:
                    continue
                data = await fetch_image(m.cover_url)
                if data:
                    item.cover_path = store_cover(item.uuid, data, ".jpg")
                    self.session.add(item)
                    return True
        return False

    async def fill_missing_covers(self, library_id: int | None = None, limit: int = 500) -> int:
        """Find covers for books/audiobooks that still have none (e.g. matched
        before cover fallback existed). Returns how many got one."""
        where = [Item.cover_path.is_(None), Item.media_type.in_((MediaType.BOOK, MediaType.AUDIOBOOK))]
        if library_id is not None:
            where.append(Item.library_id == library_id)
        rows = await self.session.execute(
            select(Item).where(*where)
            .options(selectinload(Item.credits).selectinload(ItemCredit.author), selectinload(Item.series))
            .limit(limit)
        )
        found = 0
        for item in rows.scalars():
            try:
                if await self.find_cover(item):
                    found += 1
                    await self.session.commit()
            except ProviderUnavailable as exc:
                log.warning("stopping cover search early: %s", exc)
                break
        return found

    async def _apply_credits(self, item: Item, match: MetadataMatch, replace: bool = False) -> None:
        wanted = (
            [(n, "author") for n in match.authors]
            + [(n, "artist") for n in match.artists]
            + [(n, "narrator") for n in match.narrators]
        )
        if not wanted:
            return
        if replace:
            # A hand-picked match replaces the people credited, role by role.
            roles = {role for _, role in wanted}
            for credit in list(item.credits):
                if credit.role in roles or (credit.role == "writer" and "author" in roles):
                    await self.session.delete(credit)
                    item.credits.remove(credit)
            await self.session.flush()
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

        if match.provider in (MANGAUPDATES.name, "anilist"):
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
        self, library_id: int, user_id: int | None = None, limit: int = 200,
        refresh: bool = False, task: dict | None = None, item_ids: list[int] | None = None,
    ) -> int:
        """Enrich items that have never been matched (or, with `refresh`, every
        unlocked item). Bounded per run so one call cannot burn a provider quota."""
        from trove import activity

        where = [Item.metadata_locked.is_(False)]
        if item_ids is not None:
            where.append(Item.id.in_(item_ids))
        else:
            where.append(Item.library_id == library_id)
        if not refresh:
            where.append(Item.metadata_fetched_at.is_(None))
        rows = await self.session.execute(
            select(Item)
            .where(*where)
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
        items = list(rows.scalars())
        for n, item in enumerate(items, 1):
            activity.check(task)
            if task is not None:
                task["progress"] = (n, len(items))
            try:
                match = await self.match_item(item, user_id)
            except ProviderNotConnected:
                # Nothing to do until the operator connects a provider; surface
                # it to the caller rather than stamping every item as "tried".
                raise
            except ProviderUnavailable as exc:
                log.warning("stopping enrichment early: %s", exc)
                break
            if match and await self.apply(item, match, force=refresh and match.confidence >= AUTO_APPLY_THRESHOLD):
                applied += 1
            else:
                # Stamp it either way so the next run does not retry forever.
                item.metadata_fetched_at = dt.datetime.now(dt.UTC)
                self.session.add(item)
            await self.session.commit()
        return applied


# Seconds one provider may take to answer a search before it's skipped.
SEARCH_TIMEOUT = 25

def provider_label(name: str) -> str:
    return _PROVIDER_NAMES.get(name, name.title())


_PROVIDER_NAMES = {"googlebooks": "Google Books", "openlibrary": "Open Library", "audible": "Audible",
                   "anilist": "AniList", "hardcover": "Hardcover", "mangaupdates": "MangaUpdates",
                   "amazon": "Amazon", "itunes": "Apple Books", "comicvine": "ComicVine", "mangadex": "MangaDex",
                   "audnexus": "Audnexus"}


def _friendly(provider: str, error: str) -> str:
    name = _PROVIDER_NAMES.get(provider, provider)
    if "429" in error:
        if provider == "googlebooks":
            return (f"{name} is rate-limiting this server. Add a free Google Books API key in "
                    "Settings → Account & metadata to fix it.")
        return f"{name} is rate-limiting this server; try again in a few minutes."
    return f"{name} couldn't be searched: {error}"


async def fetch_image(url: str, timeout: float = 20.0) -> bytes | None:
    """Download a cover image. Only public addresses (every redirect checked)
    and at most COVER_MAX_BYTES, so a URL can't be used to reach internal
    services or fill memory."""
    import html

    from trove import __version__
    from trove.safety import UnsafeURL, stream_public

    # Links copied out of a web page often carry "&amp;" for "&".
    url = html.unescape(url.strip())
    # Some image CDNs refuse httpx's default user agent; name ourselves instead.
    headers = {
        "user-agent": f"Trove/{__version__} (+https://github.com/slinky34/trove)",
        "accept": "image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            return await stream_public(client, url, COVER_MAX_BYTES) or None
    except UnsafeURL as exc:
        log.info("cover fetch refused for %s: %s", url, exc)
        return None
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


def metadata_config(library) -> dict:
    """A library's metadata source settings: {"order": [...] | None, "fill_gaps": bool}."""
    import json

    raw = getattr(library, "metadata_sources", None) if library is not None else None
    try:
        cfg = json.loads(raw) if raw else {}
    except (TypeError, json.JSONDecodeError):
        cfg = {}
    return cfg if isinstance(cfg, dict) else {}


def search_title(title: str) -> str:
    """What to send to providers for a long store-style title: drop a trailing
    "(Series Name Book 1)" and the marketing subtitle after a colon, which make
    catalogue searches slow and miss ("Alpha Inmates' Omega Hucow: A Reverse
    Harem Romance … (… Book 1)" → "Alpha Inmates' Omega Hucow")."""
    # Leading series numbers from file names: "1 - Orc's Craving", "01. Title", "Book 2: Title".
    t = re.sub(r"^\s*(?:(?:book|vol\.?|volume|#)\s*)?\d{1,3}(?:\.\d)?\s*[-–—.:)]\s+", "", title, flags=re.I)
    t = re.sub(r"\s*[\(\[][^\)\]]*\b(book|vol\.?|volume|part|series)\b[^\)\]]*[\)\]]\s*$", "", t, flags=re.I).strip()
    if ":" in t and len(t) > 40:
        head = t.split(":", 1)[0].strip()
        if len(head) >= 3:
            t = head
    return t or title
