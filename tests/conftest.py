"""Test fixtures.

Each test gets its own SQLite file and data dir, so tests never share state and
can run in parallel. Migrations are bypassed in favour of create_all: the schema
under test is the models, and running Alembic per test would dominate the runtime.
"""

from __future__ import annotations

import os
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

# Must be set before trove.config is imported anywhere.
os.environ.setdefault("TROVE_SECRET_KEY", "test-secret-key-not-for-production")


@pytest.fixture(autouse=True)
def _no_gutenberg(monkeypatch: pytest.MonkeyPatch):
    """Project Gutenberg needs no setup, so a test could ask the real site by accident."""
    from trove.sources import gutenberg

    monkeypatch.setattr(gutenberg, "SITE", "http://127.0.0.1:9")


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture(autouse=True)
def settings(tmp_path: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch):
    from trove.config import get_settings

    monkeypatch.setenv("TROVE_DATA_DIR", str(data_dir))
    monkeypatch.setenv("TROVE_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("TROVE_SCAN_ON_STARTUP", "false")
    monkeypatch.setenv("TROVE_SCAN_INTERVAL_MINUTES", "0")
    # Tests talk to fake hosts through mock transports; SSRF checks are
    # exercised explicitly in test_security.py.
    monkeypatch.setenv("TROVE_ALLOW_PRIVATE_URLS", "true")
    from trove import ratelimit

    ratelimit._failures.clear()
    get_settings.cache_clear()
    resolved = get_settings()
    resolved.ensure_dirs()
    yield resolved
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def session(settings) -> AsyncIterator:
    from trove import db as db_module
    from trove.models import Base

    await db_module.dispose_engine()
    engine = db_module.get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with db_module.get_sessionmaker()() as s:
        yield s

    await db_module.dispose_engine()


@pytest_asyncio.fixture
async def client(session) -> AsyncIterator:
    """ASGI client that skips lifespan (no migrations, no background scans)."""
    import httpx
    from fastapi import FastAPI

    from trove.api.router import api_router
    from trove.db import get_session

    app = FastAPI()
    app.include_router(api_router)

    async def override():
        yield session

    app.dependency_overrides[get_session] = override

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def make_epub(tmp_path: Path):
    """Build a minimal but spec-valid EPUB so parser tests exercise real code."""

    def _make(
        filename: str = "book.epub",
        title: str = "The Long Way Round",
        author: str = "Ada Lovelace",
        series: str | None = None,
        series_index: str | None = None,
        isbn: str | None = "9780306406157",
        with_cover: bool = True,
        directory: Path | None = None,
    ) -> Path:
        target = (directory or tmp_path) / filename
        target.parent.mkdir(parents=True, exist_ok=True)

        meta_extra = ""
        if series:
            meta_extra += f'<meta name="calibre:series" content="{series}"/>'
        if series_index:
            meta_extra += f'<meta name="calibre:series_index" content="{series_index}"/>'
        if with_cover:
            meta_extra += '<meta name="cover" content="cover-img"/>'
        identifier = f'<dc:identifier opf:scheme="ISBN">{isbn}</dc:identifier>' if isbn else ""
        cover_item = (
            '<item id="cover-img" href="images/cover.png" media-type="image/png"/>'
            if with_cover
            else ""
        )

        opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"
            xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:title>{title}</dc:title>
    <dc:creator opf:role="aut">{author}</dc:creator>
    <dc:language>en</dc:language>
    <dc:publisher>Analytical Press</dc:publisher>
    <dc:date>1843-07-01</dc:date>
    <dc:description>&lt;p&gt;Notes on the Analytical Engine.&lt;/p&gt;</dc:description>
    <dc:subject>Computing</dc:subject>
    {identifier}
    {meta_extra}
  </metadata>
  <manifest>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
    {cover_item}
  </manifest>
  <spine>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>"""

        container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

        with zipfile.ZipFile(target, "w") as zf:
            zf.writestr("mimetype", "application/epub+zip")
            zf.writestr("META-INF/container.xml", container)
            zf.writestr("OEBPS/content.opf", opf)
            zf.writestr("OEBPS/ch1.xhtml", "<html><body><p>One</p></body></html>")
            zf.writestr("OEBPS/ch2.xhtml", "<html><body><p>Two</p></body></html>")
            if with_cover:
                zf.writestr("OEBPS/images/cover.png", _PNG_1PX)
        return target

    return _make


@pytest.fixture
def make_cbz(tmp_path: Path):
    def _make(
        filename: str = "Series Name v03.cbz", pages: int = 3, comicinfo: bool = False
    ) -> Path:
        target = tmp_path / filename
        with zipfile.ZipFile(target, "w") as zf:
            # Deliberately out of lexical order to prove natural sorting works.
            for index in reversed(range(1, pages + 1)):
                zf.writestr(f"page{index}.png", _PNG_1PX)
            if comicinfo:
                zf.writestr(
                    "ComicInfo.xml",
                    "<ComicInfo><Series>Blade of the Immortal</Series><Number>3</Number>"
                    "<Writer>Hiroaki Samura</Writer><Year>1994</Year>"
                    "<Genre>Action, Historical</Genre></ComicInfo>",
                )
        return target

    return _make


# Smallest valid PNG: 1x1 transparent pixel.
_PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000a49444154789c6300010000050001"
    "0d0a2db40000000049454e44ae426082"
)


@pytest_asyncio.fixture
async def full_client(session):
    """Like `client`, plus the non-/api routers (kosync, OPDS)."""
    from fastapi import FastAPI

    from trove.api.router import api_router
    from trove.db import get_session
    from trove.kosync.router import router as kosync_router
    from trove.opds.router import router as opds_router

    app = FastAPI()
    app.include_router(api_router)
    app.include_router(kosync_router)
    app.include_router(opds_router)

    async def override():
        yield session

    app.dependency_overrides[get_session] = override
    import httpx

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def own_password(client, username, given, own="picked-by-myself"):
    """Sign in as someone an admin added and do the password change that comes first. Returns their token."""
    r = await client.post("/api/v1/auth/login", json={"username": username, "password": given})
    r = await client.put("/api/v1/me/password", json={"new_password": own},
                         headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]
