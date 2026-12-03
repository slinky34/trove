"""Per-library metadata sources: order, and filling gaps from the next source."""

from __future__ import annotations

import uuid

from trove.metadata.base import MetadataMatch
from trove.models import Item, Library, MediaType


async def test_library_order_and_gap_filling(client, session, tmp_path, monkeypatch):
    from trove.metadata import service as svc

    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}
    lib = Library(name="Books", path=str(tmp_path), media_type=MediaType.BOOK)
    session.add(lib)
    await session.flush()
    item = Item(library_id=lib.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title="Dune", sort_title="Dune")
    session.add(item)
    await session.commit()

    default = (await client.get(f"/api/v1/libraries/{lib.id}/metadata-sources", headers=auth)).json()
    assert default["custom"] is False and default["default"][0] == "hardcover"
    assert {s["name"] for s in default["sources"]} >= {"googlebooks", "openlibrary", "itunes", "amazon"}

    r = await client.put(f"/api/v1/libraries/{lib.id}/metadata-sources", headers=auth,
                         json={"order": ["openlibrary", "itunes", "nope", "anilist"], "fill_gaps": True})
    body = r.json()
    assert body["custom"] and [s["name"] for s in body["sources"] if s["used"]] == ["openlibrary", "itunes"]

    asked = []

    async def fake_search(self, provider, title, author, limit, user_id, media_type=None):
        asked.append(provider)
        if provider == "openlibrary":
            return [MetadataMatch(provider="openlibrary", remote_id="OL1", title="Dune", confidence=0.95)]
        return [MetadataMatch(provider=provider, remote_id="x", title="Dune", confidence=0.9,
                              description="Desert planet.", cover_url="https://example.com/c.jpg")]

    async def fake_get(self, provider, remote_id, user_id=None, media_type=None):
        return None

    monkeypatch.setattr(svc.EnrichmentService, "_search_one", fake_search)
    monkeypatch.setattr(svc.EnrichmentService, "get", fake_get)
    service = svc.EnrichmentService(session)
    from sqlalchemy.orm import selectinload

    from trove.models import ItemCredit

    loaded = await session.get(Item, item.id, options=[selectinload(Item.credits).selectinload(ItemCredit.author),
                                                       selectinload(Item.series)], populate_existing=True)
    match = await service.match_item(loaded)
    assert asked == ["openlibrary", "itunes"]
    assert match.provider == "openlibrary" and match.remote_id == "OL1"
    assert match.description == "Desert planet." and match.extra["filled_from"]["cover_url"] == "itunes"


def test_amazon_product_page_parses_quickly_without_narrators():
    """Regression: a narrator regex over the whole page took minutes on real Amazon
    pages, froze the server and made the container unhealthy."""
    import time

    from trove.metadata.amazon import parse_product

    filler = "<div>" + "x" * 200 + "</div>"
    authors = '<span class="author notFaded"><span><a href="/a">Krystal Clark</a><span class="contribution"><span>(Author)</span></span></span></span>'
    page = ('<span id="productTitle"> Alpha Inmates </span>' + authors + (filler + '<span class="author">') * 3000
            + filler * 2000)
    start = time.monotonic()
    match = parse_product(page, "B0D7L8S7B1", "com")
    assert time.monotonic() - start < 2
    assert match.title == "Alpha Inmates" and match.authors == ["Krystal Clark"] and match.narrators == []


def test_long_store_titles_are_shortened_for_searching():
    from trove.metadata.service import search_title

    t = ("Alpha Inmates' Omega Hucow: A Reverse Harem Romance Omegaverse Romance Captive Romance "
         "(Reverse Harem Pregnancy Shorts Book 1)")
    assert search_title(t) == "Alpha Inmates' Omega Hucow"
    assert search_title("Dune") == "Dune"
    assert search_title("Mistborn: The Final Empire") == "Mistborn: The Final Empire"


def test_search_title_drops_file_numbers_and_series_subtitles():
    from trove.metadata.service import search_title

    assert search_title("1 - Orc's Craving: Monster Mate Hunt") == "Orc's Craving: Monster Mate Hunt"
    assert search_title("01. Dune") == "Dune"
    assert search_title("Book 2: The Two Towers") == "The Two Towers"
    assert search_title("1984") == "1984"
    assert search_title("Dune") == "Dune"


def test_amazon_books_use_the_kindle_or_print_edition_not_audible():
    """Books matched on Amazon were filled from the Audible page (narrators,
    'Audible Studios', listening length). Results now point at the Kindle edition,
    and audiobook-only results go last."""
    from trove.metadata.amazon import is_audible_page, parse_search, print_edition_on_page

    def result(asin, title, formats):
        links = "".join(f'<a class="a-link-normal" href="/x/dp/{a}/ref=sr">{f}</a>' for a, f in formats)
        return (f'<div data-asin="{asin}" data-component-type="s-search-result">'
                f'<h2><span>{title}</span></h2>{links}</div>')

    page = (result("B0AUDIO001", "Dune (audio only)", [("B0AUDIO001", "Audible Audiobook")])
            + result("B0AUDIO002", "Dune", [("B0AUDIO002", "Audible Audiobook"), ("B0KINDLE01", "Kindle"),
                                            ("0441172717", "Paperback")]))
    books = parse_search(page, "com", "Dune", None, want_print=True)
    assert [m.remote_id for m in books] == ["B0KINDLE01", "B0AUDIO001"]
    audio = parse_search(page, "com", "Dune", None, want_print=False)
    assert [m.remote_id for m in audio] == ["B0AUDIO001", "B0AUDIO002"]

    audible = ('<div id="audibleProductDetails">Listening Length 21 hours</div>'
               '<div id="tmmSwatches"><a href="/Dune/dp/B0KINDLE01/ref=tmm"><span>Kindle</span></a>'
               '<a href="/Dune/dp/B0AUDIO002/ref=tmm"><span>Audible Audiobook</span></a></div>')
    assert is_audible_page(audible) and not is_audible_page("<span id='productTitle'>Dune</span>")
    assert print_edition_on_page(audible) == "B0KINDLE01"
