"""Podcast directory search, subscriptions and episode downloads."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trove import podcasts
from trove.api.deps import current_admin, current_user
from trove.db import get_session, session_scope
from trove.models import Item, Library, MediaFile, PodcastFeed, User

router = APIRouter(prefix="/podcasts", tags=["podcasts"])


class FeedIn(BaseModel):
    library_id: int | None = None  # defaults to the first podcast library
    feed_url: str
    auto_download: bool = False
    # Download now: nothing, the newest `download_count`, or every episode.
    download: str = "none"
    download_count: int = 3


class FeedPatch(BaseModel):
    auto_download: bool | None = None
    # Keep only the newest N downloaded episodes (0 = keep everything).
    keep_latest: int | None = None


async def _feed_out(session: AsyncSession, f: PodcastFeed) -> dict:
    count = (
        await session.scalar(select(func.count(Item.id)).where(Item.series_id == f.series_id))
        if f.series_id
        else 0
    )
    return {
        "id": f.id,
        "library_id": f.library_id,
        "series_id": f.series_id,
        "feed_url": f.feed_url,
        "title": f.title,
        "author": f.author,
        "description": f.description,
        "image_url": f.image_url,
        "auto_download": f.auto_download,
        "keep_latest": f.keep_latest or 0,
        "last_checked_at": f.last_checked_at,
        "last_error": f.last_error,
        "episodes": count or 0,
    }


@router.get("/search")
async def search(
    q: str = Query(..., min_length=1, max_length=200), _: User = Depends(current_user)
):
    try:
        return await podcasts.search_directory(q)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Podcast search failed: {exc}") from exc


@router.get("/feeds")
async def list_feeds(session: AsyncSession = Depends(get_session), _: User = Depends(current_user)):
    # The show with the newest episode first.
    newest = (
        select(func.max(func.coalesce(Item.published_at, Item.added_at)))
        .where(Item.series_id == PodcastFeed.series_id)
        .scalar_subquery()
    )
    rows = await session.execute(select(PodcastFeed).order_by(newest.is_(None), newest.desc(), PodcastFeed.title))
    return [await _feed_out(session, f) for f in rows.scalars()]


@router.get("/preview")
async def preview(
    feed_url: str = Query(..., max_length=2048), _: User = Depends(current_user)
):
    try:
        return await podcasts.preview(feed_url)
    except podcasts.PodcastError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/feeds", status_code=201)
async def add_feed(
    payload: FeedIn,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
):
    from trove.models import MediaType

    if payload.library_id:
        library = await session.get(Library, payload.library_id)
    else:
        library = await session.scalar(
            select(Library).where(Library.media_type == MediaType.PODCAST).order_by(Library.id)
        )
    if library is None:
        raise HTTPException(
            400, "Create a podcast library first (Settings → Libraries → Quick setup)"
        )
    try:
        feed = await podcasts.subscribe(session, library, payload.feed_url, payload.auto_download)
    except podcasts.PodcastError as exc:
        raise HTTPException(400, str(exc)) from exc
    await session.commit()
    background.add_task(
        podcasts.download_initial, feed.id, payload.download, payload.download_count
    )
    return await _feed_out(session, feed)


@router.patch("/feeds/{feed_id}")
async def update_feed(
    feed_id: int,
    payload: FeedPatch,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
):
    feed = await session.get(PodcastFeed, feed_id)
    if feed is None:
        raise HTTPException(404)
    if payload.auto_download is not None:
        feed.auto_download = payload.auto_download
    if payload.keep_latest is not None:
        feed.keep_latest = max(0, min(payload.keep_latest, 1000))
        await podcasts.cleanup(session, feed)
    await session.commit()
    return await _feed_out(session, feed)


@router.delete("/feeds/{feed_id}", status_code=204)
async def remove_feed(
    feed_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> None:
    """Unsubscribe. Downloaded files stay on disk; streamed-only episodes go."""
    feed = await session.get(PodcastFeed, feed_id)
    if feed is None:
        return
    if feed.series_id:
        rows = await session.execute(select(Item).where(Item.series_id == feed.series_id))
        for item in rows.scalars():
            has_file = await session.scalar(
                select(func.count(MediaFile.id)).where(MediaFile.item_id == item.id)
            )
            if not has_file:
                await session.delete(item)
    await session.delete(feed)
    await session.commit()


@router.post("/feeds/{feed_id}/refresh")
async def refresh_feed(
    feed_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(current_user)
):
    feed = await session.get(PodcastFeed, feed_id)
    if feed is None:
        raise HTTPException(404)
    added = await podcasts.refresh(session, feed)
    await session.commit()
    return {"added": added, **(await _feed_out(session, feed))}


async def _download(item_id: int) -> None:
    from trove import activity

    async with session_scope() as session:
        item = await session.get(Item, item_id)
        if item is not None:
            try:
                with activity.task("episode", "Downloading episode", item.title):
                    await podcasts.download_episode(session, item)
            except podcasts.PodcastError:
                import logging

                logging.getLogger(__name__).warning(
                    "episode %s download failed", item_id, exc_info=True
                )


@router.post("/episodes/{item_id}/download", status_code=202)
async def download(
    item_id: int,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
):
    item = await session.get(Item, item_id)
    if item is None or not item.enclosure_url:
        raise HTTPException(404, "No such episode")
    background.add_task(_download, item_id)
    return {"queued": True}


# -- OPML ------------------------------------------------------------------------


@router.get("/opml")
async def export_opml(session: AsyncSession = Depends(get_session), _: User = Depends(current_user)) -> Response:
    feeds = list((await session.execute(select(PodcastFeed).order_by(PodcastFeed.title))).scalars())
    return Response(
        podcasts.to_opml([(f.title, f.feed_url) for f in feeds]),
        media_type="text/x-opml",
        headers={"Content-Disposition": 'attachment; filename="trove-podcasts.opml"'},
    )


@router.post("/opml")
async def import_opml(
    request: Request,
    background: BackgroundTasks,
    library_id: int | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
) -> dict:
    """Subscribe to every feed in an OPML file (body = the file's bytes)."""
    from trove.models import MediaType

    body = await request.body()
    if len(body) > 5 * 1024 * 1024:
        raise HTTPException(413, "OPML file too big")
    try:
        urls = podcasts.parse_opml(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    library = (
        await session.get(Library, library_id)
        if library_id
        else await session.scalar(
            select(Library).where(Library.media_type == MediaType.PODCAST).order_by(Library.id)
        )
    )
    if library is None:
        raise HTTPException(400, "Create a podcast library first (Settings → Libraries → Quick setup)")
    background.add_task(podcasts.import_feeds, library.id, urls)
    return {"queued": len(urls)}
