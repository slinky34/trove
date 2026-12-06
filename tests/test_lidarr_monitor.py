"""Lidarr album requests keep the artist monitored, so later releases are grabbed."""

import json

import httpx

from trove.services.music import Lidarr


def _fake_lidarr(existing_album_id=None):
    calls = []
    artist = {"id": 7, "artistName": "Band", "monitored": False, "monitorNewItems": "none"}

    def handler(req: httpx.Request) -> httpx.Response:
        path, body = req.url.path, json.loads(req.content) if req.content else None
        calls.append((req.method, path, body))
        if path.endswith("/album/lookup"):
            return httpx.Response(200, json=[{"id": existing_album_id, "artistId": 7 if existing_album_id else None,
                                              "title": "New Album", "artist": {"artistName": "Band"}}])
        if path.endswith("/rootfolder"):
            return httpx.Response(200, json=[{"path": "/music"}])
        if path.endswith("/qualityprofile") or path.endswith("/metadataprofile"):
            return httpx.Response(200, json=[{"id": 1, "name": "Any"}])
        if req.method == "POST" and path.endswith("/album"):
            return httpx.Response(201, json={"id": 3, "artistId": 7})
        if path.endswith("/artist/7"):
            if req.method == "PUT":
                artist.update(body)
            return httpx.Response(200, json=artist)
        return httpx.Response(200, json={})

    return calls, artist, handler


async def _request(handler, monkeypatch):
    real = httpx.AsyncClient

    def client(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return real(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    return await Lidarr({"url": "http://lidarr:8686", "api_key": "k"}).request(
        {"type": "album", "title": "New Album", "artist": "Band"})


async def test_new_artist_is_left_monitored(monkeypatch):
    calls, artist, handler = _fake_lidarr()
    msg = await _request(handler, monkeypatch)
    assert msg.startswith("Added")
    assert artist["monitored"] is True and artist["monitorNewItems"] == "none"


async def test_existing_unmonitored_artist_is_monitored(monkeypatch):
    calls, artist, handler = _fake_lidarr(existing_album_id=3)
    msg = await _request(handler, monkeypatch)
    assert "searching" in msg and artist["monitored"] is True
    assert ("POST", "/api/v1/command", {"name": "AlbumSearch", "albumIds": [3]}) in calls
