"""Version info for the UI: release notes and "update available"."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import httpx

from trove import __version__

log = logging.getLogger(__name__)
REPO = "slinky34/trove"
REPO_URL = f"https://github.com/{REPO}"
_CACHE: dict[str, object] = {"at": 0.0, "value": None}
CHECK_EVERY = 6 * 3600


def changelog() -> str:
    """CHANGELOG.md shipped with the app (image: /app; dev: repo root)."""
    here = Path(__file__).resolve()
    for candidate in (here.parent.parent / "CHANGELOG.md", Path("/app/CHANGELOG.md"), Path.cwd() / "CHANGELOG.md"):
        try:
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        except OSError:
            continue
    return ""


def _parse(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


async def latest_release() -> dict | None:
    """Newest published release on GitHub, cached; None when offline/unknown."""
    now = time.time()
    if now - float(_CACHE["at"]) < CHECK_EVERY:
        return _CACHE["value"]  # type: ignore[return-value]
    value = None
    try:
        async with httpx.AsyncClient(timeout=8, headers={"Accept": "application/vnd.github+json",
                                                         "User-Agent": "Trove"}) as client:
            r = await client.get(f"https://api.github.com/repos/{REPO}/releases/latest")
        if r.status_code == 200:
            data = r.json()
            tag = str(data.get("tag_name") or "")
            value = {
                "version": tag.lstrip("v"),
                "url": data.get("html_url"),
                "published_at": data.get("published_at"),
                "newer": _parse(tag) > _parse(__version__),
            }
    except (httpx.HTTPError, ValueError) as exc:
        log.debug("release check failed: %s", exc)
    _CACHE.update(at=now, value=value)
    return value
