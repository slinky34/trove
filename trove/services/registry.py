"""External music services for requests: Lidarr and deemix.

Books, audiobooks and manga are fetched by Trove itself (trove/sources).

Same idea as the metadata provider registry: each service is declared once, the
UI renders its fields, and credentials are stored encrypted in the
provider_connections table (under a `svc_` prefix so they never collide with
metadata providers). Nothing is contacted until an admin connects it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trove.models import ProviderConnection


class ServiceError(Exception):
    """Something the person using the UI should be told."""


class ServiceNotConnected(ServiceError):
    pass


@dataclass(frozen=True)
class ServiceField:
    name: str
    label: str
    secret: bool = False
    required: bool = True
    placeholder: str = ""
    help: str = ""


@dataclass(frozen=True)
class ServiceSpec:
    name: str
    label: str
    summary: str
    # Which request kinds this service can fulfil.
    kinds: tuple[str, ...]
    docs_url: str
    fields: tuple[ServiceField, ...] = field(default_factory=tuple)


URL_HELP = (
    "As seen from the Trove container. In the bundled compose file use the service "
    "name, e.g. http://lidarr:8686."
)

LIDARR = ServiceSpec(
    name="lidarr",
    label="Lidarr",
    summary="Adds requested albums and artists to Lidarr and searches for them.",
    kinds=("music",),
    docs_url="https://wiki.servarr.com/lidarr",
    fields=(
        ServiceField("url", "Lidarr URL", placeholder="http://lidarr:8686", help=URL_HELP),
        ServiceField(
            "api_key", "API key", secret=True, help="Lidarr → Settings → General → API Key."
        ),
        ServiceField(
            "root_folder",
            "Root folder",
            required=False,
            placeholder="/music",
            help="Leave blank to use Lidarr's first root folder.",
        ),
        ServiceField(
            "quality_profile",
            "Quality profile",
            required=False,
            help="Name or id. Blank uses the first one.",
        ),
        ServiceField(
            "metadata_profile",
            "Metadata profile",
            required=False,
            help="Name or id. Blank uses the first one.",
        ),
    ),
)

DEEMIX = ServiceSpec(
    name="deemix",
    label="deemix",
    summary="Downloads requested songs and albums from Deezer.",
    kinds=("music",),
    docs_url="https://gitlab.com/Bockiii/deemix-docker",
    fields=(
        ServiceField("url", "deemix URL", placeholder="http://deemix:6595", help=URL_HELP),
        ServiceField(
            "arl",
            "Deezer ARL",
            secret=True,
            help="The `arl` cookie from a logged-in deezer.com session. It expires every few months.",
        ),
        ServiceField(
            "bitrate", "Bitrate", required=False, placeholder="9 = FLAC, 3 = 320kbps, 1 = 128kbps"
        ),
    ),
)

SPECS: tuple[ServiceSpec, ...] = (LIDARR, DEEMIX)
_BY_NAME = {s.name: s for s in SPECS}
PREFIX = "svc_"


def get_spec(name: str) -> ServiceSpec:
    try:
        return _BY_NAME[name]
    except KeyError:
        raise ServiceError(f"Unknown service {name!r}") from None


class ServiceStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _row(self, name: str) -> ProviderConnection | None:
        return await self.session.scalar(
            select(ProviderConnection).where(ProviderConnection.provider == PREFIX + name)
        )

    async def config(self, name: str) -> dict[str, Any] | None:
        """Decrypted settings of an enabled service, or None."""
        row = await self._row(name)
        if row is None or not row.enabled or not row.credentials:
            return None
        try:
            value = json.loads(row.credentials)
        except (TypeError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    async def describe(self) -> list[dict[str, Any]]:
        out = []
        for spec in SPECS:
            row = await self._row(spec.name)
            values: dict[str, Any] = {}
            if row and row.credentials:
                try:
                    values = json.loads(row.credentials) or {}
                except json.JSONDecodeError:
                    values = {}
            out.append(
                {
                    "name": spec.name,
                    "label": spec.label,
                    "summary": spec.summary,
                    "kinds": list(spec.kinds),
                    "docs_url": spec.docs_url,
                    "fields": [f.__dict__ for f in spec.fields],
                    "connected": row is not None,
                    "enabled": bool(row and row.enabled),
                    "last_error": row.last_error if row else None,
                    "account_label": row.account_label if row else None,
                    # Secrets are write-only: say whether one is stored, never what.
                    "values": {
                        f.name: (bool(values.get(f.name)) if f.secret else values.get(f.name, ""))
                        for f in spec.fields
                    },
                }
            )
        return out

    async def save(
        self, name: str, values: dict[str, Any], enabled: bool = True, label: str | None = None
    ) -> None:
        spec = get_spec(name)
        row = await self._row(name) or ProviderConnection(provider=PREFIX + name)
        current: dict[str, Any] = {}
        if row.credentials:
            try:
                current = json.loads(row.credentials) or {}
            except json.JSONDecodeError:
                current = {}
        merged = dict(current)
        for f in spec.fields:
            if f.name not in values:
                continue
            value = values[f.name]
            if f.secret and not value:
                continue  # blank secret = keep the stored one
            merged[f.name] = (value or "").strip() if isinstance(value, str) else value
        missing = [f.label for f in spec.fields if f.required and not merged.get(f.name)]
        if missing:
            raise ServiceError(f"{spec.label} needs: {', '.join(missing)}")
        row.credentials = json.dumps(merged)
        row.enabled = enabled
        row.account_label = label
        row.last_error = None
        self.session.add(row)
        await self.session.flush()

    async def remove(self, name: str) -> None:
        row = await self._row(name)
        if row is not None:
            await self.session.delete(row)
            await self.session.flush()

    async def record_error(self, name: str, message: str | None) -> None:
        row = await self._row(name)
        if row is not None:
            row.last_error = message[:1000] if message else None
            self.session.add(row)
