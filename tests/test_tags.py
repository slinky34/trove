"""Tapping a tag shows everything that has it."""

from tests.test_media_hub import _auth, _register
from trove.models import Item, Library, MediaType, Tag


async def test_a_tag_shows_everything_that_has_it(client, session):
    token = await _register(client)
    books = Library(name="Books", path="/books", media_type=MediaType.BOOK)
    comics = Library(name="Comics", path="/comics", media_type=MediaType.COMIC)
    session.add_all([books, comics])
    await session.flush()
    romance, both = Tag(name="Romance", kind="genre"), Tag(name="Fiction, romance", kind="genre")
    dark, fiction = Tag(name="Dark", kind="genre"), Tag(name="Fiction", kind="genre")
    for title, library, tags in [
        ("One", books, [romance, dark]), ("Two", comics, [romance]), ("Three", books, [both]), ("Four", books, [fiction]),
    ]:
        session.add(Item(title=title, sort_title=title, uuid=title, library_id=library.id, media_type=library.media_type, tags=tags))
    await session.commit()

    async def tagged(name):
        r = await client.get("/api/v1/items", headers=_auth(token), params={"tags": name, "collapse_series": "true"})
        return {i["title"] for i in r.json()["items"]}

    assert await tagged("Romance") == {"One", "Two"}
    # The comma is part of this one's name.
    assert await tagged("Fiction, romance") == {"Three"}
    assert await tagged("Dark,Fiction") == {"One", "Four"}
