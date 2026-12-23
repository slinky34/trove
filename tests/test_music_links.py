"""Playlists from Plex, Spotify, Apple Music and Deezer, and plays going to Last.fm. No
real service is contacted: each has a small stand-in here."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import plistlib
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from tests.test_music import _auth, _library, song
from trove.models import Play, Playlist, PlaylistEntry, Track, User, UserIntegration
from trove.music import bringing, elsewhere, lastfm
from trove.scanner import LibraryScanner

HERE = [("Taxman", "The Beatles"), ("Eleanor Rigby", "The Beatles"), ("Halo", "Beyoncé"), ("Crown", "Mira")]


def _sp(n: int, title: str, artist: str) -> dict:
    return {"added_at": "x", "item": {"type": "track", "name": title, "uri": f"spotify:track:{n}", "duration_ms": 60_000,
                                      "artists": [{"name": artist}], "album": {"name": "A"}}}


class Outside:
    """Everything beyond Trove."""

    def __init__(self) -> None:
        self.spotify = [_sp(1, "Taxman - 2022 Mix", "The Beatles"), _sp(2, "Not Here", "Nobody"), _sp(3, "Halo", "Beyoncé")]
        self.plex = [{"type": "track", "ratingKey": "11", "title": "Halo", "grandparentTitle": "Beyoncé", "duration": 60_000},
                     {"type": "track", "ratingKey": "12", "title": "Crown", "grandparentTitle": "Various Artists",
                      "originalTitle": "Mira", "duration": 60_000}]
        self.page_songs = 3
        self.revoked = False
        self.approved = False
        self.sent: list[dict] = []
        self.lastfm_error = 0
        self.asked: list[str] = []

    def __call__(self, r: httpx.Request) -> httpx.Response:  # noqa: PLR0911
        host, path = r.url.host, r.url.path
        self.asked.append(f"{r.method} {host}{path}")
        token = r.headers.get("X-Plex-Token")
        if host == "open.spotify.com":
            songs = [{"title": f"S{i}", "subtitle": "X,\xa0Y", "duration": 1000, "uri": f"spotify:track:p{i}"} for i in range(self.page_songs)]
            state = {"props": {"pageProps": {"state": {"data": {"entity": {"name": "Page", "trackList": songs}}}}}}
            return httpx.Response(200, text=f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(state)}</script>')
        if host == "music.apple.com":
            assert path == "/us/playlist/pl.abcdef123"
            sections = [{"itemKind": "containerDetailHeaderLockup", "items": [{"title": "Apple mix"}]},
                        {"itemKind": "trackLockup", "items": [
                            {"title": "Halo", "subtitleLinks": [{"title": "Beyoncé"}], "tertiaryLinks": [{"title": "I Am"}],
                             "duration": 60_000, "contentDescriptor": {"identifiers": {"storeAdamID": "9"}}}]}]
            return httpx.Response(200, content=('<script type="application/json" id="serialized-server-data">'
                                                + json.dumps({"data": [{"data": {"sections": sections}}]}, ensure_ascii=False) + "</script>").encode())
        if host == "api.deezer.com":
            if "index" in r.url.params:
                return httpx.Response(200, json={"data": [{"id": 2, "title": "Halo", "artist": {"name": "Beyoncé"}, "duration": 60}]})
            return httpx.Response(200, json={"title": "Deez", "tracks": {
                "data": [{"id": 1, "title": "Taxman", "artist": {"name": "The Beatles"}, "duration": 60}],
                "next": f"https://api.deezer.com{path}/tracks?index=1"}})
        if host == "accounts.spotify.com":
            assert r.headers["Authorization"].startswith("Basic ")
            if self.revoked:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "sp", "refresh_token": "refresh2", "expires_in": 3600})
        if host == "api.spotify.com":
            assert r.headers["Authorization"] == "Bearer sp"
            if path == "/v1/me":
                return httpx.Response(200, json={"id": "ana", "display_name": "Ana"})
            if path == "/v1/me/playlists":
                return httpx.Response(200, json={"next": None, "items": [
                    {"id": "mine", "name": "Road trip", "owner": {"id": "ana"}, "items": {"total": 3}},
                    {"id": "theirs", "name": "Theirs", "owner": {"id": "bo"}}]})
            if path == "/v1/playlists/mine":
                return httpx.Response(200, json={"name": "Road trip"})
            if path == "/v1/playlists/mine/items":
                at = int(r.url.params.get("offset") or 0)
                more = f"https://api.spotify.com{path}?offset={at + 2}" if at + 2 < len(self.spotify) else None
                return httpx.Response(200, json={"items": self.spotify[at:at + 2], "next": more})
            return httpx.Response(403, json={})
        if host == "plex.tv":
            assert len(r.headers["X-Plex-Client-Identifier"]) == 32
            if path == "/api/v2/pins":
                return httpx.Response(201, json={"id": 5, "code": "abcd"})
            if path == "/api/v2/pins/5":
                return httpx.Response(200, json={"authToken": "ptoken" if self.approved else None})
            if path == "/api/v2/user":
                return httpx.Response(200, json={"username": "ana_plex"})
            assert token == "ptoken"
            return httpx.Response(200, json=[
                {"provides": "server", "name": "Den", "clientIdentifier": "m1", "accessToken": "server-token", "connections": [
                    {"uri": "http://elsewhere:32400", "local": True, "protocol": "https"},
                    {"uri": "http://den:32400", "local": True, "protocol": "http"}]},
                {"provides": "player", "clientIdentifier": "tv"}])
        if host == "elsewhere":  # answers at an address Plex gave, but isn't that server
            assert path == "/identity" and token is None
            return httpx.Response(200, json={"MediaContainer": {"machineIdentifier": "other"}})
        if host == "den":
            if path == "/identity":
                assert token is None
                return httpx.Response(200, json={"MediaContainer": {"machineIdentifier": "m1"}})
            assert token == "server-token"
            one = {"ratingKey": "77", "title": "Den mix", "leafCount": 2}
            return httpx.Response(200, json={"MediaContainer": {"Metadata": self.plex if path.endswith("/items") else [one]}})
        assert host == "ws.audioscrobbler.com", host
        form = {k: v[0] for k, v in parse_qs(r.content.decode()).items()}
        signed = "".join(k + form[k] for k in sorted(form) if k not in ("format", "api_sig")) + "lsecret"
        assert form["api_sig"] == hashlib.md5(signed.encode()).hexdigest()
        if self.lastfm_error:
            return httpx.Response(403, json={"error": self.lastfm_error, "message": "No"})
        if form["method"] == "auth.getSession":
            return httpx.Response(200, json={"session": {"key": "sk", "name": "ana_fm"}})
        self.sent.append(form)
        return httpx.Response(200, json={"scrobbles": {}})


@pytest_asyncio.fixture
async def app(client, session, settings, tmp_path, monkeypatch):
    from trove.sources import settings as source_settings

    outside = Outside()
    monkeypatch.setattr(elsewhere, "transport", httpx.MockTransport(outside))
    monkeypatch.setattr(lastfm, "transport", httpx.MockTransport(outside))
    monkeypatch.setattr(lastfm, "PAUSE", 0)
    elsewhere._spotify_access.clear()
    settings.external_url = "https://trove.example.com"
    lib = await _library(session, tmp_path / "music")
    for i, (title, artist) in enumerate(HERE):
        song(Path(lib.path) / f"{i}/{title}.mp3", title, artist, f"Album {i}", seconds=60)
    await LibraryScanner(session).scan(lib)
    await source_settings.save(session, {"spotify_client_id": "cid", "spotify_client_secret": "csecret",
                                         "lastfm_api_key": "lkey", "lastfm_api_secret": "lsecret"})
    await session.commit()
    r = await client.post("/api/v1/auth/register", json={"username": "ana", "password": "correct horse battery"})
    head = _auth(r.json()["access_token"])

    async def ask(method, path, **kw):
        return await client.request(method, "/api/v1/music" + path, headers=head, **kw)

    ask.client, ask.lib = client, lib
    return ask, outside


async def _join(ask, service, answer):
    """Through a service's sign-in page and back."""
    r = await ask("POST", f"/{service}/connect")
    url = urlparse(r.json()["url"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower()
    value = cookie.split("trove_music=")[1].split(";")[0]
    if service == "spotify":
        assert q["redirect_uri"] == "https://trove.example.com/api/v1/music/spotify/callback"
        back = f"/api/v1/music/spotify/callback?code={answer}&state={q['state']}"
    else:
        assert q["cb"].startswith("https://trove.example.com/api/v1/music/lastfm/callback/")
        back = urlparse(q["cb"]).path + f"/?token={answer}"
    ask.client.cookies.clear()
    return back, value


async def _titles(ask, pid):
    return [(e["title"], e["track"] is not None) for e in (await ask("GET", f"/playlists/{pid}")).json()["entries"]]


def test_links():
    f = elsewhere.parse_link
    assert f("https://open.spotify.com/intl-de/playlist/37i9dQZF1DXcBWIGoYBM5M?si=x") == ("spotify", "37i9dQZF1DXcBWIGoYBM5M")
    assert f("https://music.apple.com/us/playlist/todays-hits/pl.f4d106fed2bd41149aaacabb233eb5eb")[1] == "us/pl.f4d106fed2bd41149aaacabb233eb5eb"
    assert f(" https://www.deezer.com/en/playlist/908622995 ") == ("deezer", "908622995")
    for bad in ("", "https://evil.example/playlist/1", "https://open.spotify.com/album/37i9dQZF1DXcBWIGoYBM5M", "https://spotify.link/abc"):
        with pytest.raises(elsewhere.CantRead):
            f(bad)


async def test_public_links(app):
    ask, outside = app
    r = (await ask("POST", "/import", json={"link": "https://music.apple.com/us/playlist/pl.abcdef123", "follow": False})).json()
    assert (r["added"], r["here"], r["playlist"]["name"], r["playlist"]["follow"]) == (1, 1, "Apple mix", False)
    r = (await ask("POST", "/import", json={"link": "https://www.deezer.com/playlist/5"})).json()
    assert (r["added"], r["here"], r["playlist"]["follow"], r["note"]) == (2, 2, True, None)
    assert await _titles(ask, r["playlist"]["id"]) == [("Taxman", True), ("Halo", True)]
    # Not signed in to Spotify: its public page, and a word about the first hundred.
    link = {"link": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"}
    outside.page_songs = 100
    r = (await ask("POST", "/import", json=link)).json()
    assert r["added"] == 100 and "100 songs" in r["note"] and r["playlist"]["waiting"] == 100
    # The start of a longer list says nothing about what's no longer in it.
    outside.page_songs = 0
    assert (await ask("POST", "/import", json=link)).json()["removed"] == 0
    assert (await ask("POST", "/import", json={"link": "https://example.com/x"})).status_code == 409
    assert len((await ask("GET", "/playlists")).json()) == 3


async def test_own_spotify_followed(app, session):
    ask, outside = app
    back, cookie = await _join(ask, "spotify", "code1")
    # Someone who was only sent the address can't finish it, and can't try again.
    bad = await ask.client.get(back)
    assert "error=" in bad.headers["location"]
    back, cookie = await _join(ask, "spotify", "code1")
    ok = await ask.client.get(back, cookies={"trove_music": cookie})
    assert ok.headers["location"] == "https://trove.example.com/#/settings?tab=account&panel=integrations&connected=spotify"
    row = await session.scalar(select(UserIntegration).where(UserIntegration.provider == "spotify"))
    assert (row.remote_username, row.access_token) == ("Ana", "refresh2")
    lists = (await ask("GET", "/import/spotify")).json()
    assert [(x["ref"], x.get("songs")) for x in lists] == [("liked", None), ("mine", 3), ("theirs", None)]
    assert "100" in lists[2]["note"]

    r = (await ask("POST", "/import", json={"source": "spotify", "ref": "mine"})).json()
    pid = r["playlist"]["id"]
    assert (r["added"], r["here"], r["playlist"]["waiting"]) == (3, 2, 1)
    assert await _titles(ask, pid) == [("Taxman - 2022 Mix", True), ("Not Here", False), ("Halo", True)]
    # Someone else's playlist: Spotify won't tell an app, so its public page is read.
    assert (await ask("POST", "/import", json={"source": "spotify", "ref": "theirs"})).json()["added"] == 3

    # Changes here and there: one removed here, one added here, one added and one taken out there.
    entries = (await ask("GET", f"/playlists/{pid}")).json()["entries"]
    await ask("DELETE", f"/playlists/{pid}/entries/{entries[0]['id']}")
    crown = await session.scalar(select(Track.id).where(Track.title == "Crown"))
    await ask("POST", f"/playlists/{pid}/tracks", json={"track_ids": [crown]})
    await ask("PATCH", f"/playlists/{pid}", json={"name": "My road trip"})
    outside.spotify = [outside.spotify[0], _sp(4, "Eleanor Rigby", "The Beatles"), outside.spotify[2]]
    r = (await ask("POST", f"/playlists/{pid}/check")).json()
    assert (r["added"], r["removed"], r["playlist"]["name"]) == (1, 1, "My road trip")
    assert await _titles(ask, pid) == [("Eleanor Rigby", True), ("Halo", True), ("Crown", True)]
    # Bringing the same one in again doesn't make a second.
    assert (await ask("POST", "/import", json={"source": "spotify", "ref": "mine"})).json()["added"] == 0
    # The same song twice stays twice.
    outside.spotify.append(_sp(3, "Halo", "Beyoncé"))
    assert (await ask("POST", f"/playlists/{pid}/check")).json()["added"] == 1
    assert (await ask("POST", f"/playlists/{pid}/check")).json()["added"] == 0

    # Once a day, by itself. A sign-in that ran out is said, and nothing is lost.
    outside.spotify.append(_sp(8, "Crown", "Mira"))
    await bringing.check_followed()
    assert len(await _titles(ask, pid)) == 4  # looked at just now
    p = await session.get(Playlist, pid)
    p.checked_at = dt.datetime.now(dt.UTC) - dt.timedelta(hours=25)
    await session.commit()
    await bringing.check_followed()
    session.expire_all()
    assert len(await _titles(ask, pid)) == 5
    elsewhere._spotify_access.clear()
    outside.revoked = True
    r = await ask("POST", f"/playlists/{pid}/check")
    assert r.status_code == 409 and "sign in again" in r.json()["detail"]
    assert "sign in again" in (await ask("GET", "/connections")).json()["spotify"]["error"]
    assert len(await _titles(ask, pid)) == 5


async def test_plex(app, session):
    ask, outside = app
    assert (await ask("GET", "/import/plex")).status_code == 409
    assert (await ask("POST", "/plex/connect")).json()["url"].startswith("https://app.plex.tv/auth#?clientID=")
    assert (await ask("POST", "/plex/finish")).json() == {"connected": False}
    outside.approved = True
    assert (await ask("POST", "/plex/finish")).json() == {"connected": True, "account": "ana_plex"}
    row = await session.scalar(select(UserIntegration).where(UserIntegration.provider == "plex"))
    assert row.access_token == "ptoken"
    lists = (await ask("GET", "/import/plex")).json()
    assert [(x["ref"], x["name"], x["songs"]) for x in lists] == [("m1/77", "Den mix", 2)]
    r = (await ask("POST", "/import", json={"source": "plex", "ref": "m1/77"})).json()
    assert (r["added"], r["here"], r["playlist"]["source"]) == (2, 2, "plex")
    assert await _titles(ask, r["playlist"]["id"]) == [("Halo", True), ("Crown", True)]
    assert (await ask("POST", "/import", json={"source": "plex", "ref": "m2/77"})).status_code == 409
    assert (await ask("POST", "/import", json={"source": "plex", "ref": "m1/../x"})).status_code == 422
    assert (await ask("DELETE", "/connections/plex")).status_code == 204
    assert not (await ask("GET", "/connections")).json()["plex"]["connected"]


async def test_music_app_export(app):
    ask, _ = app
    tracks = {"1": {"Track ID": 1, "Name": "Taxman", "Artist": "The Beatles", "Total Time": 60_000, "Persistent ID": "P1"},
              "2": {"Track ID": 2, "Name": "Home Film", "Has Video": True}}
    pick = [{"Track ID": 1}, {"Track ID": 2}]
    lists = [{"Name": "Library", "Master": True, "Playlist Items": pick}, {"Name": "Music", "Distinguished Kind": 4, "Playlist Items": pick},
             {"Name": "Old times", "Playlist Persistent ID": "AB", "Playlist Items": pick}, {"Name": "Empty"}]
    data = plistlib.dumps({"Tracks": tracks, "Playlists": lists})
    r = await ask("POST", "/import/file", files={"file": ("Library.xml", data)})
    assert r.json() == {"playlists": [{"ref": "file:AB", "name": "Old times", "songs": 1}]}
    for added in (1, 0):  # a newer export of the same playlist updates it
        r = (await ask("POST", "/import/file", files={"file": ("Library.xml", data)}, data={"pick": ["file:AB"]})).json()
        assert [(d["added"], d["here"] , d["playlist"]["can_follow"]) for d in r["done"]] == [(added, added, False)]
    pid = r["done"][0]["playlist"]["id"]
    assert (await ask("PATCH", f"/playlists/{pid}", json={"follow": True})).status_code == 400
    assert (await ask("POST", f"/playlists/{pid}/check")).status_code == 400
    for bad in (b"hello", b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><plist version="1.0"><dict/></plist>'):
        assert (await ask("POST", "/import/file", files={"file": ("x.xml", bad)})).status_code == 409


async def test_plays_go_to_lastfm(app, session):
    ask, outside = app
    halo = await session.scalar(select(Track.id).where(Track.title == "Halo"))
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)

    async def play(minutes, seconds=50):
        at = now - dt.timedelta(minutes=minutes)
        return (await ask("POST", "/plays", json={"plays": [{"track_id": halo, "played_at": at.isoformat(), "seconds": seconds}]})).json()["saved"]

    assert await play(100) == 1  # before connecting: stays here
    back, cookie = await _join(ask, "lastfm", "tok")
    ok = await ask.client.get(back, cookies={"trove_music": cookie})
    assert ok.headers["location"].endswith("connected=lastfm")
    assert (await ask("GET", "/connections")).json()["lastfm"] == {"available": True, "connected": True, "account": "ana_fm", "error": None}
    assert await play(50) == 1 and await play(40) == 1
    assert await play(30, seconds=5) == 0  # skipped
    await lastfm.send_waiting()
    assert len(outside.sent) == 1
    form = outside.sent[0]
    assert (form["method"], form["sk"], form["artist[0]"], form["track[1]"]) == ("track.scrobble", "sk", "Beyoncé", "Halo")
    assert form["timestamp[0]"] == str(int((now - dt.timedelta(minutes=50)).timestamp())) and "track[2]" not in form
    await lastfm.send_waiting()
    assert len(outside.sent) == 1  # each one once

    # Last.fm having trouble: they wait, and go later.
    outside.lastfm_error = 11
    await play(20)
    await lastfm.send_waiting()
    outside.lastfm_error = 0
    await lastfm.send_waiting()
    assert len(outside.sent) == 2
    # More than fit in one request.
    who = await session.scalar(select(User.id))
    for i in range(60):
        session.add(Play(user_id=who, track_id=halo, title="Halo", artist="Beyoncé", album="A", seconds=60, to_send=True,
                         played_at=now - dt.timedelta(days=1, minutes=i)))
    session.add(Play(user_id=who, track_id=halo, title="Old", artist="Beyoncé", album="A", seconds=60, to_send=True,
                     played_at=now - dt.timedelta(days=20)))
    await session.commit()
    await lastfm.send_waiting()
    assert [sum(k.startswith("track[") for k in f) for f in outside.sent[2:]] == [50, 10]
    await lastfm.now_playing(session, who, "Halo", "Beyoncé", "A", 60)
    assert outside.sent[-1]["method"] == "track.updateNowPlaying"
    # They took the access away at Last.fm.
    outside.lastfm_error = 9
    await play(10)
    await lastfm.send_waiting()
    session.expire_all()
    about = (await ask("GET", "/connections")).json()["lastfm"]
    assert not about["connected"] and "again" in about["error"]


async def test_not_set_up(app, session):
    from trove.sources import settings as source_settings

    ask, _ = app
    assert "secret" not in str((await ask("GET", "/connections")).json())
    await source_settings.save(session, {"spotify_client_id": "", "lastfm_api_key": ""})
    await session.commit()
    for s in ("spotify", "lastfm"):
        assert (await ask("POST", f"/{s}/connect")).status_code == 409
    c = (await ask("GET", "/connections")).json()
    assert not c["spotify"]["available"] and not c["lastfm"]["available"] and c["spotify"]["problem"] is None
    assert (await session.scalars(select(PlaylistEntry))).all() == []
