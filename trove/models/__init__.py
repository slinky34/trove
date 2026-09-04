"""Import every model here so Base.metadata is complete for Alembic autogenerate."""

from trove.models.base import Base, MediaType, ReadStatus, ScanStatus, utcnow
from trove.models.catalog import (
    Author,
    Item,
    ItemCredit,
    MediaFile,
    Series,
    Tag,
    item_tags,
)
from trove.models.library import Library, ScanJob
from trove.models.progress import (
    Bookmark,
    Collection,
    CollectionEntry,
    KoboSyncState,
    MetadataCache,
    ReadingProgress,
)
from trove.models.provider import ProviderConnection
from trove.models.user import KoboDevice, User, UserIntegration

__all__ = [
    "Author",
    "Base",
    "Bookmark",
    "Collection",
    "CollectionEntry",
    "Item",
    "ItemCredit",
    "KoboDevice",
    "KoboSyncState",
    "Library",
    "MediaFile",
    "MediaType",
    "MetadataCache",
    "ProviderConnection",
    "ReadStatus",
    "ReadingProgress",
    "ScanJob",
    "ScanStatus",
    "Series",
    "Tag",
    "User",
    "UserIntegration",
    "item_tags",
    "utcnow",
]
