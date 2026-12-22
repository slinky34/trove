"""Google Drive for personal libraries.

A person connects their Google account (read-only), picks a folder for a library, and
Trove copies the books, comics or audiobooks in it. With watching on it looks again
every few minutes: new files are added and changed ones replaced. Nothing is ever
written to Drive, and removing a file there leaves Trove's copy alone.

The server's admin registers an OAuth client with Google and saves it in Settings.
Each person's refresh token is kept, encrypted, in user_integrations.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select

from trove import userlibs
from trove.config import get_settings
from trove.models import DriveFile, DriveFolder, Library, UserIntegration

log = logging.getLogger(__name__)

PROVIDER = "google_drive"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
FOLDER = "application/vnd.google-apps.folder"
MAX_DEPTH = 12
MAX_FILES = 20_000

_access: dict[int, tuple[str, float]] = {}  # user id -> (access token, expires)
_syncing: set[int] = set()
_at_once = asyncio.Semaphore(3)
transport: httpx.AsyncBaseTransport | None = None  # replaced in tests


class DriveError(Exception):
    """Something to tell the person."""


class Reconnect(DriveError):
    def __init__(self) -> None:
        super().__init__("Google has ended Trove's access to your Drive. Connect it again.")


def _http(timeout: float = 30) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, transport=transport)


def redirect_uri() -> str:
    return get_settings().external_url.rstrip("/") + "/api/v1/drive/callback"


async def client_config(session) -> tuple[str, str]:
    from trove.sources import settings as source_settings

    cfg = await source_settings.load(session)
    return str(cfg.get("google_client_id") or "").strip(), str(cfg.get("google_client_secret") or "").strip()


def consent_url(client_id: str, state: str, challenge: str) -> str:
    return get_settings().google_auth_url + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri(), "response_type": "code", "scope": SCOPE,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        # Both are needed to be given a refresh token every time.
        "access_type": "offline", "prompt": "consent",
    })


async def _token(session, form: dict[str, str]) -> dict[str, Any]:
    client_id, secret = await client_config(session)
    if not client_id or not secret:
        raise DriveError("Google Drive isn't set up on this server")
    async with _http() as http:
        r = await http.post(get_settings().google_token_url,
                            data={"client_id": client_id, "client_secret": secret, **form})
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code == 200 and data.get("access_token"):
        return data
    if data.get("error") == "invalid_grant":
        raise Reconnect()
    raise DriveError(f"Google refused: {data.get('error_description') or data.get('error') or r.status_code}")


async def redeem(session, code: str, verifier: str) -> dict[str, str]:
    """Consent code -> what to store: the refresh token and whose Drive it is."""
    data = await _token(session, {"grant_type": "authorization_code", "code": code,
                                  "code_verifier": verifier, "redirect_uri": redirect_uri()})
    if SCOPE not in str(data.get("scope") or SCOPE).split():
        raise DriveError("Trove wasn't given access to your Drive files. Try again and tick that box.")
    if not data.get("refresh_token"):
        raise DriveError("Google didn't give lasting access. Try again.")
    async with _http() as http:
        r = await http.get(get_settings().google_drive_url + "/about", params={"fields": "user(emailAddress)"},
                           headers={"Authorization": f"Bearer {data['access_token']}"})
    if r.status_code != 200:
        raise DriveError(_why(r))
    return {"refresh_token": data["refresh_token"], "email": str(r.json().get("user", {}).get("emailAddress") or "")}


async def integration(session, user_id: int) -> UserIntegration | None:
    return await session.scalar(select(UserIntegration).where(
        UserIntegration.user_id == user_id, UserIntegration.provider == PROVIDER))


async def connect(session, user_id: int, grant: dict[str, str]) -> None:
    row = await integration(session, user_id) or UserIntegration(user_id=user_id, provider=PROVIDER)
    row.access_token = grant["refresh_token"]
    row.remote_username = grant["email"][:128] or None
    row.sync_progress, row.enabled, row.last_error = False, True, None
    session.add(row)
    await session.commit()
    _access.pop(user_id, None)


async def disconnect(session, user_id: int) -> None:
    row = await integration(session, user_id)
    _access.pop(user_id, None)
    if row is None:
        return
    token = row.access_token
    await session.delete(row)
    await session.commit()
    try:
        async with _http(10) as http:
            await http.post(get_settings().google_revoke_url, data={"token": token})
    except httpx.HTTPError as exc:
        log.info("couldn't tell Google to end Drive access: %s", exc)


async def _bearer(session, user_id: int) -> str:
    cached = _access.get(user_id)
    if cached and cached[1] > time.time():
        return cached[0]
    row = await integration(session, user_id)
    if row is None:
        raise DriveError("Connect your Google Drive first")
    if not row.enabled:
        raise Reconnect()
    try:
        data = await _token(session, {"grant_type": "refresh_token", "refresh_token": row.access_token})
    except Reconnect as exc:
        row.enabled, row.last_error = False, str(exc)
        await session.commit()
        raise
    _access[user_id] = (data["access_token"], time.time() + int(data.get("expires_in") or 3600) - 120)
    return data["access_token"]


def _why(r: httpx.Response) -> str:
    try:
        said = r.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        said = f"error {r.status_code}"
    return f"Google Drive: {said}"


async def _get(session, user_id: int, path: str, params: dict[str, Any]) -> dict[str, Any]:
    for attempt in range(4):
        token = await _bearer(session, user_id)
        async with _http() as http:
            r = await http.get(get_settings().google_drive_url + path, params=params,
                               headers={"Authorization": f"Bearer {token}"})
        if r.status_code == 200:
            return r.json()
        if r.status_code == 401 and attempt == 0:
            _access.pop(user_id, None)
            continue
        busy = r.status_code in (429, 500, 502, 503) or r.status_code == 403 and "ateLimit" in r.text
        if not busy or attempt == 3:
            break
        await asyncio.sleep(2**attempt)
    raise DriveError(_why(r))


def _quoted(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


async def _list(session, user_id: int, q: str, fields: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    page = None
    while len(out) < MAX_FILES:
        data = await _get(session, user_id, "/files", {
            "q": q, "fields": f"nextPageToken,files({fields})", "pageSize": 1000, "orderBy": "name_natural",
            "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
            **({"pageToken": page} if page else {}),
        })
        out += data.get("files") or []
        page = data.get("nextPageToken")
        if not page:
            break
    return out


async def folders(session, user_id: int, parent: str) -> list[dict[str, str]]:
    """Folders in a folder; "root" is My Drive and "shared" what others shared with them."""
    where = "sharedWithMe = true" if parent == "shared" else f"{_quoted(parent)} in parents"
    rows = await _list(session, user_id, f"{where} and mimeType = '{FOLDER}' and trashed = false", "id,name")
    return [{"id": r["id"], "name": r["name"]} for r in rows]


async def folder_name(session, user_id: int, folder_id: str) -> str:
    from urllib.parse import quote

    data = await _get(session, user_id, f"/files/{quote(folder_id, safe='')}",
                      {"fields": "id,name,mimeType", "supportsAllDrives": "true"})
    if data.get("mimeType") != FOLDER:
        raise DriveError("Pick a folder, not a file")
    return data["name"]


async def _walk(session, user_id: int, folder_id: str) -> list[tuple[Path, dict[str, Any]]]:
    """Every real file under a folder with its place in it. Google Docs and shortcuts
    have no content of their own, so no checksum, and are left out."""
    found: list[tuple[Path, dict[str, Any]]] = []
    seen = {folder_id}
    queue = [(folder_id, Path(), 0)]
    while queue and len(found) < MAX_FILES:
        fid, where, depth = queue.pop(0)
        for f in await _list(session, user_id, f"{_quoted(fid)} in parents and trashed = false",
                             "id,name,mimeType,md5Checksum,size"):
            if f["mimeType"] == FOLDER:
                if f["id"] not in seen and depth < MAX_DEPTH:
                    seen.add(f["id"])
                    queue.append((f["id"], where / userlibs.safe(f["name"]), depth + 1))
            elif f.get("md5Checksum"):
                found.append((where, f))
    return found


async def _download(session, user_id: int, f: dict[str, Any], to: Path) -> None:
    from urllib.parse import quote

    token = await _bearer(session, user_id)
    digest = hashlib.md5()  # noqa: S324 - Drive's checksum
    async with _http(120) as http, http.stream(
        "GET", f"{get_settings().google_drive_url}/files/{quote(f['id'], safe='')}",
        params={"alt": "media", "supportsAllDrives": "true"}, headers={"Authorization": f"Bearer {token}"},
    ) as r:
        if r.status_code != 200:
            await r.aread()
            raise DriveError(_why(r))
        with to.open("wb") as fh:
            async for chunk in r.aiter_bytes(1024 * 256):
                digest.update(chunk)
                await asyncio.to_thread(fh.write, chunk)
    if digest.hexdigest() != f["md5Checksum"]:
        raise DriveError(f"{f['name']} didn't arrive whole; it will be tried again")


def syncing(library_id: int) -> bool:
    return library_id in _syncing


async def sync(library_id: int) -> int:
    """Copy what's new in a library's Drive folder. Returns how many files came."""
    from trove import activity
    from trove.db import session_scope

    if library_id in _syncing:
        return 0
    _syncing.add(library_id)
    copied = 0
    try:
        async with _at_once, session_scope() as session:
            library = await session.get(Library, library_id)
            link = await session.scalar(select(DriveFolder).where(DriveFolder.library_id == library_id))
            if library is None or link is None or library.owner_id is None:
                return 0
            error = None
            try:
                # Admins see running tasks, so this one doesn't name the library.
                with activity.task("import", "Copying from Google Drive", "A personal library") as task:
                    copied, error = await _sync(session, library, link, task)
            except (DriveError, userlibs.UserLibraryError) as exc:
                error = str(exc)
            except httpx.HTTPError as exc:
                error = "Couldn't reach Google Drive; Trove will try again"
                log.info("drive sync of library %s: %r", library_id, exc)
            except OSError as exc:
                error = f"Couldn't save the files: {exc.strerror or exc}"
                log.warning("drive sync of library %s: %s", library_id, exc)
            # The folder may have been changed or removed while this ran.
            await session.refresh(link)
            link.last_error = error
            link.last_sync_at = dt.datetime.now(dt.UTC)
            await session.commit()
    finally:
        _syncing.discard(library_id)
    if copied:
        await userlibs.scan_soon(library_id)
    return copied


async def _sync(session, library: Library, link: DriveFolder, task) -> tuple[int, str | None]:
    user_id = library.owner_id
    listed = await _walk(session, user_id, link.folder_id)
    known = {row.file_id: row for row in (await session.scalars(
        select(DriveFile).where(DriveFile.library_id == library.id))).all()}
    fresh = [(where, f) for where, f in listed if userlibs.accepts(library, f["name"])
             and (f["id"] not in known or known[f["id"]].checksum != f["md5Checksum"])]
    base = Path(library.path)
    copied, failed = 0, []
    for n, (where, f) in enumerate(fresh):
        task["progress"] = (n, len(fresh))
        if int(f.get("size") or 0) > await userlibs.room(session, library):
            return copied, f"There's no room left for {f['name']} ({len(fresh) - n} files not copied)"
        # Hidden, so neither the scanner nor the folder watcher takes it half-written.
        part = base / f".drive-{hashlib.md5(f['id'].encode()).hexdigest()}.part"  # noqa: S324
        try:
            await _download(session, user_id, f, part)
            row = known.get(f["id"])
            if row is not None and (base / row.path).is_file():
                final = base / row.path  # a newer version takes the old one's place
            elif row is not None:
                # Deleted from Trove; a new version in Drive doesn't bring it back.
                row.checksum = f["md5Checksum"]
                await session.commit()
                continue
            else:
                (base / where).mkdir(parents=True, exist_ok=True)
                final = userlibs._free_name(base / where / (userlibs.clean_name(f["name"]) or "file"))
            part.replace(final)
        except (DriveError, httpx.HTTPError) as exc:
            if isinstance(exc, Reconnect):
                raise
            failed.append(f["name"])
            log.info("drive: %s: %r", f["name"], exc)
            continue
        finally:
            part.unlink(missing_ok=True)
        if row is None:
            row = DriveFile(library_id=library.id, file_id=f["id"], path=str(final.relative_to(base)))
            session.add(row)
        row.checksum = f["md5Checksum"]
        await session.commit()
        copied += 1
    if failed:
        more = f" and {len(failed) - 1} more" if len(failed) > 1 else ""
        return copied, f"Couldn't copy {failed[0]}{more}; Trove will try again"
    return copied, None


async def sync_watched() -> None:
    from trove.db import session_scope

    async with session_scope() as session:
        ids = list((await session.scalars(
            select(DriveFolder.library_id).join(Library, Library.id == DriveFolder.library_id)
            .join(UserIntegration, UserIntegration.user_id == Library.owner_id)
            .where(DriveFolder.watch.is_(True), Library.enabled.is_(True),
                   UserIntegration.provider == PROVIDER, UserIntegration.enabled.is_(True))
        )).all())
    for library_id in ids:
        await sync(library_id)


__all__ = ["DriveError", "connect", "disconnect", "folders", "sync", "sync_watched"]
