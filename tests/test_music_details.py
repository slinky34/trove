"""Looking up albums and artists, fixing details by hand, and keeping them through scans."""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import select

from tests.test_music import _jpeg, _library, _register, song
from trove.models import Album, MusicArtist, Track
from trove.music import details
from trove.scanner import LibraryScanner

DEEZER = {"id": 7, "title": "Dummy", "release_date": "1994-08-22", "nb_tracks": 2, "record_type": "album",
          "artist": {"name": "Portishead"}, "genres": {"data": [{"name": "Electro"}]},
          "cover_xl": "https://pics.example/cover/a/1000.jpg", "cover_medium": "https://pics.example/cover/a/250.jpg"}


@pytest.fixture
def outside(monkeypatch):
    """Stand-ins for the three sites. `down` holds hosts that don't answer."""
    state = {"down": set(), "asked": []}

    def answer(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        state["asked"].append(str(request.url))
        if host in state["down"]:
            return httpx.Response(503, text="no")
        if host == "api.deezer.com":
            if path == "/search/album":
                return httpx.Response(200, json={"data": [{k: v for k, v in DEEZER.items() if k not in ("release_date", "genres")}]
                                                 if "dumm" in request.url.params["q"].lower() else []})
            if path == "/search/artist":
                return httpx.Response(200, json={"data": [
                    {"id": 1, "name": "Portishead Tribute", "picture_xl": "https://pics.example/artist//x.jpg"},
                    {"id": 2, "name": "Portishead", "nb_album": 9, "picture_xl": "https://pics.example/artist/p/1000.jpg",
                     "picture_medium": "https://pics.example/artist/p/250.jpg"}]})
            if path == "/album/7":
                return httpx.Response(200, json=DEEZER)
            if path == "/album/7/tracks":
                return httpx.Response(200, json={"data": [
                    {"title": "Mysterons", "disk_number": 1, "track_position": 1, "duration": 2},
                    {"title": "Sour Times", "disk_number": 1, "track_position": 2, "duration": 3}]})
            return httpx.Response(200, json={"error": {"code": 800}})
        if host == "itunes.apple.com":
            return httpx.Response(200, content=json.dumps({"results": [
                {"collectionId": 11, "collectionName": "Dummy - Single", "artistName": "Somebody", "trackCount": 1,
                 "releaseDate": "2020-01-01T00:00:00Z", "primaryGenreName": "Pop"}]}))
        rid = "1d6b086a-aca2-4511-8dfc-789b560ae3fb"
        return httpx.Response(200, json={"releases": [
            {"id": rid, "title": "Dummy", "track-count": 11, "date": "1994", "release-group": {"id": "g", "primary-type": "Album"},
             "artist-credit": [{"name": "Portishead"}]}] * 2})

    async def picture(url):
        return _jpeg("red") if url and "pics.example" in url else None

    monkeypatch.setattr(details, "transport", httpx.MockTransport(answer))
    monkeypatch.setattr(details, "GAP", dict.fromkeys(details.GAP, 0))
    monkeypatch.setattr(details, "image", picture)
    return state


@pytest.fixture
async def shelf(client, session, tmp_path):
    root = tmp_path / "music"
    song(root / "a" / "1.mp3", "Mysterions", "Portishaed", "Dumy", track="1", seconds=2)
    song(root / "a" / "2.mp3", "Sour Times", "Portishaed", "Dumy", track="2", seconds=3)
    lib = await _library(session, root)
    await LibraryScanner(session).scan(lib)
    boss = await _register(client)
    album = await session.scalar(select(Album))
    return lib, boss, album.id, root


async def _rescan(session, lib):
    session.expire_all()
    await session.refresh(lib)
    await LibraryScanner(session).scan(lib)
    session.expire_all()
    await session.refresh(lib)


def test_likeliest_first():
    right = details.AlbumFound("deezer", "1", "Dummy (Deluxe Edition)", "Portishead", songs=11)
    wrong = details.AlbumFound("deezer", "2", "Dummy", "Somebody Else", songs=1)
    assert details.score(right, "Dummy", "Portishead", 11) > details.SURE > details.score(wrong, "Dummy", "Portishead", 11)


async def test_find_and_use(client, session, shelf, outside):
    lib, boss, album, root = shelf
    r = await client.get(f"/api/v1/music/albums/{album}/matches", params={"title": "Dummy", "artist": "Portishead"}, headers=boss)
    got = r.json()
    assert r.status_code == 200, r.text
    assert got["songs"] == 2 and not got["problems"]
    assert [m["source"] for m in got["matches"]] == ["deezer", "musicbrainz", "apple"]  # each release group once
    assert got["matches"][2]["kind"] == "Single" and got["matches"][2]["title"] == "Dummy"

    r = await client.post(f"/api/v1/music/albums/{album}/match", json={"source": "deezer", "ref": "7", "songs": True}, headers=boss)
    assert r.status_code == 200, r.text
    a = r.json()["album"]
    assert (a["title"], a["artist"], a["year"], a["genre"], a["locked"]) == ("Dummy", "Portishead", 1994, "Electro", True)
    assert a["cover"] and [t["title"] for t in a["tracks"]] == ["Mysterons", "Sour Times"] and r.json()["songs_changed"] == 1
    assert {t["artist"] for t in a["tracks"]} == {"Portishead"}
    for q in ("dummy portishead", "mysterons"):  # found by the new names
        found = (await client.get("/api/v1/music/search", params={"q": q}, headers=boss)).json()
        assert found["tracks"], q
    names = [x["name"] for x in (await client.get("/api/v1/music/artists", headers=boss)).json()["artists"]]
    assert names == ["Portishead"]

    # A changed file, and then a moved one, bring none of the old names back or lose a favourite.
    await client.put(f"/api/v1/music/tracks/{a['tracks'][0]['id']}/love", headers=boss)
    song(root / "a" / "1.mp3", "Mysterions", "Portishaed", "Dumy", track="1", genre="Rock", seconds=4)
    await _rescan(session, lib)
    (root / "b").mkdir()
    (root / "a" / "1.mp3").rename(root / "b" / "first.mp3")
    await _rescan(session, lib)
    after = (await client.get(f"/api/v1/music/albums/{album}", headers=boss)).json()
    assert (after["title"], after["genre"], after["cover"]) == ("Dummy", "Electro", a["cover"])
    assert [(t["title"], t["loved"]) for t in after["tracks"]] == [("Mysterons", True), ("Sour Times", False)]
    assert len(list(await session.scalars(select(Track)))) == 2

    # And back to the files.
    r = await client.post(f"/api/v1/music/albums/{album}/reset", headers=boss)
    b = r.json()
    assert r.status_code == 200, r.text
    assert (b["title"], b["artist"], b["locked"], b["tracks"][0]["title"]) == ("Dumy", "Portishaed", False, "Mysterions")


async def test_a_match_stays_with_the_main_artist(session, shelf, outside):
    lib, _, _, root = shelf
    song(root / "b" / "1.mp3", "ICU", "Coco Jones", "Mine", track="1")
    await _rescan(session, lib)
    for name, under in [("Coco Jones & Leon Thomas", "Coco Jones"), ("Coco Jones; COLORS", "Coco Jones"), ("Leon Thomas; COLORS", "Leon Thomas"),
                        ("Simon & Garfunkel", "Simon & Garfunkel"), ("Portishead", "Portishead")]:
        assert await details.belongs_to(session, lib.id, name) == under


async def test_only_what_is_missing(client, session, shelf, outside):
    _, boss, album, _ = shelf
    r = await client.post(f"/api/v1/music/albums/{album}/match", json={"source": "deezer", "ref": "7", "replace": False}, headers=boss)
    a = r.json()["album"]
    assert (a["title"], a["artist"], a["year"], a["locked"]) == ("Dumy", "Portishaed", 1994, False) and a["cover"]


async def test_a_site_that_is_down(client, shelf, outside):
    _, boss, album, _ = shelf
    outside["down"].add("musicbrainz.org")
    got = (await client.get(f"/api/v1/music/albums/{album}/matches", params={"title": "Dummy"}, headers=boss)).json()
    assert got["matches"] and got["problems"] == ["MusicBrainz wants fewer questions. Try again in a minute."]
    r = await client.post(f"/api/v1/music/albums/{album}/match", json={"source": "deezer", "ref": "../x"}, headers=boss)
    assert r.status_code == 404


async def test_by_hand(client, session, shelf, outside):
    lib, boss, album, _ = shelf
    r = await client.patch(f"/api/v1/music/albums/{album}", json={"title": "Dummy", "year": 1994, "genre": "Trip hop"}, headers=boss)
    assert (r.json()["title"], r.json()["year"], r.json()["artist"]) == ("Dummy", 1994, "Portishaed")
    r = await client.post(f"/api/v1/music/albums/{album}/cover", content=_jpeg("blue"), headers={**boss, "content-type": "image/jpeg"})
    assert r.status_code == 200 and r.json()["cover"]
    r = await client.post(f"/api/v1/music/albums/{album}/cover", content=b"not a picture", headers={**boss, "content-type": "image/jpeg"})
    assert r.status_code == 400
    t = r = (await client.get(f"/api/v1/music/albums/{album}", headers=boss)).json()["tracks"][0]
    r = await client.patch(f"/api/v1/music/tracks/{t['id']}", json={"title": "Mysterons", "artist": "Portishead feat. X", "number": 9}, headers=boss)
    row = next(x for x in r.json()["tracks"] if x["id"] == t["id"])
    assert (row["title"], row["artist"], row["number"]) == ("Mysterons", "Portishead feat. X", 9)

    artist = r.json()["artist_id"]
    found = (await client.get(f"/api/v1/music/artists/{artist}/matches", params={"name": "Portishead"}, headers=boss)).json()["matches"]
    assert [f["name"] for f in found] == ["Portishead"]  # the one with a picture
    r = await client.post(f"/api/v1/music/artists/{artist}/picture", json={"url": found[0]["picture"]}, headers=boss)
    assert r.json()["picture"]
    assert (await client.get(f"/api/v1/music/artists/{artist}/picture?w=100", headers=boss)).headers["content-type"] == "image/jpeg"
    # Renaming to a name that's here already puts them together, picture and all.
    r = await client.patch(f"/api/v1/music/artists/{artist}", json={"name": "Portishead"}, headers=boss)
    assert r.status_code == 200, r.text
    assert r.json()["id"] != artist and r.json()["picture"] and [a["title"] for a in r.json()["albums"]] == ["Dummy"]
    await _rescan(session, lib)
    assert [a.name for a in await session.scalars(select(MusicArtist))] == ["Portishead"]


async def test_who_may(client, session, shelf, outside):
    _, boss, album, _ = shelf
    await client.post("/api/v1/users", json={"username": "reader", "password": "correct horse battery"}, headers=boss)
    r = await client.post("/api/v1/auth/login", json={"username": "reader", "password": "correct horse battery"})
    reader = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.patch(f"/api/v1/music/albums/{album}", json={"title": "Mine"}, headers=reader)
    assert r.status_code == 403
    session.expire_all()
    assert (await session.get(Album, album)).title == "Dumy"


async def test_a_whole_library(session, shelf, outside):
    lib, _, album, root = shelf
    song(root / "c" / "1.mp3", "Glory Box", "Portishead", "Dummy", track="1", year="2001")
    song(root / "d" / "1.mp3", "What", "Nobody Knows", "Never Heard Of It", track="1")
    await _rescan(session, lib)
    assert await details.fill_library(session, lib) == 2  # one album, and its artist's picture
    session.expire_all()
    await session.refresh(lib)
    rows = {a.title: a for a in await session.scalars(select(Album))}
    assert (rows["Dummy"].year, rows["Dummy"].genre, rows["Dummy"].locked) == (2001, "Electro", False) and rows["Dummy"].cover_path
    assert rows["Never Heard Of It"].cover_path is None and rows["Never Heard Of It"].checked_at
    asked = len(outside["asked"])
    assert await details.fill_library(session, lib) == 0 and len(outside["asked"]) == asked  # not asked again
    # When nobody answers, it stops, and those are tried the next time.
    outside["down"] |= {"api.deezer.com", "itunes.apple.com"}
    song(root / "e" / "1.mp3", "New", "Someone", "Brand New", track="1")
    await _rescan(session, lib)
    assert await details.fill_library(session, lib) == 0
    session.expire_all()
    assert next(a for a in await session.scalars(select(Album)) if a.title == "Brand New").checked_at is None
