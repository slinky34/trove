"""Author photos and bios: which sources are asked, and what gets filled."""

from __future__ import annotations

import uuid

from trove import people
from trove.models import Author, Item, ItemCredit, Library, MediaType


async def test_audiobook_people_ask_audible_first_and_only_fill_gaps(session, tmp_path, monkeypatch):
    lib = Library(name="Audio", path=str(tmp_path), media_type=MediaType.AUDIOBOOK)
    session.add(lib)
    await session.flush()
    item = Item(library_id=lib.id, media_type=MediaType.AUDIOBOOK, uuid=str(uuid.uuid4()), title="X", sort_title="X")
    weir = Author(name="Andy Weir", biography="Hand-written bio.")
    session.add_all([item, weir])
    await session.flush()
    session.add(ItemCredit(item_id=item.id, author_id=weir.id, role="author"))
    await session.commit()

    asked = []

    def source(name, result):
        async def f(c, who):
            asked.append(name)
            return result
        f.__name__ = name
        return f

    monkeypatch.setattr(people, "_audnexus", source("audnexus", {"bio": "Audible bio", "image": "https://x/a.jpg", "source": "Audible"}))
    monkeypatch.setattr(people, "_anilist", source("anilist", None))
    monkeypatch.setattr(people, "_wikipedia", source("wikipedia", {"bio": "Wiki bio", "image": None, "source": "Wikipedia"}))
    monkeypatch.setattr(people, "_openlibrary", source("openlibrary", None))
    monkeypatch.setattr(people, "store_cover", lambda *a, **k: "ab/author.jpg")

    class FakeResp:
        status_code = 200
        content = b"x" * 5000

    async def fake_get(self, url, **kw):
        return FakeResp()

    import httpx

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    used = await people.enrich_person(session, weir)
    assert asked == ["audnexus"]  # photo found there; the bio was already set by hand
    assert weir.biography == "Hand-written bio." and weir.image_path == "ab/author.jpg"
    assert used == ["Audible"] and weir.looked_up_at is not None

    # "Get bio & photo" by hand replaces both from the first source that has them.
    asked.clear()
    await people.enrich_person(session, weir, force=True)
    assert weir.biography == "Audible bio"


def test_wikipedia_only_trusts_articles_about_writers_and_artists():
    assert people._PROFESSION.search("American novelist (born 1972)")
    assert people._PROFESSION.search("Japanese manga artist")
    assert not people._PROFESSION.search("English footballer")
