"""Reading one song file's tags (mutagen). Files are only ever read."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trove.music.matching import main_artist

# What can be read here. Players that can't play one of these get it converted: see api/v1/music.py.
EXTENSIONS = {".mp3", ".m4a", ".flac", ".ogg", ".oga", ".opus", ".aac", ".wav", ".aiff", ".aif",
              ".wma", ".ape", ".wv", ".dsf"}

# Each kind of file names its tags in its own way: ID3, MP4, Vorbis comments, ASF, APE.
_KEYS = {
    "title": ("TIT2", "\xa9nam", "title", "Title", "TITLE"),
    "artist": ("TPE1", "\xa9ART", "artist", "Author", "Artist"),
    "album": ("TALB", "\xa9alb", "album", "WM/AlbumTitle", "Album"),
    "album_artist": ("TPE2", "aART", "albumartist", "album artist", "WM/AlbumArtist", "Album Artist"),
    "track": ("TRCK", "trkn", "tracknumber", "WM/TrackNumber", "Track"),
    "disc": ("TPOS", "disk", "discnumber", "WM/PartOfSet", "Disc"),
    "date": ("TDOR", "TDRC", "TYER", "\xa9day", "originaldate", "originalyear", "date", "year", "WM/Year", "Year"),
    "genre": ("TCON", "\xa9gen", "genre", "WM/Genre", "Genre"),
    "compilation": ("TCMP", "cpil", "compilation", "WM/IsCompilation", "Compilation"),
}


@dataclass(slots=True)
class SongTags:
    title: str
    artist: str  # as written, everyone credited
    main_artist: str
    album: str | None = None
    album_artist: str | None = None
    compilation: bool = False
    number: int | None = None
    disc: int = 1
    year: int | None = None
    genre: str | None = None
    duration: float = 0.0
    codec: str = ""
    bitrate: int | None = None
    sample_rate: int | None = None
    bit_depth: int | None = None
    track_gain: float | None = None
    album_gain: float | None = None
    # False when the tags said nothing and the names of the file and its folders were used.
    tagged: bool = True


def _values(tags: Any, keys: tuple[str, ...]) -> list[str]:
    """Every value of the first of these tags that has one."""
    for key in keys:
        try:
            value = tags.get(key)
        except Exception:  # noqa: BLE001 - some tag types raise on odd keys
            continue
        if value is None:
            continue
        if hasattr(value, "text") and not isinstance(value, str):  # an ID3 frame
            value = value.text
        out: list[str] = []
        for v in value if isinstance(value, list | tuple) else [value]:
            if isinstance(v, tuple):  # MP4 (number, total)
                v = v[0] if v else ""
            if isinstance(v, bytes):
                v = v.decode("utf-8", "replace")
            # Several artists in one ID3 or APE tag come apart by a null character.
            out += [p.strip() for p in str(v).split("\0") if p.strip()]
        if out:
            return out
    return []


def _number(text: str | None) -> int | None:
    m = re.match(r"\s*(\d{1,5})", text or "")
    return int(m[1]) if m else None


def _gain(tags: Any, which: str) -> float | None:
    name = f"replaygain_{which}_gain"
    for key in (f"TXXX:{name.upper()}", f"TXXX:{name}", f"----:com.apple.iTunes:{name}",
                f"----:com.apple.iTunes:{name.upper()}", name, name.upper()):
        for v in _values(tags, (key,)):
            if m := re.match(r"\s*([+-]?\d+(?:\.\d+)?)", v):
                return max(-60.0, min(60.0, float(m[1])))
    # Opus keeps it in 1/256 dB against a level 5 dB quieter than ReplayGain's.
    for v in _values(tags, (f"r128_{which}_gain",)):
        if re.fullmatch(r"[+-]?\d+", v):
            return max(-60.0, min(60.0, int(v) / 256 + 5))
    return None


_LEADING = re.compile(r"^(?:(\d)[-.](?=\d\d))?(\d{1,3})(?:\s*[-._)]\s*|\s+)(?=\S)")
DISC_FOLDER = re.compile(r"^(?:.*?[\s_([-])?(?:cd|dis[ck])\s*[-_.]?\s*(\d{1,2})\W*$", re.I)


def read(path: Path, root: Path) -> SongTags:
    """A file's tags, filled in from Artist/Album/01 Title.mp3 where it has none."""
    import mutagen

    try:
        audio = mutagen.File(path)
    except Exception as exc:  # noqa: BLE001 - damaged files raise all sorts
        raise ValueError(f"can't read {path.name}: {exc}") from exc
    if audio is None:
        raise ValueError(f"{path.name} isn't a kind of audio Trove knows")
    tags = audio.tags if audio.tags is not None else {}
    info = audio.info

    def one(field: str) -> str | None:
        found = _values(tags, _KEYS[field])
        return found[0] if found else None

    folders = list(path.parent.relative_to(root).parts) if path.is_relative_to(root) else []
    folder_disc = None
    if folders and (m := DISC_FOLDER.match(folders[-1])):
        folder_disc = int(m[1])
        if len(folders) > 1:
            folders.pop()

    title, number = one("title"), _number(one("track"))
    if not title:
        stem = path.stem.replace("_", " ").strip()
        m = _LEADING.match(stem)
        if m:
            number = number if number is not None else int(m[2])
            stem = stem[m.end():]
        # "Artist - Title" is how loose downloads are named.
        head, dash, tail = stem.partition(" - ")
        if dash and not _values(tags, _KEYS["artist"]) and len(folders) < 2:
            title, named_artist = tail.strip(), head.strip()
        else:
            title, named_artist = stem, None
    else:
        named_artist = None

    credited = _values(tags, _KEYS["artist"])
    artist = ", ".join(dict.fromkeys(credited))
    if not artist:
        artist = named_artist or (folders[-2] if len(folders) > 1 else one("album_artist")) or "Unknown Artist"
    genre = one("genre")
    if genre and (m := re.fullmatch(r"\((\d+)\)(.*)", genre)):  # an old "(17)Rock"
        from mutagen.id3 import TCON

        genre = m[2].strip() or (TCON(encoding=3, text=[genre]).genres or [None])[0]
    year = re.search(r"(?<!\d)(1[89]\d\d|20\d\d)(?!\d)", " ".join(_values(tags, _KEYS["date"])))
    codec = path.suffix.lower().lstrip(".")
    if codec == "m4a" and str(getattr(info, "codec", "")).lower().startswith("alac"):
        codec = "alac"
    return SongTags(
        title=title[:1024], artist=artist[:1024],
        main_artist=main_artist(credited[0] if credited else artist)[:512],
        album=(one("album") or (folders[-1] if folders else None)),
        album_artist=one("album_artist"),
        compilation=(one("compilation") or "").lower() in ("1", "true", "yes"),
        number=number, disc=_number(one("disc")) or folder_disc or 1,
        year=int(year[1]) if year else None, genre=genre[:128] if genre else None,
        duration=float(getattr(info, "length", 0) or 0), codec=codec,
        bitrate=int(getattr(info, "bitrate", 0) or 0) or None,
        sample_rate=int(getattr(info, "sample_rate", 0) or 0) or None,
        bit_depth=int(getattr(info, "bits_per_sample", 0) or 0) or None,
        track_gain=_gain(tags, "track"), album_gain=_gain(tags, "album"),
        tagged=bool(one("title")),
    )


def picture(path: Path) -> bytes | None:
    """The cover inside a file, the front one when it says which that is."""
    import base64

    import mutagen
    from mutagen.flac import Picture

    try:
        audio = mutagen.File(path)
        tags = getattr(audio, "tags", None)
        found: list[tuple[int, bytes]] = [(p.type, p.data) for p in getattr(audio, "pictures", None) or []]
        if tags is None:
            return found[0][1] if found else None
        if hasattr(tags, "getall"):
            found += [(int(f.type), f.data) for f in tags.getall("APIC")]
        else:
            if covr := tags.get("covr"):
                return bytes(covr[0])
            for raw in tags.get("metadata_block_picture") or []:
                p = Picture(base64.b64decode(raw))
                found.append((p.type, p.data))
    except Exception:  # noqa: BLE001 - a broken picture is no picture
        return None
    found.sort(key=lambda f: f[0] != 3)
    return found[0][1] if found else None
