"""Instance settings for the built-in sources (where downloads go, keys, languages).

Stored encrypted in provider_connections under one reserved name, like the
service credentials, since some values (Anna's Archive key, download-client
passwords) are secrets.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import ProviderConnection

ROW = "cfg_sources"

DEFAULTS: dict[str, Any] = {
    # Destination libraries (ids). Their folders must be mounted read-write.
    "book_library_id": None,
    "audiobook_library_id": None,
    # Or a plain folder that isn't a library, when that's what was asked for.
    "book_folder": "",
    "audiobook_folder": "",
    "manga_library_id": None,
    # Manga (MangaDex)
    "manga_language": "en",
    "manga_data_saver": False,
    "manga_nsfw": False,
    # Mihon/Tachiyomi extensions via the embedded engine (starts when enabled).
    "extensions_enabled": False,
    # Books
    "book_languages": "en",
    "book_formats": "epub,azw3,mobi,pdf",
    # Comma-separated mirror base URLs, e.g. https://libgen.example. None ship by
    # default; the operator chooses.
    "libgen_mirrors": "",
    # Anna's Archive member fast downloads (optional).
    "annas_base_url": "",
    "annas_key": "",
    # Release sources, in priority order (top = tried / ranked first), and the
    # ones switched off. ids: annas_fast, libgen, prowlarr, audiobookbay, gutenberg.
    "source_order": "annas_fast,libgen,prowlarr,audiobookbay,gutenberg",
    "source_disabled": "",
    # Read language tags like [EN] / [BD FR] from release names when a source
    # gives no language, so they can be filtered.
    "detect_language_from_path": False,
    # AudiobookBay (audiobooks via qBittorrent)
    "abb_hostname": "",
    "abb_max_pages": 3,
    "abb_exact_phrase": False,
    "abb_rate_limit": 1.0,
    # Indexers + download clients (optional; mainly for audiobooks)
    "prowlarr_url": "",
    "prowlarr_api_key": "",
    "qbittorrent_url": "",
    # From qBittorrent 5.2 on; used instead of the username and password.
    "qbittorrent_api_key": "",
    "qbittorrent_username": "",
    "qbittorrent_password": "",
    "sabnzbd_url": "",
    "sabnzbd_api_key": "",
    # Where the download client writes, as seen from Trove (shared mount).
    "client_download_path": "/downloads",
    # Bookdrop: hold dropped/uploaded files for review instead of importing at once.
    "bookdrop_review": False,
    # Let every user upload chapters into series in libraries they can see
    # (otherwise only users given the "Upload chapters" permission, and admins).
    "chapter_upload_everyone": False,
    # Publisher sign-ins for the official chapter order of adult titles: the
    # browser Cookie header from a signed-in, age-verified account.
    "lezhin_cookie": "",
    "mrblue_cookie": "",
    # Google Drive for personal libraries: an OAuth client of the server's own.
    "google_client_id": "",
    "google_client_secret": "",
    # Music: a Spotify app (people's own playlists) and a Last.fm API account (sending plays).
    "spotify_client_id": "",
    "spotify_client_secret": "",
    "lastfm_api_key": "",
    "lastfm_api_secret": "",
    # The most one person's libraries may hold, in GB (0 = no limit).
    "own_library_limit_gb": 0,
    # Email (send to Kindle / Kobo / any e-reader address)
    "smtp_host": "",
    "smtp_port": "",
    "smtp_security": "starttls",
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    # Backups
    "backup_enabled": True,
    "backup_every_hours": 24,
    "backup_keep": 7,
    # Also copy each automatic backup to this folder inside the container
    # (mount a NAS or other disk there), so a lost data volume doesn't take
    # the backups with it. Blank = off.
    "backup_copy_to": "",
    # Notifications: one URL per line (Discord webhook, ntfy topic URL, or any
    # webhook that accepts JSON). Event switches below.
    "notify_urls": "",
    "notify_requests": True,
    "notify_new_chapters": True,
    "notify_new_episodes": False,
    "notify_imports": False,
}

SECRETS = {"google_client_secret", "spotify_client_secret", "lastfm_api_secret", "lezhin_cookie", "mrblue_cookie", "annas_key", "prowlarr_api_key", "qbittorrent_api_key", "qbittorrent_password", "sabnzbd_api_key", "smtp_password", "notify_urls"}


async def _row(session: AsyncSession) -> ProviderConnection | None:
    return await session.scalar(
        select(ProviderConnection).where(ProviderConnection.provider == ROW)
    )


async def load(session: AsyncSession) -> dict[str, Any]:
    row = await _row(session)
    stored: dict[str, Any] = {}
    if row and row.credentials:
        try:
            stored = json.loads(row.credentials) or {}
        except json.JSONDecodeError:
            stored = {}
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


def public(values: dict[str, Any]) -> dict[str, Any]:
    """Secrets become True/False (stored or not), never their value."""
    return {k: (bool(v) if k in SECRETS else v) for k, v in values.items()}


async def save(session: AsyncSession, patch: dict[str, Any]) -> dict[str, Any]:
    current = await load(session)
    for key, value in patch.items():
        if key not in DEFAULTS:
            continue
        if key in SECRETS and (value is None or value == "" or value is True):
            continue  # blank / unchanged secret keeps the stored one
        if key in SECRETS and value is False:
            value = ""  # explicit clear
        current[key] = value
    row = await _row(session) or ProviderConnection(provider=ROW)
    row.credentials = json.dumps(current)
    row.enabled = True
    session.add(row)
    await session.flush()
    return current


async def manga_library(session: AsyncSession, create: bool = True):
    """The library manga downloads go to.

    Uses the configured one if it still exists; otherwise picks the comics
    library at /library/manga (or the only comics library), and if there is
    none, creates /library/manga. The choice is saved.
    """
    from pathlib import Path

    from trove.models import Library, MediaType

    cfg = await load(session)
    library = await session.get(Library, cfg.get("manga_library_id") or 0)
    if library is not None and library.media_type == MediaType.COMIC:
        return library
    comics = list((await session.execute(
        select(Library).where(Library.media_type == MediaType.COMIC, Library.owner_id.is_(None)).order_by(Library.id)
    )).scalars())
    library = next((lib for lib in comics if Path(lib.path).name.lower() in ("manga", "manhwa")), None)
    if library is None and len(comics) == 1:
        library = comics[0]
    if library is None and create:
        root = Path("/library")
        if root.is_dir():
            folder = root / "manga"
            try:
                folder.mkdir(exist_ok=True)
            except OSError:
                folder = None
            if folder is not None:
                library = await session.scalar(select(Library).where(Library.path == str(folder.resolve())))
                if library is None:
                    library = Library(name="Manga & Manhwa", path=str(folder.resolve()),
                                      media_type=MediaType.COMIC, fetch_metadata=True)
                    session.add(library)
                    await session.flush()
    if library is not None:
        await save(session, {"manga_library_id": library.id})
    return library
