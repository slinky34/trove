"""Provider pluggability.

The guarantee under test: a fresh instance contacts nobody. Providers are
connected per instance, scans never touch them, and every provider-backed
endpoint refuses cleanly until an operator plugs one in.
"""

from __future__ import annotations

import pytest

from trove.metadata.base import ProviderError
from trove.metadata.providers import (
    HARDCOVER,
    MANGAUPDATES,
    ProviderNotConnected,
    ProviderRegistry,
    get_spec,
    list_specs,
    spec_for_media,
)
from trove.models import MediaType


def test_registry_describes_every_provider_declaratively():
    """The API and UI render from these specs, so they must be self-describing."""
    for spec in list_specs():
        assert spec.name and spec.label and spec.summary
        assert spec.docs_url.startswith("https://")
        assert spec.media_types
        for field in spec.fields:
            assert field.name and field.label


def test_provider_selection_by_media_type():
    from trove.metadata.providers import specs_for_media

    assert [s.name for s in specs_for_media(MediaType.BOOK)] == ["hardcover", "googlebooks", "amazon", "itunes", "openlibrary"]
    assert [s.name for s in specs_for_media(MediaType.AUDIOBOOK)] == ["audible", "hardcover", "itunes", "googlebooks", "amazon"]
    assert [s.name for s in specs_for_media(MediaType.COMIC)] == ["anilist", "mangaupdates", "comicvine"]
    assert spec_for_media(MediaType.BOOK) is HARDCOVER


def test_hardcover_requires_credentials_mangaupdates_does_not():
    assert HARDCOVER.requires_credentials is True
    assert MANGAUPDATES.requires_credentials is False


def test_unknown_provider_is_rejected():
    with pytest.raises(ProviderError):
        get_spec("goodreads")


async def test_nothing_is_connected_on_a_fresh_instance(session):
    registry = ProviderRegistry(session)
    states = await registry.states()
    assert states, "the registry should still advertise providers"
    # Providers that need an account stay off until connected; keyless public
    # catalogues are on by default and can be switched off.
    for s in states:
        if s.spec.default_enabled:
            assert s.usable, s.spec.name
        else:
            assert not s.connected and not s.usable, s.spec.name


async def test_using_an_unconnected_provider_raises(session):
    registry = ProviderRegistry(session)
    with pytest.raises(ProviderNotConnected):
        await registry.require_usable(HARDCOVER.name)
    with pytest.raises(ProviderNotConnected):
        await registry.require_usable(MANGAUPDATES.name)
    # Crucially it raises rather than falling back to an anonymous request.
    with pytest.raises(ProviderNotConnected):
        await registry.hardcover_token()


async def test_connect_requires_declared_credentials(session):
    registry = ProviderRegistry(session)
    with pytest.raises(ProviderError):
        await registry.connect(HARDCOVER.name, {})


async def test_connect_and_disconnect_round_trip(session):
    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "tok_abc"}, account_label="alice")

    state = await registry.state(HARDCOVER.name)
    assert state.connected and state.enabled and state.usable
    assert state.account_label == "alice"
    assert await registry.hardcover_token() == "tok_abc"

    await registry.disconnect(HARDCOVER.name)
    assert not (await registry.state(HARDCOVER.name)).connected


async def test_credential_free_provider_connects_without_fields(session):
    registry = ProviderRegistry(session)
    await registry.connect(MANGAUPDATES.name, {})
    assert (await registry.state(MANGAUPDATES.name)).usable


async def test_disabling_keeps_credentials(session):
    """Toggling off must not force the operator to re-enter a token they cannot
    read back from the UI."""
    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "tok_abc"})

    await registry.set_enabled(HARDCOVER.name, False)
    state = await registry.state(HARDCOVER.name)
    assert state.connected is True and state.enabled is False and state.usable is False

    await registry.set_enabled(HARDCOVER.name, True)
    assert await registry.hardcover_token() == "tok_abc"


async def test_reconnecting_without_a_token_keeps_the_stored_one(session):
    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "tok_abc"})
    await registry.connect(HARDCOVER.name, {"access_token": ""}, enabled=True)
    assert await registry.hardcover_token() == "tok_abc"


async def test_a_users_own_token_wins_over_the_instance_token(session):
    """Reading status is personal, so writes must use the user's own account."""
    from trove.models import User, UserIntegration
    from trove.security import hash_password

    user = User(username="alice", password_hash=hash_password("x" * 12))
    session.add(user)
    await session.flush()

    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "instance_token"})
    assert await registry.hardcover_token(user.id) == "instance_token"

    session.add(
        UserIntegration(
            user_id=user.id, provider=HARDCOVER.name, access_token="alice_token", enabled=True
        )
    )
    await session.flush()
    assert await registry.hardcover_token(user.id) == "alice_token"


async def test_a_linked_user_account_alone_makes_hardcover_usable(session):
    """A user with their own token should not need the admin to connect one."""
    from trove.models import User, UserIntegration
    from trove.security import hash_password

    user = User(username="bob", password_hash=hash_password("x" * 12))
    session.add(user)
    await session.flush()
    session.add(
        UserIntegration(
            user_id=user.id, provider=HARDCOVER.name, access_token="bob_token", enabled=True
        )
    )
    await session.flush()

    registry = ProviderRegistry(session)
    state = await registry.require_usable(HARDCOVER.name, user.id)
    assert state.user_linked is True
    assert await registry.hardcover_token(user.id) == "bob_token"


# -- enrichment gating and ORM loading -------------------------------------


async def _library_with_one_book(session, tmp_path, make_epub):
    from trove.models import Library
    from trove.scanner import LibraryScanner

    root = tmp_path / "books"
    make_epub("a.epub", title="Neuromancer", author="William Gibson", directory=root)
    library = Library(name="Books", path=str(root), media_type=MediaType.BOOK)
    session.add(library)
    await session.commit()
    await LibraryScanner(session).scan(library)
    return library


async def test_scanning_never_contacts_a_provider(session, tmp_path, make_epub, monkeypatch):
    """The core guarantee: a scan is a filesystem operation, full stop."""
    import trove.metadata.service as service_module

    async def explode(*_args, **_kwargs):
        raise AssertionError("a scan must never fetch remote metadata")

    monkeypatch.setattr(service_module.EnrichmentService, "search", explode)
    monkeypatch.setattr(service_module.EnrichmentService, "match_item", explode)
    monkeypatch.setattr(service_module, "fetch_image", explode)

    library = await _library_with_one_book(session, tmp_path, make_epub)
    from sqlalchemy import select

    from trove.models import Item

    items = (await session.execute(select(Item))).scalars().all()
    assert len(items) == 1
    assert items[0].metadata_fetched_at is None  # untouched by any provider
    assert library.fetch_metadata is False  # opt-in, not the default


async def test_enrich_refuses_when_no_provider_is_connected(session, tmp_path, make_epub):
    from trove.metadata import EnrichmentService

    library = await _library_with_one_book(session, tmp_path, make_epub)
    registry = ProviderRegistry(session)
    for name in ("googlebooks", "openlibrary", "itunes"):
        await registry.set_enabled(name, False)
    await session.commit()
    with pytest.raises(ProviderNotConnected):
        await EnrichmentService(session).enrich_library(library.id)


async def test_enrich_loads_relationships_eagerly(session, tmp_path, make_epub, monkeypatch):
    """Regression: Item.authors walks credit.author, so a bare
    selectinload(Item.credits) left it lazy and blew up mid-enrichment."""
    from trove.metadata import EnrichmentService
    from trove.metadata.base import MetadataMatch

    library = await _library_with_one_book(session, tmp_path, make_epub)
    registry = ProviderRegistry(session)
    await registry.connect(HARDCOVER.name, {"access_token": "tok"})
    await session.commit()

    seen: list[str] = []

    async def fake_search(self, provider, title, author=None, limit=5, user_id=None, media_type=None):
        # Reaching here at all proves item.authors resolved without a lazy load.
        seen.append(f"{title}|{author}")
        return [
            MetadataMatch(
                provider=HARDCOVER.name,
                remote_id="42",
                title="Neuromancer",
                confidence=1.0,
                subtitle="A Cyberspace Novel",
                description="From the provider.",
            )
        ]

    async def no_isbn_match(self, isbn13, user_id):
        # The fixture EPUB carries an ISBN, and match_item tries that first.
        # Stubbed so the test stays offline.
        return None

    monkeypatch.setattr(EnrichmentService, "_search_one", fake_search)
    monkeypatch.setattr(EnrichmentService, "_by_isbn", no_isbn_match)

    applied = await EnrichmentService(session).enrich_library(library.id)
    assert applied == 1
    # The first source answers; the rest are only asked to fill gaps (cover, publisher…).
    assert set(seen) == {"Neuromancer|William Gibson"}, seen

    from sqlalchemy import select

    from trove.models import Item

    item = await session.scalar(select(Item))
    assert item.hardcover_id == "42"
    assert item.metadata_fetched_at is not None
    # Gaps are filled...
    assert item.subtitle == "A Cyberspace Novel"
    # ...but what the file already said is left alone. The file is the thing the
    # user actually owns; a provider guess must not overwrite it.
    assert item.description == "Notes on the Analytical Engine."
