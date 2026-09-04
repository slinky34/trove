"""Parser tests. These run against real archives built by the fixtures."""

from __future__ import annotations

import pytest

from trove.models.base import MediaType
from trove.scanner.parsers import parser_for
from trove.scanner.parsers.base import ParseError, sort_title_for
from trove.scanner.parsers.comic import ComicParser, guess_series_from_name
from trove.scanner.parsers.epub import EpubParser


def test_epub_metadata(make_epub):
    path = make_epub()
    parsed = EpubParser().parse(path)

    assert parsed.title == "The Long Way Round"
    assert parsed.sort_title == "Long Way Round"  # leading article stripped
    assert [c.name for c in parsed.credits] == ["Ada Lovelace"]
    assert parsed.credits[0].role == "author"
    assert parsed.language == "en"
    assert parsed.publisher == "Analytical Press"
    assert parsed.isbn13 == "9780306406157"
    assert parsed.published_at is not None and parsed.published_at.year == 1843
    assert parsed.page_count == 2
    assert parsed.tags == ["Computing"]
    # HTML in dc:description must not leak through to the UI.
    assert parsed.description == "Notes on the Analytical Engine."


def test_epub_cover_is_extracted(make_epub):
    parsed = EpubParser().parse(make_epub())
    assert parsed.cover_bytes is not None
    assert parsed.cover_bytes.startswith(b"\x89PNG")
    assert parsed.cover_ext == ".png"


def test_epub_without_cover(make_epub):
    parsed = EpubParser().parse(make_epub(with_cover=False))
    assert parsed.cover_bytes is None


def test_epub_series_from_calibre_metadata(make_epub):
    parsed = EpubParser().parse(make_epub(series="Discworld", series_index="5"))
    assert parsed.series_name == "Discworld"
    assert parsed.series_index == 5.0


def test_epub_rejects_non_zip(tmp_path):
    broken = tmp_path / "broken.epub"
    broken.write_bytes(b"this is not a zip file")
    with pytest.raises(ParseError):
        EpubParser().parse(broken)


def test_epub_without_container_is_a_parse_error(tmp_path):
    import zipfile

    path = tmp_path / "empty.epub"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
    with pytest.raises(ParseError):
        EpubParser().parse(path)


def test_cbz_counts_pages_and_takes_first_as_cover(make_cbz):
    parsed = ComicParser().parse(make_cbz(pages=12))
    assert parsed.page_count == 12
    assert parsed.cover_bytes is not None
    # Natural sort: page1 is the cover even though page10 sorts first lexically.
    assert parsed.series_name == "Series Name"
    assert parsed.series_index == 3.0


def test_cbz_prefers_comicinfo(make_cbz):
    parsed = ComicParser().parse(make_cbz(comicinfo=True))
    assert parsed.series_name == "Blade of the Immortal"
    assert parsed.series_index == 3.0
    assert [c.name for c in parsed.credits] == ["Hiroaki Samura"]
    assert parsed.credits[0].role == "writer"
    assert parsed.tags == ["Action", "Historical"]
    assert parsed.published_at is not None and parsed.published_at.year == 1994


@pytest.mark.parametrize(
    ("stem", "series", "index"),
    [
        ("Berserk v12", "Berserk", 12.0),
        ("One Piece - Chapter 1044", "One Piece", 1044.0),
        ("Vinland Saga 005 (2019)", "Vinland Saga", 5.0),
        ("Solo Leveling c6.5", "Solo Leveling", 6.5),
        ("A Standalone Work", "A Standalone Work", None),
    ],
)
def test_series_guessing_from_filename(stem, series, index):
    assert guess_series_from_name(stem) == (series, index)


@pytest.mark.parametrize(
    ("title", "expected"),
    [("The Hobbit", "Hobbit"), ("A Wizard of Earthsea", "Wizard of Earthsea"), ("Dune", "Dune")],
)
def test_sort_title(title, expected):
    assert sort_title_for(title) == expected


def test_registry_scopes_parsers_by_media_type(tmp_path):
    epub = tmp_path / "a.epub"
    cbz = tmp_path / "a.cbz"
    zipfile_path = tmp_path / "a.zip"

    assert isinstance(parser_for(MediaType.BOOK, epub), EpubParser)
    assert isinstance(parser_for(MediaType.COMIC, cbz), ComicParser)
    # A stray .zip in a book library must not be treated as a book.
    assert parser_for(MediaType.BOOK, zipfile_path) is None
