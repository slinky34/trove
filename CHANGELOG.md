# Changelog

All notable changes. Each version is published as a GitHub Release and as the
Docker image `ghcr.io/slinky34/trove:<version>` (and `:latest`).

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
