# Trove

Self-hosted server for **ebooks, audiobooks and comics/manga**, with Kobo sync,
[Hardcover](https://hardcover.app) metadata and reading sync, and
[MangaUpdates](https://www.mangaupdates.com) metadata for manga.

Runs as one container. Point it at folders you already have; it never writes to
them.

---

## Status

This is an early, honest snapshot. What is finished, what is scaffolded:

| Area | State |
|---|---|
| Ebook libraries (EPUB) | **Working** — scan, metadata, covers, web reader, progress |
| Web reader (epub.js) | **Working** — scrolled flow, resumes by CFI, saves progress |
| Auth, users, admin | **Working** |
| Library scanning + rescan | **Working** — incremental, idempotent, safe on unmounts |
| Comics / manga (CBZ) | **Partial** — scanned, series grouped, covers, ComicInfo.xml. No reader UI yet |
| CBR / CB7 | **Not implemented** — recognised, raises a clear error. `unar` is in the image |
| Audiobooks | **Not implemented** — model, grouping and folder walk exist; parser is a documented stub |
| Provider integrations | **Working** — pluggable, connected per instance, nothing enabled by default |
| Hardcover metadata | **Working** once connected — search, ISBN lookup, rate limited, cached |
| Hardcover reading sync | **Working** for status (want-to-read / reading / read / DNF) |
| MangaUpdates metadata | **Working** once connected — series search and lookup |
| Kobo sync | **Wired, unvalidated** — auth, handshake, incremental sync, reading state. Never tested against a physical device. KEPUB conversion not done. See [docs/kobo-setup.md](docs/kobo-setup.md) |
| PDF | Minimal — page count and doc info; no cover rendering |

71 tests pass, with no network access. The ebook path has been verified
end-to-end against a running container (scan → list → cover → download → read →
progress → Kobo sync payload), and the provider connect/test/disable/disconnect
flow against the live MangaUpdates API.

---

## Quick start

```bash
git clone <your-repo> trove && cd trove
cp .env.example .env
```

Edit `.env` — at minimum set a secret and your media paths:

```bash
openssl rand -base64 48   # paste into TROVE_SECRET_KEY
```

```bash
docker compose up -d
```

Open <http://localhost:8080>. **The first account you create becomes the
administrator**, after which registration closes unless you set
`TROVE_OPEN_REGISTRATION=true`.

Then: Settings → Libraries → add `/books` as an Ebooks library. It scans
immediately.

### Mounting your folders

The compose file maps three host paths to fixed container paths:

```yaml
- "${BOOKS_PATH}:/books:ro"
- "${AUDIOBOOKS_PATH}:/audiobooks:ro"
- "${COMICS_PATH}:/comics:ro"
```

Set `BOOKS_PATH` etc. in `.env` to your host directories. Inside Trove you refer
to the **container** paths (`/books`), not the host ones. Add more mounts freely;
anything mounted can become a library.

Mounts are read-only by design. Covers, the database and caches live in the
`trove-data` volume, so Trove works against a NAS share or a read-only mount.

### Permissions

Set `PUID`/`PGID` in `.env` to the user that owns your media:

```bash
id -u && id -g
```

Getting this wrong is the usual reason a scan finds nothing.

---

## Configuration

Every setting is an environment variable prefixed `TROVE_`.

| Variable | Default | Notes |
|---|---|---|
| `TROVE_SECRET_KEY` | random per boot | **Set this.** A random default invalidates all sessions on restart. Minimum 32 bytes |
| `TROVE_EXTERNAL_URL` | `http://localhost:8080` | The URL clients actually reach. **Kobo sync breaks silently if wrong** |
| `TROVE_DATABASE_URL` | SQLite in the data dir | Set to `postgresql+asyncpg://…` for Postgres |
| `TROVE_DATA_DIR` | `/data` | Database, covers, caches |
| `TROVE_OPEN_REGISTRATION` | `false` | First account is always allowed regardless |
| `TROVE_SCAN_ON_STARTUP` | `true` | |
| `TROVE_SCAN_INTERVAL_MINUTES` | `360` | `0` disables periodic rescans |
| `TROVE_LOG_LEVEL` | `INFO` | |

### Postgres

SQLite is the default and is fine for a household. For many concurrent users:

```bash
# .env
TROVE_DATABASE_URL=postgresql+asyncpg://trove:trove@postgres:5432/trove
```

```bash
docker compose --profile postgres up -d
```

Migrations run automatically at boot on either backend.

---

## Integrations

**Nothing is connected out of the box, and nothing connects itself.** A fresh
install, a library scan, and the container build all run without contacting any
third party. Providers are plugged into each instance by its own operator, and
their credentials live in the database — there are no API tokens in
`docker-compose.yml`, `.env`, or the image.

Connect one in **Settings → Integrations**, or over the API:

```bash
curl -X PUT http://localhost:8080/api/v1/metadata/providers/hardcover \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"credentials": {"access_token": "..."}, "enabled": true}'
```

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/metadata/providers` | Every provider and this instance's connection state |
| `POST /api/v1/metadata/providers/{name}/test` | Check credentials without storing them |
| `PUT /api/v1/metadata/providers/{name}` | Connect or update (verified before it is stored) |
| `PATCH /api/v1/metadata/providers/{name}` | Enable/disable, keeping credentials |
| `DELETE /api/v1/metadata/providers/{name}` | Forget it entirely |

Until a provider is connected, every endpoint that would use it returns **409**
with a message naming the fix, rather than failing obscurely or silently falling
back to an anonymous request.

Providers are declared in [`trove/metadata/providers.py`](trove/metadata/providers.py).
Adding one means writing a client and appending a `ProviderSpec` — the API and
the settings UI render from the registry, so neither needs changing.

### Scanning is offline

A scan reads files and does nothing else. Metadata is only ever fetched by an
explicit action — the **Fetch metadata** button on a library, or
`POST /api/v1/metadata/libraries/{id}/enrich`. A library's `fetch_metadata` flag
is opt-in and only scopes those explicit runs; it can never cause a scan to
reach out.

This is verified, not asserted: the suite runs green under `--network none`, and
a container started with deliberately broken DNS registers a user and indexes
404 files without a single outbound attempt.

### Hardcover

Two scopes, deliberately. The **instance** connection is used for catalog
lookups. Reading status is personal, so each user additionally links their **own**
account under Settings, and progress is only ever written with that user's token
— syncing everyone's reading through one shared account would be wrong.

Hardcover's free plan allows **5,000 requests/day, burst 10, 60/min**. Trove
takes that seriously:

- a token-bucket limiter with a daily ceiling ([`ratelimit.py`](trove/metadata/ratelimit.py))
- every lookup cached in the database, **including negative results** — a large
  library always has a long tail of unmatched files, and re-asking about them is
  the fastest way to burn the quota
- ISBN lookups preferred over title search, since they identify an exact edition
- enrichment bounded per run, so one action cannot consume a day's budget

Only reading *status* is pushed, never page counts. Hardcover tracks progress
against a specific edition, and we usually cannot know which edition a user's
file corresponds to — writing pages against the wrong edition puts visibly wrong
numbers on their profile.

### MangaUpdates

Public API, no account needed — but it still has to be switched on, so an
instance never contacts it unless asked. Two verified quirks are handled and
documented in [`mangaupdates.py`](trove/metadata/mangaupdates.py): series IDs are
large integers (legacy short IDs 404), and `/series/search` ignores
`perpage`/`per_page` and always returns 25, so the limit is applied client-side.

### A note on credential storage

Provider tokens are stored in the database as plain text, like most self-hosted
software of this kind. Treat the data volume as a secret: keep it off
world-readable storage and out of casual backups. Encrypting at rest is a TODO
noted at the model — it needs a key-rotation story first, or changing
`TROVE_SECRET_KEY` would silently invalidate every stored credential.

## Kobo sync

See **[docs/kobo-setup.md](docs/kobo-setup.md)**. Short version: register the
device in Settings, copy the sync URL once, and set `api_endpoint` in
`.kobo/Kobo/Kobo eReader.conf` on the device.

The endpoints are implemented and authenticate correctly, and the sync payloads
have been exercised over HTTP — but never against a real e-reader. Expect to
find bugs.

---

## Development

```bash
# backend
python -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -e '.[dev]'
uvicorn trove.main:app --reload --port 8080

# frontend (proxies /api to :8080)
cd web && npm install && npm run dev
```

```bash
pytest          # 71 tests
ruff check .
```

To prove the suite really is offline:

```bash
docker build -f Dockerfile.test -t trove-testdeps .
docker run --rm --network none -v "$PWD":/src -w /src trove-testdeps pytest -q
```

Creating a migration after changing a model:

```bash
alembic revision --autogenerate -m "describe the change"
```

### Layout

```
trove/
  config.py            settings (env-driven)
  db.py                async engine/session; SQLite WAL pragmas
  security.py          argon2 hashing, JWT
  models/              SQLAlchemy models
    catalog.py         Item/Series/MediaFile/Author — one Item table for all media
  scanner/
    walker.py          filesystem traversal; groups audiobook folders
    service.py         reconciles disk against the catalog
    parsers/           epub (full), comic (CBZ), pdf (minimal), audio (stub)
  metadata/
    ratelimit.py       token bucket + daily ceiling
    cache.py           DB-backed provider cache, negative caching
    providers.py       provider registry + per-instance connections
    hardcover.py       GraphQL client
    mangaupdates.py    REST client
    service.py         matching and applying metadata
  api/v1/              REST endpoints
  kobo/router.py       Kobo sync protocol
web/                   React + Vite SPA (epub.js reader)
```

### Design notes

- **One `Item` table for all three media types.** They share ~90% of their
  columns; three tables would mean three code paths for search, progress,
  collections and Kobo.
- **Parsers are pure.** Given a path, return what the file claims. No database,
  no network. Trivially testable.
- **Scans never delete on a missing mount.** Files are flagged missing first; an
  item is only removed once every one of its files is gone. An unmounted NFS
  share must not wipe the catalog and everyone's reading progress with it.
- **Unchanged files are detected by mtime + size**, not hashing. Hashing a large
  manga library on every pass is unaffordable.
- **User edits win.** Editing an item sets `metadata_locked`, so the next rescan
  does not helpfully undo the correction.
- **No provider is contacted implicitly.** Integrations are opt-in per instance
  and every call site checks the connection first, so an un-configured Trove is
  observably offline — which is also what makes the test suite runnable with no
  network at all.

---

## Reader notes

The reader uses epub.js in **scrolled** flow with the default view manager.
Paginated (column) flow was tried first and rejected: it depends on the container
reporting final pixel dimensions at attach time, and inside a flex layout it
intermittently mis-sized, producing blank pages.

Reading position is tracked by **polling `rendition.currentLocation()`** every 5
seconds, not by relying on epub.js's `relocated` event. The event is still used
as a fast path, but it does not fire for every book, and when it does not, every
bit of a reader's progress is lost silently. Polling is boring and always
correct. Position is also flushed immediately when the reader unmounts.

Progress is stored twice: `percent` (portable, what providers understand) and
`locator`, the EPUB CFI, which is what actually restores your exact place.
Percentages need epub.js to generate locations first, which is slow on a large
book — so it runs in the background and never blocks reading or saving.

## Known issues

- **Kobo sync is unvalidated against hardware** (above).
- **Percentages lag on first open.** Until epub.js finishes generating locations
  the reader shows 0%, though the exact position is already being saved.
- **Intermittent 500s seen once, unexplained.** During the first smoke run,
  DB-backed routes returned occasional 500s. After fixing the logging bug below,
  this could not be reproduced across single/multi-container, bind-mount/volume,
  idle and 400-file-scan-under-load configurations (150-request soak: 0 failures).
  No traceback was ever captured, so the cause remains unconfirmed. The exception
  middleware in `trove/main.py` will capture it if it recurs — please open an
  issue with the traceback.

### Fixed during development (each has a regression test or a comment at the site)

- Applying migrations at boot called Alembic's `fileConfig()`, which defaults to
  `disable_existing_loggers=True`, silently disabling uvicorn's access *and
  error* loggers for the life of the process — no request logs and, worse, no
  tracebacks. Guarded in `alembic/env.py`.
- `index.html` was served cacheable, so browsers kept loading a stale,
  content-hashed bundle after every upgrade. Now `no-cache`.
- The scanner lazy-loaded a new item's relationships inside the async session,
  raising `greenlet_spawn has not been called` and losing the item.
- `percentageFromCfi` throws before locations exist; thrown inside epub.js's
  event handler it was swallowed, silently disabling all progress saving.
- The reader's cleanup used shared refs, so under StrictMode one mount destroyed
  the other's live rendition.
- An expired session left the authenticated shell mounted showing an empty
  library instead of returning to the login screen.

## License

MIT.
