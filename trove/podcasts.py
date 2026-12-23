"""Podcast subscriptions: find shows, read RSS feeds, download episodes.

A podcast library is the one library type Trove writes into: downloaded
episodes go to `<library>/<show>/<episode>.<ext>`, so mount that folder
read-write. Episodes are listed as soon as a feed is read and stream straight
from the publisher until they are downloaded.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import email.utils
import logging
import re
import uuid as uuidlib
from pathlib import Path
from urllib.parse import urlparse

import httpx
from defusedxml import ElementTree as ET
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.covers import store_cover
from trove.models import Item, Library, MediaFile, MediaType, PodcastFeed, Series
from trove.scanner.parsers.base import sort_title_for

log = logging.getLogger(__name__)
UA = "Trove/0.2 (+self-hosted podcast client)"
TIMEOUT = httpx.Timeout(30.0, read=120.0)
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
_EXT_BY_TYPE = {
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".aac",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/flac": ".flac",
}


class PodcastError(Exception):
    pass


def _safe_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise PodcastError("Enter an http(s) feed URL")
    return url.strip()


def _safe_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name).strip(" .")
    return re.sub(r"\s+", " ", cleaned)[:150] or "Untitled"


async def search_directory(term: str, limit: int = 25) -> list[dict]:
    """Apple's public podcast directory (what Audiobookshelf uses)."""
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}) as client:
        r = await client.get(
            "https://itunes.apple.com/search",
            params={"media": "podcast", "term": term[:200], "limit": limit},
        )
        r.raise_for_status()
        results = r.json().get("results", [])
    return [
        {
            "title": x.get("collectionName") or x.get("trackName"),
            "author": x.get("artistName"),
            "feed_url": x.get("feedUrl"),
            "cover": x.get("artworkUrl600") or x.get("artworkUrl100"),
            "genre": x.get("primaryGenreName"),
            "episodes": x.get("trackCount"),
        }
        for x in results
        if x.get("feedUrl")
    ]


def _text(el, path: str) -> str | None:
    found = el.find(path)
    return found.text.strip() if found is not None and found.text else None


def parse_feed(xml: bytes) -> dict:
    try:
        root = ET.fromstring(xml)
    except Exception as exc:  # noqa: BLE001
        raise PodcastError(f"That doesn't look like a podcast feed: {exc}") from exc
    channel = root.find("channel")
    if channel is None:
        raise PodcastError("That doesn't look like an RSS podcast feed")
    image = None
    itunes_image = channel.find(f"{ITUNES}image")
    if itunes_image is not None:
        image = itunes_image.get("href")
    image = image or _text(channel, "image/url")
    episodes = []
    for it in channel.findall("item"):
        enc = it.find("enclosure")
        if enc is None or not enc.get("url"):
            continue
        published = None
        raw_date = _text(it, "pubDate")
        if raw_date:
            try:
                published = email.utils.parsedate_to_datetime(raw_date)
                if published.tzinfo is None:
                    published = published.replace(tzinfo=dt.UTC)
            except (TypeError, ValueError):
                published = None
        duration = _parse_duration(_text(it, f"{ITUNES}duration"))
        ep_image = it.find(f"{ITUNES}image")
        episodes.append(
            {
                "guid": (_text(it, "guid") or enc.get("url"))[:1024],
                "title": _text(it, "title") or "Untitled episode",
                "description": _text(it, "description") or _text(it, f"{ITUNES}summary"),
                "url": enc.get("url"),
                "type": enc.get("type") or "audio/mpeg",
                "published": published,
                "duration": duration,
                "episode": _text(it, f"{ITUNES}episode"),
                "image": ep_image.get("href") if ep_image is not None else None,
            }
        )
    return {
        "title": _text(channel, "title") or "Untitled podcast",
        "author": _text(channel, f"{ITUNES}author"),
        "description": _text(channel, "description") or _text(channel, f"{ITUNES}summary"),
        "image": image,
        "episodes": episodes,
    }


def _parse_duration(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parts = [float(p) for p in value.strip().split(":")]
    except ValueError:
        return None
    total = 0.0
    for p in parts:
        total = total * 60 + p
    return total or None


MAX_FEED_BYTES = 25 * 1024 * 1024
MAX_EPISODE_BYTES = 4 * 1024 * 1024 * 1024


async def _fetch(url: str) -> bytes:
    """Feeds and artwork: public addresses only, size-capped."""
    from trove.safety import UnsafeURL, stream_public

    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}) as client:
        try:
            return await stream_public(client, url, MAX_FEED_BYTES)
        except UnsafeURL as exc:
            raise PodcastError(str(exc)) from exc


async def subscribe(
    session: AsyncSession, library: Library, feed_url: str, auto_download: bool = False
) -> PodcastFeed:
    if library.media_type != MediaType.PODCAST:
        raise PodcastError("Pick a podcast library")
    feed_url = _safe_url(feed_url)
    existing = await session.scalar(
        select(PodcastFeed).where(
            PodcastFeed.library_id == library.id, PodcastFeed.feed_url == feed_url
        )
    )
    if existing:
        return existing
    try:
        data = parse_feed(await _fetch(feed_url))
    except httpx.HTTPError as exc:
        raise PodcastError(f"Couldn't download that feed: {exc}") from exc
    series = await session.scalar(
        select(Series).where(Series.library_id == library.id, Series.name == data["title"][:512])
    )
    if series is None:
        series = Series(
            library_id=library.id,
            name=data["title"][:512],
            sort_name=sort_title_for(data["title"])[:512],
            description=data["description"],
            folder_path=str(Path(library.path) / _safe_name(data["title"])),
        )
        session.add(series)
        await session.flush()
    feed = PodcastFeed(
        library_id=library.id,
        series_id=series.id,
        feed_url=feed_url,
        title=data["title"][:512],
        author=(data["author"] or "")[:255] or None,
        description=data["description"],
        image_url=data["image"],
        auto_download=auto_download,
    )
    session.add(feed)
    await session.flush()
    await _apply(session, feed, library, series, data, first=True)
    return feed


async def refresh(session: AsyncSession, feed: PodcastFeed) -> int:
    library = await session.get(Library, feed.library_id)
    series = await session.get(Series, feed.series_id) if feed.series_id else None
    if library is None or series is None:
        return 0
    try:
        data = parse_feed(await _fetch(feed.feed_url))
    except (httpx.HTTPError, PodcastError) as exc:
        feed.last_error = str(exc)[:1000]
        feed.last_checked_at = dt.datetime.now(dt.UTC)
        return 0
    return await _apply(session, feed, library, series, data, first=False)


async def _apply(
    session: AsyncSession,
    feed: PodcastFeed,
    library: Library,
    series: Series,
    data: dict,
    first: bool,
) -> int:
    known = set(
        (await session.execute(select(Item.guid).where(Item.series_id == series.id))).scalars()
    )
    cover_rel = series.cover_path
    if data.get("image") and not cover_rel:
        try:
            cover_rel = store_cover(f"podcast-{feed.id}", await _fetch(data["image"]), ".jpg")
            series.cover_path = cover_rel
        except Exception:  # noqa: BLE001 - a missing cover is not worth failing over
            cover_rel = None
    new_items = []
    for ep in data["episodes"]:
        if ep["guid"] in known:
            continue
        item = Item(
            library_id=library.id,
            series_id=series.id,
            media_type=MediaType.PODCAST,
            uuid=str(uuidlib.uuid4()),
            title=ep["title"][:1024],
            sort_title=ep["title"][:1024],
            description=ep["description"],
            published_at=ep["published"],
            duration_seconds=ep["duration"],
            guid=ep["guid"],
            enclosure_url=ep["url"][:2048],
            cover_path=cover_rel,
            added_at=ep["published"] or dt.datetime.now(dt.UTC),
            series_index=float(ep["episode"]) if (ep["episode"] or "").isdigit() else None,
            credits=[],
            tags=[],
            files=[],
        )
        session.add(item)
        new_items.append(item)
    feed.last_checked_at = dt.datetime.now(dt.UTC)
    feed.last_error = None
    # Saved now: downloads take minutes, and nothing else could save in the meantime.
    await session.commit()
    # Auto-download only what is new since subscribing, never a whole back catalogue.
    if feed.auto_download and not first:
        for item in new_items:
            try:
                await download_episode(session, item)
                await session.commit()
            except PodcastError as exc:
                log.warning("auto-download failed for %s: %s", item.title, exc)
    if new_items and not first:
        from trove.notify import notify

        latest = new_items[0].title
        notify("episodes", f"New episode{'s' if len(new_items) != 1 else ''}: {feed.title}",
               latest if len(new_items) == 1 else f"{latest} (+{len(new_items) - 1} more)",
               f"/podcasts/{feed.id}")
    return len(new_items)


async def download_episode(session: AsyncSession, item: Item) -> MediaFile:
    if not item.enclosure_url:
        raise PodcastError("This episode has no audio link")
    library = await session.get(Library, item.library_id)
    series = await session.get(Series, item.series_id) if item.series_id else None
    folder = Path(library.path) / _safe_name(series.name if series else "Podcast")
    url = _safe_url(item.enclosure_url)
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix not in (".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".m4b"):
        suffix = ".mp3"
    date = item.published_at.strftime("%Y-%m-%d ") if item.published_at else ""
    target = folder / f"{date}{_safe_name(item.title)}{suffix}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        from trove.safety import UnsafeURL, stream_public

        async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}) as client:
            try:
                with tmp.open("wb") as fh:
                    await stream_public(client, url, MAX_EPISODE_BYTES, sink=fh)
            except UnsafeURL as exc:
                tmp.unlink(missing_ok=True)
                raise PodcastError(f"Download refused: {exc}") from exc
        await asyncio.to_thread(tmp.replace, target)
    except PermissionError as exc:
        raise PodcastError(
            f"Can't write to {folder}. Mount the podcast library read-write (no :ro)."
        ) from exc
    except (httpx.HTTPError, OSError) as exc:
        raise PodcastError(f"Download failed: {exc}") from exc

    duration = item.duration_seconds
    try:
        from trove.scanner.parsers.audio import AudioParser

        parsed = await asyncio.to_thread(AudioParser().parse_group, [target])
        duration = parsed.duration_seconds or duration
    except Exception:  # noqa: BLE001
        pass
    stat = target.stat()
    media_file = MediaFile(
        item_id=item.id,
        path=str(target),
        fmt=suffix.lstrip("."),
        size_bytes=stat.st_size,
        mtime=stat.st_mtime,
        sequence=0,
        duration_seconds=duration,
    )
    item.duration_seconds = duration
    session.add_all([media_file, item])
    await session.flush()
    return media_file


async def cleanup(session: AsyncSession, feed: PodcastFeed) -> int:
    """Delete downloaded audio beyond the newest `keep_latest` episodes.

    The episode stays listed (it can be streamed or downloaded again)."""
    keep = feed.keep_latest or 0
    if keep <= 0 or not feed.series_id:
        return 0
    rows = (
        await session.execute(
            select(MediaFile, Item)
            .join(Item, Item.id == MediaFile.item_id)
            .where(Item.series_id == feed.series_id)
            .order_by(Item.published_at.desc().nulls_last(), Item.added_at.desc())
        )
    ).all()
    removed = 0
    for mf, _item in rows[keep:]:
        try:
            Path(mf.path).unlink(missing_ok=True)
        except OSError as exc:
            log.warning("couldn't delete %s: %s", mf.path, exc)
            continue
        await session.delete(mf)
        removed += 1
    if removed:
        log.info("podcast %s: removed %d old download(s)", feed.title, removed)
    return removed


def to_opml(feeds: list[tuple[str, str]]) -> bytes:
    from xml.sax.saxutils import quoteattr

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<opml version="2.0"><head><title>Trove podcasts</title></head><body>',
    ]
    for title, url in feeds:
        lines.append(f'  <outline type="rss" text={quoteattr(title)} title={quoteattr(title)} xmlUrl={quoteattr(url)}/>')
    lines.append("</body></opml>")
    return "\n".join(lines).encode()


def parse_opml(data: bytes) -> list[str]:
    from defusedxml import ElementTree as SafeET

    try:
        root = SafeET.fromstring(data)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Not a valid OPML file: {exc}") from exc
    urls = []
    for el in root.iter("outline"):
        url = el.get("xmlUrl") or el.get("xmlurl")
        if url and url.startswith(("http://", "https://")) and url not in urls:
            urls.append(url)
    if not urls:
        raise ValueError("No podcast feeds found in that file")
    return urls[:1000]


async def import_feeds(library_id: int, urls: list[str]) -> None:
    from trove.db import session_scope

    async with session_scope() as session:
        library = await session.get(Library, library_id)
        if library is None:
            return
        for url in urls:
            try:
                await subscribe(session, library, url)
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                log.warning("OPML import of %s failed: %s", url, exc)


async def refresh_all() -> None:
    from trove.db import session_scope

    async with session_scope() as session:
        feeds = list((await session.execute(select(PodcastFeed))).scalars())
        for feed in feeds:
            try:
                added = await refresh(session, feed)
                if added:
                    log.info("podcast %s: %d new episode(s)", feed.title, added)
                await session.commit()
                if await cleanup(session, feed):
                    await session.commit()
            except Exception:  # noqa: BLE001
                log.exception("refreshing podcast %s failed", feed.title)
                await session.rollback()


async def preview(feed_url: str, limit: int = 100) -> dict:
    """Read a feed without subscribing, for the "add podcast" dialog."""
    try:
        data = parse_feed(await _fetch(_safe_url(feed_url)))
    except httpx.HTTPError as exc:
        raise PodcastError(f"Couldn't download that feed: {exc}") from exc
    episodes = [
        {
            "title": e["title"],
            "published": e["published"].isoformat() if e["published"] else None,
            "duration": e["duration"],
            "description": re.sub(r"<[^>]+>", " ", e["description"] or "")[:400],
        }
        for e in data["episodes"][:limit]
    ]
    return {
        "title": data["title"],
        "author": data["author"],
        "description": re.sub(r"<[^>]+>", " ", data["description"] or "").strip(),
        "image": data["image"],
        "episode_count": len(data["episodes"]),
        "episodes": episodes,
    }


async def download_initial(feed_id: int, mode: str, count: int) -> None:
    """After subscribing: download none, the latest `count`, or all episodes."""
    from trove.db import session_scope

    if mode not in ("latest", "all"):
        return
    async with session_scope() as session:
        feed = await session.get(PodcastFeed, feed_id)
        if feed is None or feed.series_id is None:
            return
        stmt = (
            select(Item)
            .where(Item.series_id == feed.series_id, Item.enclosure_url.is_not(None))
            .order_by(Item.added_at.desc())
        )
        if mode == "latest":
            stmt = stmt.limit(max(1, min(count, 500)))
        items = list((await session.execute(stmt)).scalars())
        from trove import activity

        with activity.task("episode", f"Downloading {feed.title}", f"{len(items)} episode(s)") as t:
            for n, item in enumerate(items):
                t["progress"] = (n, len(items))
                try:
                    await download_episode(session, item)
                    await session.commit()
                except PodcastError as exc:
                    log.warning("download of %s failed: %s", item.title, exc)
