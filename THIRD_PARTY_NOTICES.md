# Third-party notices

Trove is released under the MIT License (see [LICENSE](LICENSE)). The web app bundles, and the Docker image contains, the open-source software below, which keeps its own license. The image is based on the official `python:3.12-slim` (Debian) image, whose packages carry their own licenses.

## Bundled in the web app

| Component | License | Project |
|---|---|---|
| React / React DOM | MIT | <https://github.com/facebook/react> |
| React Router | MIT | <https://github.com/remix-run/react-router> |
| epub.js | BSD-2-Clause | <https://github.com/futurepress/epub.js> |
| Lucide icons (lucide-react) | ISC | <https://github.com/lucide-icons/lucide> |
| Inter font (@fontsource-variable/inter) | SIL OFL 1.1 | <https://github.com/rsms/inter> |

## In the apps (`apps/`)

| Component | License | Project |
|---|---|---|
| epub.js | BSD-2-Clause | <https://github.com/futurepress/epub.js> |
| JSZip | MIT (dual-licensed with GPL-3.0) | <https://github.com/Stuk/jszip> |
| Electron (Windows and Linux) | MIT | <https://github.com/electron/electron> |
| AndroidX, Jetpack Compose and Media3 (Android) | Apache-2.0 | <https://github.com/androidx> |
| Kotlin, kotlinx.serialization and coroutines (Android) | Apache-2.0 | <https://github.com/JetBrains/kotlin> |
| OkHttp (Android) | Apache-2.0 | <https://github.com/square/okhttp> |
| Coil (Android) | Apache-2.0 | <https://github.com/coil-kt/coil> |

## Python packages

| Component | License | Project |
|---|---|---|
| FastAPI | MIT | <https://github.com/fastapi/fastapi> |
| Uvicorn | BSD-3-Clause | <https://github.com/encode/uvicorn> |
| SQLAlchemy | MIT | <https://github.com/sqlalchemy/sqlalchemy> |
| Alembic | MIT | <https://github.com/sqlalchemy/alembic> |
| Pydantic / pydantic-settings | MIT | <https://github.com/pydantic/pydantic> |
| python-multipart | Apache-2.0 | <https://github.com/Kludex/python-multipart> |
| PyJWT | MIT | <https://github.com/jpadilla/pyjwt> |
| argon2-cffi | MIT | <https://github.com/hynek/argon2-cffi> |
| cryptography | Apache-2.0 or BSD-3-Clause | <https://github.com/pyca/cryptography> |
| HTTPX | BSD-3-Clause | <https://github.com/encode/httpx> |
| defusedxml | PSF-2.0 | <https://github.com/tiran/defusedxml> |
| Pillow | MIT-CMU (HPND) | <https://github.com/python-pillow/Pillow> |
| Mutagen | GPL-2.0-or-later | <https://github.com/quodlibet/mutagen> |
| rarfile | ISC | <https://github.com/markokr/rarfile> |
| py7zr | LGPL-2.1-or-later | <https://github.com/miurahr/py7zr> |
| pypdf | BSD-3-Clause | <https://github.com/py-pdf/pypdf> |
| pypdfium2 (with PDFium) | Apache-2.0 or BSD-3-Clause | <https://github.com/pypdfium2-team/pypdfium2> |
| aiosqlite | MIT | <https://github.com/omnilib/aiosqlite> |
| greenlet | MIT and PSF-2.0 | <https://github.com/python-greenlet/greenlet> |
| asyncpg (optional) | Apache-2.0 | <https://github.com/MagicStack/asyncpg> |

## Programs in the Docker image

| Component | License | Project |
|---|---|---|
| FFmpeg / FFprobe (static build from mwader/static-ffmpeg) | GPL-3.0-or-later (this build) | <https://github.com/wader/static-ffmpeg> |
| 7-Zip (7zz) | LGPL-2.1-or-later, BSD-3-Clause, with the unRAR license restriction | <https://www.7-zip.org> |
| kepubify | MIT | <https://github.com/pgaskin/kepubify> |
| Suwayomi-Server (manga extensions engine) | MPL-2.0 | <https://github.com/Suwayomi/Suwayomi-Server> |
| Eclipse Temurin Java runtime (trimmed) | GPL-2.0 with Classpath Exception | <https://adoptium.net> |
| Jackson (patched into Suwayomi-Server) | Apache-2.0 | <https://github.com/FasterXML/jackson> |
| Guava (patched into Suwayomi-Server) | Apache-2.0 | <https://github.com/google/guava> |
| Calibre (only in the `-calibre` image) | GPL-3.0 | <https://calibre-ebook.com> |
| tini | MIT | <https://github.com/krallin/tini> |

These programs run as separate processes and aren't linked into Trove's code. Their source code is available from the project links above (Debian packages from <https://sources.debian.org>). The 7-Zip unRAR code may not be used to recreate the RAR compression algorithm. Suwayomi-Server's jar is used unmodified apart from swapping in newer Jackson and Guava releases for security fixes; its source is at the link above.

Each component is the property of its authors and is distributed under its own license. Full license texts come with each package (in `site-packages`, `node_modules` or the image's `/usr/share/licenses` and `/usr/share/doc` folders) and are available from each project's website. If you notice a missing or wrong entry, please open an issue.
