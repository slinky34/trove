"""Audiobook tools (Audiobookshelf-style): chapter lookup, writing tags into the
files, and merging a multi-file book into one M4B.

Writing tags and merging change files on disk, so both are explicit admin
actions. Merging never deletes anything: the original files are moved into a
hidden `.originals` folder next to the new M4B (the scanner skips it).
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import tempfile
from pathlib import Path

import httpx

from trove import __version__

log = logging.getLogger(__name__)
UA = f"Trove/{__version__} (+https://github.com/slinky34/trove)"


class AudioToolError(Exception):
    pass


async def lookup_chapters(asin: str, region: str = "us") -> dict:
    """Audible's chapter list for an ASIN (via Audnexus): [{title, start}] + runtime."""
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": UA}) as c:
        r = await c.get(f"https://api.audnex.us/books/{asin}/chapters", params={"region": region})
    if r.status_code == 404:
        raise AudioToolError("Audible has no chapter list for that ASIN")
    if r.status_code != 200:
        raise AudioToolError(f"Audnexus said {r.status_code}")
    body = r.json()
    chapters = [{"title": c.get("title") or f"Chapter {i + 1}", "start": round((c.get("startOffsetMs") or 0) / 1000, 3)}
                for i, c in enumerate(body.get("chapters") or [])]
    return {"chapters": chapters, "runtime": (body.get("runtimeLengthMs") or 0) / 1000,
            "accurate": bool(body.get("isAccurate"))}


def clean_chapters(chapters: list[dict], duration: float | None) -> list[dict]:
    """Sorted, de-duplicated, within the book's length, the first at 0."""
    out = []
    for c in sorted(chapters, key=lambda c: float(c.get("start") or 0)):
        start = max(0.0, float(c.get("start") or 0))
        if duration and start >= duration:
            continue
        if out and abs(out[-1]["start"] - start) < 0.5:
            continue
        out.append({"title": str(c.get("title") or f"Chapter {len(out) + 1}")[:300], "start": round(start, 3)})
    if out:
        out[0]["start"] = 0.0
    return out


# -- tags --------------------------------------------------------------------------------


def write_tags(paths: list[Path], meta: dict, cover: bytes | None) -> int:
    """Title, author, narrator, series, year, description, genre and cover into each
    file (MP3, M4B/M4A, FLAC, OGG/Opus). Returns how many files were written."""
    import mutagen
    from mutagen.flac import Picture
    from mutagen.id3 import APIC, COMM, TALB, TCOM, TCON, TDRC, TIT2, TPE1, TPE2, TRCK
    from mutagen.mp4 import MP4Cover

    written = 0
    total = len(paths)
    for n, path in enumerate(paths, 1):
        audio = mutagen.File(path)
        if audio is None:
            continue
        track_title = meta["title"] if total == 1 else f"{meta['title']} - Part {n}"
        ext = path.suffix.lower()
        from mutagen.id3 import ID3
        from mutagen.mp4 import MP4

        if audio.tags is None:
            audio.add_tags()
        # By tag format, not extension: WAV and AIFF carry ID3 too.
        if isinstance(audio.tags, ID3):
            t = audio.tags
            t.setall("TIT2", [TIT2(encoding=3, text=track_title)])
            t.setall("TALB", [TALB(encoding=3, text=meta["title"])])
            t.setall("TPE1", [TPE1(encoding=3, text=meta["authors"])])
            t.setall("TPE2", [TPE2(encoding=3, text=meta["authors"])])
            if meta.get("narrators"):
                t.setall("TCOM", [TCOM(encoding=3, text=meta["narrators"])])
            if meta.get("year"):
                t.setall("TDRC", [TDRC(encoding=3, text=str(meta["year"]))])
            if meta.get("genre"):
                t.setall("TCON", [TCON(encoding=3, text=meta["genre"])])
            if meta.get("description"):
                t.setall("COMM", [COMM(encoding=3, lang="eng", desc="", text=meta["description"])])
            t.setall("TRCK", [TRCK(encoding=3, text=f"{n}/{total}")])
            if cover:
                t.setall("APIC", [APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover)])
        elif isinstance(audio, MP4):
            t = audio.tags
            t["\xa9nam"] = [track_title]
            t["\xa9alb"] = [meta["title"]]
            t["\xa9ART"] = [meta["authors"]]
            t["aART"] = [meta["authors"]]
            if meta.get("narrators"):
                t["\xa9wrt"] = [meta["narrators"]]
            if meta.get("year"):
                t["\xa9day"] = [str(meta["year"])]
            if meta.get("genre"):
                t["\xa9gen"] = [meta["genre"]]
            if meta.get("description"):
                t["desc"] = [meta["description"][:4000]]
            t["trkn"] = [(n, total)]
            if cover:
                t["covr"] = [MP4Cover(cover, imageformat=MP4Cover.FORMAT_JPEG)]
        else:  # Vorbis comments (FLAC, OGG, Opus)
            audio["title"] = track_title
            audio["album"] = meta["title"]
            audio["artist"] = meta["authors"]
            audio["albumartist"] = meta["authors"]
            if meta.get("narrators"):
                audio["composer"] = meta["narrators"]
            if meta.get("year"):
                audio["date"] = str(meta["year"])
            if meta.get("genre"):
                audio["genre"] = meta["genre"]
            if meta.get("description"):
                audio["description"] = meta["description"]
            audio["tracknumber"] = str(n)
            if cover and ext == ".flac":
                pic = Picture()
                pic.type, pic.mime, pic.data = 3, "image/jpeg", cover
                audio.clear_pictures()
                audio.add_picture(pic)
        audio.save()
        written += 1
    return written


# -- merge to M4B --------------------------------------------------------------------------


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def probe_chapters(path: Path, timeout: float = 30) -> list[dict]:
    """Chapters as ffprobe sees them. Many M4Bs (Audible, Libation, OpenAudible)
    keep chapters in a QuickTime text track that mutagen doesn't read; ffprobe
    reads both kinds. [] when there are none or ffprobe isn't installed."""
    import json as _json
    import subprocess

    if not shutil.which("ffprobe"):
        return []
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_chapters", str(path)],
            capture_output=True, timeout=timeout, check=False,
        ).stdout
        data = _json.loads(out or b"{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    found = []
    for i, ch in enumerate(data.get("chapters") or []):
        try:
            start = float(ch.get("start_time") or 0)
        except (TypeError, ValueError):
            continue
        title = ((ch.get("tags") or {}).get("title") or "").strip() or f"Chapter {i + 1}"
        found.append({"title": title, "start": start})
    return found


def _ffmetadata(meta: dict, chapters: list[dict], duration: float) -> str:
    def esc(v: str) -> str:
        return str(v).replace("\\", "\\\\").replace("=", "\\=").replace(";", "\\;").replace("#", "\\#").replace("\n", " ")

    lines = [";FFMETADATA1", f"title={esc(meta['title'])}", f"album={esc(meta['title'])}",
             f"artist={esc(meta['authors'])}", f"album_artist={esc(meta['authors'])}", "genre=Audiobook"]
    if meta.get("narrators"):
        lines.append(f"composer={esc(meta['narrators'])}")
    if meta.get("year"):
        lines.append(f"date={esc(meta['year'])}")
    for i, ch in enumerate(chapters):
        start = int(ch["start"] * 1000)
        end = int((chapters[i + 1]["start"] if i + 1 < len(chapters) else duration) * 1000)
        if end <= start:
            continue
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={start}", f"END={end}", f"title={esc(ch['title'])}"]
    return "\n".join(lines) + "\n"


async def merge_to_m4b(paths: list[Path], meta: dict, chapters: list[dict], duration: float,
                       cover: bytes | None, bitrate: str = "96k") -> Path:
    """Concatenate the parts into one M4B with chapters and cover, next to them;
    the parts move into `.originals/`. AAC parts are copied, others re-encoded."""
    if not ffmpeg_available():
        raise AudioToolError("ffmpeg isn't installed in this container")
    if len(paths) < 2:
        raise AudioToolError("This audiobook is already a single file")
    folder = paths[0].parent
    safe = "".join(ch for ch in meta["title"] if ch not in '\\/:*?"<>|').strip()[:150] or "Audiobook"
    target = folder / f"{safe}.m4b"
    if target.exists():
        raise AudioToolError(f"{target.name} already exists")
    copy = all(p.suffix.lower() in (".m4a", ".m4b", ".aac", ".mp4") for p in paths)
    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        listing = tmpd / "parts.txt"
        listing.write_text("".join(f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n"
                                   for p in paths))
        (tmpd / "meta.txt").write_text(_ffmetadata(meta, chapters, duration))
        args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                "-i", str(listing), "-i", str(tmpd / "meta.txt")]
        if cover:
            (tmpd / "cover.jpg").write_bytes(cover)
            args += ["-i", str(tmpd / "cover.jpg"), "-map", "0:a", "-map", "2:v",
                     "-c:v", "copy", "-disposition:v", "attached_pic"]
        else:
            args += ["-map", "0:a"]
        args += ["-map_metadata", "1", "-map_chapters", "1"]
        args += ["-c:a", "copy"] if copy else ["-c:a", "aac", "-b:a", bitrate]
        out = tmpd / "out.m4b"
        args += ["-f", "mp4", str(out)]
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode != 0 or not out.is_file():
            raise AudioToolError(f"ffmpeg failed: {err.decode(errors='replace')[-400:]}")
        shutil.move(str(out), target)
    originals = folder / ".originals"
    originals.mkdir(exist_ok=True)
    for p in paths:
        shutil.move(str(p), originals / p.name)
    log.info("merged %d parts into %s", len(paths), target)
    return target


def chapters_json(chapters: list[dict]) -> str:
    return json.dumps(chapters)
