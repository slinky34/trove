"""Reader fonts: font files an admin adds to the server, for the web EPUB reader.

Files live in `<data_dir>/fonts/`, with a small `fonts.json` index next to
them (family, weight, style per file). No database table: the index is tiny
and the files themselves are the data.

The file download is public on purpose. The reader loads fonts from inside the
book's iframe through CSS `@font-face`, which can't send the sign-in header.
Only fonts can be stored here (each upload is checked for a font signature),
so nothing private is exposed.
"""

from __future__ import annotations

import json
import re
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from trove.api.deps import current_admin, current_user
from trove.config import get_settings
from trove.models import User

router = APIRouter(prefix="/fonts", tags=["fonts"])

MAX_BYTES = 15 * 1024 * 1024
_KINDS = {  # signature -> (extension, media type, CSS format)
    b"wOF2": ("woff2", "font/woff2", "woff2"),
    b"wOFF": ("woff", "font/woff", "woff"),
    b"OTTO": ("otf", "font/otf", "opentype"),
    b"\x00\x01\x00\x00": ("ttf", "font/ttf", "truetype"),
    b"true": ("ttf", "font/ttf", "truetype"),
}
_WEIGHTS = [
    ("extralight", 200), ("ultralight", 200), ("semibold", 600), ("demibold", 600),
    ("extrabold", 800), ("ultrabold", 800), ("hairline", 100), ("thin", 100), ("light", 300),
    ("regular", 400), ("book", 400), ("normal", 400), ("medium", 500), ("bold", 700),
    ("heavy", 900), ("black", 900),
]


class FontOut(BaseModel):
    id: str
    family: str
    weight: int
    style: str
    format: str
    url: str
    size: int


class FontEdit(BaseModel):
    family: str | None = Field(default=None, min_length=1, max_length=80)
    weight: int | None = Field(default=None, ge=100, le=900)
    style: str | None = Field(default=None, pattern="^(normal|italic)$")


def _dir():
    d = get_settings().data_dir / "fonts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load() -> list[dict]:
    f = _dir() / "fonts.json"
    try:
        data = json.loads(f.read_text())
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(rows: list[dict]) -> None:
    f = _dir() / "fonts.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1))
    tmp.replace(f)


def guess_style(filename: str) -> tuple[str, int, str]:
    """Family, weight and style from a file name like "Literata-SemiBoldItalic.ttf"."""
    stem = re.sub(r"\.(woff2?|ttf|otf)$", "", filename, flags=re.I)
    stem = re.sub(r"[\[\(].*?[\]\)]", "", stem)  # "[wght]", "(1)"
    words = re.split(r"[-_ ]+", stem)
    family_words = words[:1] if len(words) > 1 else words
    tail = "".join(words[1:]).lower() if len(words) > 1 else ""
    if not tail:
        # "LiterataBold" style names with no separator.
        m = re.match(r"^(.*?)((?:Extra|Ultra|Semi|Demi)?(?:Light|Bold|Medium|Black|Thin|Regular|Heavy|Book)?(?:Italic|Oblique)?)$", stem)
        if m and m.group(2):
            family_words, tail = [m.group(1)], m.group(2).lower()
    style = "italic" if ("italic" in tail or "oblique" in tail) else "normal"
    weight = 400
    for word, w in _WEIGHTS:
        if word in tail:
            weight = w
            break
    family = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", " ".join(family_words)).strip() or "Custom font"
    return family[:80], weight, style


def _out(row: dict) -> FontOut:
    return FontOut(id=row["id"], family=row["family"], weight=row["weight"], style=row["style"],
                   format=row["format"], url=f"/api/v1/fonts/{row['id']}/file", size=row.get("size", 0))


@router.get("", response_model=list[FontOut])
async def list_fonts(user: User = Depends(current_user)) -> list[FontOut]:
    rows = sorted(_load(), key=lambda r: (r["family"].lower(), r["weight"], r["style"]))
    return [_out(r) for r in rows]


@router.post("", response_model=list[FontOut])
async def add_fonts(
    files: Annotated[list[UploadFile], File()],
    family: Annotated[str | None, Form()] = None,
    admin: User = Depends(current_admin),
) -> list[FontOut]:
    """Add font files (TTF, OTF, WOFF, WOFF2). The family, weight and style
    come from each file name unless `family` is given."""
    rows = _load()
    added: list[dict] = []
    for up in files:
        data = await up.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"{up.filename}: fonts can be up to 15 MB")
        kind = _KINDS.get(data[:4])
        if kind is None:
            raise HTTPException(400, f"{up.filename}: not a font file (TTF, OTF, WOFF or WOFF2)")
        ext, _media, fmt = kind
        fam, weight, style = guess_style(up.filename or "font")
        if family and family.strip():
            fam = family.strip()[:80]
        fid = secrets.token_hex(8)
        (_dir() / f"{fid}.{ext}").write_bytes(data)
        row = {"id": fid, "family": fam, "weight": weight, "style": style, "format": fmt,
               "ext": ext, "size": len(data), "filename": (up.filename or "")[:200]}
        rows.append(row)
        added.append(row)
    _save(rows)
    return [_out(r) for r in added]


@router.patch("/{font_id}", response_model=FontOut)
async def edit_font(font_id: str, body: FontEdit, admin: User = Depends(current_admin)) -> FontOut:
    rows = _load()
    for r in rows:
        if r["id"] == font_id:
            if body.family is not None:
                r["family"] = body.family.strip()
            if body.weight is not None:
                r["weight"] = body.weight
            if body.style is not None:
                r["style"] = body.style
            _save(rows)
            return _out(r)
    raise HTTPException(404, "Font not found")


@router.delete("/{font_id}")
async def delete_font(font_id: str, admin: User = Depends(current_admin)) -> dict:
    rows = _load()
    keep = [r for r in rows if r["id"] != font_id]
    if len(keep) == len(rows):
        raise HTTPException(404, "Font not found")
    for r in rows:
        if r["id"] == font_id:
            (_dir() / f"{r['id']}.{r['ext']}").unlink(missing_ok=True)
    _save(keep)
    return {"deleted": font_id}


@router.get("/{font_id}/file", include_in_schema=False)
async def font_file(font_id: str) -> FileResponse:
    if not re.fullmatch(r"[0-9a-f]{16}", font_id):
        raise HTTPException(404, "Font not found")
    for r in _load():
        if r["id"] == font_id:
            path = _dir() / f"{r['id']}.{r['ext']}"
            if path.is_file():
                media = next(k[1] for k in _KINDS.values() if k[0] == r["ext"])
                return FileResponse(path, media_type=media, headers={
                    "Cache-Control": "public, max-age=31536000, immutable",
                    "Access-Control-Allow-Origin": "*",
                })
    raise HTTPException(404, "Font not found")
