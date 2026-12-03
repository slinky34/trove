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

    async def fake_get(self, provider, remote_id, user_id=None):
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
