"""Aggregates every versioned API router under /api/v1."""

from fastapi import APIRouter

from trove.api.v1 import (
    activity,
    audiobooks,
    auth,
    authors,
    bookmarks,
    devices,
    drive,
    feeds,
    fonts,
    invites,
    items,
    koreader,
    libraries,
    media,
    metadata,
    music,
    music_details,
    music_links,
    mylibraries,
    oidc,
    podcasts,
    progress,
    remote,
    requests,
    series,
    shelves,
    signincode,
    sources,
    stats,
    tools,
    tracking,
    users,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(signincode.router)
api_router.include_router(oidc.router)
api_router.include_router(libraries.router)
api_router.include_router(items.router)
api_router.include_router(progress.router)
api_router.include_router(metadata.router)
api_router.include_router(devices.router)
api_router.include_router(media.router)
api_router.include_router(users.router)
api_router.include_router(invites.router)
api_router.include_router(podcasts.router)
api_router.include_router(requests.router)
api_router.include_router(koreader.router)
api_router.include_router(sources.router)
api_router.include_router(series.router)
api_router.include_router(shelves.router)
api_router.include_router(authors.router)
api_router.include_router(tools.router)
api_router.include_router(stats.router)
api_router.include_router(bookmarks.router)
api_router.include_router(feeds.router)
api_router.include_router(activity.router)
api_router.include_router(tracking.router)
api_router.include_router(audiobooks.router)
api_router.include_router(fonts.router)
api_router.include_router(mylibraries.router)
api_router.include_router(drive.router)
api_router.include_router(music.router)
api_router.include_router(music_details.router)
api_router.include_router(music_links.router)
api_router.include_router(remote.router)
