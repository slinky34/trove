"""Response hardening helpers."""

from __future__ import annotations

SAFE_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp", "image/avif", "image/bmp"}

# Headers for any response whose bytes came from somewhere else (extension
# sources, proxied covers): never sniff, never run script, never frame.
UNTRUSTED_MEDIA_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox",
}


def image_type(mime: str | None, data: bytes | None = None) -> str:
    """A content type that is safe to serve on Trove's origin.

    Third-party image bytes keep their type only if it's a plain raster image;
    anything else (text/html, image/svg+xml, ...) would run script in the
    user's session, so it is served as an opaque download instead. When the
    declared type is missing, the bytes' magic number decides."""
    base = (mime or "").split(";")[0].strip().lower()
    if base == "image/jpg":
        base = "image/jpeg"
    if base in SAFE_IMAGE_TYPES:
        return base
    if data:
        if data[:3] == b"\xff\xd8\xff":
            return "image/jpeg"
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return "image/png"
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return "image/gif"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
    return "application/octet-stream"


# -- outbound requests to user-supplied URLs ------------------------------------

import ipaddress  # noqa: E402
import socket  # noqa: E402
from urllib.parse import urljoin, urlparse  # noqa: E402


class UnsafeURL(ValueError):
    pass


def check_public_url(url: str) -> None:
    """Refuse URLs that point at this machine or a private network (SSRF).

    Used for URLs a person types (covers, podcast feeds, ...). Resolves the
    host and rejects loopback, private, link-local (cloud metadata), multicast
    and reserved addresses."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeURL("Only http(s) URLs are allowed")
    from trove.config import get_settings

    if get_settings().allow_private_urls:
        return  # operator opted in (e.g. podcast feeds hosted on the LAN)
    host = parsed.hostname
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURL(f"Can't resolve {host}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                or ip.is_reserved or ip.is_unspecified):
            raise UnsafeURL(f"{host} points to a private or local address")


async def get_public(client, url: str, max_redirects: int = 5):
    """GET following redirects manually, checking every hop with check_public_url."""
    import asyncio

    for _ in range(max_redirects + 1):
        await asyncio.to_thread(check_public_url, url)
        r = await client.get(url, follow_redirects=False)
        if r.is_redirect and r.headers.get("location"):
            url = urljoin(url, r.headers["location"])
            continue
        return r
    raise UnsafeURL("Too many redirects")


async def stream_public(client, url: str, max_bytes: int, sink=None, max_redirects: int = 5) -> bytes:
    """GET a public URL (every redirect hop checked), streaming at most
    `max_bytes`. Writes to `sink` (a binary file) when given, otherwise returns
    the body. Raises UnsafeURL for private targets or oversized bodies and
    httpx.HTTPStatusError for error statuses."""
    import asyncio

    for _ in range(max_redirects + 1):
        await asyncio.to_thread(check_public_url, url)
        async with client.stream("GET", url, follow_redirects=False) as r:
            if r.is_redirect and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            r.raise_for_status()
            declared = int(r.headers.get("content-length") or 0)
            if declared > max_bytes:
                raise UnsafeURL("Response is too large")
            total, parts = 0, []
            async for chunk in r.aiter_bytes(1 << 16):
                total += len(chunk)
                if total > max_bytes:
                    raise UnsafeURL("Response is too large")
                if sink is not None:
                    sink.write(chunk)
                else:
                    parts.append(chunk)
            return b"".join(parts)
    raise UnsafeURL("Too many redirects")
