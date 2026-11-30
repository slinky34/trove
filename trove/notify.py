"""Outgoing notifications (Discord, ntfy, generic JSON webhooks).

Like Jellyseerr / Shelfmark / Audiobookshelf notifications: tell people when a
request is ready, new manga chapters or podcast episodes arrive, or a Bookdrop
import finishes. Configured in Settings → Email, backups & tools (one URL per
line):

* `https://discord.com/api/webhooks/...`  → Discord embed
* `https://ntfy.sh/<topic>` or `ntfy://<host>/<topic>` (add `?token=` for auth)
                                           → ntfy (title + message, click link)
* anything else (http/https)               → POST JSON
  `{"event", "title", "message", "url"}` (Home Assistant, n8n, Gotify proxy...)

Sending never blocks or breaks the caller: it runs as a background task and
failures are only logged.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

log = logging.getLogger(__name__)

EVENTS = {
    "request": "notify_requests",
    "chapters": "notify_new_chapters",
    "episodes": "notify_new_episodes",
    "import": "notify_imports",
    "test": None,
}

_tasks: set[asyncio.Task] = set()


def _targets(raw: str) -> list[str]:
    return [u.strip() for u in (raw or "").splitlines() if u.strip() and not u.strip().startswith("#")]


def _app_link(path: str | None) -> str | None:
    if not path:
        return None
    from trove.config import get_settings

    return get_settings().external_url.rstrip("/") + "/#" + path


async def _send_one(client: httpx.AsyncClient, url: str, event: str, title: str, message: str, link: str | None) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in ("discord.com", "discordapp.com") and "/api/webhooks/" in parsed.path:
        embed: dict[str, Any] = {"title": title[:256], "description": message[:4000], "color": 0x8B7CF6}
        if link:
            embed["url"] = link
        r = await client.post(url, json={"username": "Trove", "embeds": [embed]})
    elif parsed.scheme == "ntfy" or host == "ntfy.sh" or parsed.path.count("/") == 1 and "ntfy" in host:
        token = parse_qs(parsed.query).get("token", [None])[0]
        scheme = "https" if parsed.scheme in ("ntfy", "https") else "http"
        target = f"{scheme}://{parsed.netloc}{parsed.path}"
        headers = {"Title": title.encode("utf-8").decode("latin-1", "ignore"), "Tags": "books"}
        if link:
            headers["Click"] = link
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = await client.post(target, content=message.encode(), headers=headers)
    else:
        r = await client.post(url, json={"event": event, "title": title, "message": message, "url": link})
    if r.status_code >= 400:
        raise httpx.HTTPStatusError(f"{r.status_code} {r.text[:200]}", request=r.request, response=r)


async def deliver(urls: list[str], event: str, title: str, message: str, link: str | None = None) -> list[str]:
    """Send to every URL; returns error strings (empty when all worked)."""
    errors = []
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        for url in urls:
            try:
                await _send_one(client, url, event, title, message, link)
            except Exception as exc:  # noqa: BLE001 - never let a webhook break anything
                host = urlparse(url).hostname or url[:30]
                errors.append(f"{host}: {exc}")
                log.warning("notification to %s failed: %s", host, exc)
    return errors


async def _send(event: str, title: str, message: str, path: str | None) -> None:
    from trove.db import session_scope
    from trove.sources import settings as source_settings

    try:
        async with session_scope() as session:
            cfg = await source_settings.load(session)
    except Exception:  # noqa: BLE001
        return
    switch = EVENTS.get(event)
    if switch and not cfg.get(switch):
        return
    urls = _targets(str(cfg.get("notify_urls") or ""))
    if urls:
        await deliver(urls, event, title, message, _app_link(path))


def notify(event: str, title: str, message: str, path: str | None = None) -> None:
    """Fire-and-forget. Safe to call from anywhere inside the event loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_send(event, title, message, path))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# -- request status changes, wherever they happen ---------------------------------


def _install_request_hook() -> None:
    """Notify when any MediaRequest becomes available or failed (all code paths)."""
    from sqlalchemy import event, inspect
    from sqlalchemy.orm import Session

    from trove.models import MediaRequest

    @event.listens_for(Session, "after_flush")
    def _collect(session, _ctx):  # noqa: ANN001
        for obj in list(session.dirty) + list(session.new):
            if not isinstance(obj, MediaRequest):
                continue
            hist = inspect(obj).attrs.status.history
            if hist.added and hist.added[0] in ("available", "failed") and hist.added[0] not in (hist.deleted or ()):
                session.info.setdefault("trove_notify", []).append(
                    (obj.status, obj.title, obj.kind, obj.note)
                )

    @event.listens_for(Session, "after_commit")
    def _fire(session):  # noqa: ANN001
        for status, title, kind, note in session.info.pop("trove_notify", []):
            if status == "available":
                notify("request", f"Ready: {title}", f"Your {kind} request is in the library.", "/requests")
            else:
                notify("request", f"Request failed: {title}", note or "Couldn't get it.", "/requests")

    @event.listens_for(Session, "after_rollback")
    def _drop(session):  # noqa: ANN001
        session.info.pop("trove_notify", None)


_install_request_hook()
