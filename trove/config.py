"""Runtime configuration, loaded from environment (12-factor) with .env support."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="TROVE_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Core -------------------------------------------------------------
    app_name: str = "Trove"
    # Public base URL of this server. Required for Kobo sync: the device is told
    # where to fetch book files from, so a wrong value breaks downloads silently.
    external_url: str = "http://localhost:11881"
    # Other web apps allowed to call the API from a browser tab (CORS), comma
    # separated, e.g. "https://myapp.example.com". Empty = only Trove itself.
    # They still need an API key or token; no cookies are shared with them.
    cors_origins: str = ""
    secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    log_level: str = "INFO"

    # --- Storage ----------------------------------------------------------
    # Everything Trove itself owns (db, covers, cache). Libraries live elsewhere,
    # mounted read-only, and are never written to.
    data_dir: Path = Path("/data")
    # Empty means "sqlite in data_dir". Set to a postgresql+asyncpg:// URL to use Postgres.
    database_url: str = ""

    # --- Credential encryption -------------------------------------------
    # Ordered, comma-separated. The first key encrypts; every key can decrypt,
    # which is what makes rotation possible without downtime (see trove/crypto.py).
    # Leave empty to have Trove manage a key file in the data directory.
    encryption_keys: str = ""

    # --- Auth -------------------------------------------------------------
    access_token_ttl_minutes: int = 60
    refresh_token_ttl_days: int = 30
    # The interactive API pages (/docs, /redoc, /openapi.json). Off, so a server on
    # the internet doesn't hand strangers a list of everything it can do.
    api_docs: bool = False
    # When true, the first account created is an admin and registration then closes.
    open_registration: bool = False

    # --- Single sign-on (OpenID Connect: Authentik, Authelia, Keycloak, ...) ---
    # Set issuer + client id/secret to show a "Sign in with ..." button. The
    # redirect URI to register with the provider is
    # <external_url>/api/v1/auth/oidc/callback
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_name: str = "SSO"
    oidc_scopes: str = "openid profile email"
    # Create a Trove account on first SSO login (otherwise only linked users).
    oidc_auto_register: bool = True
    # Members of this group (from the `groups` claim) become admins.
    oidc_admin_group: str | None = None
    # Hide the username/password form (/#/login?local=1 still shows it).
    oidc_only: bool = False

    # --- Reverse-proxy sign-in (Authelia, Authentik, oauth2-proxy forward auth) ---
    # The header your proxy puts the signed-in username in, e.g. "Remote-User".
    # Only trusted from the proxy's own addresses below (comma-separated IPs or
    # CIDRs, e.g. "172.18.0.0/16"); with none set, proxy sign-in stays off.
    auth_proxy_header: str | None = None
    auth_proxy_trusted: str = ""
    auth_proxy_name_header: str | None = "Remote-Name"
    auth_proxy_groups_header: str | None = "Remote-Groups"
    auth_proxy_admin_group: str | None = None
    auth_proxy_auto_register: bool = True

    # Let user-supplied URLs (podcast feeds, cover URLs) reach private/LAN
    # addresses. Off by default: such URLs could otherwise be used to read
    # internal services through Trove (SSRF).
    allow_private_urls: bool = False

    # Where people's personal libraries live, one folder each. Empty means
    # /library/personal-libraries, or `libraries` in the data directory when /library isn't
    # there or can't be written to.
    user_libraries_path: str = ""

    # --- Google Drive (personal libraries) -------------------------------
    # The client id and secret are saved in Settings, not here.
    google_auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_url: str = "https://oauth2.googleapis.com/token"
    google_revoke_url: str = "https://oauth2.googleapis.com/revoke"
    google_drive_url: str = "https://www.googleapis.com/drive/v3"
    # How often to look for new files in the Drive folders people watch; 0 = never.
    drive_check_minutes: int = 10

    # --- Scanning ---------------------------------------------------------
    scan_on_startup: bool = True
    scan_interval_minutes: int = 360  # 0 disables periodic rescans
    # Scan a library as soon as files change in it (inotify; polling for network shares).
    watch_folders: bool = True
    watch_polling: bool = False
    scan_workers: int = 4

    # --- Metadata providers ----------------------------------------------
    # No credentials here on purpose. Providers are plugged into each instance at
    # runtime (Settings → Integrations, or PUT /api/v1/metadata/providers/{name})
    # and their tokens live in the database, not the environment. What remains
    # below are operational knobs: endpoints and rate limits.
    hardcover_api_url: str = "https://api.hardcover.app/v1/graphql"
    # Free plan: 5000/day, burst 10, 60/min. Stay under it or the whole scan 429s.
    hardcover_rate_per_minute: int = 55
    hardcover_burst: int = 8
    hardcover_daily_limit: int = 4500

    mangaupdates_api_url: str = "https://api.mangaupdates.com/v1"
    mangaupdates_rate_per_minute: int = 60

    metadata_cache_ttl_days: int = 30

    # --- Podcasts and requests -------------------------------------------
    podcast_refresh_minutes: int = 60  # 0 disables feed polling
    # How often to check whether approved requests have shown up in a library,
    # and to poll Suwayomi/Shelfmark for finished downloads.
    request_check_minutes: int = 10
    # How often followed manga are checked for new chapters.
    manga_update_minutes: int = 360

    # --- Kobo -------------------------------------------------------------
    kobo_enabled: bool = True
    # Forward requests Trove does not implement to the real Kobo store, so the
    # device keeps working as a normal Kobo (store, firmware updates, wishlists).
    kobo_proxy_upstream: bool = True
    kobo_store_url: str = "https://storeapi.kobo.com"
    # Convert EPUB -> KEPUB on the fly so Kobo reports progress per-chapter.
    kobo_kepubify: bool = True
    kepubify_path: str = "kepubify"

    @field_validator("data_dir", mode="before")
    @classmethod
    def _expand(cls, v: str | Path) -> Path:
        return Path(str(v)).expanduser()

    @property
    def encryption_key_list(self) -> list[str]:
        return [k.strip() for k in self.encryption_keys.split(",") if k.strip()]

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite+aiosqlite:///{self.data_dir / 'trove.db'}"

    @property
    def is_sqlite(self) -> bool:
        return self.sqlalchemy_url.startswith("sqlite")

    @property
    def covers_dir(self) -> Path:
        return self.data_dir / "covers"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.covers_dir, self.cache_dir):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
