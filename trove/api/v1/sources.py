"""Built-in sources: settings, followed manga, and book downloads in flight."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.api.deps import current_admin, current_user, current_user_or_query_token
from trove.db import get_session
from trove.models import Library, SourceFollow, User
from trove.safety import UNTRUSTED_MEDIA_HEADERS, image_type
from trove.sources import manga as manga_dl
from trove.sources import settings as source_settings

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("/settings")
async def get_settings_(
    session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
):
    return source_settings.public(await source_settings.load(session))


class DownloadFolderIn(BaseModel):
    key: str  # book_library_id | audiobook_library_id | manga_library_id
    path: str
    # What to do with a folder that isn't a library: make it one, scanned and watched
    # (True), only save there (False), or say so and change nothing (None).
    make_library: bool | None = True


@router.post("/download-folder")
async def set_download_folder(
    body: DownloadFolderIn,
    background: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
):
    """Send one kind of download to a server folder.

    A folder that already is a library selects that library. A folder outside every
    library becomes a new library of the right type, so what lands there shows up,
    unless the caller asked for something else (see make_library)."""
    import os
    from pathlib import Path

    from trove.api.v1.libraries import run_scan
    from trove.models import MediaType

    kinds = {"book_library_id": (MediaType.BOOK, "Ebooks"), "audiobook_library_id": (MediaType.AUDIOBOOK, "Audiobooks"),
             "manga_library_id": (MediaType.COMIC, "Manga")}
    if body.key not in kinds:
        raise HTTPException(400, "Unknown download type")
    media, label = kinds[body.key]
    folder = Path(body.path.strip() or "/")
    if not folder.is_absolute() or not folder.is_dir():
        raise HTTPException(400, f"Trove can't see a folder at {body.path}. Mount it in the container first.")
    if not os.access(folder, os.W_OK):
        raise HTTPException(400, f"Trove can't write to {folder}. Mount it read-write and check PUID/PGID.")
    folder = folder.resolve()
    created = False
    library = None
    for lib in (await session.scalars(select(Library))).all():
        root = Path(lib.path).resolve()
        if root == folder:
            library = lib
        elif root in folder.parents:
            raise HTTPException(400, f"That folder is inside the {lib.name} library. Pick {root} itself, "
                                     "or a folder outside it.")
        elif folder in root.parents:
            raise HTTPException(400, f"The {lib.name} library ({root}) is inside that folder. Pick a folder "
                                     "of its own.")
    if library is not None and library.media_type != media:
        raise HTTPException(400, f"{folder} is the {library.name} library, which holds "
                                 f"{library.media_type.value}s, not {media.value}s.")
    if library is None and body.make_library is None:
        return {"library_id": None, "name": folder.name or label, "path": str(folder), "created": False,
                "ask": True, "settings": None}
    plain = {"book_library_id": "book_folder", "audiobook_library_id": "audiobook_folder"}.get(body.key)
    if library is None and body.make_library is False:
        if plain is None:
            raise HTTPException(400, "Manga needs a library, so Trove can keep track of its chapters.")
        values = await source_settings.save(session, {body.key: None, plain: str(folder)})
        await session.commit()
        return {"library_id": None, "name": folder.name or label, "path": str(folder), "created": False,
                "ask": False, "settings": source_settings.public(values)}
    if library is None:
        library = Library(name=folder.name or label, path=str(folder), media_type=media, fetch_metadata=True)
        session.add(library)
        await session.flush()
        created = True
    values = await source_settings.save(session, {body.key: library.id, **({plain: ""} if plain else {})})
    await session.commit()
    if created:
        background.add_task(run_scan, library.id)
    if body.key == "manga_library_id" and values.get("extensions_enabled"):
        from trove.extensions.runtime import start_if_enabled

        background.add_task(start_if_enabled)
    return {"library_id": library.id, "name": library.name, "path": str(folder), "created": created, "ask": False,
            "settings": source_settings.public(values)}


@router.put("/settings")
async def put_settings(
    body: dict[str, Any],
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
):
    for key in ("book_library_id", "audiobook_library_id", "manga_library_id"):
        if body.get(key):
            lib = await session.get(Library, int(body[key]))
            if lib is None:
                raise HTTPException(400, f"No library with id {body[key]}")
    # A plain folder is set, and checked, by /download-folder. Here it can only be cleared.
    for key, plain in (("book_library_id", "book_folder"), ("audiobook_library_id", "audiobook_folder")):
        if body.get(key):
            body[plain] = ""
        elif body.get(plain):
            del body[plain]
    from trove.officialorder import clean_cookie

    for key, site in (("lezhin_cookie", "Lezhin"), ("mrblue_cookie", "Mr.Blue")):
        if isinstance(body.get(key), str) and body[key].strip():
            try:
                body[key] = clean_cookie(body[key])
            except ValueError:
                raise HTTPException(
                    400,
                    f"That doesn't look like a {site} cookie. Copy the Cookie request header "
                    f"(name=value; name2=value2…) from the site's page in your browser's dev tools.",
                ) from None
    copy_to = body.get("backup_copy_to")
    if isinstance(copy_to, str) and copy_to.strip():
        from pathlib import Path

        folder = Path(copy_to.strip())
        if not folder.is_absolute() or not folder.is_dir():
            raise HTTPException(400, f"Trove can't see a folder at {copy_to.strip()}. Mount it in the container first.")
        body["backup_copy_to"] = str(folder)
    values = await source_settings.save(session, body)
    await session.commit()
    if values.get("extensions_enabled") and "manga_library_id" in body:
        import asyncio

        from trove.extensions.runtime import start_if_enabled

        # Restarts the engine if the manga folder changed.
        asyncio.get_running_loop().create_task(start_if_enabled())
    return source_settings.public(values)


@router.post("/test/{name}")
async def test_source(
    name: str, session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
):
    from trove.sources import books

    cfg = await source_settings.load(session)
    try:
        return {"ok": True, "detail": await books.test(cfg, name)}
    except books.BookSourceError as exc:
        return {"ok": False, "detail": str(exc)}


def _follow_out(f: SourceFollow) -> dict[str, Any]:
    done = manga_dl.downloaded_count(f)
    return {
        "id": f.id,
        "title": f.title,
        "source": f.source,
        "source_id": f.source_id,
        "language": f.language,
        "cover_url": f.cover_url,
        "folder": f.folder,
        "auto_update": f.auto_update,
        "downloaded": done,
        "total": f.total_chapters,
        "state": f.state,
        "last_checked_at": f.last_checked_at,
        "last_error": f.last_error,
        "library_id": f.library_id,
        "download_mode": f.download_mode,
        "series_id": f.series_id,
    }


@router.get("/follows")
async def list_follows(
    session: AsyncSession = Depends(get_session), _: User = Depends(current_user)
):
    rows = await session.execute(select(SourceFollow).order_by(SourceFollow.title))
    return [_follow_out(f) for f in rows.scalars()]


class FollowIn(BaseModel):
    manga_id: str
    language: str | None = None
    library_id: int | None = None
    source: str = "mangadex"
    title: str | None = None
    download_mode: str = "all"


@router.post("/follows", status_code=201)
async def add_follow(
    body: FollowIn, session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
):
    cfg = await source_settings.load(session)
    library = (await session.get(Library, body.library_id)) if body.library_id else await source_settings.manga_library(session)
    if library is None:
        raise HTTPException(400, "Add a comics/manga library first (Settings → Libraries → Quick setup)")
    try:
        row = await manga_dl.follow(
            session, library, body.manga_id, body.language or cfg["manga_language"]
        )
    except manga_dl.MangaError as exc:
        raise HTTPException(400, str(exc)) from exc
    await session.commit()
    return _follow_out(row)


class FollowPatch(BaseModel):
    auto_update: bool | None = None
    download_mode: str | None = None


@router.patch("/follows/{follow_id}")
async def update_follow(
    follow_id: int,
    body: FollowPatch,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(current_admin),
):
    row = await session.get(SourceFollow, follow_id)
    if row is None:
        raise HTTPException(404)
    if body.auto_update is not None:
        row.auto_update = body.auto_update
    if body.download_mode in ("all", "new", "none") and row.source.startswith("suwayomi:"):
        if body.download_mode == "new" and row.download_mode != "new":
            row.known_chapters = None  # baseline = what exists now
        row.download_mode = body.download_mode
        if row.state != "downloading":
            row.state = "queued"
            manga_dl.kick()
    await session.commit()
    return _follow_out(row)


@router.post("/follows/{follow_id}/check")
async def check_follow(
    follow_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
):
    row = await session.get(SourceFollow, follow_id)
    if row is None:
        raise HTTPException(404)
    if row.state != "downloading":
        row.state = "queued"
    await session.commit()
    manga_dl.kick()
    return _follow_out(row)


@router.delete("/follows/{follow_id}", status_code=204)
async def delete_follow(
    follow_id: int, session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)
) -> None:
    """Stop following. Downloaded chapters stay on disk and in the library."""
    row = await session.get(SourceFollow, follow_id)
    if row is not None:
        # Streamed chapters go; downloaded files stay in the library.
        await manga_dl.remove_virtual(session, row)
        await session.delete(row)
        await session.commit()


_COVER_CACHE: dict[str, tuple[bytes, str]] = {}


@router.get("/cover")
async def cover(url: str, _: User = Depends(current_user_or_query_token)):
    """Proxy MangaDex cover thumbnails: its image host refuses browser hotlinks.

    Only uploads.mangadex.org is allowed, so this can't be used to fetch
    arbitrary URLs from the server.
    """
    import httpx
    from fastapi.responses import Response

    from trove.sources.mangadex import COVERS, UA

    if not url.startswith(COVERS + "/") or ".." in url:
        raise HTTPException(400, "Not a MangaDex cover")
    if url not in _COVER_CACHE:
        async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA}) as client:
            r = await client.get(url)
        if r.status_code != 200:
            raise HTTPException(404, "No cover")
        if len(_COVER_CACHE) > 500:
            _COVER_CACHE.clear()
        _COVER_CACHE[url] = (r.content, r.headers.get("content-type", "image/jpeg"))
    data, mime = _COVER_CACHE[url]
    return Response(data, media_type=image_type(mime, data), headers={"Cache-Control": "private, max-age=604800", **UNTRUSTED_MEDIA_HEADERS})


# -- manga extensions (embedded Suwayomi engine) ----------------------------------

KEIYOUSHI = "https://github.com/keiyoushi/extensions/raw/repo/index.pb"


def _ext_errors(exc: Exception) -> HTTPException:
    return HTTPException(409, str(exc))


@router.get("/extensions/status")
async def extensions_status(session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)):
    from trove.extensions.runtime import runtime

    cfg = await source_settings.load(session)
    return {
        "installed": runtime.installed,
        "enabled": bool(cfg.get("extensions_enabled")),
        "running": runtime.running and await runtime.ready(),
        "starting": runtime.running and not await runtime.ready(),
        "error": runtime.last_error,
        "suggested_repo": KEIYOUSHI,
    }


@router.post("/extensions/enable")
async def extensions_enable(body: dict[str, bool], session: AsyncSession = Depends(get_session),
                            _: User = Depends(current_admin)):
    from trove.extensions.runtime import EngineUnavailable, ensure_running, runtime

    enabled = bool(body.get("enabled"))
    await source_settings.save(session, {"extensions_enabled": enabled})
    await session.commit()
    if not enabled:
        await runtime.stop()
        return {"enabled": False, "running": False}
    try:
        await ensure_running(session)
    except EngineUnavailable as exc:
        raise _ext_errors(exc) from exc
    return {"enabled": True, "running": True}


async def _engine(session: AsyncSession) -> None:
    from trove.extensions.runtime import EngineUnavailable, ensure_running

    try:
        await ensure_running(session)
    except EngineUnavailable as exc:
        raise _ext_errors(exc) from exc


@router.get("/extensions/repos")
async def list_repos(session: AsyncSession = Depends(get_session), _: User = Depends(current_admin)):
    from trove.extensions import client

    await _engine(session)
    try:
        return await client.stores()
    except client.ExtensionError as exc:
        raise _ext_errors(exc) from exc


@router.post("/extensions/repos")
async def add_repo(body: dict[str, str], session: AsyncSession = Depends(get_session),
                   _: User = Depends(current_admin)):
    from trove.extensions import client

    await _engine(session)
    try:
        return await client.add_store(body.get("url", ""))
    except client.ExtensionError as exc:
        raise HTTPException(400, f"Couldn't add that repository: {exc}") from exc


@router.delete("/extensions/repos", status_code=204)
async def remove_repo(url: str, session: AsyncSession = Depends(get_session),
                      _: User = Depends(current_admin)) -> None:
    from trove.extensions import client

    await _engine(session)
    try:
        await client.remove_store(url)
    except client.ExtensionError as exc:
        raise _ext_errors(exc) from exc


@router.get("/extensions")
async def list_extensions(refresh: bool = False, session: AsyncSession = Depends(get_session),
                          _: User = Depends(current_admin)):
    from trove.extensions import client

    await _engine(session)
    try:
        if refresh:
            await client.refresh_extensions()
        return await client.extensions()
    except client.ExtensionError as exc:
        raise _ext_errors(exc) from exc


@router.post("/extensions/{pkg}/{action}")
async def change_extension(pkg: str, action: str, session: AsyncSession = Depends(get_session),
                           _: User = Depends(current_admin)):
    from trove.extensions import client

    await _engine(session)
    try:
        return await client.change_extension(pkg, action)
    except client.ExtensionError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/extensions/icon/{pkg}")
async def extension_icon(pkg: str, _: User = Depends(current_user_or_query_token)):
    from fastapi.responses import Response

    from trove.extensions import client

    try:
        data, mime = await client.icon(pkg)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(404, "No icon") from exc
    return Response(data, media_type=image_type(mime, data), headers={"Cache-Control": "private, max-age=604800", **UNTRUSTED_MEDIA_HEADERS})


@router.get("/extensions/thumbnail/{manga_id}")
async def extension_thumbnail(manga_id: int, session: AsyncSession = Depends(get_session),
                              _: User = Depends(current_user_or_query_token)):
    """Cover of a manga from the extension engine.

    Fetched thumbnails are kept on disk, so covers still show when the engine is
    stopped (or extensions are switched off); failing that, the cover stored on
    the library series that follows this manga is used."""
    from fastapi.responses import FileResponse, Response

    from trove.config import get_settings
    from trove.covers import cover_path
    from trove.extensions import client
    from trove.models import Series

    cache = get_settings().covers_dir / "ext-thumbs" / f"{manga_id}.img"
    try:
        data, mime = await client.thumbnail(manga_id)
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(data)
            cache.with_suffix(".mime").write_text(mime or "image/jpeg")
        except OSError:
            pass
        return Response(data, media_type=image_type(mime, data), headers={"Cache-Control": "private, max-age=604800", **UNTRUSTED_MEDIA_HEADERS})
    except Exception:  # noqa: BLE001 - engine off or source down: use what we have
        pass
    if cache.is_file():
        mime_file = cache.with_suffix(".mime")
        mime = mime_file.read_text().strip() if mime_file.is_file() else "image/jpeg"
        return FileResponse(cache, media_type=image_type(mime), headers={"Cache-Control": "private, max-age=86400", **UNTRUSTED_MEDIA_HEADERS})
    follow = await session.scalar(
        select(SourceFollow).where(SourceFollow.cover_url == f"/api/v1/sources/extensions/thumbnail/{manga_id}")
    )
    if follow is not None and follow.series_id:
        series = await session.get(Series, follow.series_id)
        path = cover_path(series.cover_path) if series else None
        if path is not None:
            return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
    raise HTTPException(404, "No thumbnail")
