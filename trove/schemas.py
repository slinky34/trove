"""Pydantic request/response models. Kept in one module — the API surface is
small enough that splitting it costs more in navigation than it saves."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field, computed_field

from trove.models.base import MediaType, ReadStatus, ScanStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# -- auth ------------------------------------------------------------------


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    email: str | None = None
    display_name: str | None = None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    # Nothing else works until PUT /me/password has set a password of their own.
    must_change_password: bool = False


class RefreshRequest(BaseModel):
    refresh_token: str


class UserOut(ORMModel):
    id: int
    username: str
    email: str | None
    display_name: str | None
    is_admin: bool
    is_active: bool
    must_change_password: bool = False
    # May have libraries of their own (Users → Access). The apps leave the page out otherwise.
    own_libraries: bool = True
    created_at: dt.datetime
    oidc_subject: str | None = Field(default=None, exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sso_linked(self) -> bool:
        return bool(self.oidc_subject)


# -- libraries -------------------------------------------------------------


class LibraryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    path: str
    media_type: MediaType
    # Opt-in: only consulted by an explicit enrich request, never by a scan.
    fetch_metadata: bool = True  # match new items with metadata providers after scans
    extensions: str | None = None


class LibraryUpdate(BaseModel):
    icon: str | None = Field(default=None, max_length=16)
    name: str | None = None
    enabled: bool | None = None
    fetch_metadata: bool | None = None
    show_on_home: bool | None = None
    extensions: str | None = None
    # "" turns the library's own Bookdrop folder off.
    bookdrop_path: str | None = None


class LibraryOut(ORMModel):
    id: int
    name: str
    path: str
    media_type: MediaType
    enabled: bool
    fetch_metadata: bool
    icon: str | None = None
    bookdrop_path: str | None = None
    last_scan_at: dt.datetime | None
    item_count: int = 0
    scanning: bool = False
    # Personal libraries: whose it is, whether that's you, and whether everyone sees it.
    owner: str | None = None
    mine: bool = False
    shared: bool = False
    # Home screen: the server's setting, your own choice (null = none), and what that comes to.
    show_on_home: bool = True
    home_choice: bool | None = None
    on_home: bool = True
    # How you last had this library's page on the website.
    my_view: dict[str, str] | None = None


class ScanJobOut(ORMModel):
    id: int
    library_id: int
    status: ScanStatus
    started_at: dt.datetime | None
    finished_at: dt.datetime | None
    files_seen: int
    items_added: int
    items_updated: int
    items_removed: int
    errors: int
    message: str | None


class PathEntry(BaseModel):
    """One row in the folder browser used when adding a library."""

    name: str
    path: str
    is_dir: bool
    media_file_count: int = 0


class PathListing(BaseModel):
    path: str
    parent: str | None
    entries: list[PathEntry]


# -- catalog ---------------------------------------------------------------


class AuthorOut(ORMModel):
    id: int
    name: str


class CreditOut(BaseModel):
    name: str
    role: str


class SeriesOut(ORMModel):
    id: int
    name: str
    description: str | None = None
    status: str | None = None
    total_volumes: int | None = None
    item_count: int = 0
    has_cover: bool = False


class MediaFileOut(ORMModel):
    id: int
    fmt: str
    size_bytes: int
    sequence: int
    duration_seconds: float | None
    page_count: int | None
    missing: bool
    # Where it is on the server. Only for admins and the owner of a personal library.
    location: str | None = None


class ProgressOut(ORMModel):
    status: ReadStatus
    percent: float
    rating: float | None = None
    locator: str | None = None
    page: int | None = None
    audio_position_seconds: float | None = None
    last_read_at: dt.datetime | None = None
    started_at: dt.datetime | None = None
    finished_at: dt.datetime | None = None


class ItemOut(ORMModel):
    id: int
    uuid: str
    library_id: int
    media_type: MediaType
    title: str
    subtitle: str | None
    series_id: int | None
    series_name: str | None = None
    series_index: float | None
    authors: list[str] = []
    narrators: list[str] = []
    page_count: int | None
    duration_seconds: float | None
    has_cover: bool = False
    added_at: dt.datetime
    formats: list[str] = []
    progress: ProgressOut | None = None
    # Set when comics are collapsed into one card per series (Browse all).
    series_item_count: int | None = None
    # Set by the New chapters shelf: the chapter's release date.
    released_at: dt.datetime | None = None
    published_at: dt.datetime | None = None
    # For the table view.
    publisher: str | None = None
    language: str | None = None
    year: int | None = None


class ItemDetail(ItemOut):
    description: str | None = None
    publisher: str | None = None
    language: str | None = None
    isbn13: str | None = None
    hardcover_id: str | None = None
    mangaupdates_id: str | None = None
    metadata_locked: bool = False
    tags: list[str] = []
    files: list[MediaFileOut] = []
    chapter_kind: str | None = None
    volume_number: float | None = None
    chapters: list[dict] = []
    enclosure_url: str | None = None
    editions: list[dict] = []
    custom_fields: dict[str, str] = {}
    # In a library of your own: you may edit it, and delete it with its files.
    mine: bool = False
    # You may delete it, with its files.
    can_delete: bool = False


class ItemUpdate(BaseModel):
    chapter_kind: str | None = Field(default=None, pattern="^(volume|chapter|special)$")
    volume_number: float | None = None
    authors: list[str] | None = None
    narrators: list[str] | None = None
    series_name: str | None = None
    tags: list[str] | None = None
    published_year: int | None = None
    title: str | None = None
    subtitle: str | None = None
    description: str | None = None
    publisher: str | None = None
    language: str | None = None
    isbn13: str | None = None
    series_index: float | None = None
    metadata_locked: bool | None = None
    custom_fields: dict[str, str] | None = None


class Page(BaseModel):
    total: int
    offset: int
    limit: int


class ItemPage(Page):
    items: list[ItemOut]
    # With letters=true on a title sort: where each starting letter begins,
    # e.g. [{"letter": "#", "offset": 0}, {"letter": "A", "offset": 12}, ...].
    letters: list[dict] | None = None


class SeriesPage(Page):
    items: list[SeriesOut]


# -- progress --------------------------------------------------------------


class ProgressUpdate(BaseModel):
    percent: float | None = Field(default=None, ge=0.0, le=100.0)
    locator: str | None = None
    page: int | None = Field(default=None, ge=0)
    audio_position_seconds: float | None = Field(default=None, ge=0)
    status: ReadStatus | None = None
    source: str = "web"


# -- metadata --------------------------------------------------------------


class MatchOut(BaseModel):
    provider: str
    remote_id: str
    title: str
    confidence: float
    authors: list[str] = []
    description: str | None = None
    cover_url: str | None = None
    published_at: dt.datetime | None = None
    series_name: str | None = None
    series_index: float | None = None
    subtitle: str | None = None
    narrators: list[str] = []
    artists: list[str] = []
    publisher: str | None = None
    page_count: int | None = None
    duration_seconds: float | None = None
    isbn13: str | None = None
    tags: list[str] = []
    provider_label: str | None = None


class ApplyMatchRequest(BaseModel):
    provider: str
    remote_id: str
    # "replace": the picked record wins; "fill": only fills fields the book is missing.
    mode: str = Field(default="replace", pattern="^(replace|fill)$")


class ProviderFieldOut(BaseModel):
    """Describes one input so the UI can render a provider it knows nothing about."""

    name: str
    label: str
    secret: bool
    required: bool
    placeholder: str = ""
    help: str = ""


class ProviderOut(BaseModel):
    name: str
    label: str
    summary: str
    docs_url: str
    notes: str = ""
    media_types: list[MediaType] = []
    fields: list[ProviderFieldOut] = []
    requires_credentials: bool = False
    supports_user_accounts: bool = False
    supports_reading_sync: bool = False
    # Connection state for this instance.
    connected: bool = False
    enabled: bool = False
    account_label: str | None = None
    last_verified_at: dt.datetime | None = None
    last_error: str | None = None
    # Credentials are stored but cannot be decrypted with the configured keys.
    undecryptable: bool = False
    # Whether the calling user has linked their own account.
    user_linked: bool = False


class ProviderConnectIn(BaseModel):
    """Credentials keyed by the field names the provider declared."""

    credentials: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class ProviderEnableIn(BaseModel):
    enabled: bool


class ProviderTestOut(BaseModel):
    ok: bool
    account_label: str | None = None
    detail: str | None = None


class IntegrationIn(BaseModel):
    provider: str = "hardcover"
    access_token: str
    sync_progress: bool = True


class IntegrationOut(ORMModel):
    id: int
    provider: str
    remote_username: str | None
    enabled: bool
    sync_progress: bool
    last_sync_at: dt.datetime | None
    last_error: str | None


# -- kobo ------------------------------------------------------------------


class KoboDeviceIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class KoboDeviceOut(ORMModel):
    id: int
    name: str
    device_model: str | None
    last_sync_at: dt.datetime | None
    last_seen_at: dt.datetime | None
    enabled: bool


class KoboDeviceCreated(KoboDeviceOut):
    """The sync URL is returned exactly once, at creation.

    It embeds the raw token, which is the device's only credential; storing it
    for later redisplay would mean keeping a bearer secret retrievable in plain
    text for no benefit.
    """

    sync_url: str
