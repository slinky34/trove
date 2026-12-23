"""Phase 7: scoped API keys, proxy sign-in, filters + editions, gaps, year in review."""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select

from tests.conftest import own_password
from trove.api.v1.series import missing_numbers
from trove.models import (
    Author,
    Item,
    ItemCredit,
    Library,
    MediaFile,
    MediaType,
    ReadingProgress,
    ReadStatus,
    Series,
)


async def _setup(client, session, tmp_path):
    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    a = Library(name="Books", path=str(tmp_path / "a"), media_type=MediaType.BOOK)
    b = Library(name="Audio", path=str(tmp_path / "b"), media_type=MediaType.AUDIOBOOK)
    session.add_all([a, b])
    await session.flush()
    herbert = Author(name="Frank Herbert")
    session.add(herbert)
    dune = Item(library_id=a.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title="Dune", sort_title="Dune",
                publisher="Ace", language="en", page_count=600,
                published_at=dt.datetime(1965, 1, 1, tzinfo=dt.UTC))
    dune_audio = Item(library_id=b.id, media_type=MediaType.AUDIOBOOK, uuid=str(uuid.uuid4()), title="Dune",
                      sort_title="Dune", publisher="Macmillan Audio", language="en")
    other = Item(library_id=a.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title="Dune",
                 sort_title="Dune", language="fr")  # a different "Dune", different author
    session.add_all([dune, dune_audio, other])
    await session.flush()
    session.add_all([ItemCredit(item_id=dune.id, author_id=herbert.id, role="author", position=0),
                     ItemCredit(item_id=dune_audio.id, author_id=herbert.id, role="author", position=0)])
    other_author = Author(name="Someone Else")
    session.add(other_author)
    await session.flush()
    session.add(ItemCredit(item_id=other.id, author_id=other_author.id, role="author", position=0))
    await session.commit()
    return h, a, b, dune, dune_audio, other


async def test_scoped_api_keys(client, session, tmp_path):
    h, a, b, dune, dune_audio, _ = await _setup(client, session, tmp_path)
    key = (await client.post("/api/v1/me/api-keys", headers=h,
                             json={"name": "ro", "read_only": True, "library_ids": [a.id]})).json()
    assert key["read_only"] is True and key["library_ids"] == [a.id]
    kh = {"X-Api-Key": key["key"]}
    titles = {(i["id"]) for i in (await client.get("/api/v1/items", headers=kh)).json()["items"]}
    assert dune.id in titles and dune_audio.id not in titles
    assert (await client.get(f"/api/v1/items/{dune_audio.id}", headers=kh)).status_code in (403, 404)
    r = await client.patch(f"/api/v1/items/{dune.id}", headers=kh, json={"title": "Changed"})
    assert r.status_code == 403 and "read-only" in r.text
    # a normal key still writes
    full = (await client.post("/api/v1/me/api-keys", headers=h, json={"name": "rw"})).json()
    r = await client.post("/api/v1/items/status", headers={"X-Api-Key": full["key"]},
                          json={"item_ids": [dune.id], "status": "reading"})
    assert r.status_code == 200


async def test_proxy_sign_in(client, monkeypatch):
    from trove.config import get_settings

    s = get_settings()
    assert (await client.post("/api/v1/auth/proxy", headers={"Remote-User": "bob"})).status_code == 401
    monkeypatch.setattr(s, "auth_proxy_header", "Remote-User")
    monkeypatch.setattr(s, "auth_proxy_trusted", "10.0.0.0/8")
    # the test client's address isn't in the trusted range
    assert (await client.post("/api/v1/auth/proxy", headers={"Remote-User": "bob"})).status_code == 401
    monkeypatch.setattr(s, "auth_proxy_trusted", "127.0.0.1, testclient")
    from trove import proxyauth

    monkeypatch.setattr(proxyauth, "trusted", lambda host: True)
    r = await client.post("/api/v1/auth/proxy", headers={"Remote-User": "bob", "Remote-Name": "Bob B"})
    assert r.status_code == 200
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})).json()
    assert me["username"] == "bob" and me["is_admin"] is True  # first account
    assert (await client.post("/api/v1/auth/proxy")).status_code == 401  # no header


def test_proxy_trusted_ranges(monkeypatch):
    from trove import proxyauth
    from trove.config import get_settings

    monkeypatch.setattr(get_settings(), "auth_proxy_trusted", "172.18.0.0/16, 192.168.1.5")
    assert proxyauth.trusted("172.18.4.2") and proxyauth.trusted("192.168.1.5")
    assert not proxyauth.trusted("192.168.1.6") and not proxyauth.trusted("garbage") and not proxyauth.trusted(None)


async def test_filters_editions_and_table_fields(client, session, tmp_path):
    h, a, b, dune, dune_audio, other = await _setup(client, session, tmp_path)
    items = (await client.get("/api/v1/items?publishers=Ace", headers=h)).json()["items"]
    assert [i["id"] for i in items] == [dune.id] and items[0]["year"] == 1965 and items[0]["publisher"] == "Ace"
    assert [i["id"] for i in (await client.get("/api/v1/items?languages=FR", headers=h)).json()["items"]] == [other.id]
    facets = (await client.get("/api/v1/facets", headers=h)).json()
    assert "Ace" in facets["publishers"] and set(facets["languages"]) == {"en", "fr"}
    detail = (await client.get(f"/api/v1/items/{dune.id}", headers=h)).json()
    assert [e["id"] for e in detail["editions"]] == [dune_audio.id]
    assert detail["publisher"] == "Ace"


def test_missing_numbers():
    assert missing_numbers([1, 2, 5, 6, 9]) == ["3–4", "7–8"]
    assert missing_numbers([3, 4]) == ["1–2"]
    assert missing_numbers([1, 2, 2.5, 3]) == []
    assert missing_numbers([1, 2], total=4) == ["3–4"]
    assert missing_numbers([0, 1, 3]) == ["2"]


async def test_series_gaps_and_year_review(client, session, tmp_path):
    h, a, b, dune, *_ = await _setup(client, session, tmp_path)
    s = Series(library_id=a.id, name="Dune Chronicles")
    session.add(s)
    await session.flush()
    for n in (1, 2, 4):
        session.add(Item(library_id=a.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title=f"D{n}",
                         sort_title=f"D{n}", series_id=s.id, series_index=float(n)))
    session.add(ReadingProgress(user_id=1, item_id=dune.id, status=ReadStatus.FINISHED, percent=100.0,
                                finished_at=dt.datetime(2026, 3, 2, tzinfo=dt.UTC), rating=5))
    await session.commit()
    health = (await client.get("/api/v1/library-health", headers=h)).json()
    assert health["series_gaps"] == [{"series_id": s.id, "name": "Dune Chronicles", "volumes": ["3"], "chapters": []}]
    yr = (await client.get("/api/v1/stats/year/2026", headers=h)).json()
    assert yr["books_finished"] == 1 and yr["pages_read"] == 600 and yr["longest"]["id"] == dune.id
    assert yr["first"]["title"] == "Dune" and yr["top_rated"][0]["id"] == dune.id
    earned = {x["id"] for x in yr["achievements"] if x["earned"]}
    assert "first_finish" in earned and "ten_books" not in earned


def test_side_stories_keep_their_place():
    from types import SimpleNamespace

    from trove.api.v1.series import classify

    def item(title, idx=None):
        return SimpleNamespace(title=title, files=[], series_index=idx, chapter_kind=None, volume_number=None)

    assert classify(item("Side Story 3")) == {"kind": "special", "volume": None, "number": 3.0, "side": True}
    c = classify(item("Episode 101 (Side Story 1)"))
    assert c["kind"] == "chapter" and c["number"] == 101.0 and c["side"] is True
    assert classify(item("Chapter 12"))["side"] is False
    for t in ("side.1", "Side 2", "side_3"):
        c = classify(item(t, 1.0))
        assert c["kind"] == "special" and c["side"] is True, t
    assert classify(item("side.1"))["number"] == 1.0
    assert missing_numbers([1, 2, 3]) == []


async def test_permissions_gate_metadata_edits_and_devices(client, session, tmp_path):
    h, a, b, dune, *_ = await _setup(client, session, tmp_path)
    r = await client.post("/api/v1/users", headers=h, json={
        "username": "bob", "password": "correct-horse-battery", "library_ids": [a.id],
        "permissions": {"edit_metadata": False, "opds": False, "api_keys": False}})
    assert r.status_code == 201 and r.json()["library_ids"] == [a.id]
    bh = {"Authorization": f"Bearer {await own_password(client, 'bob', 'correct-horse-battery')}"}
    assert (await client.patch(f"/api/v1/items/{dune.id}", headers=bh, json={"title": "X"})).status_code == 403
    assert (await client.post("/api/v1/me/api-keys", headers=bh, json={"name": "k"})).status_code == 403
    bob = r.json()["id"]
    await client.patch(f"/api/v1/users/{bob}", headers=h, json={"permissions": {"edit_metadata": True}})
    assert (await client.patch(f"/api/v1/items/{dune.id}", headers=bh, json={"title": "Dune!"})).status_code == 200
    perms = (await client.get("/api/v1/me/permissions", headers=bh)).json()
    assert perms["permissions"]["edit_metadata"] is True and perms["permissions"]["opds"] is False
    assert perms["library_ids"] == [a.id]


def test_eink_copy_is_grayscale_and_screen_width(tmp_path):
    import io
    import zipfile

    from PIL import Image

    from trove import eink

    src = tmp_path / "ch1.cbz"
    with zipfile.ZipFile(src, "w") as z:
        for n in range(2):
            buf = io.BytesIO()
            Image.new("RGB", (1600, 6000), (200, 30, 30)).save(buf, "PNG")
            z.writestr(f"{n:03}.png", buf.getvalue())
        z.writestr("ComicInfo.xml", "<ComicInfo/>")
    out = eink.build(src, tmp_path / "out.cbz", eink.pick_width(1072))
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert names == ["000.jpg", "001.jpg", "ComicInfo.xml"]
        with Image.open(io.BytesIO(z.read("000.jpg"))) as im:
            assert im.mode == "L" and im.width == 1072 and im.height == 4020
    assert eink.pick_width(1080) == 1072 and eink.pick_width(0) == 1264
    # Colour e-readers keep their colours.
    out = eink.build(src, tmp_path / "out-c.cbz", 1072, color=True)
    with zipfile.ZipFile(out) as z, Image.open(io.BytesIO(z.read("000.jpg"))) as im:
        assert im.mode == "RGB" and im.width == 1072
        r, g, b = im.getpixel((10, 10))
        assert r > 150 and g < 80


async def test_eink_copies_are_made_one_at_a_time(tmp_path, monkeypatch):
    import asyncio
    import io
    import zipfile

    from PIL import Image

    from trove import eink

    src = tmp_path / "ch.cbz"
    with zipfile.ZipFile(src, "w") as z:
        buf = io.BytesIO()
        Image.new("RGB", (1600, 9000), (20, 120, 220)).save(buf, "JPEG")
        z.writestr("000.jpg", buf.getvalue())
    calls, running, peak = [], 0, 0
    real = eink.build

    def slow_build(s, d, w, c=False):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        calls.append(d.name)
        try:
            import time
            time.sleep(0.05)
            return real(s, d, w, c)
        finally:
            running -= 1

    monkeypatch.setattr(eink, "build", slow_build)
    eink._gate = None
    a, b2 = tmp_path / "a.cbz", tmp_path / "b.cbz"
    # The same chapter asked for twice, plus another chapter, all at once.
    await asyncio.gather(eink.build_once(src, a, 1072), eink.build_once(src, a, 1072), eink.build_once(src, b2, 1072))
    assert sorted(calls) == ["a.cbz", "b.cbz"] and peak == 1
    with zipfile.ZipFile(a) as z, Image.open(io.BytesIO(z.read("000.jpg"))) as im:
        assert im.width == 1072


async def test_official_order_puts_side_stories_in_place(client, session, tmp_path, monkeypatch):
    from trove import officialorder
    from trove.officialorder import Official

    h, a, *_ = await _setup(client, session, tmp_path)
    s = Series(library_id=a.id, name="Webtoon X")
    session.add(s)
    await session.flush()
    for t, idx in (("Episode 1", 1.0), ("Episode 2", 2.0), ("Episode 3", 3.0), ("side.1", None)):
        session.add(Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title=t, sort_title=t,
                         series_id=s.id, series_index=idx))
    await session.commit()

    async def fake(url, cookies=None):
        return [Official(1, "Episode 1", 1.0, False), Official(2, "Episode 2", 2.0, False),
                Official(3, "Side Story 1", None, True), Official(4, "Episode 3", 3.0, False)]

    monkeypatch.setattr(officialorder, "fetch", fake)
    r = await client.post(f"/api/v1/series/{s.id}/official-order", headers=h,
                          json={"url": "https://www.webtoons.com/en/x/list?title_no=1"})
    assert r.status_code == 200 and r.json()["matched"] == 4, r.text
    d = (await client.get(f"/api/v1/series/{s.id}", headers=h)).json()
    assert [c["title"] for c in d["chapters"]] == ["Episode 1", "Episode 2", "side.1", "Episode 3"]
    assert d["specials"] == [] and d["chapters"][2]["side"] is True
    assert d["official_url"].startswith("https://www.webtoons.com")
    assert (await client.delete(f"/api/v1/series/{s.id}/official-order", headers=h)).status_code == 204


def test_official_sites():
    from trove.officialorder import _classify, site_of

    assert site_of("https://www.webtoons.com/en/x/list?title_no=1") == "WEBTOON"
    assert site_of("https://m.tapas.io/series/abc") == "Tapas"
    assert site_of("https://example.com") is None
    assert _classify("Episode 12", "The fall") == (12.0, False)
    assert _classify("Episode 40", "Side Story 2")[1] is True
    for host, name in (("www.lezhinus.com", "Lezhin"), ("www.lezhin.com", "Lezhin"), ("www.lezhin.jp", "Lezhin"),
                       ("www.tappytoon.com", "Tappytoon"), ("manta.net", "Manta"), ("www.mrblue.com", "Mr.Blue")):
        assert site_of(f"https://{host}/x") == name


def test_clean_pasted_links():
    from trove.officialorder import clean_url, site_of

    assert clean_url("https://www.lezhinus.com/en/comic/revenge#") == "https://www.lezhinus.com/en/comic/revenge"
    assert clean_url(" www.lezhinus.com/en/comic/revenge/#top. ") == "https://www.lezhinus.com/en/comic/revenge"
    assert clean_url("https://www.webtoons.com/en/x/list?title_no=12&utm_source=share#") == \
        "https://www.webtoons.com/en/x/list?title_no=12"
    assert clean_url("https://manta.net/en/series/x?seriesId=3874&fbclid=1") == "https://manta.net/en/series/x?seriesId=3874"
    assert site_of(clean_url("<https://WWW.MRBLUE.COM/webtoon/wt_1>")) == "Mr.Blue"


def test_cookie_paste_is_checked():
    import pytest

    from trove.officialorder import clean_cookie

    assert clean_cookie("Cookie: a=1; b=x%20y;\n c=") == "a=1; b=x%20y; c="
    assert clean_cookie('_ga=GA1.1.2; prefs={"a":1, "b":2}; s=a b') == '_ga=GA1.1.2; prefs={"a":1, "b":2}; s=a b'
    for bad in ("# created: 2026 AGE-SECRET-KEY-1ABC", "AGE-SECRET-KEY-1ABC", "just some text", "", "a=1; b c"):
        with pytest.raises(ValueError):
            clean_cookie(bad)


def test_publisher_page_parsers():
    import json

    from trove.officialorder import parse_lezhin, parse_manta, parse_mrblue, parse_tappytoon

    eps = [{"seq": 3, "name": "x1", "display": {"type": "x", "title": "Special Episode (1)"}},
           {"seq": 1, "name": "1", "display": {"type": "g", "title": "Episode 1"}},
           {"seq": 2, "name": "2", "display": {"type": "g", "title": "Episode 2"}}]
    rsc = json.dumps('{"comic":{"episodes":' + json.dumps(eps) + '}}')[1:-1]
    lz = parse_lezhin(f'<script>self.__next_f.push([1,"{rsc}"])</script>')
    assert [(o.title, o.number, o.side) for o in lz] == [("Episode 1", 1.0, False), ("Episode 2", 2.0, False),
                                                       ("Special Episode (1)", None, True)]
    # Other shapes Lezhin has used: a preview list before the full one, a
    # second push argument, the list inside a JSON string, a plain <script>.
    two = json.dumps('{"preview":{"episodes":[' + json.dumps(eps[1]) + ']},"x":"{\\"episodes\\":'
                     + json.dumps(eps).replace('"', '\\"') + '}"}')[1:-1]
    lz2 = parse_lezhin(f'<script nonce="n">self.__next_f.push([1, "{two}"]);</script>')
    assert len(lz2) == 3
    lz3 = parse_lezhin('<script>window.__DATA__ = {"episodeList": ' + json.dumps(eps) + '};</script>')
    assert len(lz3) == 3 and lz3[2].side

    def nd(props):
        return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": props})}</script>'

    m = parse_manta(nd({"pageProps": {"initialSeries": {"episodes": [{"ord": 2}, {"ord": 1}]}}}))
    assert [o.title for o in m] == ["Episode 1", "Episode 2"]

    tt, total = parse_tappytoon(nd({"initialState": {"entities": {
        "comics": {"1": {"totalChaptersCount": 99}},
        "chapters": {"a": {"order": 2, "title": "Episode 2"}, "b": {"order": 1, "title": "Episode 1"}}}}}))
    assert [o.number for o in tt] == [1.0, 2.0] and total == 99

    mb = parse_mrblue('<ul><li data-vol="2"><strong class="vol-title">1화</strong></li>'
                      '<li data-vol="1"><strong class="vol-title">예고편</strong></li>'
                      '<li data-vol="3"><strong class="vol-title">2화</strong>'
                      '<span class="vol-sub-title">Hi</span></li></ul>')
    assert [(o.title, o.number, o.side) for o in mb] == [("예고편", None, True), ("1화", 1.0, False),
                                                       ("2화 Hi", 2.0, False)]


async def test_koreader_overview_devices_and_settings(client, session, tmp_path):
    h, *_ = await _setup(client, session, tmp_path)
    r = await client.post("/api/v1/koreader/hello", headers=h,
                          json={"device_id": "abc123", "model": "Kobo_spaColour", "version": "2.5.0"})
    assert r.status_code == 200 and r.json()["settings"]["folder"] == "series"
    users = (await client.get("/api/v1/users", headers=h)).json()
    assert users[0]["koreader_devices"][0]["name"] == "Kobo_spaColour"
    assert users[0]["koreader_devices"][0]["plugin_version"] == "2.5.0"
    o = (await client.get("/api/v1/koreader/overview", headers=h)).json()
    dev = o["devices"][0]
    assert dev["name"] == "Kobo_spaColour" and dev["plugin_version"] == "2.5.0"
    assert (await client.patch(f"/api/v1/koreader/devices/{dev['id']}", headers=h,
                               json={"name": "Kobo Clara Colour", "retired": True})).status_code == 200
    o = (await client.get("/api/v1/koreader/overview", headers=h)).json()
    assert o["devices"][0]["name"] == "Kobo Clara Colour" and o["devices"][0]["retired"] is True
    p = (await client.put("/api/v1/koreader/settings", headers=h, json={"folder": "series", "file": "index_title"})).json()
    assert p == {"hide_audiobooks": True, "folder": "series", "file": "index_title", "library_folders": {}}
    # Per-library folders: relative to the device's Trove folder, merged one at a time.
    p = (await client.put("/api/v1/koreader/settings", headers=h,
                          json={"library_folders": {"1": " Manhwa ", "2": "/Books//Fiction/", "3": "../../etc"}})).json()
    assert p["library_folders"] == {"1": "Manhwa", "2": "Books/Fiction", "3": "etc"}
    p = (await client.put("/api/v1/koreader/settings", headers=h, json={"library_folders": {"2": ""}})).json()
    assert p["library_folders"] == {"1": "Manhwa", "3": "etc"} and p["folder"] == "series"
    r = await client.post("/api/v1/koreader/hello", headers=h, json={"device_id": "abc123", "version": "2.5.0"})
    assert r.json()["settings"]["folder"] == "series"
    # Only what was picked is stored, so defaults can change later.
    import json

    from trove.models import User

    u = await session.get(User, 1)
    await session.refresh(u)
    stored = json.loads(u.preferences)["koreader"]
    assert "hide_audiobooks" not in stored and stored["file"] == "index_title"


def test_series_key_matches_name_variants():
    from trove.scanner.service import series_key

    assert series_key("Pumpkin Spice (Official)") == series_key("pumpkin spice") == series_key("Pumpkin-Spice [Webtoon]")
    assert series_key("Dune") != series_key("Dune Messiah")


async def test_merge_series_replaces_online_standins(client, session, tmp_path):
    h, a, *_ = await _setup(client, session, tmp_path)
    online = Series(library_id=a.id, name="Pumpkin Spice")
    disk = Series(library_id=a.id, name="Pumpkin Spice (Official)")
    session.add_all([online, disk])
    await session.flush()
    stand_in = Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title="Ch 1", sort_title="1",
                    series_id=online.id, series_index=1.0, guid="ext:1")
    extra = Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title="Ch 2", sort_title="2",
                 series_id=online.id, series_index=2.0, guid="ext:2")
    real = Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title="Ch 1", sort_title="1",
                series_id=disk.id, series_index=1.0)
    session.add_all([stand_in, extra, real])
    await session.flush()
    session.add(ReadingProgress(user_id=1, item_id=stand_in.id, status=ReadStatus.READING, percent=50.0))
    await session.commit()
    r = await client.post(f"/api/v1/series/{disk.id}/merge", headers=h, json={"other_id": online.id})
    assert r.status_code == 200 and r.json() == {"moved": 1, "replaced_online": 1}
    d = (await client.get(f"/api/v1/series/{disk.id}", headers=h)).json()
    assert sorted(c["number"] for c in d["chapters"]) == [1.0, 2.0]
    assert (await client.get(f"/api/v1/series/{online.id}", headers=h)).status_code == 404
    from sqlalchemy import select

    p = (await session.execute(select(ReadingProgress).where(ReadingProgress.item_id == real.id))).scalars().all()
    assert len(p) == 1 and p[0].percent == 50.0


async def test_remove_online_chapters_and_online_only_series(client, session, tmp_path):
    h, a, *_ = await _setup(client, session, tmp_path)
    mixed = Series(library_id=a.id, name="Mixed")
    online = Series(library_id=a.id, name="Only Online")
    session.add_all([mixed, online])
    await session.flush()

    def ch(series, n, guid=None):
        return Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title=f"Ch {n}",
                    sort_title=str(n), series_id=series.id, series_index=float(n), guid=guid)

    s1, s2, real = ch(mixed, 1, "ext:11"), ch(mixed, 2, "ext:12"), ch(mixed, 3)
    session.add_all([s1, s2, real, ch(online, 1, "ext:21"), ch(online, 2, "ext:22")])
    await session.commit()

    r = (await client.post(f"/api/v1/series/{mixed.id}/remove-online", headers=h,
                           json={"item_ids": [s1.id, real.id]})).json()
    assert r == {"removed": 1, "left": 2, "series_deleted": False}  # the downloaded chapter is never removed
    r = (await client.post(f"/api/v1/series/{mixed.id}/remove-online", headers=h, json={"stop_following": True})).json()
    assert r == {"removed": 1, "left": 1, "series_deleted": False}
    r = (await client.post(f"/api/v1/series/{online.id}/remove-online", headers=h, json={"stop_following": True})).json()
    assert r["series_deleted"] is True
    assert (await client.get(f"/api/v1/series/{online.id}", headers=h)).status_code == 404


async def test_book_series_lists_books_not_chapters(client, session, tmp_path):
    h, a, *_ = await _setup(client, session, tmp_path)
    s = Series(library_id=a.id, name="Midnight Heat")
    session.add(s)
    await session.flush()
    for t, idx in (("The Princess Trap", 1.0), ("The Roommate Risk", 2.0)):
        it = Item(library_id=a.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title=t, sort_title=t,
                  series_id=s.id, series_index=idx)
        session.add(it)
        await session.flush()
        session.add(MediaFile(item_id=it.id, path=str(tmp_path / f"{t}.epub"), fmt="epub"))
    await session.commit()
    d = (await client.get(f"/api/v1/series/{s.id}", headers=h)).json()
    assert d["media_type"] == "book"
    assert d["chapters"] == [] and [v["title"] for v in d["volumes"]] == ["The Princess Trap", "The Roommate Risk"]
    assert d["continue_label"] == "Book 1"
    assert d["can_upload"] is False


async def test_bare_numbered_chapters_are_chapters(client, session, tmp_path):
    h, a, *_ = await _setup(client, session, tmp_path)
    s = Series(library_id=a.id, name="Can't Think Straight")
    session.add(s)
    await session.flush()
    for stem in ("Can't Think Straight 132", "Can't Think Straight - 133.5", "Can't Think Straight"):
        it = Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title="Can't Think Straight",
                  sort_title="Can't Think Straight", series_id=s.id)
        session.add(it)
        await session.flush()
        session.add(MediaFile(item_id=it.id, path=str(tmp_path / f"{stem}.cbz"), fmt="cbz"))
    await session.commit()
    d = (await client.get(f"/api/v1/series/{s.id}", headers=h)).json()
    assert [c["number"] for c in d["chapters"]] == [132.0, 133.5]
    # One with nothing to go on stays an extra, but isn't labelled with the series name.
    assert [x["title"] for x in d["specials"]] == ["Untitled extra"]


async def test_goal_counts_books_and_whole_finished_series(client, session, tmp_path):
    h, a, b, dune, *_ = await _setup(client, session, tmp_path)
    me = (await client.get("/api/v1/auth/me", headers=h)).json()["id"]
    now = dt.datetime.now(dt.UTC)
    done = Series(library_id=a.id, name="Done Manhwa", status="completed")
    running = Series(library_id=a.id, name="Running Manhwa", status="ongoing")
    session.add_all([done, running])
    await session.flush()
    chapters = []
    for s in (done, running):
        for n in range(3):
            it = Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title=f"Ch {n}",
                      sort_title=f"Ch {n}", series_id=s.id, series_index=float(n))
            session.add(it)
            chapters.append(it)
    await session.flush()
    for it in [dune, *chapters]:
        session.add(ReadingProgress(user_id=me, item_id=it.id, status=ReadStatus.FINISHED, finished_at=now, percent=100))
    await session.commit()
    st = (await client.get("/api/v1/stats", headers=h)).json()
    # Dune + the completed series; not 7 chapters, not the still-running series.
    assert st["goal"]["done"] == 2
    assert st["goal_by_month"][-1]["count"] == 2


async def test_publisher_cookie_setting_rejects_non_cookies(client, session, tmp_path):
    h, *_ = await _setup(client, session, tmp_path)
    r = await client.put("/api/v1/sources/settings", headers=h, json={"lezhin_cookie": "AGE-SECRET-KEY-1ABC"})
    assert r.status_code == 400 and "doesn't look like a Lezhin cookie" in r.text
    r = await client.put("/api/v1/sources/settings", headers=h, json={"lezhin_cookie": "Cookie: a=1; b=2"})
    assert r.status_code == 200 and r.json()["lezhin_cookie"] is True


async def test_backup_copied_to_second_folder(client, session, tmp_path, monkeypatch):
    from trove import tools

    h, *_ = await _setup(client, session, tmp_path)
    r = await client.put("/api/v1/sources/settings", headers=h, json={"backup_copy_to": "/no/such/folder"})
    assert r.status_code == 400
    extra = tmp_path / "nas"
    extra.mkdir()
    r = await client.put("/api/v1/sources/settings", headers=h, json={"backup_copy_to": str(extra), "backup_keep": 3})
    assert r.status_code == 200
    import os

    for i in range(5):
        f = tmp_path / f"trove-auto-{i}.zip"
        f.write_bytes(b"z")
        os.utime(f, (1000 + i, 1000 + i))
        out = tools.copy_backup(f, extra, 3)
        os.utime(out, (1000 + i, 1000 + i))
    assert sorted(p.name for p in extra.glob("trove-auto-*.zip")) == ["trove-auto-2.zip", "trove-auto-3.zip", "trove-auto-4.zip"]


async def test_download_folder_picks_or_makes_a_library(client, session, tmp_path, monkeypatch):
    import trove.api.v1.libraries as libs

    async def no_scan(library_id, job_id=None):
        return None

    monkeypatch.setattr(libs, "run_scan", no_scan)
    h, a, b, *_ = await _setup(client, session, tmp_path)
    (tmp_path / "a" / "sub").mkdir(parents=True)
    (tmp_path / "new-books").mkdir()
    url = "/api/v1/sources/download-folder"
    # An existing library's own folder selects it.
    r = await client.post(url, headers=h, json={"key": "book_library_id", "path": str(tmp_path / "a")})
    assert r.status_code == 200 and r.json()["library_id"] == a.id and not r.json()["created"]
    # A folder inside a library, or a library of another type, is refused.
    assert (await client.post(url, headers=h, json={"key": "book_library_id", "path": str(tmp_path / "a" / "sub")})).status_code == 400
    assert (await client.post(url, headers=h, json={"key": "audiobook_library_id", "path": str(tmp_path / "a")})).status_code == 400
    # A folder that isn't a library is asked about first, and nothing changes.
    new = str((tmp_path / "new-books").resolve())
    r = await client.post(url, headers=h, json={"key": "book_library_id", "path": new, "make_library": None})
    assert r.json()["ask"] and r.json()["library_id"] is None
    cfg = (await client.get("/api/v1/sources/settings", headers=h)).json()
    assert cfg["book_library_id"] == a.id and cfg["book_folder"] == ""
    # "Only save there" keeps it out of the libraries. Saving the page leaves it alone.
    r = await client.post(url, headers=h, json={"key": "book_library_id", "path": new, "make_library": False})
    cfg = r.json()["settings"]
    assert cfg["book_library_id"] is None and cfg["book_folder"] == new
    cfg = (await client.put("/api/v1/sources/settings", headers=h, json={**cfg, "book_folder": "/etc"})).json()
    assert cfg["book_folder"] == new
    from trove.sources.books import _destination

    where = await _destination(session, cfg, "book")
    assert where.path == new and where.id is None and where not in session
    assert await session.scalar(select(Library).where(Library.path == new)) is None
    assert (await client.post(url, headers=h, json={"key": "manga_library_id", "path": new, "make_library": False})).status_code == 400
    # Picking a library again lets go of the folder.
    cfg = (await client.put("/api/v1/sources/settings", headers=h, json={**cfg, "book_library_id": a.id})).json()
    assert cfg["book_library_id"] == a.id and cfg["book_folder"] == ""
    # A new folder becomes a library of the right type and is saved as the destination.
    r = await client.post(url, headers=h, json={"key": "book_library_id", "path": str(tmp_path / "new-books")})
    body = r.json()
    assert r.status_code == 200 and body["created"] and body["name"] == "new-books"
    assert body["settings"]["book_library_id"] == body["library_id"]
    lib = await session.get(Library, body["library_id"])
    assert lib.media_type == MediaType.BOOK


async def test_series_bookmarks_in_reading_order(client, session, tmp_path):
    h, a, *_ = await _setup(client, session, tmp_path)
    s = Series(name="Tiger", library_id=a.id)
    session.add(s)
    await session.flush()
    ch2 = Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title="Ch. 2", sort_title="Ch. 2",
               series_id=s.id, series_index=2)
    ch1 = Item(library_id=a.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title="Ch. 1", sort_title="Ch. 1",
               series_id=s.id, series_index=1)
    session.add_all([ch2, ch1])
    await session.commit()
    for item, page in ((ch2, 4), (ch1, 9), (ch1, 2)):
        r = await client.post(f"/api/v1/items/{item.id}/bookmarks", headers=h,
                              json={"locator": f"page:{page}", "percent": page})
        assert r.status_code == 201
    rows = (await client.get(f"/api/v1/series/{s.id}/bookmarks", headers=h)).json()
    assert [(r["item_title"], r["locator"]) for r in rows] == [("Ch. 1", "page:2"), ("Ch. 1", "page:9"), ("Ch. 2", "page:4")]
