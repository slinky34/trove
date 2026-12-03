"""0.22.1: sort titles follow title changes; bulk people lookup."""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

from trove.models import Author, Item, Library, MediaType


async def _admin(client):
    r = await client.post("/api/v1/auth/register", json={"username": "ann", "password": "correct-horse-battery"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_edit_title_resorts(client, session, tmp_path):
    h = await _admin(client)
    lib = Library(name="B", path=str(tmp_path), media_type=MediaType.BOOK)
    session.add(lib)
    await session.flush()
    it = Item(library_id=lib.id, media_type=MediaType.BOOK, uuid=str(uuid.uuid4()), title="zzz_file_name",
              sort_title="zzz_file_name")
    session.add(it)
    await session.commit()
    r = await client.patch(f"/api/v1/items/{it.id}", headers=h, json={"title": "The Orc's Craving"})
    assert r.status_code == 200
    await session.refresh(it)
    assert it.sort_title == "Orc's Craving"


def test_migration_rebuilds_only_stale_sort_titles():
    path = Path(__file__).parent.parent / "alembic" / "versions" / "0020_fix_sort_titles.py"
    spec = importlib.util.spec_from_file_location("m0020", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m._core("The Hobbit") == m._core("Hobbit, The") == m._core("Hobbit")
    assert m._core("Snowed Inn [With a Demon]") != m._core("01 - snowed_inn_v2")
    assert m._sort_for("A Wizard of Earthsea") == "Wizard of Earthsea"


async def test_bulk_people_lookup_queues(client, session, monkeypatch):
    h = await _admin(client)
    a, b = Author(name="Ava Ross"), Author(name="L.E. Eldridge", biography="x", image_path="p.jpg")
    session.add_all([a, b])
    await session.commit()
    seen = []

    async def fake(ids):
        seen.append(ids)
        return len(ids)

    from trove import people

    monkeypatch.setattr(people, "lookup_many", fake)
    r = await client.post("/api/v1/authors/lookup", headers=h, json={"author_ids": [a.id, b.id, a.id]})
    assert r.status_code == 202 and r.json() == {"queued": 2}
    r = await client.post("/api/v1/authors/lookup", headers=h, json={"missing": True})
    assert r.json() == {"queued": 1} and seen[-1] == [a.id]
    assert (await client.post("/api/v1/authors/lookup", headers=h, json={})).status_code == 400


def test_log_lines_hide_provider_keys():
    import logging

    from trove.main import _redact_secrets

    rec = logging.LogRecord("httpx", logging.INFO, "", 0, 'HTTP Request: GET %s "%s"',
                            ("https://www.googleapis.com/books/v1/volumes?key=AIzaSECRET&q=dune", "HTTP/1.1 200 OK"), None)
    _redact_secrets(rec)
    assert "AIzaSECRET" not in rec.getMessage() and "key=•••&q=dune" in rec.getMessage()


def test_access_log_keeps_its_arguments_when_masking():
    """uvicorn's access formatter unpacks five arguments; clearing them broke every
    request line that carried ?access_token= ("Logging error" in the logs)."""
    import logging

    from uvicorn.logging import AccessFormatter

    from trove.main import _redact_secrets

    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", "/api/v1/items/3/cover?access_token=SECRET&v=2", "1.1", 200), None)
    _redact_secrets(rec)
    line = AccessFormatter("%(client_addr)s %(request_line)s %(status_code)s").format(rec)
    assert "SECRET" not in line and "access_token=•••" in line
