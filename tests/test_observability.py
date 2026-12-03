"""Regression tests for the things that make failures debuggable.

These exist because a silent server is the worst failure mode for self-hosted
software: applying migrations at boot used to disable uvicorn's loggers, so
neither request logs nor tracebacks appeared for the life of the process.
"""

from __future__ import annotations

import logging

import httpx
import pytest


async def test_unhandled_exception_is_logged_with_a_traceback(caplog):
    """A 500 must leave a traceback in the logs, not just a bare status code."""
    from trove.main import create_app

    app = create_app()

    @app.get("/api/v1/_boom")
    async def boom():
        raise RuntimeError("kaboom")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="trove.main"):
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            response = await client.get("/api/v1/_boom")

    assert response.status_code == 500
    records = [r for r in caplog.records if "unhandled error" in r.getMessage()]
    assert records, "the exception middleware did not log the failure"
    assert records[0].exc_info is not None, "logged without a traceback"
    assert "GET" in records[0].getMessage() and "_boom" in records[0].getMessage()


def test_alembic_env_does_not_disable_existing_loggers():
    """Guards the specific regression: fileConfig() defaults to
    disable_existing_loggers=True, which silences uvicorn for the whole run."""
    source = (__import__("pathlib").Path(__file__).parent.parent / "alembic" / "env.py").read_text()
    assert "disable_existing_loggers=False" in source
    assert 'config.attributes.get("configure_logger"' in source


def test_app_startup_sets_the_configure_logger_attribute():
    source = (__import__("pathlib").Path(__file__).parent.parent / "trove" / "main.py").read_text()
    assert 'cfg.attributes["configure_logger"] = False' in source


@pytest.mark.parametrize("level", ["INFO", "DEBUG", "WARNING"])
def test_log_level_setting_is_applied(level, monkeypatch):
    from trove.config import get_settings

    monkeypatch.setenv("TROVE_LOG_LEVEL", level)
    get_settings.cache_clear()
    assert get_settings().log_level == level
    get_settings.cache_clear()


async def test_index_html_is_not_cached_but_assets_are():
    """A cached index.html pins users to a stale, content-hashed bundle after an
    upgrade — the browser keeps requesting JS that no longer exists."""
    from trove.main import _cache_headers

    assert "no-cache" in _cache_headers("index.html")["Cache-Control"]
    assert "immutable" in _cache_headers("index-A1b2C3.js")["Cache-Control"]
    assert "immutable" in _cache_headers("index-A1b2C3.css")["Cache-Control"]
    # Icons keep their names between releases: cached briefly, not forever.
    assert "immutable" not in _cache_headers("icon-512.png")["Cache-Control"]
    assert "no-cache" in _cache_headers("manifest.webmanifest")["Cache-Control"]
