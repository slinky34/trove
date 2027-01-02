"""Import every model here so Base.metadata is complete for Alembic autogenerate."""

from trove.models.base import Base, MediaType, ReadStatus, ScanStatus, utcnow
from trove.models.booklog import LogBook, LogEntry, LogRead
from trove.models.catalog import (
    Author,
    Item,
    ItemCredit,
    MediaFile,
    Series,
    SeriesLink,
    Tag,
    item_tags,
)
from trove.models.library import DriveFile, DriveFolder, Library, ScanJob
from trove.models.progress import (
    Bookmark,
    Collection,
    CollectionEntry,
    KoboSyncState,
    ListeningSession,
    MetadataCache,
    ReadingDay,
    ReadingProgress,
)
from trove.models.provider import ProviderConnection
from trove.models.requests import (
    KoreaderAlias,
    KoreaderDevice,
    KosyncDocument,
    MediaRequest,
    PodcastFeed,
    SourceFollow,
)
from trove.models.user import ApiKey, Invite, KoboDevice, TrackingExclusion, User, UserIntegration

__all__ = [
    "ListeningSession",
    "ApiKey",
    "Author",
    "Base",
    "Bookmark",
    "Collection",
    "CollectionEntry",
    "Invite",
    "Item",
    "ItemCredit",
    "KoboDevice",
    "KoboSyncState",
    "KosyncDocument",
    "KoreaderAlias",
    "KoreaderDevice",
    "Library",
    "LogBook",
    "LogEntry",
    "LogRead",
    "MediaFile",
    "MediaRequest",
    "MediaType",
    "MetadataCache",
    "PodcastFeed",
    "ProviderConnection",
    "ReadStatus",
    "ReadingDay",
    "ReadingProgress",
    "ScanJob",
    "DriveFile",
    "DriveFolder",
    "ScanStatus",
    "Series",
    "SeriesLink",
    "SourceFollow",
    "Tag",
    "User",
    "TrackingExclusion",
    "UserIntegration",
    "item_tags",
    "utcnow",
]
