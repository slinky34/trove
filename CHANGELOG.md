# Changelog

All notable changes. Each version is published as a GitHub Release and as the
Docker image `ghcr.io/slinky34/trove:<version>` (and `:latest`).

## 0.9.1

- **Default port is now 11881** (was 8080, which clashes with qBittorrent, SABnzbd and
  many other containers). Compose and Portainer stacks publish `${TROVE_PORT:-11881}:8080`
  and `TROVE_EXTERNAL_URL` defaults to `http://localhost:11881`. Inside the container Trove
  still listens on 8080. If you set `TROVE_PORT` / `TROVE_EXTERNAL_URL` yourself, nothing
  changes; otherwise update KOReader, Kobo and OPDS clients to the new port.

## 0.9.0

More download sources, Shelfmark style.

- **Download source priority** (Settings → Sources & downloads): Anna's Archive fast
  downloads, Library Genesis, Prowlarr and AudiobookBay in one list. Move them up/down
  and switch each on/off. Order decides which result is picked automatically for a
  request and which source serves an ebook file first.
- **AudiobookBay** as an audiobook source: hostname (you choose the domain), max pages
  (1-10), exact-phrase search (retried without quotes), delay between requests, and a
  Test button. Releases go to qBittorrent and are filed into the audiobook library like
  Prowlarr torrents. If the site answers with a bot challenge, Trove says so and stops.
- **Detect language from release names**: tags like `[EN]` or `[BD FR]` in release
  names/paths are read when a source gives no language, and results tagged with a
  language you didn't list are dropped.

## 0.8.0

Take your library with you (inspired by Kavita+ scrobbling and Audiobookshelf's RSS feeds).

- **AniList sync**: connect your AniList account in Settings → Account (paste a token; the
  page walks you through getting one). Finishing a manga/manhwa chapter, or marking a series
  read, sets your AniList progress to the highest chapter you've finished (never lowering
  it) and marks it completed at the last chapter. Series are matched by AniList metadata,
  or by name (remembered).
- **Podcast-app feeds for audiobooks**: "Podcast app feed" on an audiobook copies a private
  RSS link for Overcast, Pocket Casts, AntennaPod, Apple Podcasts... Each file is an
  episode, in order. Links are per user and per book, need the download permission, and
  "Reset feed links" (Settings → Account) revokes them all. `TROVE_EXTERNAL_URL` must be an
  address your phone can reach.
- Series can carry an AniList id (set when AniList metadata is applied, or via the API).

### Fixed

- **Multi-file audiobooks**: tracks after the first were flagged "missing" on every rescan,
  so the web player could stop after track 1, and tracks added to an existing audiobook
  folder were never picked up. Rescanning now restores them (run a scan after upgrading).
  If you used 0.7.0's "Forget missing files", a rescan re-adds those tracks.

Upgrading runs migration `0011` automatically on start.

## 0.7.0

Keeping people in the loop and the library tidy (inspired by Jellyseerr/Shelfmark
notifications, Kavita reading lists and Grimmory's library tools).

- **Notifications** (Settings → Email, backups & tools): Discord webhooks, ntfy (ntfy.sh or
  self-hosted, with token) or any JSON webhook. Choose events: requests ready/failed, new
  manga chapters downloaded, new podcast episodes, Bookdrop imports. "Save & send test"
  checks the setup. Request notifications fire from every code path (downloads, Lidarr,
  library arrival, manual changes).
- **Library health**: lists missing files, books/audiobooks without a cover or metadata,
  empty series and requests stuck downloading; one click forgets missing files or removes
  empty series (nothing on disk is touched).
- **Reorder shelves** (reading lists): drag cards, or use the arrows in Reorder mode.

## 0.6.0

Family-friendly accounts and handy downloads (inspired by Kavita, Audiobookshelf and
Calibre-Web).

- **Content restrictions**: in Settings → Users → Access, hide everything tagged with chosen
  genres/tags (e.g. Adult, Mature, Horror) from a user. Applies to browsing, search,
  series, shelves, want-to-read, item/file/cover/page/audio links and OPDS. Admins are
  never restricted.
- Access checks now also cover OPDS feeds, covers and downloads (library limits and the
  download permission), manual shelves and want-to-read.
- **Download a series as one ZIP** from its page: every downloaded volume/chapter, streamed
  (no temp files, works for very large series). Needs the download permission.
- **Podcasts**: mark episodes played / not played.
- **Recent activity** on the Stats page: what you read or listened to, per day.

## 0.5.0

Sign-in and listening (inspired by Audiobookshelf, Kavita and Grimmory).

- **Single sign-on (OpenID Connect)**: "Sign in with Authentik/Authelia/Keycloak/..." on
  the login page. Authorization code flow with PKCE; accounts are created on first login
  (optional), admins can come from a provider group, and existing accounts can be linked
  in Settings → Account. Configure with the new `TROVE_OIDC_*` variables (see README).
- **Up next queue**: add audiobooks and podcast episodes to a queue; when one finishes the
  next starts. The queue survives a reload.
- **Audio bookmarks**: bookmark the current position from the player, jump back or delete.
  Bookmarks API for the web readers (`/items/{id}/bookmarks`).
- **Yearly reading goal** on the Stats page, with on-track / behind indicator.
- Settings can be deep-linked to a tab (`#/settings?tab=account`).

Upgrading runs migration `0010` automatically on start.

## 0.4.0

Accounts, stats and reading comfort (inspired by Kavita, Audiobookshelf, Grimmory
and Calibre-Web-Automated).

- **Per-user library access**: an admin can limit a user to some libraries (Settings → Users →
  Access). Hidden libraries disappear from browsing, search, shelves, authors, series and
  file/cover/page/audio links.
- **Permissions**: per user, allow or deny downloading files, uploading books and making
  requests. Users with upload permission get the Upload page.
- **Reading stats**: Trove now records time spent reading and listening. A new **Stats** page
  shows an activity heatmap, current and longest streak, time by media type, finished per
  month, and top genres and authors.
- **Sleep timer** in the audio player: 5–90 minutes or end of chapter.
- **Two-page spreads** in the comic/manga reader (cover and wide pages shown alone; right-to-left
  aware).
- **PDF reading in the browser**, with a saved page.
- **Duplicate finder** (Settings → Email, backups & tools): spots books/audiobooks with the same
  ISBN or title and author, and merges them into one entry with several formats. Files on disk
  are never deleted.
- **Podcasts**: OPML import and export, and "keep the newest N downloads" per podcast (older
  audio is deleted, episodes stay listed for streaming).

Upgrading runs migration `0009` automatically on start.

## 0.3.0

Shelves, ratings, authors and getting books in (inspired by Grimmory, BookOrbit,
Kavita and Calibre-Web-Automated).

- **Shelves**: make your own, add books from a book's page or in bulk. **Smart shelves** fill
  themselves from rules (type, library, your status, genres, formats, author, rating, year,
  recently added). Admins can share shelves with everyone.
- **Reading status**: Want to read / Reading / Finished / Abandoned, plus a **Want to read** page.
- **Ratings and reviews**: half-star ratings and a review on every book; see what others on the
  server thought.
- **Authors**: browse everyone in the library (authors, narrators, writers, artists), author pages
  with bio and photo from Open Library, rename or merge duplicates.
- **Library filters**: status, genre, format, rating, author. **Bulk select** to shelve or mark many.
- **Upload & Bookdrop**: drag-and-drop upload in the browser, or drop files in `/library/bookdrop`.
  Trove sorts them into the right library as `Author/Title`, optionally after review.
- **Send to device**: email books to Kindle/Kobo/any e-reader address (Settings → Email & backups).
- **Backups**: automatic database backups (configurable), back up now, download.
- Comic series stay one card on smart shelves too.
- CI runs the test suite against the source tree; the KOReader plugin ships with the package.

## 0.2.0

The media-hub release: Trove now covers books, audiobooks, podcasts and
comics/manga/manhwa, with requests and built-in downloading.

- Audiobooks: multi-file books play as one timeline, chapters, speed, resume, persistent player.
- Podcasts: search Apple's directory or add RSS, preview before subscribing, download latest/all, auto-download.
- Comics/manga/manhwa (Kavita-style): series pages with Volumes/Chapters/Specials, read tracking,
  paged LTR/RTL and webtoon reader, continuous reading, chapter rename/renumber.
- Requests for books, audiobooks, music (Lidarr/deemix) and manga, with approval flow.
- Built-in book downloads (Libgen, Anna's Archive member API, Prowlarr → qBittorrent/SABnzbd).
- Built-in manga: MangaDex, plus Mihon/Tachiyomi extension repositories (e.g. Keiyoushi) via an
  embedded engine; "library only" (read online) or download.
- Metadata: Google Books, Open Library, Audible, AniList, Hardcover, MangaUpdates; auto-fetch on
  scan, edit, find, refresh.
- KOReader: kosync server, OPDS catalog, Trove plugin (status + highlights).
- One `/library` folder with Quick setup; libraries managed from the web UI.
- New UI: dark/light themes, accent colours, icon sidebar, global search, dashboard shelves.
- Portainer stack and GitHub release workflow.
