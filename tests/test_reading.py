"""Phase 6: highlights hub + export, Readwise, CBL reading lists, series links."""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select

from trove import highlights, readinglists, serieslinks
from trove.models import Bookmark, Item, Library, MediaType, Series, UserIntegration


async def _setup(client, session, tmp_path):
    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    books = Library(name="Books", path=str(tmp_path / "b"), media_type=MediaType.BOOK)
    comics = Library(name="Comics", path=str(tmp_path / "c"), media_type=MediaType.COMIC)
    session.add_all([books, comics])
    await session.flush()
    dune = Item(library_id=books.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title="Dune", sort_title="Dune")
    session.add(dune)
    bat = Series(library_id=comics.id, name="Batman (2011)")
    nw = Series(library_id=comics.id, name="Nightwing")
    session.add_all([bat, nw])
    await session.flush()
    issues = {}
    for s, n in ((bat, 1), (bat, 2), (nw, 1)):
        it = Item(library_id=comics.id, media_type=MediaType.COMIC, uuid=str(uuid.uuid4()), title=f"{s.name} #{n}",
                  sort_title=f"{s.name} {n}", series_id=s.id, series_index=float(n))
        session.add(it)
        issues[(s.name, n)] = it
    await session.commit()
    return h, dune, bat, nw, issues


async def test_highlights_add_list_filter_export(client, session, tmp_path):
    h, dune, *_ = await _setup(client, session, tmp_path)
    r = await client.post(f"/api/v1/items/{dune.id}/highlights", headers=h, json={
        "locator": "epubcfi(/6/4!/4/2,/1:0,/1:20)", "text": "Fear is the mind-killer.", "note": "litany",
        "chapter": "Book One", "color": "green", "percent": 12.5})
    assert r.status_code == 201 and r.json()["color"] == "green" and r.json()["source"] == "web"
    session.add(Bookmark(user_id=1, item_id=dune.id, locator="p12", highlight_text="The spice must flow.",
                         color="koreader:yellow"))
    session.add(Bookmark(user_id=1, item_id=dune.id, locator="epubcfi(/6/8)", title="a plain bookmark"))
    await session.commit()

    rows = (await client.get("/api/v1/highlights", headers=h)).json()
    assert {x["text"] for x in rows} == {"Fear is the mind-killer.", "The spice must flow."}
    assert [x["text"] for x in (await client.get("/api/v1/highlights?source=koreader", headers=h)).json()] == ["The spice must flow."]
    assert [x["text"] for x in (await client.get("/api/v1/highlights?color=green", headers=h)).json()] == ["Fear is the mind-killer."]
    assert len((await client.get("/api/v1/highlights?q=litany", headers=h)).json()) == 1
    # plain bookmarks stay out of highlights, highlights stay out of bookmarks
    assert [b["title"] for b in (await client.get(f"/api/v1/items/{dune.id}/bookmarks", headers=h)).json()] == ["a plain bookmark"]

    md = await client.get("/api/v1/highlights/export?format=markdown", headers=h)
    assert md.status_code == 200 and "## Dune" in md.text and "> Fear is the mind-killer." in md.text and "litany" in md.text
    csv = await client.get("/api/v1/highlights/export?format=csv", headers=h)
    assert csv.text.splitlines()[0].startswith("book,authors,chapter,highlight")
    js = await client.get("/api/v1/highlights/export?format=json", headers=h)
    assert len(js.json()) == 2

    hid = rows[0]["id"] if rows[0]["source"] == "web" else rows[1]["id"]
    await client.patch(f"/api/v1/bookmarks/{hid}", headers=h, json={"color": "pink", "note": "edited"})
    again = {x["id"]: x for x in (await client.get("/api/v1/highlights", headers=h)).json()}
    assert again[hid]["color"] == "pink" and again[hid]["note"] == "edited"


async def test_readwise_push_shapes_the_payload(client, session, tmp_path, monkeypatch):
    h, dune, *_ = await _setup(client, session, tmp_path)
    session.add(UserIntegration(user_id=1, provider="readwise", access_token="rw-token", remote_user_id=""))
    b = Bookmark(user_id=1, item_id=dune.id, locator="x", highlight_text="Quote", note="n", color="web:yellow")
    session.add(b)
    await session.commit()
    sent = {}

    class FakeClient:
        def __init__(self, *a, headers=None, **k):
            sent["headers"] = headers

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None):
            sent["url"], sent["json"] = url, json

            class R:
                status_code = 200
            return R()

    monkeypatch.setattr(highlights.httpx, "AsyncClient", FakeClient)
    assert await highlights.push_readwise(session, 1, [b.id]) == 1
    assert sent["url"] == "https://readwise.io/api/v2/highlights/"
    assert sent["headers"]["Authorization"] == "Token rw-token"
    hl = sent["json"]["highlights"][0]
    assert hl["text"] == "Quote" and hl["title"] == "Dune" and hl["note"] == "n" and hl["category"] == "books"

    # A library left out of Readwise in Settings sends nothing.
    rw = await session.scalar(select(UserIntegration).where(UserIntegration.provider == "readwise"))
    rw.library_ids = json.dumps([dune.library_id + 999])
    await session.commit()
    sent.clear()
    assert await highlights.push_readwise(session, 1, [b.id]) == 0
    assert sent == {}


CBL = b"""<?xml version="1.0"?>
<ReadingList xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <Name>Court of Owls</Name>
  <Books>
    <Book Series="Batman" Number="1" Volume="2011" Year="2011"/>
    <Book Series="Nightwing" Number="1" Volume="2011" Year="2011"/>
    <Book Series="Batman" Number="2" Volume="2011" Year="2011"/>
    <Book Series="Batman Annual" Number="1" Volume="2012" Year="2012"/>
  </Books>
</ReadingList>"""


async def test_cbl_import_keeps_order_and_reports_missing(client, session, tmp_path):
    h, _dune, _bat, _nw, issues = await _setup(client, session, tmp_path)
    r = await client.post("/api/v1/shelves/import-cbl", headers={**h, "Content-Type": "application/xml"}, content=CBL)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Court of Owls" and body["matched"] == 3 and body["total"] == 4
    assert body["missing"] == [{"series": "Batman Annual", "number": "1", "year": "2012"}]
    items = (await client.get(f"/api/v1/shelves/{body['shelf_id']}/items", headers=h)).json()["items"]
    assert [i["id"] for i in items] == [issues[("Batman (2011)", 1)].id, issues[("Nightwing", 1)].id,
                                       issues[("Batman (2011)", 2)].id]
    bad = await client.post("/api/v1/shelves/import-cbl", headers=h, content=b"<!DOCTYPE x [<!ENTITY a 'b'>]><x/>")
    assert bad.status_code == 400


def test_cbl_name_matching():
    assert readinglists.norm("The Batman (2011)") == readinglists.norm("Batman")
    assert readinglists._num("12.5") == 12.5 and readinglists._num("") is None


async def test_series_links_manual_and_anilist(client, session, tmp_path, monkeypatch):
    h, _dune, bat, nw, _ = await _setup(client, session, tmp_path)
    r = await client.post(f"/api/v1/series/{bat.id}/links", headers=h, json={"target_id": nw.id, "relation": "spin-off"})
    assert r.status_code == 201
    links = (await client.get(f"/api/v1/series/{bat.id}/links", headers=h)).json()
    assert links[0]["title"] == "Nightwing" and links[0]["relation"] == "spin-off" and links[0]["in_library"]
    back = (await client.get(f"/api/v1/series/{nw.id}/links", headers=h)).json()
    assert back[0]["title"] == "Batman (2011)" and back[0]["relation"] == "main story"

    nw.anilist_id = "200"
    bat.anilist_id = "100"
    await session.commit()

    async def fake_gql(query, variables):
        return {"Media": {"relations": {"edges": [
            {"relationType": "SEQUEL", "node": {"id": 200, "type": "MANGA", "title": {"english": "Nightwing"}}},
            {"relationType": "SEQUEL", "node": {"id": 300, "type": "ANIME", "title": {"english": "The Anime"}}},
            {"relationType": "ADAPTATION", "node": {"id": 301, "type": "ANIME", "title": {"english": "Batman TV"}}},
            {"relationType": "SIDE_STORY", "node": {"id": 400, "type": "MANGA", "title": {"romaji": "Gaiden"}}},
        ]}}}

    monkeypatch.setattr(serieslinks, "_gql", fake_gql)
    assert (await client.post(f"/api/v1/series/{bat.id}/links/lookup", headers=h)).json() == {"found": 3}
    links = (await client.get(f"/api/v1/series/{bat.id}/links", headers=h)).json()
    rels = [(x["relation"], x["title"], x["in_library"]) for x in links]
    assert ("sequel", "Nightwing", True) in rels and ("side story", "Gaiden", False) in rels
    assert ("adaptation", "Batman TV", False) in rels and all(t != "The Anime" for _, t, _ in rels)
    manual = next(x for x in links if x["source"] == "manual")
    assert (await client.delete(f"/api/v1/series/{bat.id}/links/{manual['id']}", headers=h)).status_code == 204


async def test_reader_fonts_admin_adds_users_list_file_is_public(full_client):
    from trove.api.v1.fonts import guess_style

    assert guess_style("Literata-SemiBoldItalic.ttf") == ("Literata", 600, "italic")
    assert guess_style("AtkinsonHyperlegible-Bold.woff2") == ("Atkinson Hyperlegible", 700, "normal")
    assert guess_style("Merriweather.otf") == ("Merriweather", 400, "normal")

    admin = (await full_client.post("/api/v1/auth/register",
                                    json={"username": "boss", "password": "correct-horse-battery"})).json()["access_token"]
    h = {"Authorization": f"Bearer {admin}"}
    ttf = b"\x00\x01\x00\x00" + b"\x00" * 200
    r = await full_client.post("/api/v1/fonts", headers=h,
                               files=[("files", ("Literata-BoldItalic.ttf", ttf, "font/ttf"))])
    assert r.status_code == 200, r.text
    font = r.json()[0]
    assert (font["family"], font["weight"], font["style"], font["format"]) == ("Literata", 700, "italic", "truetype")
    bad = await full_client.post("/api/v1/fonts", headers=h,
                                 files=[("files", ("evil.ttf", b"<html>nope</html>", "font/ttf"))])
    assert bad.status_code == 400

    got = await full_client.get(font["url"])  # no sign-in: loaded from inside the book
    assert got.status_code == 200 and got.content == ttf and got.headers["content-type"] == "font/ttf"

    r = await full_client.patch(f"/api/v1/fonts/{font['id']}", headers=h, json={"family": "Literata Pro"})
    assert r.json()["family"] == "Literata Pro"
    assert [f["family"] for f in (await full_client.get("/api/v1/fonts", headers=h)).json()] == ["Literata Pro"]

    await full_client.post("/api/v1/auth/register", json={"username": "reader", "password": "correct-horse-battery"})
    tok = (await full_client.post("/api/v1/auth/login",
                                  json={"username": "reader", "password": "correct-horse-battery"})).json().get("access_token")
    if tok:
        rh = {"Authorization": f"Bearer {tok}"}
        assert len((await full_client.get("/api/v1/fonts", headers=rh)).json()) == 1
        assert (await full_client.delete(f"/api/v1/fonts/{font['id']}", headers=rh)).status_code == 403

    assert (await full_client.delete(f"/api/v1/fonts/{font['id']}", headers=h)).status_code == 200
    assert (await full_client.get(font["url"])).status_code == 404
