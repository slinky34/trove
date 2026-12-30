"""Application entry point."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from trove import __version__, notify  # noqa: F401 - installs the request hook
from trove.api.router import api_router
from trove.config import get_settings
from trove.db import dispose_engine, get_engine
from trove.kobo.router import router as kobo_router
from trove.kosync.router import router as kosync_router
from trove.opds.router import router as opds_router
from trove.workers import scheduler

log = logging.getLogger(__name__)

# Content Security Policy for the web app. Inline styles are allowed (React
# style props, the EPUB reader); scripts only from this origin. Covers and
# podcast audio may come from other hosts, so images/media allow https.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob: https:; media-src 'self' blob: https: http:; "
    "font-src 'self' data:; connect-src 'self'; frame-src 'self' blob:; "
    "worker-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'self'; "
    "frame-ancestors 'none'"
)


class _RedactTokens(logging.Filter):
    """Keep ?access_token=... (used by <img>/<audio> URLs) out of access logs."""

    import re as _re

    _pat = _re.compile(r"(access_token=)[^&\s\"]+")

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.args = tuple(self._pat.sub(r"\1[redacted]", a) if isinstance(a, str) else a for a in record.args)
        if isinstance(record.msg, str) and "access_token=" in record.msg:
            record.msg = self._pat.sub(r"\1[redacted]", record.msg)
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactTokens())

# Built by the frontend stage of the Dockerfile; absent in a bare dev checkout,
# in which case the API still runs and the SPA is served by Vite instead.
STATIC_DIR = Path(__file__).parent / "static"


async def _safe_remember_copies() -> None:
    from trove import eink

    try:
        await eink.remember_cached_copies()
    except Exception:  # noqa: BLE001 - a startup nicety, never fatal
        log.warning("couldn't match cached e-reader comic copies", exc_info=True)


async def _close_interrupted_scans() -> None:
    """Scans still marked running at startup were cut off by a restart."""
    import datetime as dt

    from sqlalchemy import update

    from trove.db import session_scope
    from trove.models import ScanJob, ScanStatus

    try:
        async with session_scope() as session:
            await session.execute(
                update(ScanJob)
                .where(ScanJob.status.in_((ScanStatus.RUNNING, ScanStatus.QUEUED)))
                .values(status=ScanStatus.FAILED, message="Interrupted by a restart",
                        finished_at=dt.datetime.now(dt.UTC))
            )
            await session.commit()
    except Exception:  # noqa: BLE001 - never block startup on housekeeping
        log.warning("couldn't tidy interrupted scans", exc_info=True)


_SECRET_PARAMS = re.compile(r"([?&](?:key|api_key|apikey|token|access_token|auth)=)[^&\s\"']+", re.I)


def _mask(value):
    if isinstance(value, str) and "=" in value and _SECRET_PARAMS.search(value):
        return _SECRET_PARAMS.sub(r"\1•••", value)
    return value


def _redact_secrets(record: logging.LogRecord) -> bool:
    """Mask keys and tokens in URLs. The arguments are masked in place, not
    merged into the message: uvicorn's access formatter unpacks them."""
    try:
        record.msg = _mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_mask(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: _mask(v) for k, v in record.args.items()}
    except Exception:  # noqa: BLE001
        pass
    return True


FROZEN_SECONDS = 20


async def _notice_freezes() -> None:
    """When nothing gets an answer for a while, print what the server was doing.

    One slow call made in the wrong place stops everything, the log included, so there
    was nothing to see afterwards. The clock is outside Python and runs regardless."""
    import faulthandler
    import sys

    try:
        while True:
            faulthandler.dump_traceback_later(FROZEN_SECONDS, file=sys.__stderr__)
            await asyncio.sleep(5)
    except (ValueError, AttributeError, RuntimeError):
        return  # nowhere to print to
    finally:
        faulthandler.cancel_dump_traceback_later()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Adds a root handler so `trove.*` logs are emitted. uvicorn's own loggers
    # are left alone — it has already configured them, and clobbering them loses
    # request logs.
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    logging.getLogger("trove").setLevel(settings.log_level.upper())
    # Outgoing request lines can carry provider keys in the URL (Google Books'
    # ?key=…). Mask them so logs are safe to share.
    for name in ("", "uvicorn.access", "uvicorn.error"):
        for handler in logging.getLogger(name).handlers:
            handler.addFilter(_redact_secrets)
    settings.ensure_dirs()
    _check_secret_key(settings)
    _log_encryption_mode(settings)

    await _wait_for_database()
    await _run_migrations()
    await _close_interrupted_scans()
    await _load_sso_settings()
    app.state.eink_aliases = asyncio.create_task(_safe_remember_copies())

    if settings.scan_on_startup:
        from trove.api.v1.libraries import scan_all_enabled

        # Fire and forget: a large first scan must not delay the port opening,
        # or the container looks unhealthy and orchestrators restart it.
        app.state.startup_scan = asyncio.create_task(_safe_scan(scan_all_enabled))

    scheduler.start(app.state)
    freezes = asyncio.create_task(_notice_freezes())
    log.info("%s ready at %s", settings.app_name, settings.external_url)
    try:
        yield
    finally:
        freezes.cancel()
        await scheduler.stop(app.state)
        await dispose_engine()


async def _load_sso_settings() -> None:
    """Lay single sign-on settings saved from the web over the environment's."""
    from trove import ssoconfig
    from trove.db import session_scope

    try:
        async with session_scope() as session:
            await ssoconfig.refresh(session)
    except Exception:  # noqa: BLE001 - a bad row must not stop the server starting
        log.exception("Couldn't load saved single sign-on settings; using the environment's")


# HS256 keys shorter than the 32-byte hash output weaken the signature and make
# PyJWT emit a warning on every single token operation.
MIN_SECRET_BYTES = 32


def _check_secret_key(settings) -> None:
    if len(settings.secret_key.encode()) < MIN_SECRET_BYTES:
        log.warning(
            "TROVE_SECRET_KEY is only %d bytes; use at least %d. "
            "Generate one with: openssl rand -base64 48",
            len(settings.secret_key.encode()),
            MIN_SECRET_BYTES,
        )


def _log_encryption_mode(settings) -> None:
    """Say plainly where the credential key comes from.

    The two modes have materially different properties — a managed key keeps the
    database and its key apart, a generated key file does not — so this should
    never be something an operator has to go digging to discover.
    """
    from trove.crypto import KEYFILE_NAME

    keys = settings.encryption_key_list
    if keys:
        log.info(
            "credential encryption: using TROVE_ENCRYPTION_KEYS (%d key%s; "
            "the first encrypts, all can decrypt)",
            len(keys),
            "" if len(keys) == 1 else "s",
        )
    else:
        log.info(
            "credential encryption: using the key file at %s. Set "
            "TROVE_ENCRYPTION_KEYS to keep the key out of the data volume.",
            settings.data_dir / KEYFILE_NAME,
        )


async def _safe_scan(fn) -> None:
    try:
        await fn()
    except Exception:
        log.exception("startup scan failed")


async def _wait_for_database(attempts: int = 30) -> None:
    """Postgres in the same compose file may not be listening yet."""
    for attempt in range(1, attempts + 1):
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
            return
        except Exception as exc:  # noqa: BLE001
            if attempt == attempts:
                raise
            log.warning("database not ready (%s); retrying %d/%d", exc, attempt, attempts)
            await asyncio.sleep(2)


async def _run_migrations() -> None:
    """Apply Alembic migrations at boot.

    Deliberate: a self-hosted user should not have to run a migration command
    after every upgrade. Alembic's runner is synchronous, so it goes to a thread.
    """
    from alembic.config import Config

    from alembic import command

    root = Path(__file__).resolve().parent.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", get_settings().sqlalchemy_url)
    # Without this, Alembic's fileConfig() disables every logger that already
    # exists, including uvicorn's — see the comment in alembic/env.py.
    cfg.attributes["configure_logger"] = False

    def _upgrade() -> None:
        command.upgrade(cfg, "head")

    await asyncio.to_thread(_upgrade)
    log.info("database schema is up to date")


def cors_origins(raw: str) -> list[str]:
    """Parse TROVE_CORS_ORIGINS into exact origins (scheme://host[:port]).
    Anything else, including "*", is dropped with a warning."""
    out: list[str] = []
    for part in (raw or "").split(","):
        part = part.strip().rstrip("/")
        if not part:
            continue
        if re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", part):
            out.append(part.lower())
        else:
            logging.getLogger("trove").warning("Ignoring TROVE_CORS_ORIGINS entry %r (use https://host[:port])", part)
    return out


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Self-hosted books, audiobooks, podcasts and comics, with requests and KOReader/Kobo sync.",
        lifespan=lifespan,
        docs_url="/docs" if settings.api_docs else None,
        redoc_url="/redoc" if settings.api_docs else None,
        openapi_url="/openapi.json" if settings.api_docs else None,
    )

    # Same-origin in production (the SPA is served from this app); permissive in
    # dev so the Vite server on :5173 can talk to the API.
    # TROVE_CORS_ORIGINS adds other web apps (bearer tokens only, so no
    # credentials are allowed once any are listed).
    extra = cors_origins(settings.cors_origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", *extra],
        allow_credentials=not extra,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        """Defence in depth for the browser app: only our own scripts run, the
        app can't be framed (clickjacking), responses aren't type-sniffed and
        URLs (which can carry ?access_token=) aren't sent as Referer."""
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Content-Security-Policy", CSP)
        if request.headers.get("cf-ray") and request.headers.get("x-forwarded-proto") == "https":
            # Once a browser has come by https, it never tries plain http here again.
            h.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    @app.middleware("http")
    async def https_from_the_internet(request: Request, call_next):
        """Through Cloudflare, plain http is sent to https, so a password never
        crosses the internet in the clear. The home network is left alone."""
        if request.headers.get("cf-ray") and request.headers.get("x-forwarded-proto") == "http":
            return RedirectResponse(str(request.url.replace(scheme="https")), status_code=308)
        return await call_next(request)

    @app.middleware("http")
    async def log_slow_requests(request: Request, call_next):
        """Note any API call that takes over 3 seconds, so a slow reader or page
        can be traced in `docker logs` (path only: no query, which may hold a token)."""
        started = time.monotonic()
        response = await call_next(request)
        took = time.monotonic() - started
        # A TV waiting for its remote holds its call open on purpose, for as long as it says.
        took -= float(w) if (w := request.query_params.get("wait", "")).isdigit() else 0
        if took > 3 and request.url.path.startswith(("/api/", "/kosync", "/opds")):
            log.warning("slow request: %s %s took %.1fs", request.method, request.url.path, took)
        return response

    @app.middleware("http")
    async def log_unhandled_errors(request: Request, call_next):
        """Log the traceback for any unhandled exception.

        Starlette turns these into a bare "Internal Server Error" with no detail,
        and uvicorn's own error logging is easy to lose behind a logging config.
        A self-hosted operator debugging their own server needs the traceback in
        `docker logs`, so it is emitted here explicitly.
        """
        try:
            return await call_next(request)
        except Exception:
            log.exception("unhandled error: %s %s", request.method, request.url.path)
            raise

    app.include_router(api_router)
    if settings.kobo_enabled:
        app.include_router(kobo_router)
    app.include_router(kosync_router)
    app.include_router(opds_router)

    @app.get("/api/v1/version", include_in_schema=False)
    async def version() -> JSONResponse:
        return JSONResponse({"version": __version__})

    @app.get("/api/v1/about", include_in_schema=False)
    async def about() -> JSONResponse:
        """Version, the release notes, and the newest GitHub release (if reachable)."""
        from trove import about as about_mod

        return JSONResponse({
            "version": __version__,
            "changelog": about_mod.changelog(),
            "latest": await about_mod.latest_release(),
            "repo": about_mod.REPO_URL,
        })

    @app.get("/health", include_in_schema=False)
    async def health() -> JSONResponse:
        try:
            async with get_engine().connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            # Details go to the log, not to unauthenticated callers.
            log.warning("health check: database unreachable", exc_info=True)
            return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    _mount_frontend(app)
    return app


# index.html must never be cached: its <script> tag points at a content-hashed
# bundle that changes on every build. A browser holding a stale index.html keeps
# loading the previous frontend after an upgrade — silently, because the old
# hashed asset is gone but the cached HTML still references it.
_NO_CACHE = {"Cache-Control": "no-cache, must-revalidate", "Pragma": "no-cache"}


# Files at the root (icons, manifest) keep their names across releases, so
# they're only cached for a day; a new icon then shows up without a hard reload.
_SHORT = {"Cache-Control": "public, max-age=86400"}
# Content-hashed bundles ("index-A1b2C3.js") never change, so they're cached hard.
_IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}


def _cache_headers(filename: str) -> dict[str, str]:
    import re

    if filename.endswith((".html", ".webmanifest")):
        return _NO_CACHE
    if re.search(r"-[A-Za-z0-9_]{6,}\.(js|css|woff2?)$", filename):
        return _IMMUTABLE
    return _SHORT


def _mount_frontend(app: FastAPI) -> None:
    if not STATIC_DIR.is_dir():
        log.info("no built frontend at %s; serving API only", STATIC_DIR)
        return

    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        """Serve real files, and fall back to index.html for client-side routes.

        Without the fallback, reloading the page on /library/3 would 404.
        """
        candidate = (STATIC_DIR / path).resolve()
        if path and str(candidate).startswith(str(STATIC_DIR.resolve())) and candidate.is_file():
            return FileResponse(candidate, headers=_cache_headers(candidate.name))
        return FileResponse(STATIC_DIR / "index.html", headers=_NO_CACHE)


app = create_app()
