"""End-to-end scanner tests against a real folder of real EPUB files."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from trove.models import Item, Library, MediaFile, MediaType
from trove.scanner import LibraryScanner


async def _library(session, path: Path, media_type=MediaType.BOOK) -> Library:
    library = Library(name="Test", path=str(path), media_type=media_type)
    session.add(library)
    await session.commit()
    await session.refresh(library)
    return library


async def test_scan_indexes_epubs(session, tmp_path, make_epub):
    root = tmp_path / "books"
    make_epub("one.epub", title="First Book", directory=root)
    make_epub("two.epub", title="Second Book", author="Grace Hopper", directory=root)

    library = await _library(session, root)
    stats = await LibraryScanner(session).scan(library)

    assert stats.added == 2
    assert stats.errors == 0

    items = (await session.execute(select(Item).order_by(Item.title))).scalars().all()
    assert [i.title for i in items] == ["First Book", "Second Book"]
    assert all(i.uuid for i in items)  # Kobo sync depends on a stable UUID
    assert all(i.cover_path for i in items)


async def test_rescan_is_idempotent(session, tmp_path, make_epub):
    root = tmp_path / "books"
    make_epub("one.epub", directory=root)
    library = await _library(session, root)
    scanner = LibraryScanner(session)

    first = await scanner.scan(library)
    second = await scanner.scan(library)

    assert first.added == 1
    # Unchanged files are skipped on mtime+size, not re-parsed and re-added.
    assert second.added == 0
    assert second.updated == 0
    assert await session.scalar(select(Item).where(Item.library_id == library.id)) is not None


async def test_scan_finds_files_in_nested_folders(session, tmp_path, make_epub):
    root = tmp_path / "books"
    make_epub("deep.epub", title="Nested", directory=root / "Author" / "Series")
    library = await _library(session, root)

    stats = await LibraryScanner(session).scan(library)
    assert stats.added == 1


async def test_scan_ignores_junk_directories(session, tmp_path, make_epub):
    root = tmp_path / "books"
    make_epub("real.epub", directory=root)
    make_epub("hidden.epub", directory=root / "@eaDir")
    make_epub("trash.epub", directory=root / ".Trash-1000")

    library = await _library(session, root)
    stats = await LibraryScanner(session).scan(library)
    assert stats.added == 1


async def test_deleted_file_removes_the_item(session, tmp_path, make_epub):
    root = tmp_path / "books"
    path = make_epub("gone.epub", directory=root)
    library = await _library(session, root)
    scanner = LibraryScanner(session)

    await scanner.scan(library)
    path.unlink()
    stats = await scanner.scan(library)

    assert stats.removed == 1
    assert await session.scalar(select(Item).where(Item.library_id == library.id)) is None


async def test_unparseable_file_is_counted_but_still_indexed(session, tmp_path, make_epub):
    root = tmp_path / "books"
    make_epub("good.epub", directory=root)
    (root / "bad.epub").write_bytes(b"not a zip")

    library = await _library(session, root)
    stats = await LibraryScanner(session).scan(library)

    # The broken file falls back to filename metadata rather than disappearing.
    assert stats.added == 2
    assert stats.errors == 1
    titles = {i.title for i in (await session.execute(select(Item))).scalars()}
    assert "bad" in titles


async def test_comic_scan_groups_into_series(session, tmp_path, make_cbz):
    root = tmp_path / "comics"
    root.mkdir(parents=True)
    for volume in (1, 2):
        source = make_cbz(f"Berserk v{volume:02d}.cbz")
        source.rename(root / source.name)

    library = await _library(session, root, MediaType.COMIC)
    stats = await LibraryScanner(session).scan(library)

    assert stats.added == 2
    items = (await session.execute(select(Item))).scalars().all()
    series_ids = {i.series_id for i in items}
    assert len(series_ids) == 1 and None not in series_ids  # both volumes, one series


async def test_metadata_lock_survives_rescan(session, tmp_path, make_epub):
    root = tmp_path / "books"
    path = make_epub("one.epub", title="Original Title", directory=root)
    library = await _library(session, root)
    scanner = LibraryScanner(session)
    await scanner.scan(library)

    item = await session.scalar(select(Item))
    item.title = "Corrected Title"
    item.metadata_locked = True
    session.add(item)
    await session.commit()

    # Touch the file so the scanner re-parses it.
    path.write_bytes(path.read_bytes() + b"\0")
    await scanner.scan(library)

    await session.refresh(item)
    assert item.title == "Corrected Title"


async def test_media_file_records_size_and_format(session, tmp_path, make_epub):
    root = tmp_path / "books"
    make_epub("one.epub", directory=root)
    library = await _library(session, root)
    await LibraryScanner(session).scan(library)

    media_file = await session.scalar(select(MediaFile))
    assert media_file.fmt == "epub"
    assert media_file.size_bytes > 0
    assert media_file.missing is False
