# Trove

Self-hosted server for **ebooks, audiobooks and comics/manga**, with Kobo sync,
[Hardcover](https://hardcover.app) metadata and reading sync, and
[MangaUpdates](https://www.mangaupdates.com) metadata for manga.

Runs as one container. Point it at folders you already have; it never writes to
them.

---

## What's in it

| Area | What it does |
|---|---|
| **Home dashboard** | Shelves you arrange per user (Customize): continue reading/listening/comics/podcasts, recently added per library, A–Z library shelves, stats, your requests. Saved on the server. |
| **Libraries** | Added, renamed, disabled and removed from the web UI (Settings → Libraries) with a server folder browser. Compose only decides which host folders the container can see. |
| **Ebooks** | EPUB reader in the browser, PDF download, OPDS catalog, Kobo sync, KOReader sync. |
| **Audiobooks** | Multi-file books play as one timeline: chapters (M4B chapter atoms or one per file), speed, skip, resume, a persistent player bar, lock-screen controls. |
| **Podcasts** | Search Apple's podcast directory or paste an RSS URL; episodes stream immediately, download on demand or automatically into the podcast folder. |
| **Comics / manga / manhwa** | CBZ, CBR, CB7. Page-by-page reader: left-to-right, right-to-left (manga) and vertical webtoon (manhwa), remembered per series; "next chapter". |
| **Requests** | Books, audiobooks, music, manga. Non-admins' requests wait for approval unless the user is set to auto-approve. Requests turn "Available" by themselves when the item shows up in a library. |
| **Built-in book downloads** (Shelfmark-style) | Library Genesis search + direct download, Anna's Archive fast downloads with a member key, and Prowlarr → qBittorrent / SABnzbd for audiobooks (and ebooks not found directly). Finished downloads are filed into your libraries as `Author/Title`. Settings → Sources. |
| **Built-in manga downloads** (Suwayomi-style) | MangaDex out of the box. Turn on **manga extensions** (Settings → Sources) to add Mihon/Tachiyomi repositories such as Keiyoushi (`https://github.com/keiyoushi/extensions/raw/repo/index.pb`), install extensions, and search them all. Trove runs the extensions itself with a bundled, private Suwayomi engine (starts only when enabled). Followed series download as CBZ into the manga library; new chapters are checked every 6 hours. |
| **Metadata** (BookOrbit-style) | Google Books, Open Library, Audible (narrators, series, runtime), AniList (manga/manhwa) work with no account; Hardcover and MangaUpdates too. New items are matched automatically after each scan (per library "Auto metadata"). Every item has **Edit** (all fields, people, series, tags, cover upload/URL; edits lock the item), **Find metadata** (search all providers, pick one) and **Refresh**. Libraries have **Refresh metadata**. |
| **Music requests** (Jukebox-style) | Deezer search; albums/artists go to Lidarr, single songs to deemix (`docker compose --profile music up -d`). |
| **KOReader** | kosync-compatible progress sync at `/kosync`, OPDS at `/opds`, and a Trove plugin (Settings → KOReader & Kobo → download) that sets both up in one step and sends reading status and highlights back to Trove. |
| **Users** | Admins create users, reset passwords, set admin / auto-approve. |

Trove itself is one container. Install with Docker Compose (`docker-compose.yml`) or Portainer
(`portainer-stack.yml`, which pulls `ghcr.io/slinky34/trove`, built by `.github/workflows/build.yaml`).
Everything lives in one host folder, `LIBRARY_PATH`, mounted at `/library`.

## Status

113 automated tests pass offline (audio parsing and chaptering, comic pages, KOReader hash and kosync
round-trip, OPDS, podcasts, requests, built-in manga and book-source logic, Libgen parsing, download
import). Checked end-to-end in a running container: library scan of each type, audiobook playback
across files, the webtoon reader, and a real MangaDex request downloaded to CBZ and scanned.

Not yet tested against real services: Libgen / Anna's Archive downloads, Prowlarr, qBittorrent,
SABnzbd, Lidarr, deemix, a physical Kobo, and the KOReader plugin on a device.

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

Open <http://localhost:11881>. **The first account you create becomes the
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

### Forgot a password

Admins can reset anyone's password under Settings → Users. If the admin password itself is lost, run this on the server:

```bash
docker compose exec trove trove reset-password <username>
```

---

## Configuration

Every setting is an environment variable prefixed `TROVE_`.

| Variable | Default | Notes |
|---|---|---|
| `TROVE_SECRET_KEY` | random per boot | **Set this.** A random default invalidates all sessions on restart. Minimum 32 bytes |
| `TROVE_ENCRYPTION_KEYS` | key file in data dir | Encrypts stored provider credentials. Ordered list; first encrypts, all decrypt. See [Credential storage](#how-credentials-are-stored) |
| `TROVE_EXTERNAL_URL` | `http://localhost:11881` | The URL clients actually reach. **Kobo sync breaks silently if wrong** |
| `TROVE_CORS_ORIGINS` | empty | Other web apps allowed to call the API from a browser tab, comma separated (`https://app.example.com`). They still need an API key; no cookies are shared |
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

### Single sign-on (OIDC)

Trove can sign people in through any OpenID Connect provider (Authentik, Authelia,
Keycloak, Pocket ID, Latchkey, Zitadel...).

The easy way: **Settings → Users → Single sign-on**. Pick your provider, paste the issuer,
client ID and secret, press Test, then Save. No restart. The panel also holds the proxy
sign-in settings below. Values saved there win over environment variables; anything never
saved there keeps the environment's value, so both ways work.

Or with environment variables:

1. In the provider, create a confidential OAuth2/OIDC client with redirect URI
   `<TROVE_EXTERNAL_URL>/api/v1/auth/oidc/callback` and scopes `openid profile email`
   (add `groups` if you want admin mapping).
2. Set `TROVE_OIDC_ISSUER`, `TROVE_OIDC_CLIENT_ID` and `TROVE_OIDC_CLIENT_SECRET`
   (plus optionally `TROVE_OIDC_NAME`, `TROVE_OIDC_ADMIN_GROUP`, `TROVE_OIDC_AUTO_REGISTER`,
   `TROVE_OIDC_ONLY`) and restart.
3. The login page shows "Sign in with ...". Existing accounts can be linked in
   Settings → Account. Accounts are matched only by the provider's subject id, never by
   name or e-mail.

KOReader (kosync) and OPDS keep using their own passwords, which you set in Settings → Devices.

### API keys for other apps

Settings → Account → API keys makes a personal key (`trove_…`) for an app or script, so it
never needs your password (handy with single sign-on, where you may not have one). Use it:

- in OPDS apps (Panels, KyBook, Chunky…): catalog `<TROVE_EXTERNAL_URL>/opds`, your username, the key as the password;
- anywhere else: `Authorization: Bearer <key>` or `X-Api-Key: <key>` on `/api/v1/…`.

A key can do what you can, except manage keys. Only a hash is stored; revoke a key to sign that app out.

### Security settings

| Variable | Default | Meaning |
|---|---|---|
| `TROVE_ALLOW_PRIVATE_URLS` | `false` | Let podcast feeds / cover URLs point at LAN or local addresses. Leave off unless you host feeds on your network. |
| `TROVE_ALLOW_ROOT` | `false` | Allow `PUID=0`. Running as root is refused otherwise. |
| `TROVE_OIDC_ONLY` | `false` | With SSO configured, only admins may still sign in with a password. |

Failed sign-ins are rate-limited (10 per account or address per 15 minutes). Changing a
password signs out all other sessions.

## Integrations

**Nothing is connected out of the box, and nothing connects itself.** A fresh
install, a library scan, and the container build all run without contacting any
third party. Providers are plugged into each instance by its own operator, and
their credentials live in the database — there are no API tokens in
`docker-compose.yml`, `.env`, or the image.

Connect one in **Settings → Integrations**, or over the API:

```bash
curl -X PUT http://localhost:11881/api/v1/metadata/providers/hardcover \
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

### How credentials are stored

Provider tokens are **encrypted at rest**. The database holds ciphertext, so a
leaked `trove.db` — a support bundle, a backup of just the database, a snapshot
pasted into an issue — yields no usable tokens on its own. It does not protect a
fully compromised host: with both the database and the key, an attacker has the
credentials. That is the realistic threat model here, and worth stating plainly
rather than implying more.

Kobo sync tokens are **hashed, not encrypted**. That token is only ever checked,
never read back — the sync URL is shown once at registration — so storing a
SHA-256 is strictly better: it stays indexable for the per-request lookup, and
the stored form is useless even to someone holding the encryption key.

Passwords remain argon2 hashes, as before.

#### Where the key lives

```bash
docker compose run --rm trove trove keygen      # generate one
```

Put it in `TROVE_ENCRYPTION_KEYS` and the key never enters the data volume, so
database and key are separated. Leave it unset and Trove generates one on first
use at `<data_dir>/credentials.key`, mode 0600 — zero-config, still protects the
database on its own, but a backup of the whole data directory then contains both
halves. The startup log says which mode is active.

#### Rotating the key

The setting is an ordered list: the first key encrypts, every key can decrypt.
So rotation has no downtime and no flag day.

```bash
# 1. new key first, old key retained
TROVE_ENCRYPTION_KEYS=<new>,<old>        # restart

# 2. re-encrypt everything under <new>
docker compose exec trove trove rotate-credentials

# 3. retire the old key
TROVE_ENCRYPTION_KEYS=<new>              # restart
```

#### If the key is lost

Trove degrades rather than breaking. The server still boots, users still sign
in, libraries and the reader are unaffected, and Kobo devices keep syncing
(hashes need no key). The affected integration shows **"Credentials unreadable"**
in Settings with an explanation, provider-backed endpoints return 409 rather
than 500, and `trove rotate-credentials` names the rows it could not read. The
fix is to add the old key back, or reconnect the integration.

This is deliberate: raising on load would fail every query touching the table —
including the settings page the operator needs in order to fix it.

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
pytest          # 92 tests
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
- **Secrets are protected at the column level.** `EncryptedText` means a new
  credential is covered by declaring its column with that type, rather than by
  every call site remembering to encrypt. Secrets that only need *checking* are
  hashed instead, which is strictly stronger.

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
- The container entrypoint logged its startup banner to stdout, corrupting the
  output of one-shot commands like `docker run --rm trove trove keygen`.
- Losing the encryption key made the settings page 500 — the one page needed to
  recover from it.

## Disclaimer

- **No warranty.** This is a personal hobby project, provided **as is**, without warranty of any kind. You use it at your own risk. I'm not liable for lost data, broken setups, account problems or any other damage that comes from using it (see the license for the full terms). Keep backups.
- **Unofficial.** Trove is an independent project. It is not affiliated with, endorsed by or sponsored by Kobo or Rakuten, KOReader, Hardcover, MangaUpdates, Google, Open Library or the Internet Archive, Audible or Amazon, AniList, Apple, MangaDex, Mihon or Tachiyomi, Keiyoushi, Suwayomi, Library Genesis, Anna's Archive, Prowlarr, qBittorrent, SABnzbd, Lidarr, deemix, Deezer, Calibre, BookOrbit or Shelfmark. Phrases like "Shelfmark-style" only describe a kind of feature. Those names and any related logos and trademarks belong to their owners and are used here only to describe what the app works with.
- **Third-party services.** You are responsible for following the terms of service of anything you connect it to, and the laws where you live. Outside services can change or shut off their APIs at any time, which can break features without notice.
- **Downloads and copyright.** Trove doesn't host, upload or supply any books, comics, audiobooks or music, and none come with it. The download features are tools that connect to sources and services **you** choose and set up. Some of those sources may offer material that you don't have the right to download where you live. Only download content that you own, that's in the public domain, or that you're otherwise legally allowed to download. I don't condone piracy, and how you use these features is your responsibility.
- **Manga extensions.** Mihon/Tachiyomi extension repositories are third-party code. Trove runs them through the bundled Suwayomi engine only after you turn the feature on and add a repository. Only add repositories you trust.
- **AI-assisted code.** Much of this project was written with the help of AI coding tools (Anthropic's Claude) and then reviewed and tested by me. It can still contain bugs or security problems that a careful human author would have caught, so read the code before you trust it with anything important.
- **Security.** Please report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).
- **Third-party software.** Open-source components this project uses, and their licenses, are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

MIT. See [LICENSE](LICENSE).
