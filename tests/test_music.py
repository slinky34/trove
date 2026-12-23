"""The music library: reading tags, scanning, playing, favourites, plays and playlists."""

from __future__ import annotations

import datetime as dt
import shutil
from io import BytesIO
from pathlib import Path

import pytest
from mutagen.id3 import APIC, ID3, TALB, TCMP, TCON, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, TXXX
from sqlalchemy import select

from trove.models import Album, Library, MediaType, MusicArtist, PlaylistEntry, Track, User
from trove.music import tags
from trove.music.matching import best_match, first_of, title_key
from trove.scanner import LibraryScanner


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _register(client, name="boss"):
    r = await client.post("/api/v1/auth/register", json={"username": name, "password": "correct horse battery"})
    assert r.status_code in (200, 201), r.text
    r = await client.post("/api/v1/auth/login", json={"username": name, "password": "correct horse battery"})
    return _auth(r.json()["access_token"])


def _jpeg(colour: str) -> bytes:
    from PIL import Image

    out = BytesIO()
    Image.new("RGB", (40, 40), colour).save(out, "JPEG")
    return out.getvalue()


def song(path: Path, title: str | None = None, artist=None, album: str | None = None, album_artist: str | None = None,
         track: str | None = None, disc: str | None = None, year: str | None = None, genre: str | None = None,
         compilation: bool = False, cover: str | None = None, gain: str | None = None, seconds: float = 2) -> Path:
    """A silent MP3 with these tags."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = b"\xff\xfb\x90\x00" + bytes(413)
    path.write_bytes(frame * int(seconds * 44100 / 1152 + 1))
    t = ID3()
    for cls, value in ((TIT2, title), (TPE1, artist), (TALB, album), (TPE2, album_artist), (TRCK, track),
                       (TPOS, disc), (TDRC, year), (TCON, genre)):
        if value is not None:
            t.add(cls(encoding=3, text=value))
    if compilation:
        t.add(TCMP(encoding=3, text="1"))
    if gain:
        t.add(TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text=gain))
    if cover:
        t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=_jpeg(cover)))
    t.save(path)
    return path


async def _library(session, root: Path, **kw) -> Library:
    root.mkdir(parents=True, exist_ok=True)
    lib = Library(name="Music", path=str(root), media_type=MediaType.MUSIC, **kw)
    session.add(lib)
    await session.commit()
    return lib


async def _albums(session) -> dict[str, tuple[str, list[str]]]:
    session.expire_all()
    out = {}
    for a in await session.scalars(select(Album)):
        rows = await session.scalars(select(Track).where(Track.album_id == a.id, Track.missing.is_(False))
                                     .order_by(Track.disc, Track.number))
        out[a.title] = (a.artist.name, [t.title for t in rows])
    return out


# -- tags ------------------------------------------------------------------------


def test_reads_tags(tmp_path):
    got = tags.read(song(tmp_path / "a.mp3", "Levitating", "Dua Lipa feat. DaBaby", "Future Nostalgia", "Dua Lipa", "5/11",
                         "1/2", "2020-03-27", "(13)", gain="-7.25 dB", seconds=3), tmp_path)
    assert (got.title, got.artist, got.main_artist, got.album, got.album_artist) == (
        "Levitating", "Dua Lipa feat. DaBaby", "Dua Lipa", "Future Nostalgia", "Dua Lipa")
    assert (got.number, got.disc, got.year, got.genre, got.track_gain) == (5, 1, 2020, "Pop", -7.25)
    assert 2.8 < got.duration < 3.2 and got.codec == "mp3" and got.tagged
    two = tags.read(song(tmp_path / "b.mp3", "Song", ["First", "Second"]), tmp_path)
    assert (two.artist, two.main_artist) == ("First, Second", "First")
    assert tags.read(song(tmp_path / "c.mp3", "Mrs. Robinson", "Simon & Garfunkel"), tmp_path).main_artist == "Simon & Garfunkel"


def test_untagged_files_go_by_their_names(tmp_path):
    a = tags.read(song(tmp_path / "Nina Simone/Pastel Blues/CD 2/07 - Sinnerman.mp3"), tmp_path)
    assert (a.title, a.artist, a.album, a.number, a.disc, a.tagged) == ("Sinnerman", "Nina Simone", "Pastel Blues", 7, 2, False)
    b = tags.read(song(tmp_path / "Burial - Archangel.mp3"), tmp_path)
    assert (b.title, b.artist, b.album) == ("Archangel", "Burial", None)
    c = tags.read(song(tmp_path / "Prince/1999/99 Problems.mp3"), tmp_path)
    assert c.artist == "Prince" and c.album == "1999"
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"nothing here")
    with pytest.raises(ValueError):
        tags.read(broken, tmp_path)


def test_matching():
    have = [{"id": 1, "title": "Bad Guy (Live)", "artist": "Billie Eilish", "duration": 260},
            {"id": 2, "title": "bad guy", "artist": "Billie Eilish", "duration": 194},
            {"id": 3, "title": "Bad Guy", "artist": "Eminem", "duration": 434}]
    assert best_match({"title": "bad guy", "artist": "Billie Eilish", "duration": 194.1}, have)["id"] == 2
    assert best_match({"title": "bad guy", "artist": "Someone Else", "duration": 194}, have) is None
    assert title_key("Heroes - 2017 Remaster") == title_key("“Heroes”") == "heroes"
    assert title_key("!!!") == "!!!"


# -- scanning --------------------------------------------------------------------


async def test_scan_groups_albums(session, tmp_path):
    root = tmp_path / "music"
    song(root / "Beyonce/Lemonade/01.mp3", "Pray You Catch Me", "Beyoncé", "Lemonade", None, "1", year="2016", genre="R&B", cover="red")
    song(root / "Beyonce/Lemonade/06.mp3", "Freedom", "Beyonce feat. Kendrick Lamar", "Lemonade", None, "10")
    song(root / "Wall/CD1/01.mp3", "In the Flesh?", "Pink Floyd", "The Wall", None, "1")
    song(root / "Wall/CD2/01.mp3", "Hey You", "Pink Floyd", "The Wall", None, "1")
    (root / "Wall/cover.jpg").write_bytes(_jpeg("blue"))
    for i, who in enumerate(("ABBA", "Queen", "Blur", "Pulp")):
        song(root / f"Hits/{i}.mp3", f"Hit {i}", who, "Now 1", None, str(i + 1))
    song(root / "OST/1.mp3", "Theme", "Someone", "Film", "various artists", "1")
    song(root / "Loose.mp3", "Alone", "Nobody")
    (root / "bad.mp3").write_bytes(b"not music")
    lib = await _library(session, root)
    stats = await LibraryScanner(session).scan(lib)
    assert (stats.added, stats.errors) == (10, 1)
    got = await _albums(session)
    assert got["Lemonade"] == ("Beyoncé", ["Pray You Catch Me", "Freedom"])
    assert got["The Wall"] == ("Pink Floyd", ["In the Flesh?", "Hey You"])
    assert got["Now 1"][0] == got["Film"][0] == "Various Artists" and len(got["Now 1"][1]) == 4
    assert got["Unknown Album"] == ("Nobody", ["Alone"])
    rows = {a.title: a for a in await session.scalars(select(Album))}
    assert rows["Lemonade"].year == 2016 and rows["Lemonade"].genre == "R&B"
    assert rows["Lemonade"].cover_path and rows["The Wall"].cover_path and not rows["Now 1"].cover_path
    await session.refresh(lib)
    # Nothing changed: nothing is read again. A cover added later is found all the same.
    seen = []
    real = tags.read
    tags.read = lambda *a: seen.append(a) or real(*a)
    try:
        again = await LibraryScanner(session).scan(lib)
        assert (again.added, again.updated, again.removed) == (0, 0, 0)
        assert seen == []  # not even the folder with a broken file in it
        (root / "Hits/folder.jpg").write_bytes(_jpeg("green"))
        await LibraryScanner(session).scan(lib)
    finally:
        tags.read = real
    session.expire_all()
    assert (await session.scalar(select(Album).where(Album.title == "Now 1"))).cover_path


async def test_moved_and_missing_files(session, tmp_path, client):
    head = await _register(client)
    root = tmp_path / "music"
    one = song(root / "a/1.mp3", "One", "Artist", "Album", track="1")
    two = song(root / "a/2.mp3", "Two", "Artist", "Album", track="2")
    lib = await _library(session, root)
    await LibraryScanner(session).scan(lib)
    ids = {t.title: t.id for t in await session.scalars(select(Track))}
    assert (await client.put(f"/api/v1/music/tracks/{ids['One']}/love", headers=head)).status_code == 204
    (root / "b").mkdir()
    one.rename(root / "b/new name.mp3")
    two.unlink()
    stats = await LibraryScanner(session).scan(lib)
    assert (stats.added, stats.removed) == (0, 1)
    loved = (await client.get("/api/v1/music/tracks?loved=true", headers=head)).json()
    assert [t["id"] for t in loved["tracks"]] == [ids["One"]]
    assert [t["title"] for t in (await client.get("/api/v1/music/tracks", headers=head)).json()["tracks"]] == ["One"]
    # The whole folder gone: a drive that isn't connected. Nothing changes.
    root.rename(tmp_path / "away")
    root.mkdir()
    stats = await LibraryScanner(session).scan(lib)
    assert stats.removed == 0
    job = (await client.get(f"/api/v1/libraries/{lib.id}/scans", headers=head)).json()[0]
    assert job["status"] == "failed" and "connected" in job["message"]
    assert (await client.get("/api/v1/music/tracks", headers=head)).json()["total"] == 1
    # A month later the missing one is forgotten, and an album with nothing left goes too.
    root.rmdir()
    (tmp_path / "away").rename(root)
    (root / "b/new name.mp3").unlink()
    song(root / "c/3.mp3", "Three", "Other", "Else")
    await client.delete(f"/api/v1/music/tracks/{ids['One']}/love", headers=head)
    await LibraryScanner(session).scan(lib)
    old = dt.datetime.now(dt.UTC) - dt.timedelta(days=40)
    from sqlalchemy import update

    await session.execute(update(Track).where(Track.missing.is_(True)).values(updated_at=old))
    await session.commit()
    await LibraryScanner(session).scan(lib)
    session.expire_all()
    assert [t.title for t in await session.scalars(select(Track))] == ["Three"]
    assert [a.name for a in await session.scalars(select(MusicArtist))] == ["Other"]


def test_who_comes_first():
    assert first_of("Coco Jones; COLORS") == ("Coco Jones", True)
    assert first_of("Coco Jones & Leon Thomas") == ("Coco Jones", False)
    assert first_of("Simon & Garfunkel") == ("Simon", False)  # nobody here is called Simon
    for whole in ("Coco Jones", "Florence and the Machine", "Tyler, the Creator", "AC/DC", "Lil Nas X", "; COLORS"):
        assert first_of(whole) is None, whole


async def test_artists_together(session, tmp_path):
    lib = await _library(session, tmp_path / "music")
    for i, name in enumerate(("Coco Jones", "Coco Jones; COLORS", "Coco Jones & Leon Thomas", "Simon & Garfunkel",
                              "Nobody Yet; COLORS", "Prince", "Prince & The Revolution")):
        song(tmp_path / f"music/{i}/1.mp3", f"Song {i}", name, f"Album {i}", name)
    for _ in range(2):  # the second time nothing is new
        await session.refresh(lib)
        await LibraryScanner(session).scan(lib)
        assert {t: a for t, (a, _) in (await _albums(session)).items()} == {
            "Album 0": "Coco Jones", "Album 1": "Coco Jones", "Album 2": "Coco Jones", "Album 3": "Simon & Garfunkel",
            "Album 4": "Nobody Yet", "Album 5": "Prince", "Album 6": "Prince & The Revolution"}
        assert set(await session.scalars(select(MusicArtist.name))) == {
            "Coco Jones", "Simon & Garfunkel", "Nobody Yet", "Prince", "Prince & The Revolution"}
        assert await session.scalar(select(Track.artist_name).where(Track.title == "Song 1")) == "Coco Jones; COLORS"
    song(tmp_path / "music/1/1.mp3", "Song 1", "Coco Jones; COLORS", "Album 1", "Coco Jones; COLORS", genre="R&B", seconds=3)
    await session.refresh(lib)
    await LibraryScanner(session).scan(lib)
    assert (await _albums(session))["Album 1"] == ("Coco Jones", ["Song 1"])


async def test_retagging_moves_a_song(session, tmp_path):
    root = tmp_path / "music"
    path = song(root / "x/1.mp3", "One", "Wrong", "Old")
    lib = await _library(session, root)
    await LibraryScanner(session).scan(lib)
    before = (await session.scalars(select(Track.id))).one()
    song(path, "One", "Right", "New", seconds=4)
    await LibraryScanner(session).scan(lib)
    assert await _albums(session) == {"New": ("Right", ["One"])}
    assert (await session.scalars(select(Track.id))).one() == before


# -- the API ---------------------------------------------------------------------


@pytest.fixture
async def shelf(client, session, tmp_path):
    head = await _register(client)
    root = tmp_path / "music"
    for i, title in enumerate(("Yellow Submarine", "Eleanor Rigby", "Taxman")):
        song(root / f"Beatles/Revolver/{i}.mp3", title, "The Beatles", "Revolver", track=str(i + 1), year="1966",
             genre="Rock", cover="red", seconds=60)
    song(root / "Beyonce/Halo.mp3", "Halo", "Beyoncé", "I Am... Sasha Fierce", track="1", genre="Pop", seconds=60)
    lib = await _library(session, root)
    await LibraryScanner(session).scan(lib)
    ids = {t.title: t.id for t in await session.scalars(select(Track))}
    return client, head, ids, lib


async def test_browse_and_search(shelf):
    c, head, ids, lib = shelf
    get = lambda path: c.get(f"/api/v1/music{path}", headers=head)  # noqa: E731
    everyone = (await get("/artists")).json()
    assert [(a["name"], a["albums"]) for a in everyone["artists"]] == [("The Beatles", 1), ("Beyoncé", 1)]
    page = (await get(f"/artists/{everyone['artists'][0]['id']}")).json()
    assert [a["title"] for a in page["albums"]] == ["Revolver"] and page["appears_on"] == []
    album = (await get(f"/albums/{page['albums'][0]['id']}")).json()
    assert [t["title"] for t in album["tracks"]] == ["Yellow Submarine", "Eleanor Rigby", "Taxman"]
    assert album["year"] == 1966 and album["cover"] and 175 < album["duration"] < 185
    assert (await get(f"/albums/{album['id']}/cover?w=100")).headers["content-type"] == "image/jpeg"
    assert [a["title"] for a in (await get("/albums?genre=Pop")).json()["albums"]] == ["I Am... Sasha Fierce"]
    assert (await get("/albums?sort=random")).json()["total"] == 2
    assert {g["name"]: g["songs"] for g in (await get("/genres")).json()} == {"Rock": 3, "Pop": 1}
    found = (await get("/search?q=beyonce")).json()
    assert [a["name"] for a in found["artists"]] == ["Beyoncé"] and [t["title"] for t in found["tracks"]] == ["Halo"]
    assert [t["title"] for t in (await get("/search?q=beatles rigby")).json()["tracks"]] == ["Eleanor Rigby"]
    assert (await get("/search?q=%25")).json()["tracks"] == []
    home = (await get("/home")).json()
    assert len(home["added"]) == 2 and home["count"] == {"songs": 4, "albums": 2, "artists": 2, "loved": 0}


async def test_stream(shelf, monkeypatch):
    c, head, ids, _ = shelf
    url = f"/api/v1/music/tracks/{ids['Halo']}/stream"
    r = await c.get(url, headers={**head, "Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100 and r.headers["content-type"] == "audio/mpeg"
    token = head["Authorization"].split()[1]
    assert (await c.get(f"{url}?access_token={token}")).status_code == 200
    assert (await c.get(url)).status_code == 401
    assert (await c.get(f"{url}?as=exe", headers=head)).status_code == 400
    if shutil.which("ffmpeg"):
        r = await c.get(f"{url}?as=flac", headers=head)
        assert r.status_code == 200 and r.content[:4] == b"fLaC"
        again = await c.get(f"{url}?as=flac", headers={**head, "Range": "bytes=0-3"})
        assert again.status_code == 206 and again.content == b"fLaC"


async def test_plays(shelf):
    c, head, ids, _ = shelf
    at = dt.datetime(2026, 12, 1, 9, 30, tzinfo=dt.UTC)
    plays = [{"track_id": ids["Halo"], "played_at": at.isoformat(), "seconds": 58},
             {"track_id": ids["Halo"], "played_at": at.isoformat(), "seconds": 58},
             {"track_id": ids["Taxman"], "played_at": (at + dt.timedelta(minutes=2)).isoformat(), "seconds": 31},
             {"track_id": ids["Taxman"], "played_at": (at + dt.timedelta(minutes=5)).isoformat(), "seconds": 8},
             {"track_id": 999, "played_at": at.isoformat(), "seconds": 60}]
    assert (await c.post("/api/v1/music/plays", headers=head, json={"plays": plays})).json() == {"saved": 2}
    assert (await c.post("/api/v1/music/plays", headers=head, json={"plays": plays})).json() == {"saved": 0}
    heard = (await c.get("/api/v1/music/history", headers=head)).json()
    assert [h["title"] for h in heard] == ["Taxman", "Halo"] and heard[1]["track"]["id"] == ids["Halo"]
    assert heard[1]["played_at"].startswith("2026-12-01T09:30:00") and heard[1]["played_at"][-1] in "Z0"
    home = (await c.get("/api/v1/music/home", headers=head)).json()
    assert [a["title"] for a in home["recent"]] == ["Revolver", "I Am... Sasha Fierce"]
    artist = (await c.get(f"/api/v1/music/artists/{heard[0]['track']['artist_id']}", headers=head)).json()
    assert [t["title"] for t in artist["top"]] == ["Taxman"]


async def test_playlists(shelf, session, tmp_path):
    c, head, ids, lib = shelf
    base = "/api/v1/music/playlists"
    p = (await c.post(base, headers=head, json={"name": "Mix", "track_ids": [ids["Halo"], ids["Taxman"]]})).json()
    assert p["songs"] == 2 and p["mine"] and len(p["covers"]) == 1
    assert (await c.post(f"{base}/{p['id']}/tracks", headers=head,
                         json={"track_ids": [ids["Eleanor Rigby"], 999]})).json() == {"added": 1}
    full = (await c.get(f"{base}/{p['id']}", headers=head)).json()
    assert [e["title"] for e in full["entries"]] == ["Halo", "Taxman", "Eleanor Rigby"]
    e = [x["id"] for x in full["entries"]]
    assert (await c.put(f"{base}/{p['id']}/order", headers=head, json={"entry_ids": [e[2], e[0]]})).status_code == 204
    assert (await c.delete(f"{base}/{p['id']}/entries/{e[0]}", headers=head)).status_code == 204
    full = (await c.get(f"{base}/{p['id']}", headers=head)).json()
    assert [x["title"] for x in full["entries"]] == ["Eleanor Rigby", "Taxman"]
    # A song that isn't here yet keeps its place until its file arrives.
    session.add(PlaylistEntry(playlist_id=p["id"], position=1, title="Crazy in Love (feat. Jay-Z)", artist="Beyoncé",
                              album="", duration=60, source_key="s1"))
    await session.commit()
    full = (await c.get(f"{base}/{p['id']}", headers=head)).json()
    assert full["waiting"] == 1 and [x["waiting"] for x in full["entries"]].count(True) == 1
    song(Path(lib.path) / "Beyonce/Crazy.mp3", "Crazy In Love", "Beyoncé feat. Jay-Z", "Dangerously in Love", seconds=60)
    await LibraryScanner(session).scan(lib)
    session.expire_all()
    full = (await c.get(f"{base}/{p['id']}", headers=head)).json()
    assert full["waiting"] == 0 and any(x["track"] and x["track"]["title"] == "Crazy In Love" for x in full["entries"])
    assert (await c.patch(f"{base}/{p['id']}", headers=head, json={"follow": True})).status_code == 400
    assert (await c.patch(f"{base}/{p['id']}", headers=head, json={"name": "Best"})).json()["name"] == "Best"

    # Someone else sees it once it's shared, and can't change it.
    from trove.security import hash_password

    session.add(User(username="kid", password_hash=hash_password("correct horse battery")))
    await session.commit()
    kid = _auth((await c.post("/api/v1/auth/login", json={"username": "kid", "password": "correct horse battery"}))
                .json()["access_token"])
    assert (await c.get(f"{base}/{p['id']}", headers=kid)).status_code == 404
    await c.patch(f"{base}/{p['id']}", headers=head, json={"shared": True})
    assert [(x["name"], x["mine"]) for x in (await c.get(base, headers=kid)).json()] == [("Best", False)]
    assert (await c.delete(f"{base}/{p['id']}", headers=kid)).status_code == 403
    # Limited to other libraries: no songs, no covers, no streaming.
    me = await session.scalar(select(User).where(User.username == "kid"))
    me.library_ids = "[999]"
    await session.commit()
    assert (await c.get("/api/v1/music/tracks", headers=kid)).json()["total"] == 0
    assert (await c.get("/api/v1/music/home", headers=kid)).json()["count"]["songs"] == 0
    assert (await c.get(f"/api/v1/music/tracks/{ids['Halo']}/stream", headers=kid)).status_code == 404
    assert all(x["track"] is None for x in (await c.get(f"{base}/{p['id']}", headers=kid)).json()["entries"])
    assert (await c.delete(f"{base}/{p['id']}", headers=head)).status_code == 204
    assert (await c.get(base, headers=head)).json() == []


async def test_older_apps_never_see_a_music_library(shelf):
    c, head, _, lib = shelf
    assert (await c.get("/api/v1/libraries", headers=head)).json() == []
    rows = (await c.get("/api/v1/libraries?music=1", headers=head)).json()
    assert [(x["media_type"], x["item_count"]) for x in rows] == [("music", 4)]
    # Taking the library away keeps the playlists' and history's own words for the songs.
    assert (await c.delete(f"/api/v1/libraries/{lib.id}", headers=head)).status_code == 204
    assert (await c.get("/api/v1/music/tracks", headers=head)).json()["total"] == 0
