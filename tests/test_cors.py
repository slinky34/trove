"""TROVE_CORS_ORIGINS lets another web app call the API from a browser tab."""

from __future__ import annotations

from fastapi.testclient import TestClient

from trove.main import cors_origins


def test_parsing_keeps_exact_origins_and_drops_the_rest():
    raw = " https://App.example.com/ , http://10.0.0.5:8080, *, https://x.com/path, javascript:alert(1),,"
    assert cors_origins(raw) == ["https://app.example.com", "http://10.0.0.5:8080"]
    assert cors_origins("") == []


def _preflight(monkeypatch, value, origin):
    from trove import main
    from trove.config import get_settings

    monkeypatch.setenv("TROVE_CORS_ORIGINS", value)
    get_settings.cache_clear()
    try:
        app = main.create_app()
        with TestClient(app) as c:
            return c.options("/api/v1/libraries", headers={
                "Origin": origin, "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization"})
    finally:
        get_settings.cache_clear()


def test_listed_origin_is_allowed_without_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv("TROVE_DATA_DIR", str(tmp_path))
    r = _preflight(monkeypatch, "https://app.example.com", "https://app.example.com")
    assert r.headers.get("access-control-allow-origin") == "https://app.example.com"
    assert "access-control-allow-credentials" not in r.headers


def test_unlisted_origin_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("TROVE_DATA_DIR", str(tmp_path))
    r = _preflight(monkeypatch, "https://app.example.com", "https://evil.example.com")
    assert r.headers.get("access-control-allow-origin") is None
