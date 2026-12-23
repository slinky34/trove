"""Provider registry and connection management.

Providers are described declaratively so that adding one means writing a client
and appending a `ProviderSpec` — no changes to the API layer, and none to the UI,
which renders whatever fields the spec declares.

Nothing here contacts a provider unless an operator has connected it on this
instance. `get_client()` raises `ProviderNotConnected` rather than quietly
falling back to an unauthenticated call, so an un-configured install can never
leak requests to a third party.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from trove.metadata.base import ProviderError, ProviderUnavailable
from trove.models import MediaType, ProviderConnection, UserIntegration


class ProviderNotConnected(ProviderError):
    """Raised when a provider is used before it has been connected.

    Distinct from ProviderUnavailable: this is a configuration state the user can
    fix in Settings, not a transient outage, and the API maps it to 409 so the UI
    can prompt rather than show an error.
    """


@dataclass(frozen=True)
class ProviderField:
    """One credential/config input, rendered by the UI without provider-specific code."""

    name: str
    label: str
    secret: bool = True
    required: bool = True
    placeholder: str = ""
    help: str = ""


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    label: str
    summary: str
    docs_url: str
    # Which libraries this provider is consulted for.
    media_types: tuple[MediaType, ...]
    # Instance-level credential fields. Empty means the public API needs no
    # account — but the provider must still be explicitly enabled before use.
    fields: tuple[ProviderField, ...] = ()
    # True when individual users additionally link their own account, which is
    # what personal reading sync uses.
    supports_user_accounts: bool = False
    supports_reading_sync: bool = False
    notes: str = ""
    # Public, keyless APIs are switched on out of the box; an admin can turn
    # them off. Anything needing credentials stays off until connected.
    default_enabled: bool = False

    @property
    def requires_credentials(self) -> bool:
        return any(f.required for f in self.fields)


HARDCOVER = ProviderSpec(
    name="hardcover",
    label="Hardcover",
    summary="Book and audiobook metadata, and optional reading-status sync.",
    docs_url="https://docs.hardcover.app/api/getting-started/",
    media_types=(MediaType.BOOK, MediaType.AUDIOBOOK),
    fields=(
        ProviderField(
            name="access_token",
            label="Personal access token",
            secret=True,
            required=True,
            placeholder="Bearer token from your Hardcover account",
            help=(
                "Create one at hardcover.app → Settings → Hardcover API. "
                "The free plan allows 5,000 requests per day."
            ),
        ),
    ),
    supports_user_accounts=True,
    supports_reading_sync=True,
    notes=(
        "The instance token is used for catalog lookups. Reading status is personal, "
        "so each user links their own account separately and progress is only ever "
        "written with that user's own token."
    ),
)

MANGAUPDATES = ProviderSpec(
    name="mangaupdates",
    label="MangaUpdates",
    summary="Series metadata for manga, manhwa, manhua and comics.",
    docs_url="https://api.mangaupdates.com/",
    media_types=(MediaType.COMIC,),
    fields=(),  # public read-only API
    notes=(
        "Series lookups need no account. It still has to be switched on here, so an "
        "instance never contacts MangaUpdates unless its operator asked for it."
    ),
)

GOOGLEBOOKS = ProviderSpec(
    name="googlebooks",
    label="Google Books",
    summary="Book descriptions, covers, ISBNs, publishers and categories.",
    docs_url="https://developers.google.com/books/docs/v1/using#APIKey",
    media_types=(MediaType.BOOK, MediaType.AUDIOBOOK),
    fields=(
        ProviderField(
            name="api_key",
            label="API key (optional)",
            secret=True,
            required=False,
            help="Without a key Google often rate-limits (429). A free key from Google Cloud "
            "Console → APIs → Books API removes that.",
        ),
    ),
    default_enabled=True,
)

OPENLIBRARY = ProviderSpec(
    name="openlibrary",
    label="Open Library",
    summary="Free, open book catalogue: covers, subjects, authors.",
    docs_url="https://openlibrary.org/developers/api",
    media_types=(MediaType.BOOK,),
    default_enabled=True,
)

AUDIBLE = ProviderSpec(
    name="audible",
    label="Audible",
    summary="Audiobook narrators, series and order, runtime, covers (like Audiobookshelf).",
    docs_url="https://audible.com",
    media_types=(MediaType.AUDIOBOOK,),
    default_enabled=True,
)

ANILIST = ProviderSpec(
    name="anilist",
    label="AniList",
    summary="Manga, manhwa and manhua: titles, synopsis, genres, staff, status, covers.",
    docs_url="https://anilist.gitbook.io/anilist-apiv2-docs/",
    media_types=(MediaType.COMIC,),
    default_enabled=True,
)

AMAZON = ProviderSpec(
    name="amazon",
    label="Amazon",
    summary="Descriptions, high-resolution covers, ISBNs, series and page counts from Amazon's "
    "book pages (like Calibre's Amazon source). Good for indie and Kindle-only books.",
    docs_url="https://www.amazon.com/books",
    media_types=(MediaType.BOOK, MediaType.AUDIOBOOK),
    fields=(
        ProviderField(
            name="domain",
            label="Store (optional)",
            secret=False,
            required=False,
            help="com, co.uk, ca, com.au, de, fr, es, it, in, co.jp or nl. Default: com.",
        ),
    ),
    notes="Off until you enable it. If Amazon shows a robot check, lookups pause until it clears.",
)

ITUNES = ProviderSpec(
    name="itunes",
    label="Apple Books",
    summary="Apple Books ebooks and audiobooks: large covers, descriptions, genres and ratings.",
    docs_url="https://performance-partners.apple.com/search-api",
    media_types=(MediaType.BOOK, MediaType.AUDIOBOOK),
    fields=(
        ProviderField(
            name="country",
            label="Store country (optional)",
            secret=False,
            required=False,
            help="Two letters, e.g. us, gb, ca, au, de. Default: us.",
        ),
    ),
    default_enabled=True,
)

COMICVINE = ProviderSpec(
    name="comicvine",
    label="ComicVine",
    summary="Western comics: series (volumes) with publisher, start year, description and covers.",
    docs_url="https://comicvine.gamespot.com/api/",
    media_types=(MediaType.COMIC,),
    fields=(
        ProviderField(
            name="api_key",
            label="API key",
            secret=True,
            required=True,
            help="Free from comicvine.gamespot.com/api after signing in.",
        ),
    ),
)

SPECS: tuple[ProviderSpec, ...] = (
    HARDCOVER, GOOGLEBOOKS, OPENLIBRARY, AMAZON, ITUNES, AUDIBLE, ANILIST, MANGAUPDATES, COMICVINE,
)

# Default order tried for each media type (best first). Disabled ones are skipped.
# A library can choose its own (Settings → Libraries → Metadata sources).
ORDER: dict[MediaType, tuple[str, ...]] = {
    MediaType.BOOK: ("hardcover", "googlebooks", "amazon", "itunes", "openlibrary"),
    MediaType.AUDIOBOOK: ("audible", "hardcover", "itunes", "googlebooks", "amazon"),
    MediaType.COMIC: ("anilist", "mangaupdates", "comicvine"),
    MediaType.PODCAST: (),
}
_BY_NAME = {spec.name: spec for spec in SPECS}


def list_specs() -> tuple[ProviderSpec, ...]:
    return SPECS


def get_spec(name: str) -> ProviderSpec:
    try:
        return _BY_NAME[name]
    except KeyError:
        raise ProviderError(f"Unknown provider {name!r}") from None


def specs_for_media(media_type: MediaType) -> list[ProviderSpec]:
    return [_BY_NAME[n] for n in ORDER.get(media_type, ()) if n in _BY_NAME]


def spec_for_media(media_type: MediaType) -> ProviderSpec | None:
    """The provider that is authoritative for a media type.

    One provider per type on purpose: Hardcover has poor manga coverage and
    MangaUpdates does not do books, so asking both wastes quota to no benefit.
    """
    for spec in SPECS:
        if media_type in spec.media_types:
            return spec
    return None


@dataclass
class ConnectionState:
    spec: ProviderSpec
    connected: bool = False
    enabled: bool = False
    account_label: str | None = None
    last_verified_at: dt.datetime | None = None
    last_error: str | None = None
    user_linked: bool = False
    # Ciphertext present but undecryptable with the configured keys.
    undecryptable: bool = False

    @property
    def usable(self) -> bool:
        return self.connected and self.enabled


class ProviderRegistry:
    """Session-bound view of which providers this instance has plugged in."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _row(self, name: str) -> ProviderConnection | None:
        return await self.session.scalar(
            select(ProviderConnection).where(ProviderConnection.provider == name)
        )

    async def _raw_credentials_present(self, name: str) -> bool:
        """Whether ciphertext exists, bypassing decryption.

        Lets us tell "no credentials stored" apart from "stored but the key no
        longer decrypts them", which are the same `None` after loading.
        """
        raw = await self.session.scalar(
            text("SELECT credentials FROM provider_connections WHERE provider = :p"),
            {"p": name},
        )
        return bool(raw)

    async def state(self, name: str, user_id: int | None = None) -> ConnectionState:
        spec = get_spec(name)
        row = await self._row(name)
        state = ConnectionState(spec=spec)
        if row is None and spec.default_enabled:
            state.connected = state.enabled = True
        if row is not None:
            creds = _load(row.credentials)
            unreadable = (
                spec.requires_credentials
                and not creds
                and await self._raw_credentials_present(name)
            )
            if unreadable:
                # Ciphertext is there but unreadable: say so, rather than showing
                # "not connected" and leaving the operator to guess.
                state.undecryptable = True
                state.last_error = (
                    "Stored credentials could not be decrypted. Add the previous "
                    "key to TROVE_ENCRYPTION_KEYS, or reconnect this integration."
                )
            # A provider needing no credentials counts as connected once its row
            # exists; one that needs them is only connected when they are present.
            state.connected = (
                all(creds.get(f.name) for f in spec.fields if f.required)
                if spec.requires_credentials
                else True
            )
            state.enabled = row.enabled
            state.account_label = row.account_label
            state.last_verified_at = row.last_verified_at
            state.last_error = state.last_error or row.last_error
        if user_id is not None and spec.supports_user_accounts:
            state.user_linked = (
                await self.session.scalar(
                    select(UserIntegration).where(
                        UserIntegration.user_id == user_id,
                        UserIntegration.provider == name,
                        UserIntegration.enabled.is_(True),
                    )
                )
            ) is not None
        return state

    async def states(self, user_id: int | None = None) -> list[ConnectionState]:
        return [await self.state(spec.name, user_id) for spec in SPECS]

    async def credentials(self, name: str) -> dict[str, Any]:
        row = await self._row(name)
        return _load(row.credentials) if row else {}

    async def is_usable(self, name: str, user_id: int | None = None) -> bool:
        return (await self.state(name, user_id)).usable

    async def connect(
        self,
        name: str,
        credentials: dict[str, Any] | None = None,
        *,
        enabled: bool = True,
        account_label: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> ProviderConnection:
        spec = get_spec(name)
        credentials = credentials or {}
        row = await self._row(name) or ProviderConnection(provider=name)

        # Merge before validating, not after. Secrets are write-only in the UI,
        # so an operator updating a connection submits blank fields for values
        # they are keeping — validating the submission alone would reject that.
        merged = {**_load(row.credentials), **{k: v for k, v in credentials.items() if v}}
        missing = [f.label for f in spec.fields if f.required and not merged.get(f.name)]
        if missing:
            raise ProviderError(f"{spec.label} needs: {', '.join(missing)}")

        row.credentials = json.dumps(merged) if merged else None
        if options is not None:
            row.options = json.dumps(options)
        row.enabled = enabled
        row.account_label = account_label
        row.last_verified_at = dt.datetime.now(dt.UTC) if account_label else None
        row.last_error = None
        self.session.add(row)
        await self.session.flush()
        return row

    async def set_enabled(self, name: str, enabled: bool) -> ProviderConnection:
        spec = get_spec(name)
        row = await self._row(name)
        if row is None and spec.default_enabled:
            row = ProviderConnection(provider=name, enabled=enabled)
        if row is None:
            raise ProviderNotConnected(f"{name} is not connected")
        row.enabled = enabled
        self.session.add(row)
        await self.session.flush()
        return row

    async def disconnect(self, name: str) -> None:
        row = await self._row(name)
        if row is not None:
            await self.session.delete(row)
            await self.session.flush()

    async def record_error(self, name: str, message: str) -> None:
        row = await self._row(name)
        if row is None:
            return
        row.last_error = message[:1000]
        self.session.add(row)  # saved with the caller's commit: more lookups may follow

    # -- clients -----------------------------------------------------------

    async def hardcover_token(self, user_id: int | None = None) -> str:
        """The token to talk to Hardcover with.

        A user's own token wins: it is the only one allowed to write their
        reading status. The instance token is the read-only fallback for catalog
        lookups by users who have not linked an account.
        """
        if user_id is not None:
            integration = await self.session.scalar(
                select(UserIntegration).where(
                    UserIntegration.user_id == user_id,
                    UserIntegration.provider == HARDCOVER.name,
                    UserIntegration.enabled.is_(True),
                )
            )
            if integration and integration.access_token:
                return integration.access_token

        state = await self.state(HARDCOVER.name)
        if not state.usable:
            raise ProviderNotConnected(
                "Hardcover is not connected on this server. Add a token in "
                "Settings → Integrations, or link your own Hardcover account."
            )
        token = (await self.credentials(HARDCOVER.name)).get("access_token")
        if not token:
            raise ProviderNotConnected("Hardcover is connected but has no token stored.")
        return token

    async def require_usable(self, name: str, user_id: int | None = None) -> ConnectionState:
        state = await self.state(name, user_id)
        if state.usable:
            return state
        # A linked personal account is enough to use Hardcover even when the
        # instance itself has no token.
        if state.user_linked:
            return state
        if not state.connected:
            raise ProviderNotConnected(
                f"{state.spec.label} is not connected. Enable it in Settings → Integrations."
            )
        raise ProviderNotConnected(f"{state.spec.label} is connected but disabled.")


VerifyFn = Callable[[dict[str, Any]], Awaitable[str]]


async def verify(name: str, credentials: dict[str, Any]) -> str:
    """Prove a connection works, returning a human label for the linked account.

    Run before storing anything, so a bad token surfaces immediately instead of
    as silent failures days later.
    """
    spec = get_spec(name)
    if spec.name == HARDCOVER.name:
        from trove.metadata.hardcover import HardcoverClient

        token = credentials.get("access_token", "")
        async with HardcoverClient(token) as client:
            profile = await client.me()
        if not profile:
            raise ProviderError("Token accepted but no Hardcover account was returned.")
        return str(profile.get("username") or profile.get("id"))

    if spec.name == "amazon":
        from trove.metadata.amazon import AmazonClient

        async with AmazonClient(credentials.get("domain")) as client:
            await client.search("dune", "frank herbert", 1)
        return f"amazon.{client.domain}"

    if spec.default_enabled:
        from trove.metadata.free import client_for

        async with client_for(spec.name, credentials) as client:
            await client.search("dune", None, 1)
        return "public API"

    if spec.name == MANGAUPDATES.name:
        from trove.metadata.mangaupdates import MangaUpdatesClient

        async with MangaUpdatesClient() as client:
            # Any successful lookup proves reachability; the API needs no account.
            await client.search("test", limit=1)
        return "public API"

    raise ProviderError(f"No verification implemented for {spec.name}")


def _load(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


__all__ = [
    "ConnectionState",
    "ProviderField",
    "ProviderNotConnected",
    "ProviderRegistry",
    "ProviderSpec",
    "ProviderUnavailable",
    "SPECS",
    "get_spec",
    "list_specs",
    "spec_for_media",
    "verify",
]
