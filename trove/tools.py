"""Send-to-e-reader (email) and database backups."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import mimetypes
import smtplib
import sqlite3
import ssl
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from trove.config import get_settings

log = logging.getLogger(__name__)

# Most mail services cap attachments around 25 MB; Kindle's own limit is 50 MB.
MAX_ATTACHMENT = 48 * 1024 * 1024
# Kindle accepts EPUB, PDF, DOC(X), TXT, RTF, HTML and images (MOBI/AZW3 no longer).
SEND_ORDER = ("epub", "pdf", "azw3", "mobi", "fb2", "cbz", "txt", "rtf", "docx")


class SendError(Exception):
    pass


def send_file(cfg: dict[str, Any], to: str, path: Path, title: str) -> None:
    host = cfg.get("smtp_host")
    if not host:
        raise SendError("Email isn't set up yet (Settings → Sources & downloads → Email)")
    if path.stat().st_size > MAX_ATTACHMENT:
        raise SendError("This file is too big to email (over 48 MB)")
    msg = EmailMessage()
    msg["Subject"] = title
    msg["From"] = cfg.get("smtp_from") or cfg.get("smtp_user") or "trove@localhost"
    msg["To"] = to
    msg.set_content(f"{title}\n\nSent from Trove.")
    ctype, _ = mimetypes.guess_type(path.name)
    maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
    msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    port = int(cfg.get("smtp_port") or (465 if cfg.get("smtp_security") == "ssl" else 587))
    security = cfg.get("smtp_security") or "starttls"
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60)
        else:
            server = smtplib.SMTP(host, port, timeout=60)
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
        with server:
            if cfg.get("smtp_user"):
                server.login(cfg["smtp_user"], cfg.get("smtp_password") or "")
            server.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise SendError(f"Couldn't send: {exc}") from exc


def test_smtp(cfg: dict[str, Any]) -> str:
    host = cfg.get("smtp_host")
    if not host:
        raise SendError("Fill in the SMTP server first")
    port = int(cfg.get("smtp_port") or (465 if cfg.get("smtp_security") == "ssl" else 587))
    security = cfg.get("smtp_security") or "starttls"
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30)
        else:
            server = smtplib.SMTP(host, port, timeout=30)
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
        with server:
            if cfg.get("smtp_user"):
                server.login(cfg["smtp_user"], cfg.get("smtp_password") or "")
    except (smtplib.SMTPException, OSError) as exc:
        raise SendError(f"SMTP failed: {exc}") from exc
    return f"Logged in to {host}:{port}"


# -- backups ---------------------------------------------------------------------


def backup_dir() -> Path:
    d = get_settings().data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _db_path() -> Path | None:
    s = get_settings()
    if not s.is_sqlite:
        return None
    return s.data_dir / "trove.db"


def make_backup(label: str = "manual") -> Path:
    """Consistent SQLite snapshot (online backup API) plus the credential key file."""
    import zipfile

    db = _db_path()
    if db is None:
        raise RuntimeError("Backups here cover SQLite. For Postgres use pg_dump.")
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    snap = backup_dir() / f".snapshot-{stamp}.db"
    src = sqlite3.connect(str(db))
    dst = sqlite3.connect(str(snap))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    out = backup_dir() / f"trove-{label}-{stamp}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(snap, "trove.db")
        key = get_settings().data_dir / "credentials.key"
        if key.is_file():
            zf.write(key, "credentials.key")
        zf.writestr("README.txt", (
            "Trove backup.\n\nTo restore: stop Trove, replace trove.db (and credentials.key) in the\n"
            "data volume with these files, start Trove.\n"
        ))
    snap.unlink(missing_ok=True)
    return out


def list_backups() -> list[dict[str, Any]]:
    return [
        {"name": p.name, "size": p.stat().st_size,
         "created": dt.datetime.fromtimestamp(p.stat().st_mtime, dt.UTC).isoformat()}
        for p in sorted(backup_dir().glob("trove-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    ]


def prune(keep: int) -> int:
    auto = sorted(backup_dir().glob("trove-auto-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for p in auto[keep:]:
        p.unlink(missing_ok=True)
        removed += 1
    return removed


async def scheduled_backup() -> None:
    from trove.db import session_scope
    from trove.sources import settings as source_settings

    async with session_scope() as session:
        cfg = await source_settings.load(session)
    if not cfg.get("backup_enabled", True):
        return
    newest = next(iter(sorted(backup_dir().glob("trove-auto-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)), None)
    hours = int(cfg.get("backup_every_hours") or 24)
    if newest and (dt.datetime.now().timestamp() - newest.stat().st_mtime) < hours * 3600:
        return
    from trove import activity

    with activity.task("backup", "Backing up the database"):
        path = await asyncio.to_thread(make_backup, "auto")
    keep = int(cfg.get("backup_keep") or 7)
    await asyncio.to_thread(prune, keep)
    log.info("backup written: %s", path.name)
    copy_to = str(cfg.get("backup_copy_to") or "").strip()
    if copy_to:
        try:
            await asyncio.to_thread(copy_backup, path, Path(copy_to), keep)
        except OSError as e:
            log.warning("couldn't copy the backup to %s: %s", copy_to, e)
            from trove.notify import notify

            notify("backup", "Trove backup copy failed", f"Couldn't copy {path.name} to {copy_to}: {e}")


def copy_backup(path: Path, folder: Path, keep: int) -> Path:
    """Copy one backup to a second folder and keep only the newest `keep` there."""
    import shutil

    if not folder.is_dir():
        raise OSError(f"{folder} isn't a folder Trove can see (mount it in the container)")
    tmp = folder / f".{path.name}.part"
    shutil.copy2(path, tmp)
    out = folder / path.name
    tmp.replace(out)
    for old in sorted(folder.glob("trove-auto-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)[keep:]:
        old.unlink(missing_ok=True)
    return out
