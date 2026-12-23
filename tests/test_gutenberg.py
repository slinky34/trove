"""Project Gutenberg as a source of free ebooks."""

import httpx
import pytest

from trove.sources import books, gutenberg

SEARCH = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>https://www.gutenberg.org/ebooks/authors/search.opds/?query=x</id><title>Authors</title><content type="text">One</content></entry>
<entry><id>https://www.gutenberg.org/ebooks/84.opds</id><title>Frankenstein; or, The modern Prometheus</title><content type="text">Mary Wollstonecraft Shelley</content></entry>
<entry><id>https://www.gutenberg.org/ebooks/99.opds</id><title>Old Tales</title><content type="text">829 downloads</content></entry>
</feed>"""
ONE = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Frankenstein</title>
<link type="application/epub+zip" rel="http://opds-spec.org/acquisition" href="https://www.gutenberg.org/ebooks/84.epub.noimages"/>
<link type="application/epub+zip" rel="http://opds-spec.org/acquisition" href="https://evil.test/84.epub3.images"/>
<link type="application/epub+zip" rel="http://opds-spec.org/acquisition" href="https://www.gutenberg.org/ebooks/84.epub3.images"/>
</entry></feed>"""


@pytest.fixture
def site(monkeypatch):
    asked, body = [], {"book": b"PK\x03\x04book"}

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        path = request.url.path
        if path == "/ebooks/search.opds/":
            return httpx.Response(200, text=SEARCH)
        if path == "/ebooks/84.opds":
            return httpx.Response(200, text=ONE)
        return httpx.Response(200, content=body["book"])

    monkeypatch.setattr(gutenberg, "SITE", "https://www.gutenberg.org")
    real = httpx.AsyncClient
    monkeypatch.setattr(gutenberg.httpx, "AsyncClient",
                        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}))
    return asked, body


async def test_search_and_download(site, tmp_path):
    asked, body = site
    hit, nameless = await gutenberg.search("frankenstein", ["en"])
    assert (hit["title"], hit["creator"]) == ("Frankenstein; or, The modern Prometheus", "Mary Wollstonecraft Shelley")
    assert nameless["creator"] == ""
    assert asked[0].url.params["query"] == "frankenstein l.en" and len(asked) == 1
    # Their terms: say who is asking, with somewhere to write to.
    assert asked[0].headers["user-agent"].startswith("Trove/") and "+https://" in asked[0].headers["user-agent"]

    got = await gutenberg.download(hit["payload"], tmp_path, hit["creator"], "Frankenstein")
    assert got == tmp_path / "Mary Wollstonecraft Shelley" / "Frankenstein.epub" and got.read_bytes().startswith(b"PK")
    assert str(asked[-1].url) == "https://www.gutenberg.org/ebooks/84.epub3.images"

    body["book"] = b"<html>slow down</html>"
    with pytest.raises(gutenberg.GutenbergError, match="web page"):
        await gutenberg.download(hit["payload"], tmp_path, "Someone", "Frankenstein")
    assert not list((tmp_path / "Someone").iterdir())
    with pytest.raises(gutenberg.GutenbergError):
        await gutenberg.download({"number": "../../x"}, tmp_path, "A", "B")


def test_only_the_book_that_was_asked_for():
    hit = {"title": "Frankenstein; or, The modern Prometheus", "creator": "Mary Wollstonecraft Shelley"}
    assert gutenberg.is_book(hit, "Frankenstein: The 1818 Text", "Mary Shelley")
    assert not gutenberg.is_book(hit, "Frankenstein", "Junji Ito")
    assert not gutenberg.is_book(hit, "Frankenstein", None)
    assert not gutenberg.is_book(hit, "Frankenstein in Baghdad", "Mary Shelley")


async def test_newer_books_can_still_be_requested(site, monkeypatch):
    async def catalogue(q, kind="book", limit=24):
        return [{"id": "openlibrary:1", "title": "New", "creator": "", "payload": {"source": "openlibrary"}}]

    monkeypatch.setattr(books, "openlibrary_search", catalogue)
    results, errors = await books.search({}, "book", "frankenstein")
    assert errors == [] and [r["payload"]["source"] for r in results] == ["gutenberg", "gutenberg", "openlibrary"]
    assert "gutenberg" not in books.enabled_sources({}, "audiobook")
    assert books.enabled_sources({"source_disabled": "gutenberg"}, "book") == []


async def test_waiting_requests_ask_it_once_each(session, site, tmp_path, monkeypatch):
    from trove.models import MediaRequest, User
    from trove.services import dispatch
    from trove.sources import settings

    async def nothing(q, kind="book", limit=24):
        return []

    async def cfg(session):
        return {"book_folder": str(tmp_path)}

    monkeypatch.setattr(books, "openlibrary_search", nothing)
    monkeypatch.setattr(settings, "load", cfg)
    user = User(username="u", password_hash="x")
    session.add(user)
    await session.flush()
    for title in ("Something New", "Something Newer"):
        session.add(MediaRequest(user_id=user.id, kind="book", title=title, creator="A Writer", status="approved"))
    await session.commit()
    for _ in range(4):
        await dispatch.check_requests()
    assert len(site[0]) == 2
