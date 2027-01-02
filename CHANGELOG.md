# Changelog

All notable changes. Each version is published as a GitHub Release and as the
Docker image `ghcr.io/slinky34/trove:<version>` (and `:latest`).

## Unreleased

- **A new look for book tracking** (website and apps 1.15.0):
  - My books shows what you're reading on big cards in the colours of the cover, your goals as rings, Up next as a numbered list, and everything you finished as a wall of covers, year by year.
  - A book's page shows your rating large with gold stars, and your review and notes as text you press to change. Moods have their own colour and face, and the times you read it and your journal are timelines.
- On the website, Stats is now a tab in My books instead of a page of its own. Old links still work.
- **The line under a book's page works like a Kindle's** (website and apps 1.15.0). Press the words to change what they say: your page in the chapter, pages or time left in the chapter, pages, time or percentage left in the book, your page in the book, or nothing. The time follows how fast you read. Reading a page at a time, the line stays when the bars are hidden.
- Fixed: on iPhone and iPad, a page would not scroll when your finger started on the stars.

## 0.46.0

- **Book tracking** (website and apps 1.14.0). Trove now keeps your whole reading life, not only the books it has files for:
  - **My books** is a new page with what you're reading, what's up next, what you want to read, and everything you finished or stopped. Add any book to it, also one on paper, from the library or on another reader.
  - Every time you read a book is kept with its own dates, so a reread counts in its own year.
  - Rate in quarter stars. Write a review others on your server can read, and private notes only you see. Say what the mood and pace were, what drives the story, and what readers should be warned about.
  - Keep a journal for each book, with the page you were on.
  - Put books in Up next, in the order you want to read them.
  - Set a goal for books, pages or hours each year. On the website, Stats shows charts of your months, moods, pace, ratings and genres.
  - On the website, bring in your history from a Goodreads, StoryGraph or Hardcover export (you see what will happen before anything is saved), and download your own log as a CSV file whenever you like.
  - What you had already rated, reviewed, started and finished in Trove is there from the start.
- Fixed: on the website, the day you started or finished a book could show one day off.
- Apple TV 1.13.1: only what it can open is shown. Ebook and PDF libraries are gone from the menu, and their titles from Home, search and series.
- Apple TV 1.13.2: comics open one page at a time instead of two side by side. A long webtoon strip fills half the screen's width, and each press moves down it before the next page. Two pages is still there: press Select while reading.

## 0.45.1

- On the website, a podcast library opens on its shows, one tile each, instead of every episode. A show opens its own page with all its episodes, newest first. Episodes is still in the menu at the top.
- Apps 1.13.0: Home leaves out the libraries you turned off for your home screen. Needs server 0.45.0.

## 0.45.0

- Choose which libraries show on the home screen. Everyone picks for themselves under Home → Customize, and an admin sets what people start with under Settings → Libraries → On home screen. A library you turn off stays in the sidebar, in search and everywhere else.
- On the website, each library's page opens the way you left it: series or chapters, sort order, covers or table. It's kept with your account, so it's the same in every browser. New sort: Recently updated.
- Kobo plugin 3.36.1: its Home follows the same choice.

## 0.44.3

- Security: a stranger typing wrong passwords for your username could lock you out for 15 minutes, and behind a tunnel or reverse proxy could lock out everyone. Wrong tries now count against the visitor who makes them. This covers the website, the apps, OPDS and KOReader sync.
- Security: through Cloudflare, plain http is now sent to https.
- The interactive API pages (`/docs`, `/redoc`, `/openapi.json`) are off unless you set `TROVE_API_DOCS=true`.

## 0.44.2

- In a series of books or audiobooks, each one is listed by its title with its number under it, instead of the other way round (website, and apps 1.12.2). Comics still go by chapter number.

## 0.44.1

- Fixed: on the website, closing a comic, book or PDF left the reader behind in Back, so Back on the series page opened the chapter again, over and over. Back now goes to the page you were on before the series. Going from chapter to chapter no longer adds a step for each one either.
- Fixed (iPhone, iPad and Mac app 1.12.1): leaving the Podcasts page while it was refreshing left "That didn't load" under the podcasts when you came back. The same could happen on a shelf's page. Both can now be pulled down to refresh.

## 0.44.0

- **More reading statuses** for books and audiobooks (website, and apps 1.12.0): Unread, Want to read, Currently reading, Rereading, On hold, Finished, Skimmed and Abandoned. A book's page shows your status and lets you change it, with the day you started and the day you finished. Libraries and smart shelves can be filtered by each one.
- Fixed: an ebook read to its last page stayed at "Reading" instead of becoming Finished.
- Opening a finished book from an earlier page makes it Rereading, and it still counts as finished on the day you finished it. Rereading, when you pick it yourself, starts the book from the beginning.
- A status you pick on a book's page now goes to Hardcover, StoryGraph and your other trackers right away. Before, only reading itself did that. On hold is Paused on Hardcover, and stays "currently reading" on StoryGraph.
- Fixed: in the comic reader's vertical mode, short pages had black bars above and below them, which cut speech bubbles in half.
- Fixed: in vertical mode, going on to a chapter with exactly as many pages as the last one stopped the page number and your place from being kept.
- Fixed: on the website, a menu opened at the bottom of a book's header was cut off.

## 0.43.0

- **Pages in the book reader** (website, and apps 1.11.0): under Text and theme you can now choose Pages instead of Scroll. Tap the sides or swipe to turn a page, and tap the middle for the bars; arrow keys, space and Page Up/Down work too. A wide screen shows two pages side by side. The bottom bar says which page of the chapter you're on. Switching, or changing the text size, keeps your place.
- **Literata**, the book font Google made for Play Books, is built into the reader, on the website and in the apps, under Text and theme. In the apps it works offline too.
- Fixed: when scrolling, a book reopened some paragraphs before or after where you stopped, further off the larger the text. It now opens on the same line.
- Fixed: scrolling through a book could show a blank page between chapters. Chapters now load ahead of you.
- Fixed: on iPhone and iPad, flicking up past the start of a chapter jumped to the start of the one before it.
- Fixed: turning the device, or changing the text size or font, while scrolling a book lost your place.
- Fixed: a book whose file had been replaced could open on a blank page.

## 0.42.2

- **Tags you can tap** (apps 1.10.0): on a book's page in the iPhone, iPad and Mac apps each tag opens everything that has it, across your libraries, like on the website. A series' genres do the same. The Android app shows tags now too, and they work the same way.
- **Tags with a comma in them**, like "Fiction, romance", showed nothing or the wrong books when they were picked, on the website too.
- **Android app 1.9.1**: on Android 17 the app asks to reach devices on your network, which a server at home needs. Without that, Android quietly blocks it and the server looks like it's down. If it isn't allowed, the app now says so and opens the right settings page.

## 0.42.1

- **Cancel a download**: books, audiobooks and manga that are being fetched have a Cancel button, in Requests and in the Activity list. It stops the download halfway and takes it out of qBittorrent or SABnzbd, with what was downloaded so far. Before, deleting a request only took it off the list and the book still arrived. If it had already finished, Trove says so.
- **Delete a book, audiobook or comic** from its own page, with its files, in any library. For admins; in your own libraries you could already.
- **Where a file is** on the server shows under Files on its page, for admins and in your own libraries.

## 0.42.0

- **Music has left Trove**, to become an app of its own: the music library and player, downloads for listening offline, playlists from Plex, Spotify, Apple Music and Deezer, Last.fm, and music requests with Lidarr and deemix. Trove is books, audiobooks, podcasts and comics again. Your music files aren't touched. Playlists, favourites, plays and earlier music requests stay in Trove's database, out of sight, so nothing is lost and going back to 0.41.0 brings them back (the server's Spotify and Last.fm keys may need entering again).
- The remote for Trove on a TV stays, for audiobooks, podcasts and comics.
- Apps 1.9.0: music is gone from the iPhone, iPad, Mac, Apple TV and Android apps, CarPlay and Android Auto too. Songs downloaded to a device are cleared from it the first time the new app opens; downloaded books, comics and podcasts stay. Downloads are back as a tab of their own in the car.
- **Project Gutenberg**: ebook search also finds its free books, which are out of copyright in the USA. There's nothing to set up, and it can be switched off under Settings → Sources → Download sources. A request without a picked file only takes one when the title and author match.

## 0.41.0

- **Sign in on Apple TV with a code**: the TV shows a code and a picture to scan. Approve it on a computer at `/tv` on your server, or in the iPhone, iPad, Mac or Android app under Settings → Sign in a TV. Nothing but the server's address is typed with the remote, and a password still works.
- **Your phone, tablet or Mac as the TV's remote**: with Trove open on the TV and signed in to the same account, a TV button shows in the player. Pick the TV and what's playing carries on there, and whatever you play next goes there too. Play, pause, skip, seek, speed and pages of a comic work from the device in your hand, and comics have "Read on" your TV (hold a chapter to find it). Everything goes through your own server.
- **Fix music details and covers**, like books and comics: an album has Find metadata, which looks it up on Deezer, Apple Music and MusicBrainz, and Edit, for its title, artist, year, genre and cover. Song names and numbers can be fixed from the match or one by one. Artists have pictures now, and two spellings of one artist can be put together. A music library in Settings has "Fill in missing metadata" for covers, years, genres and pictures. What you choose is kept through scans, "Go back to what the files say" undoes it, and the music files are never changed.
- **AirPlay** is on the Mac too, and in the small player at the bottom on iPhone, iPad and Mac.
- iPad: the player's controls no longer run off the edge of its window when the iPad is upright.
- **Music in CarPlay** (iPhone app 1.8.0): playlists, favourites, artists, albums and what was added lately, with shuffle, repeat, favourite and the queue. With a music library the downloads move into Continue, because a car takes four tabs.
- **Podcasts without a connection** (apps 1.8.0): download an episode from its row, or the newest five, everything unplayed or the ones you pick from the button at the top of the show. Downloads groups them by show, and what's saved plays with no connection.
- **Music without a connection** (apps 1.8.0): download albums, playlists, favourites or single songs on Android, iPhone, iPad and Mac. A downloaded playlist or your favourites stay up to date by themselves, a song that's in several is stored once, and Music shows what's on the device when the server can't be reached.
- **The Bookshelf home page in the apps**: what you're reading at the top, then tabs for Reading, Recently added, Series and Want to read. The button at the top of Home, or Settings, switches between it and Dashboard, and the website uses the same choice.
- **Search finds music** too: the box at the top of the website and Search in the apps show artists, albums and songs beside everything else.
- **Artists who made something together** ("Coco Jones; COLORS", "Coco Jones & Leon Thomas") go under the first of them, if they're an artist in your library themselves. The song still says who is on it. It happens on the next scan, and leaves alone what you've edited.
- A link to a music library opens Music, and one to a library that's gone says so. Both showed an empty "Library" page.
- **Integrations** in Settings holds your own accounts: Plex, Spotify and Last.fm next to Hardcover, AniList and the other trackers. Once Plex or Spotify is connected, its playlists show under Bring in playlists. Everyone sees only their own; the server's metadata sources are for admins, under Metadata sources.
- **Mark available**: a request for something that's in the library already can be marked available instead of approved, so nothing is downloaded. Trove points out the ones it seems to have. On the website and in the apps.
- **Sign-up links show who used them**, and when, in Settings under Users.
- **Personal libraries** can be turned on or off for each person right in the list of users. When it's off, My libraries leaves the menus of the website and the apps. What someone already has stays readable.
- **Downloads ask first**: pick a folder that isn't a library under Settings → Sources → Where downloads go, and Trove asks whether to make it a library, scanned and watched, or only save there.
- **Audiobook downloads** are filed as Author, then Book, then the files, also when the search result named no author: the audio files say who wrote it. A book on several discs keeps every file, when they were numbered from 1 on each.
- **qBittorrent** can be connected with an API key (qBittorrent 5.2 or newer) instead of a username and password.
- Search results no longer show web code in place of a title, which also ended up in the names of saved files.
- **Report a problem**, in the menu under your name and in the apps' Settings, puts together the versions and the kind of device for you to send. Your name, your server's address and your library aren't in it.
- The apps say when your server is too old for something, and Settings shows its version.
- Android: the keyboard no longer covers what you're typing when signing in.
- iPhone, iPad and Mac: a podcast or audiobook without a cover no longer shows the last song's.
- Android: the music player fits the screen of a Galaxy Z Flip and other short, wide screens.

## 0.40.3

- Trove no longer stops answering with big libraries. Watching the library folders for new files went through every folder in a way that held up everything else, and did it again every 5 minutes. With a lot of folders or a slow drive no page loaded, nothing could be saved and the container showed as unhealthy. It now happens in a process of its own, and only starts over when a library is added or removed.
- Scanning checks files and stores covers without holding up pages.
- If the server ever stops answering for 20 seconds, its log says what it was doing.

## 0.40.2

- Settings → Account & metadata opens again. It turned the whole page blank, since 0.36.4.
- Fewer "database is locked" errors: looking up details online, downloading podcast episodes and reading album covers no longer stop everything else from saving. The log now names anything that holds the database for more than five seconds.
- If part of a page breaks, it now says so where it was, and the menus and the rest keep working.
- **Music on iPhone, iPad, Mac and Apple TV** (apps 1.7.0): its own tab, with artists, albums, favourites, playlists, search, shuffle, repeat, and a queue that's still there after a restart. Songs heard without a connection are counted once it's back. On a phone with a music library, Requests moves into Library to make room. Playlists are changed on the iPhone, iPad and Mac; the Apple TV plays them. CarPlay has no music yet.
- iPad and Mac: the player bar stays on every page. It went missing on pages opened from another page.

## 0.40.1

- **Music on Android** (app 1.7.0): its own tab, gapless playing, a queue that's still there after a restart, and Android Auto with playlists, albums, artists and voice search. Songs heard without a connection are counted once it's back. The iPhone, iPad, Mac and Apple TV apps don't have music yet.
- Comics: touching the screen to stop a scroll no longer counts as a tap, which jumped most of a screen ahead. A tap that does move the page no longer starts with a small jerk backwards. On the website and in the apps.
- Android: the clock and navigation bars no longer stay over a comic or book after you swipe down from the top.

## 0.40.0

- **Music.** Add a library of the type Music and Trove reads the songs' tags into artists, albums and songs. Play them on the website with a queue, shuffle, repeat, favourites, search and playlists you can share. The next song is loaded early, so one runs into the next with a gap of about two hundredths of a second at most. Files a browser can't play (ALAC, WMA) are converted on the way.
- **Playlists from elsewhere.** Bring them in from Plex, Spotify, Apple Music and Deezer, and keep them up to date every day. Songs you don't have yet keep their place and join in when their files are added.
- **Last.fm.** One API key in Settings serves the whole server. Each person connects their own account, and what they play goes to their profile.
- Music isn't in the phone, tablet and TV apps yet.
- A reading streak no longer shows 0 in the evening when the server's time zone is behind UTC.

## 0.39.1

- Podcasts go by release date, not by name. Episodes are listed newest first, on a show's page and in the library, and the show with the newest episode comes first. The other orders are still in the sort menu.
- Trove reads the release date of podcast files you add yourself, from the file's tags or a date in its name. Episodes already in your library get theirs on the next scan. One with no date goes by when it was added.

## 0.39.0

- **My libraries** takes whole folders as well as files: choose one or drop it on the page, with any folders inside it. Files the library doesn't hold are left out. In a comic library each folder of chapters becomes a series, and in an audiobook library each folder of tracks becomes one audiobook, with "CD 1" and "CD 2" folders kept together and in order.
- Sending a file that's already there, name and contents alike, no longer makes a second copy, so a folder can be sent again to add what's new.

## 0.38.0

- **My libraries**: everyone can make libraries of their own, one each for books, comics or audiobooks, and upload files into them from the browser or the apps. A library is private until its owner turns on **Share with everyone**. What's in a private one stays out of everybody else's search, home page, stats, OPDS, Kobo and KOReader, the admin's included. Admins see its name, owner and size, and can delete it.
- **Sign-up links**: Users → Invite with a link makes a link that lets one person create their own account. You set how long it works (an hour to a year) and what the account may see and do. It works with registration closed, and can be withdrawn.
- Someone you add with a password, or whose password you reset, has to choose their own when they next sign in. Until then nothing else works, in the browser, the apps or OPDS. API keys and Kobo or KOReader syncs they already had keep working.
- **Google Drive** for those libraries: connect a Drive (read-only), pick a folder, and Trove copies the files in it and keeps watching for new ones. It needs a Google client that the admin makes once; the steps are in the README and in Settings → Libraries.
- In a library of your own you can edit and delete anything without the "Edit metadata" permission.
- New permission "Have private libraries of their own" (on by default) under Users → Access, and a storage limit per person under Settings → Libraries.
- Personal files are kept in `personal-libraries/` inside `/library`, or in the data folder if `/library` can't be written to. `TROVE_USER_LIBRARIES_PATH` moves them.
- Fixed the comic reader's top bar running off narrow screens, which left its last buttons out of reach. It takes a second row now.
- Fixed two-page comics losing the outer edge of each page on squarer screens. Both pages fit side by side now.
- Fixed "last sync" and "scanned" times in Settings being shown in UTC on SQLite servers.
- Fixed single-file audiobooks dropped into the Bookdrop being saved without their file extension.

## 0.37.0

- Single sign-on for the Trove apps: an app opens the sign-in page in a browser sheet and gets a one-time code back that only that app can use. Nothing to change with your provider; the redirect address stays the same.
- The source of the Trove apps for iPhone, iPad, Mac, Apple TV, Android, Windows and Linux is now in `apps/`. The server and its Docker image don't include them.

## 0.36.4

- Trackers: a **Sync now** button beside each connected tracker re-sends your 10 most recently read titles and clears an old error once nothing fails. The Sync checkbox only turns syncing on or off.

## 0.36.3

- New `TROVE_CORS_ORIGINS` setting: list other web apps (for example a reading hub running in a browser tab) that may call Trove's API directly. Exact origins only; `*` is refused, and listed apps still need an API key.

## 0.36.2

- Fixed Hardcover and StoryGraph syncing failing with "MissingGreenlet ... item_credits". The author lookup no longer lazy-loads an item's credits inside the async sync.

## 0.36.0

- Single sign-on can now be set up from the web: Settings → Users → Single sign-on. Presets
  for Authentik, Authelia, Pocket ID and Latchkey fill in the button name, scopes and admin
  group; the redirect address is shown with a copy button; Test checks the issuer from the
  server before you save. Proxy sign-in (Remote-User headers) has its own section there.
- Saved values win over `TROVE_OIDC_*` / `TROVE_AUTH_PROXY_*` environment variables; keys
  never saved keep the environment's value. Changes apply without a restart.
- Admins can always still sign in with their password, so a wrong setting can't lock you out.
## 0.35.90

- **Tag chips on a book page work:** tapping a genre/tag (Romance, Christmas, …) opens Browse all filtered to that tag, with the filter shown so it can be changed or cleared.

## 0.35.89

- **KOReader plugin 3.36.0:** comic reading settings (zoom, scroll, pinch) are KOReader's own again, and the bottom menu no longer crashes after a zoom (koptoptions.lua:172).

## 0.35.88

- **Ebook reader on iPad:**
  - Highlighting: the reader now watches the text selection itself, so selecting with a long press and the handles brings up the highlight bar (iPad Safari often skipped epub.js's own event).
  - Full screen works in the home-screen app: Safari has no full screen there, so the button hides the reader's bars and lets the page fill the screen; tap the button again or the page to get them back.
  - The top bar is no longer smeared: the night light is a plain tint now (Safari on iPad drew everything under the old blend layer blurry).
  - No white strip under the reader: the space behind it takes the page colour.

## 0.35.87

- **KOReader plugin 3.35.2:** comic chapters in Trove's download folder get Trove's reading mode (fit to width, continuous scroll for webtoons) even when the plugin lost its record of them, for example after an e-reader reset. Fixes webtoon panels shifted sideways.

## 0.35.86

- **KOReader plugin 3.35.1:** Home → Libraries → a library opens from saved data right away instead of waiting on the server each time; fresh data is fetched in the background.

## 0.35.85

- **Webtoon panels line up on the Kobo:** the screen-sized copies of comic chapters now give every page exactly the screen width (narrower pages are widened too). Strips that mix page widths showed a panel split across two pages shifted sideways in continuous scroll. Chapters download as the new copies from now on; "Redownload my comics in colour" redoes the ones already on the Kobo.

## 0.35.84

- **KOReader plugin 3.35.0:** at start, damaged downloads (cut short when the Kobo was forced off, "No reader engine for this file") are removed and come back with the next check.

## 0.35.83

- **KOReader plugin 3.34.4:** lighter on the Kobo's memory: one background job at a time, none started when memory is low, and comic pinch zoom limited to twice the fitted size.

## 0.35.82

- **KOReader plugin 3.34.3:** fixes a crash when opening the bottom menu's zoom tab after pinch-zooming a comic.

## 0.35.81

- **KOReader plugin 3.34.2:** the reconnect progress sync no longer runs in the middle of a book; it waits until the book is closed.

## 0.35.80

- **Cleaner author names** on library cards and book pages: each author once, and audiobook credits like "Vitruvian Sound NYC - producer" left out (as in the player since 0.35.73).

## 0.35.79

- **Ebook and audiobook pair up more often:** a book's page links to its other form (ebook ↔ audiobook) even when the titles differ by "(Unabridged)", ": A Novel", "(Book 1)", a leading "The" or punctuation. Before, the titles had to match exactly.

## 0.35.78

- **KOReader plugin 3.34.1:** checking for new chapters no longer re-downloads chapters you've already read (and that were removed from the Kobo after reading), which showed up as "25 chapters downloaded" with nothing new.

## 0.35.77

- **KOReader plugin 3.34.0: faster "Check for new chapters".** The Kobo now asks Trove about every series it keeps up to date in one small request (new `POST /api/v1/koreader/followed`, only the fields the plugin uses and no read chapters unless the whole series is kept), and the downloads run in the background instead of holding the screen.

## 0.35.76

- **Chapters button on the audiobook page**, next to Play and the download button: a list of the book's chapters; tap one to start playing there. For books scanned before 0.35.73 it reads the chapters from the file the first time you open it.

## 0.35.75

- **KOReader plugin 3.33.2:** pinch to zoom out and spread to zoom in on manhwa, manga and comics.

## 0.35.74

- **KOReader plugin 3.33.1:** when the Kobo gets Wi-Fi back, everything done offline syncs by itself in one go (reading status, ratings, and your place in every downloaded book). No more syncing book by book.

## 0.35.73

- **Audiobook chapters:** many M4Bs (Audible-style) keep their chapters in a chapter track Trove couldn't read, so the player showed none. Trove now reads those too: at the next scan, and for books already in your library the first time you play them. The player has a **Chapters** button at all times; for a file with no chapters it says so and points to "Find chapters from Audible" on the book's page.
- **Player bar spacing:** the title and author stay in their own column (cut with … instead of running under the progress bar), each author once, and credits like "- producer" are left out.
- **Smaller buttons** on book, audiobook and series pages, so they fit on one row.

## 0.35.72

Easier to get around, on the web and on the Kobo.

- **"Now reading" bar:** a small bar at the bottom of every page (except Home) with the book you're in the middle of and a Resume button. Close it with × and it stays away until your next visit. It steps aside while audio plays.
- **Made-up covers:** books without a cover get one with the title in serif on a colour picked from the title (the same look as the Kobo), instead of a blank grey card.
- **Send to Kobo:** from a book's page, or for many at once with Select on a library page. The Kobo downloads them at its next sync (plugin 3.33.0).
- **Settings, simpler:** the tabs are grouped (You, Library, Admin) and a search box finds a setting by name ("cookie", "font", "backup") and opens its panel.
- **Manhwa and manga series page:** a bar that stays at the top while you scroll the chapters, with "Next: Ch. N", a "First unread" jump, and a progress bar while chapters download.
- **KOReader plugin 3.33.0:** faster cover browsing, sync status and a storage line on Home, a big "Read Ch. N" button on series, and the same hold menu on every cover. See the plugin's changes.

## 0.35.71

- Web: the top bar's text and icons are sharp again on iPad. The frosted glass now sits on its own layer behind the bar; Safari was blurring the bar's contents along with what scrolls under it.

## 0.35.70

- KOReader plugin 3.32.0: manga/comic libraries can be sorted by **Recently updated**, so a series with a new chapter moves to the top. API: `/items?sort=updated` orders a comic series by its newest chapter.

## 0.35.69

- Home → Customize → Home style: pick **Dashboard** (shelves and cards you arrange) or **Bookshelf** (the book you're reading up top, then Reading / Recently added / Series / Want to read tabs of covers, like the Kobo start page). Remembered per account.
- The dashboard's shelves are back to one sideways-scrolling row (Customize still sets 1, 2 or 3 rows per shelf).

## 0.35.68

- EPUB reader: highlights made on the Kobo (KOReader or Kobo) now show on the page, found by their text, and tapping one in Notes jumps to it. Before, they only appeared in the list and couldn't be tapped.
- EPUB reader: nine more built-in fonts (Iowan, Georgia, Palatino, Baskerville, Charter, Athelas, Avenir, Optima, Helvetica), on top of Publisher, Serif, Sans, Readable and any fonts an admin adds.

## 0.35.67

- KOReader plugin 3.31.1: plugin updates only download the files that changed, and retry a file a few times when the Kobo's Wi-Fi drops, instead of failing with "HTTP wantread".

## 0.35.66

- KOReader plugin 3.31.0: after you uninstall SimpleUI (or another start-page plugin), Trove Home opens on start again. The removed plugin's leftover start setting is put back to the file browser.

## 0.35.65

- KOReader plugin 3.30.1: finding the next chapter online at the end of a manhwa chapter now runs in the background, so the Kobo no longer locks up while it asks the server. Online-only chapters say so on their page instead of "Can't open this format".

## 0.35.64

- KOReader plugin 3.30.0: the chosen interface font now shows on Trove's Home screens (Bookshelf and dashboard), right away.

## 0.35.63

- KOReader plugin 3.29.0: remove downloaded manhwa (or any book) from the Kobo by long-pressing it or its folder on the Bookshelf, or from the series page.

## 0.35.62

- KOReader plugin 3.28.0: Kobo Home dashboard sections show two rows of covers (Settings → Home → Rows per section: 1, 2 or 3).

## 0.35.61

- KOReader plugin 3.27.0: the end of a downloaded chapter marks it finished and goes straight to the next downloaded chapter, offline too.
- Home shelves wrap onto two rows (with Show more) instead of one long sideways row. The 1 / 2 / 3 rows choice in Customize still works per shelf.

## 0.35.60

- Everything that folds now starts folded: sidebar Libraries, Shelves and Activity sections, Library health groups, and an audiobook's chapter list. Your open/closed choice is still remembered.

## 0.35.59

- KOReader plugin 3.26.0: cleans up leftovers that could keep the plugin failing after an update, and adds Repair the plugin.
- The plugin zip includes a `.files` list of what that version ships, so the plugin can remove files an older version left behind.

## 0.35.58

- KOReader plugin 3.25.0: cover grids no longer wait on the network, and memory is handed back as you browse (ideas taken from how the BookOrbit and Bookshelf plugins stay smooth).

## 0.35.57

- Cover endpoints (`/items/{id}/cover`, `/series/{id}/cover`) take `?w=` for a smaller copy, made once and kept in the cache. The KOReader plugin uses it.
- KOReader plugin 3.24.0: fixes the "cannot allocate memory" crash (bomb screen) while browsing Trove's cover grids on a Kobo.

## 0.35.56

- KOReader plugin 3.23.2: lighter on memory and never freezes the screen for background work (see the plugin's changes).

## 0.35.55

- Comic reader: moving to another chapter no longer briefly asks for the old chapter's pages under the new chapter's id (wasted requests, and 404s when the new chapter is shorter).
- The waiting screen says which step it's on ("Opening the chapter" or "Getting the pages") with a timer.
- The server logs any API call that takes over 3 seconds ("slow request: GET /api/v1/items/… took 12.3s") in the container log, to track down slowness on a particular setup.

## 0.35.54

- KOReader plugin 3.23.1: Trove only steps aside when SimpleUI's "Start with Home Screen" is actually switched on, not just because SimpleUI is installed.

## 0.35.53

- Comic reader: the next chapter gets ready while you read the current one (Trove fetches its page list and the first pages ahead of time), so moving on no longer sits on a blank "Loading…" screen.
- While a chapter's pages are on their way, the reader shows the chapter name, a spinner and how long it's been, and after a few seconds offers Back and Try again. A source that hasn't answered within 40 seconds gets a clear message instead of an endless wait; it keeps fetching in the background, so Try again is quick.
- Several requests for the same online chapter now share one fetch from the source.

## 0.35.52

- Series page buttons tidied: every button has an icon and the same size, and Upload chapters, Find metadata, Edit details and Edit chapters/order now sit in one "More" menu next to Mark all read and Download ZIP.

## 0.35.51

- Series page: the Continue button's text no longer spills out of the button. Side stories and extras show by their short name ("Continue bonus.1"), and anything still too long is cut off with "…".
- Continue now points to the next unread main-story chapter, and only offers side stories and extras once the main story is read.

## 0.35.50

- Settings → Account & metadata no longer crashes the web app. The Tracking section broke a React rule (some of its state was set up only after it had loaded), which took the whole page down as soon as the tracker list arrived.

## 0.35.49

- KOReader plugin 3.23.0: plays nicely with SimpleUI and other start-page plugins, and stops the freezes they made worse (see the plugin's changes).

## 0.35.48

- KOReader plugin 3.22.1: Select → Download runs in the background (one book at a time) instead of freezing the Kobo until the whole selection is done.

## 0.35.47

- KOReader plugin 3.22.0: downloaded books are marked in Trove's cover grids (outline, star or badge, in the Bookshelf colour; Settings → Downloads → Mark books on this Kobo).

## 0.35.46

- KOReader plugin 3.21.1: the dashboard is the page after the Bookshelf start page (swipe or › to go to it, ‹ to come back).

## 0.35.45

- KOReader plugin 3.21.0: the Bookshelf start page is redesigned: a coloured "Now reading" panel, serif type, pill tabs, stacked folder cards, made-up covers for books without one, and a choice of accent colour (Settings → Home → Bookshelf colour).

## 0.35.44

- KOReader plugin 3.20.0: Select in the library, search, shelf and series grids to download many books (or whole series) at once; a single download no longer opens the book unless you turn that on; a timed-out connection is retried instead of showing "Search failed: wantread".
- Web: tapping a search result in the top search box opens it on iPad and iPhone Safari (the list closed before the tap landed).
- Downloading a long manhwa series to a Kobo no longer brings the web app down: e-ink copies of chapters are made one at a time, a chapter asked for twice is only converted once, and big JPEG pages are decoded at the size they're shrunk to.
- Series: chapters titled "bounus" or "bouns" (as some sources spell bonus) go under Side stories & extras instead of the main chapter list.
- Official order from Lezhin: the episode list is found in more page layouts, and when Lezhin leaves it out (usually an expired or not age-verified sign-in) Trove says that instead of "use the series page link".

## 0.35.43

- KOReader plugin 3.19.1: a finished chapter that the plugin deletes (moving on to the next chapter, "Clean up read chapters", or making room when storage is full) is marked as read in Trove first. Offline, it's saved on the Kobo and sent as soon as Wi-Fi is back, so chapters never have to be synced one by one.
- KOReader sync: `PUT /kosync/trove/status` also accepts the Trove `item_id`, for a file that's already gone.

## 0.35.42

- Web EPUB reader: the whole book is one continuous scroll. The next chapter loads below the one you're reading, so there's no tapping arrows between chapters.
- Web EPUB reader: full screen button (where the browser allows it), and tapping the page hides or shows the top and bottom bars.
- Web EPUB reader: night light (warm filter with warmth and dim sliders) from the moon button or Text and theme.
- Web EPUB reader: bookmarks (bookmark button at the top) and notes on a page without selecting text. The Notes panel lists bookmarks, page notes and highlights.

## 0.35.41

- KOReader plugin 3.19.0: **Bookshelf start page.** Trove's Home now opens as a bookshelf: your current book on top (cover, title, author, series, progress and time left), tabs for Home, Recent, Series and Favorites, and folder and book cards with covers underneath. It reads only what's on the Kobo, so it's quick and works offline. The ▦ button opens the full Trove dashboard; Settings → Home → Starting layout switches back to Tiles or Shelves.
- KOReader plugin 3.19.0: **Fonts.** Settings → Fonts sets KOReader's interface font (menus, file browser and Trove) and the default reading font, and "Get fonts from Trove" copies the fonts an admin added on the web to the Kobo.
- KOReader plugin 3.19.0: rounded corners are back on tiles and cards.
- Web reader: opening a book no longer saves anything until you turn a page, so just opening it can't reset your progress to 0% or mark a finished book as reading again.

## 0.35.40

- KOReader plugin 3.18.1: the ☰ menu shows "Back to book" only when Trove was opened from inside a book (it just closes Trove). Opened from Home, that tile is "Continue reading" with your last book.

## 0.35.39

- KOReader plugin 3.18.0: series downloads on book libraries talk about books. The book sheet says "Download all books in <series>", and the result says how many books came down, or that this is the only book of the series in your library, instead of "every chapter is already on this device".

## 0.35.38

- Reader fonts: admins add font files (TTF, OTF, WOFF, WOFF2) in Settings → Email, backups & tools → Reader fonts. Each family shows up for everyone in the EPUB reader's Text and theme panel. Family, weight and style are read from the file name and can be changed. Files are kept in the data volume under `fonts/`.

## 0.35.37

- KOReader plugin 3.17.0: the Home sync button now syncs reading progress both ways for every Trove book on the Kobo, plus new chapters. Whichever side you read last wins: Kobo progress goes to Trove, and books you moved ahead or marked finished on the web are updated on the Kobo. New `/kosync/trove/sync` endpoint.

## 0.35.36

- KOReader plugin 3.16.0: a book you started in the web reader opens on the Kobo at the same spot the first time you open it there.

## 0.35.35

- KOReader plugin 3.15.0: Recently added on Home shows the last week's additions and fills the page with more rows of covers.

## 0.35.34

- Settings now have Save buttons where changes used to save silently: KOReader plugin settings (folder layout, file names, each library's folder), Backups (schedule, how many to keep, copy-to folder), Tracking (Sync and Libraries per tracker) and library names. Each one shows "Unsaved changes" until you save.
- A "Saved" note pops up at the bottom of Settings whenever a change is saved, including the switches that still apply right away (Enabled, Auto metadata, user permissions).

## 0.35.33

- KOReader plugin 3.14.0: books in a series download to `Series/<series title>/`, and books not in a series to `Standalone/`.
- Accounts that still had the old "flat" folder setting saved (saving any KOReader setting used to save every default along with it) now use the series layout. From now on, Trove stores only the KOReader settings you actually pick.

## 0.35.32

- KOReader plugin 3.13.0: downloads no longer go in a `Trove/` folder. They go straight into the device storage (/mnt/onboard on a Kobo), and the old Trove folder's contents move up there once.
- Settings → KOReader shows paths from /mnt/onboard, and the folder choices are now "Series (Standalone if none)", "Author" and "No folders".

## 0.35.31

- The "Sync to Hardcover" tick on a book or series page now follows Settings → Tracking → Libraries. When the book's library is turned off for every connected tracker, the page says "Not synced to Hardcover: this library is turned off" instead of showing a tick. (Syncing itself already skipped those libraries.)
- Readwise highlights now skip libraries left out in its Libraries setting, and books or series kept out of tracking.
- Settings: every section now starts collapsed, showing just its title and a short summary (libraries, users, "3 of 170 linked", extensions installed). Tap a title to open it; each section remembers being open or closed in that browser.

## 0.35.30

- Web Settings → KOReader → Where each library saves: each library shows where
  its downloads will land, and the help says that a library folder keeps the
  usual layout inside it (Trove/<folder>/<series>/… or Trove/<folder>/Standalone/…).

## 0.35.29

- KOReader plugin 3.12.1: a folder button at the top of Trove Home goes back to
  KOReader's file browser; the Trove menu's "On device" is now "File browser".

## 0.35.28

- KOReader downloads are sorted by default: books go to Trove/<Series>/, or
  Trove/Standalone/ when they aren't in a series; comics stay in
  Trove/Manhwa/<Series>/. Plugin 3.12.0. The other folder choices are still in
  Settings → KOReader → File naming.

## 0.35.27

- KOReader plugin 3.11.1: a library folder set in Trove is created on the
  e-reader before the first download into it (downloads failed with "No such
  file or directory").

## 0.35.26

- KOReader plugin 3.11.0: Trove's own look. Square corners, hairline frames,
  serif titles, small-caps section headings and a ribbon-bookmark Resume bar on
  Home, book pages, library, menus and the sync sheet. The older rounded styles
  are still under Settings → Home.

## 0.35.25

- KOReader plugin 3.10.4: downloads go to the e-reader's storage
  (/mnt/onboard/Trove on a Kobo) when KOReader has no home folder set, instead
  of .adds/koreader/Trove; anything already saved there is moved once.

## 0.35.24

- KOReader plugin 3.10.3: taps answer straight away. Home, a book's page and
  the series checks now ask Trove in a separate process, so Resume and book
  details no longer wait behind a refresh.

## 0.35.23

- KOReader plugin 3.10.2: downloads keep at least 1 GB free on the e-reader,
  clearing finished chapters first when space runs short; finished chapters are
  deleted on moving to the next one by default.

## 0.35.22

- KOReader plugin 3.10.1: chapters kept ahead and series kept up to date
  download in the background, so closing a chapter no longer freezes KOReader.

## 0.35.21

- KOReader: choose where each library's downloads go. Settings → KOReader →
  "Where each library saves" sets a folder (inside the e-reader's Trove folder)
  per library, for each user. Plugin 3.10 uses it as the default and can
  override it per device (Settings → Downloads → Folder for each library).

## 0.35.20

- KOReader plugin 3.9.1: in a book, the Trove icon in the top menu opens the
  book's sync sheet, which now also links to Trove Home.

## 0.35.19

- Fixed the last security findings from the image scan: the Jackson and Guava
  libraries bundled inside Suwayomi (the extension engine) are swapped for
  patched releases (Jackson 2.22.4 / 3.2.4, Guava 33.7.2) at build time,
  until Suwayomi ships them itself.

## 0.35.18

Security review.

- KOReader file links now belong to the account that made them. Another
  account (unless it's an admin) can no longer re-point or remove them.
- The image picks up Debian security updates (OpenSSL, zstd) on every release.
- kepubify 4.0.4 → 5.1.0 (built with a current Go; the old binary used Go 1.17).
  Books already converted keep their cached KEPUB.
- Reading-list (.cbl) imports use the hardened XML parser.

## 0.35.17

- KOReader plugin 3.9: Edit Home. Menu → Customize (or Home settings →
  Customize Home) shows Home's tiles with a ✕ on each. Tap a tile to move it
  earlier or later, make it small, medium or large, or remove it. "+ Add a
  widget" opens a sheet of 21 widgets by kind (Not on Home, Reading, Stats,
  Library, Device, Decor), with new ones: Today, New chapters, Want to read,
  Go to, Clock, Calendar page and Empty space. Tiles that come out short drop
  their extra lines instead of spilling over.
- Settings → Opening Trove → Shortcut: pick a corner tap or hold that opens
  Trove Home (or none). Whatever that spot did before comes back when you
  pick another one.
- Home settings → "Tap Continue reading": turn it off to open the book's page
  instead of the book.

## 0.35.16

- KOReader plugin 3.8: sync books Trove didn't download. "Trove: sync this
  book" (reader menu, or a gesture) opens a sheet showing whether the book is
  linked to Trove, your position here and on Trove, Sync now, Open in Trove and
  an Auto-sync switch. A copy Trove doesn't recognise is matched by title, or by
  series and chapter from the file name, and linked once you pick the book.
  Settings → Sync status → "Link books already on this Kobo" does the same for
  every book on the device.
- `POST /api/v1/koreader/match`, `POST /api/v1/koreader/link` and
  `DELETE /api/v1/koreader/link/{hash}`: which Trove item a KOReader file
  fingerprint belongs to, best guesses for unknown ones, and linking them.

## 0.35.15

- KOReader plugin 3.7: a book page on the Kobo (cover, year, publisher and
  series, tap-to-rate stars, genre tags, a status dropdown, progress, a
  Download or Read button, the description, and Similar books / More by author
  / More in series covers), and a "Shelves" layout for the first page of Home
  (a stats strip, Continue reading cards, a Discover row and a Browse list),
  picked in Home settings → Starting layout.
- `GET /api/v1/items/{id}/similar`: items of the same kind that share the most
  genres/tags, leaving out the rest of the item's series.

## 0.35.14

- KOReader plugin 3.6: a new ☰ menu sheet on Home (Sync now, Customize,
  Go to with counts, Settings, Sync status, Help & about), card-style settings
  pages with switches, a Home look (Outline, Soft or Ink tiles; interface size
  1.0x–1.2x; covers per row), a Series browse grid, and a series page with
  stacked covers, a per-book read bar, "Up next" with Continue, and the
  reading order as a numbered cover grid.

## 0.35.13

- KOReader plugin 3.5: a new library browse screen on the Kobo (Sort, Filter
  and Library dropdowns, list/grid switch, progress and read ticks under each
  cover, an A–Z jump bar and a page footer), plus "Discover: all libraries".
- `GET /api/v1/items` takes `letters=true` (on a title sort, where each first
  letter starts) and `media_types=book,comic`.

## 0.35.12

- KOReader plugin 3.4: Home on the Kobo opens with a tile dashboard (Continue
  reading, streak, this week, yearly goal, quick buttons, also reading, last
  finished, highlight of the day, Discover, Recently added, and library counts).
  Switch back with Home settings → "Dashboard tiles on page 1".
- New `GET /api/v1/dashboard/recent-finished`: what you finished most recently.

## 0.35.11

- KOReader plugin 3.3 (updates itself on the Kobo):
  - Comic series get "Download chapters…": the next 5, the next 10, all chapters
    ahead, or the whole series. With 5 or 10, Trove keeps that many unread
    chapters on the Kobo and tops it up each time you close a chapter.
  - Chapters show as "Chapter 12: Name" instead of their raw file titles.
  - Comics download to Trove/Manhwa/<series>/ as "Chapter 012 - Name.cbz".
    Chapters already on the Kobo move there once, keeping their progress.

## 0.35.10

- KOReader sync now works for comics too. The Trove plugin downloads manga and
  manhwa chapters shrunk for the e-reader's screen, and Trove couldn't match those
  copies to their chapter, so reading progress, Finished status and highlights
  from them never reached Trove. Trove now remembers each copy it sends, and on
  startup it also matches copies already sent before this update.

## 0.35.9

- Manga reader, vertical mode: taps now work like Suwayomi. Tap the right side to
  move forward a screen, the left side to go back, and the middle to show or hide
  the menu bars. Scrolling anywhere still scrolls in "Tap + scroll". The tap guide
  shows the new zones once.

## 0.35.8

- Manga reader: a tap guide shows where to tap. In vertical mode it marks the top
  (scroll up), middle (show or hide the menu) and bottom (scroll down). In page
  modes it marks previous page, menu and next page, flipped for right-to-left.
  It appears the first time, and again after you change the controls or reading
  mode. The new hand button in the top bar brings it back. Tap anywhere to close it.

## 0.35.7

- Manga reader: the whole page is black while reading, so iPad and iPhone Safari
  no longer show a white strip at the bottom of the screen.

## 0.35.6

- On phones and iPad, the side menu now closes when you tap the page beside it,
  pick any link or tab, or tap More again (it used to stay open until you tapped Home).

## 0.35.5

- Manga reader: taps are now read from touch/pointer events instead of clicks, so
  tapping the edges turns pages (and taps near the top/bottom scroll in vertical
  mode) reliably in iPad and iPhone Safari, in both "Tap + scroll" and "Tap only".

## 0.35.4

- **Smaller updates, part two.** The Python libraries were rebuilt on every release
  just because the version number changed, and that dragged Java and the manga engine
  along (about 270 MB). The image now keeps those layers until a dependency actually
  changes, so from the next release on an update downloads a few MB.
## 0.35.3

- Manga reader taps on iPad and iPhone: the reader no longer allows double-tap zoom,
  which made Safari swallow every second quick tap, and tap-to-scroll in vertical mode
  animates itself instead of relying on Safari's smooth scrolling.
## 0.35.2

- **Faster updates.** Every release used to rebuild the whole image, so an update
  downloaded about 380 MB even when only a few files changed. The build now reuses
  unchanged layers, so from the next release on, an update downloads only the changed
  part, usually a few MB. (This update itself is still a full download.)
## 0.35.1

- Home's **Currently reading** card scrolls: its list scrolls inside the card instead of
  being cut off, and it now holds up to 10 titles instead of 3.
## 0.35.0

- **Bookmarks in the manga reader.** The bookmark button in the top bar (or the B key)
  marks the page you're on; it turns red while the page is marked. The list button next
  to it shows every bookmark in the series, chapter by chapter in reading order. Pick one
  to jump straight there (another chapter opens at that page), or remove it with ×.
- New API: `GET /series/{id}/bookmarks`; `/comic/<id>?page=<n>` opens a chapter at a page.
## 0.34.1

- Manga reader: the "Tap to turn" button is now one **Controls** choice in the top bar:
  Tap + scroll (the default, both at once), Tap only, or Scroll only. With Scroll only,
  a tap just shows or hides the bars; with Tap only, the wheel and swipes don't turn pages.
## 0.34.0

Manga reader (web):
- **Vertical (webtoon):** tap the bottom of the screen to scroll down a screen, the top to
  scroll up (a little overlap so no panel is skipped); the middle shows or hides the bars.
  Space / Page Down / Page Up do the same, arrow keys scroll, and going down from the very
  end opens the next chapter.
- **Paged:** the mouse wheel and trackpad swipes turn pages (a page taller than the screen
  scrolls first, then turns at its edge), and on phones a sideways finger swipe turns
  pages, following left-to-right or manga order.
- **Tap to turn** button in the top bar switches edge taps off if you only want taps to
  show the bars. Remembered per browser.
## 0.33.1

- **In progress now lists everything you're partway through**, most recent first, one
  card per comic series, the same as Home's Currently reading. Before, it only looked at
  the first 60 titles A–Z, so most in-progress manhwa and books were missing. The page
  heading now says "In progress" to match the menu.
## 0.33.0

- **Pick a download folder from the server.** Settings → Sources & downloads → Where
  downloads go has Browse… beside Ebooks, Audiobooks and Manga. Pick any folder Trove can
  write to: if it's already a library, that library is used; if not, it becomes a new
  library of the right type (first scan starts at once) so downloads show up. A folder
  inside another library, or a library of the wrong type, is refused with a reason.
- The library lists there show each library's folder.
## 0.32.2

- Settings → Libraries → Add a library lines up: type and name on one row, folder,
  Browse and Add on the next, one row on wide screens, stacked on phones.
## 0.32.1

- Series and book pages: the cover lines up with the top of the title again, instead of
  dropping to the bottom of a tall header and leaving an empty gap above it.
## 0.32.0

- **A Bookdrop folder per library.** Settings → Libraries → Bookdrop on any ebook,
  audiobook or comic library sets a folder of its own (it suggests
  `/library/bookdrop/<library name>`). Anything put there imports into that library
  instead of being sorted by file type; a file of the wrong kind is held with a note
  saying so. The folder must sit outside your libraries, so scans don't grab files early.
- The Upload page has an "Upload into" choice for those libraries, and each waiting
  file shows which library it's going to.
## 0.31.3

- Removed the Mr.Blue cookie field from Publisher sign-ins, since Mr.Blue is Korean-only.
  Mr.Blue series links still work for all-ages titles.
## 0.31.2

- Every card under Settings → Sources & downloads now folds open and shut from its
  header. They start folded, and each one remembers how you left it.
## 0.31.1

- Each library page has a Scan button for admins, next to search. While a scan runs
  it becomes Cancel scan, and the page reloads its items when the scan finishes.
## 0.31.0

- **KOReader plugin 3.2** (the Kobo updates itself): works offline (status, ratings and highlights wait and send later), "Clean up read chapters", covers in search and series pages, shelves and reading lists with "Download all", a richer book sheet with "Next", and a faster Home.
- **Official chapter order for every series at once:** Settings → Sources & downloads → Official chapter order lists every comic series, shows which have a publisher link, lets you paste one in place, and refreshes all linked series in one go.
- **Backups to a second place:** Settings → Email, backups & tools → "Also copy each automatic backup to". Mount a folder on another disk or NAS into the container and Trove copies every automatic backup there too, keeping the same number. Trove notifies you if a copy fails.

## 0.30.2

- **Lezhin adult titles tested end to end:** with a signed-in cookie saved, Revenge's 52 episodes come through in order.
- **Publisher sign-ins check what you paste.** The cookie boxes refuse anything that isn't a Cookie header (a key file, a sentence), and a "Cookie:" prefix or line breaks are tidied away.
- **Save stays in reach** on Settings → Sources & downloads: it sticks to the bottom of the screen instead of sitting at the end of the long form.

## 0.30.1

- **Lidarr keeps the artist monitored.** Requesting an album used to add its artist to Lidarr unmonitored, so Lidarr wouldn't grab the album when it came out later (or a better copy). Trove now leaves the artist monitored; the artist's other albums stay unmonitored.

## 0.30.0

- **Chapter order from Lezhin, Tappytoon, Manta and Mr.Blue.** Paste a series link from lezhinus.com (or lezhin.com, lezhin.jp, lezhin.es), tappytoon.com, manta.net or mrblue.com into the chapter-order box, as with WEBTOON and Tapas. Side stories and specials are placed where the publisher puts them.
- **Adult titles on Lezhin and Mr.Blue** are only shown to a signed-in, age-verified account. Paste your browser's cookie for that site in Settings → Sources → Publisher sign-ins and Trove uses it to read the list. Trove tells you when the sign-in is missing or expired.
- **Tappytoon** shows only the first 40 chapters without signing in, so later chapters keep Trove's order, and Trove says so.
- **Pasted links are cleaned:** a stray "#", spaces, trailing punctuation and tracking bits (utm, fbclid…) are dropped.

## 0.29.4

- **Home cards smaller again:** six to a row on wide screens, shorter cards, a smaller goal ring, numbers and charts.

## 0.29.3

- **Reading goal counts books, not chapters.** The yearly goal and the Home "This month" card count books and audiobooks. A manhwa or manga series counts once, when you've read every chapter and the series has ended (not ongoing or on hiatus). Single chapters no longer count. The stats chart of everything finished is unchanged.

## 0.29.2

- **Smaller Home cards:** five to a row on wide screens (four, then three on narrower ones), with smaller numbers and charts.

## 0.29.1

- **Chapters named only with a number** ("Can't Think Straight 132", "… - 133.5", "132.cbz") now count as chapters in their place. They used to land under Side stories & extras.
- An extra that has no title of its own shows its file name (or "Untitled extra") instead of repeating the series name.

## 0.29.0

KOReader plugin 3.1:
- **Manhwa in colour on colour Kobos.** Comic pages shrunk for the e-reader used to be turned grayscale. On a colour screen (Kobo Libra Colour, Clara Colour) they now keep their colours. The server takes a new `eink_color=1` option on `/items/{id}/file`. A plugin setting turns it off, and "Redownload my comics in colour" refetches chapters already on the device.
- **Libraries as cover grids** with Sort (title, recently added, published, series, random) and Filter (unread, reading, finished, want to read, on this device, genre). Each library remembers its choice, and List switches back to the text list.

## 0.28.1

- **Book series open the right reader.** Tapping a book in a book or audiobook series (or Start/Continue) used to open the comic reader, which said "This item has no comic archive". EPUBs now open in the book reader, PDFs in the PDF reader, and audiobooks on their page. Old links to the comic reader forward to the right one.
- **Book series read like books.** Entries show as Book 1, Book 2 under a Books tab, the button says Continue Book N, and comic-only tools (upload chapters, official chapter order) are hidden. Comics kept in a book library still show as chapters.

## 0.28.0

### Trove on your phone
- **Tab bar** along the bottom on phones: Home, Reading, Browse, Search and More (the full menu). The top bar drops the menu and back/forward buttons it no longer needs.
- **Mini player** above the tab bar: cover, title, chapter, back 15 s and play/pause, with a thin progress line. It no longer covers the page.
- **Now playing:** tap the mini player for a full-screen player with a big cover, scrubber, chapter skip, ±15/30 s, speed, bookmarks, up next, sleep timer and the chapter list.
- When Trove is added to the Home Screen, the top bar, readers and player stay clear of the notch and the home indicator.

### Metadata
- **Amazon no longer fills books from Audible.** Search results now point at the Kindle or print edition, audiobook-only results go last, and an Audible page is swapped for its Kindle/print edition (or loses its narrators and audio publisher if none is listed). Audiobooks still use Audible's details.

## 0.27.1

### Comic reader
- The page slider works in vertical (webtoon) mode: dragging it now scrolls the strip to that page.
- The reading-mode picker in the reader's top bar showed as a blank white box with the light theme. It's dark like the rest of the reader bar now.

## 0.27.0

### KOReader plugin 3.0: one plugin in place of BookOrbit, SimpleUI and Bookshelf
Devices update themselves from Trove (or re-download the plugin under Settings → KOReader & Kobo).
- **Whole series:** a series in the plugin starts with “Download all” and “Download unread”, and the book sheet has “Download the whole series”. Downloads run one after another with a count and skip what's already on the device.
- **New chapters on their own:** series you download (or mark “Keep up to date”) get new chapters when KOReader starts on Wi-Fi, when Wi-Fi connects, or from “New chapters” on Home. Never while a book is open.
- **Dashboard Home** like the web Home: date and time, a “Now reading” card with progress and Continue, stat cards (day streak, yearly goal, time read this week), quick actions (Wi-Fi, light, new chapters, refresh), progress bars under covers, pinned Trove shelves as rows.
- **Colour** on Kobo Libra/Clara Colour: Trove red progress bars, badges and labels.
- **Rate and mark from the device:** hold a cover for the book sheet, then Rate… (1–5 stars) or Want to read.
- **Highlights tab** with everything you've highlighted in Trove or KOReader.
- Each Home block can be switched off under Trove settings → Home sections.

## 0.26.0

### Fixes
- **Refresh metadata** from the library's multi-select failed with "Method Not Allowed": the page called the wrong address. Fixed.
- The logs no longer fill with "--- Logging error ---" tracebacks for every cover request. Masking access tokens in log lines broke uvicorn's access log format.

### Remove online chapters and series
- On a series page, tick online chapters and **Remove selected**, or use **Remove online chapters & stop following**. Downloaded chapters are never touched.
- A series that only has online chapters gets **Remove from library** instead.

### Edit from the cover
- Hover a book or series cover for a pencil: **Edit details**, **Find metadata** or **Refresh metadata** without opening it. Shown to admins and users with the "Edit metadata" permission.

### Home
- The cards at the top of Home (streak, currently reading, goal, highlight, DNA, …) now sit in one sliding row with arrows. Their order is the one you set in Customize: drag them to reorder.

### Sign-in
- The password-reset command is no longer shown on the sign-in screen. It's in the README under "Forgot a password", and admins can still reset anyone's password under Settings → Users.

## 0.25.4

### KOReader column under Users
- The KOReader column now lists each device using the Trove plugin, with its name and plugin version (hover for when it was last seen). Before, it only showed a progress-sync login, so plugin users looked "not connected".
- KOReader plugin 2.5.1: the device checks in as soon as KOReader starts on Wi-Fi, and on Test connection, instead of only when Trove Home opens.

## 0.25.3

### Users
- Admins now show **Full access (admin)** where other users have the **Access** button. Admins always see every library and can do everything; untick Admin to limit someone. Previously the button just vanished for admins, so it looked missing.

## 0.25.2

### Smaller image, faster pulls
- The Docker image is about 30% smaller (1.86 GB at 0.23 → 1.30 GB), so pulls and redeploys are quicker. Nothing was removed:
  - CBR/RAR comics are now read with 7-Zip instead of unar, which dropped a large chain of build tools. Solid RAR and multi-volume RAR still open.
  - The Java runtime for manga extensions is now trimmed to the parts it uses. Search and chapter lists were checked against live sources.
  - pip is removed from the final image (it is never used at runtime).

## 0.25.1

### Online-only and downloaded comics stay one series
- A series followed online-only and the same series downloaded into the manga library now join up even when the folder name differs a little ("Pumpkin Spice (Official)", "pumpkin-spice [Webtoon]"): case, punctuation, accents and tags like (Official) or [Webtoon] are ignored when matching. Each downloaded chapter replaces its online stand-in and reading progress moves over.
- **Merge another series into this one…** on a series page, for any that did end up split: chapters move over, downloaded files replace online stand-ins, follows, links and progress come along.

## 0.25.0

### KOReader settings (BookOrbit-style), plugin 2.5.0
- **KOReader status** at the top of Settings → KOReader & Kobo: who you sync as, last sync, synced, matched and unmatched books, reading sessions and highlights.
- **Devices**: every KOReader that syncs or opens the plugin, with its plugin version (Up to date / Update to …), last sync and last book. **Rename** or **Retire** (hide, keeping what it synced).
- **Plugin library**: hide audiobook-only books in the plugin.
- **File naming**: save downloads in the Trove folder or a folder per author or series, and name files by title, "01.00 - Title" or "Author - Title", with a live example. Devices pick it up the next time the plugin opens.

## 0.24.1

### Comics: the official chapter order
- On a series page, **Use the official chapter order…** takes a **WEBTOON** or **Tapas** series link, reads the publisher's chapter list, and puts your chapters in that order: side stories, extras and season breaks land where the publisher put them, with their official titles. Seasons that restart their numbering are matched to chapters numbered straight through. Change or clear it any time.
- Lezhin, Tappytoon, Manta and Mr.Blue only show their chapter lists to signed-in apps, so they can't be read yet; use Edit chapters to fix the order by hand there.
- The chapter order also drives "next chapter" in the KOReader plugin.

### KOReader plugin 2.4.1
- https:// servers use KOReader's own web client (as its OPDS and sync do).

## 0.24.0

### Faster manhwa on e-readers (KOReader plugin 2.4.0)
- Chapters download with their pages **shrunk to the device's screen width, in grayscale** (about half the size), so page turns and scrolling on a Kobo no longer wait on huge colour images. Trove keeps the converted copy, so the next download is instant. Turn it off in Trove settings on the device.
- Downloaded chapters show the **series cover** in KOReader's file browser, history and SimpleUI instead of their first page.
- A **download sheet** (BookOrbit-style) when you tap a book that isn't on the device: format and size, folder and file name, Download and read, Download only, Details, Change download folder.

### Updates are quicker to pull and build
- The image is ~200 MB smaller (a static ffmpeg instead of Debian's, which brought X11 and GPU libraries).
- Releases build each architecture on its own native machine (arm64 was emulated before) and only once per release, so a new version is ready to pull sooner.

## 0.23.6

### Comics
- Side stories named like "side.1", "Side 2" or "side_3" are recognised: they go to **Side stories & extras** as "Side story 1", 2, 3…, in their own order, instead of showing up as Chapter 1 next to the real Chapter 1.

## 0.23.5

### Security
- Logs no longer show provider keys or tokens in URLs (Google Books' `?key=…`, `?access_token=…` on cover and download links). They're masked as `•••`, so logs are safe to share.

## 0.23.4

### Home (BookOrbit-style customize)
- **Show/hide** any shelf or card with a switch in Customize, without deleting it.
- **Drag to reorder** shelves and cards in Customize (the arrows still work).
- New cards: **Reading DNA** (length, variety, rhythm, time and streak, with your reading "type") and **Diversity score** (authors, genres and formats you finish).
- Reading rhythm, This month and Waiting on your shelf are added to Home once.

## 0.23.3

### Users (BookOrbit-style)
- **Access** is grouped (Library & books, Requests, Devices & access, Integrations) with **None / Standard / Everything** presets, and opens right after you add a user so you can pick their libraries and permissions straight away.
- New permissions: **Edit metadata and covers** (off by default; lets non-admins use Edit, Find metadata and Auto-fill), **Kobo sync**, **KOReader sync**, **OPDS access**, **Create API keys**, **Tracking sync** and **Send to device**. All but Edit metadata are on by default, so existing users keep what they had.
- Which libraries each user sees was already in Access; it can now also be set when the account is created (API).

## 0.23.2

### Find metadata (BookOrbit-style)
- **Source chips** with result counts: untick a source to search without it; double-click one to see only its results.
- **ISBN** field: an exact ISBN match comes first.
- **Auto-fill**: takes the best match from each source in turn and only fills fields the book is missing.
- **Fill gaps only** on any result, next to Use this.
- Titles from file names like "1 - Orc's Craving: Monster Mate Hunt" are searched without the number, and without the part after the colon when the full title finds nothing.

## 0.23.1

### Home
- **Cards** (BookOrbit-style, side by side): reading streak with the last 7 days, currently reading with progress, reading goal ring, highlight of the day, reading rhythm by weekday, and this month's challenge. Added to your Home once; remove or move them in Customize.
- **Discover something new**: random picks with a Shuffle button. **Waiting on your shelf**: the oldest books you haven't started.
- Customize: **rows per shelf** (1, 2 or 3) and a **two-column** layout.

### Libraries
- Settings → Libraries: **Add a library** is at the top, and **Quick setup** folds away once it's done.
- A **+** next to Libraries in the sidebar (admins) jumps to adding one.
- Pick an **emoji** for each library; it replaces the icon in the sidebar.
- **Refresh metadata** for books you pick with Select in a library.
- Metadata fetching can be **cancelled** from Activity.

### Comics
- **Side stories** are handled better: a numbered side story stays in its place in the chapter list with a "Side story" badge; unnumbered ones go to "Side stories & extras", sorted by their own number; neither counts as a missing chapter.

### KOReader plugin 2.3.0
- Fixed: a server address without `http://` made every request fail ("invalid host 'nil'"), so Home stayed empty and updates failed.
- Works offline with what was loaded last, says when it's offline or why Trove can't be reached, "Test connection" in Trove settings, choose Home sections and covers per row.
- The plugin download from Settings → KOReader now uses the address you opened Trove on when `TROVE_EXTERNAL_URL` is left at localhost.

## 0.23.0

### Library power tools
- **Table view**: switch any library (or Browse all) between covers and a Calibre-Web style table with title, author, series, year, publisher, language, format and progress.
- **Browse by publisher and language** in Filters.
- **Missing volumes**: a series page lists the volume and chapter numbers you don't have (Kavita style), and Settings → Library health lists every series with gaps.
- **Editions**: an ebook and its audiobook (same title, same author) link to each other ("Also an audiobook" / "Also an ebook") on the book's page.
- **Custom fields**: Calibre's custom columns ("Read in", "Shelf", yes/no, ratings, dates…) show in a book's details, and you can add your own in Edit. Rescans refresh Calibre's columns and keep yours.

### Stats
- **Year in review**: books, time, pages and comics finished, a month by month chart, your biggest month, most read author and series, longest book, and the covers of everything you finished. Step back through past years.
- **Achievements**: eleven to earn, from your first finished book to a 30 day streak and 100 hours.

### Sign-in and access
- **Scoped API keys**: make a key read-only (it can browse and download but not change anything) or limit it to some libraries.
- **Sign in through your reverse proxy** (Authelia, Authentik, oauth2-proxy forward auth): set `TROVE_AUTH_PROXY_HEADER` (e.g. `Remote-User`) and `TROVE_AUTH_PROXY_TRUSTED` (your proxy's address or network). Trove only believes the header from those addresses. Optional `TROVE_AUTH_PROXY_ADMIN_GROUP` (from `Remote-Groups`).

## 0.22.1

### Fixes
- **A–Z order after updating a book**: changing a title (Find metadata or Edit) now re-files the book under its new name. Books renamed before this update are re-sorted automatically when it starts.

### Authors
- **Select** on the Authors page: pick people (or "Select all shown") and look up their photos and biographies again, or look up everyone missing a photo or bio. Runs in the background (see Activity). The page now also shows more than the first 300 people.

### KOReader plugin 2.2.0
- **Library** browses your Trove: libraries, then books and series (A–Z) and their chapters. Tap to download and read. Your device's own files are under "Files on this device".
- A **Trove tab with the Trove logo** in KOReader's top menu (in the file browser and while reading), and the logo on Trove Home.
- Devices update themselves from Trove (Trove → Check for updates).

## 0.22.0

### Reading (Kindle/BookOrbit-style web reader)
- **Text and theme** menu in the EPUB reader: Light, Sepia, Dark and Black pages; Publisher, Serif, Sans or a more readable font; size, line spacing and page width. Remembered per browser.
- **Contents** drawer to jump to any chapter; the current chapter shows under the title.
- **Highlights and notes**: select text, pick a colour, add a note. Highlights are drawn in the book and listed in a side panel (KOReader highlights for the book show there too).

### Highlights page
- One place for every highlight and note from the web reader, KOReader and Kobo, grouped by book: search, filter by colour or where it was made.
- **Export** as Markdown, CSV or JSON.
- **Readwise**: connect it in Settings → Tracking with your token. New highlights (web and KOReader) are sent as you make them; "Readwise" on the Highlights page sends everything.

### Comics
- **Reading lists**: import a `.cbl` file (the ComicRack format Kavita and Komga use) from New shelf. Trove matches series and issue numbers in your libraries, keeps the list's order, and tells you which issues are missing.
- **Related series**: sequels, prequels, spin-offs and side stories on a series page. Link them yourself, or let Trove look them up on AniList (automatically for series with an AniList id, or with the AniList button).

### Home
- New **shelf widget**: put any shelf or smart shelf on the dashboard (Customize → A shelf or smart shelf).

## 0.21.0

### Audiobook tools (Audiobookshelf-style)
- **Chapter editor** on an audiobook's page (admins): edit titles and start times, add or remove chapters, or **look them up on Audible** by the book's ASIN (or one you type). Trove warns when Audible's runtime doesn't match your files, a sign of a different edition. Saved chapters survive rescans.
- **Write tags to files**: title, author, narrator, year, genre, description and cover go into the audio files themselves (MP3, M4B/M4A, FLAC, OGG/Opus, WAV), so other players show them too.
- **Merge into M4B**: a multi-file audiobook becomes one M4B with chapters and cover, in the background (see Activity). AAC parts are joined without re-encoding. The original files are kept in a hidden `.originals` folder, and listening progress carries over. The image now includes ffmpeg.
- **Listening and reading sessions**: every sitting is recorded with its device (browser, KOReader with the device's name, …), how long, and from where to where. Shown on each book's page.
- **Watch folders**: a library is scanned as soon as files appear, change or go, once things have been quiet for 45 seconds. `TROVE_WATCH_FOLDERS` (on by default) and `TROVE_WATCH_POLLING=true` for network shares and Docker Desktop, where change events don't arrive. The periodic scan stays as a safety net.

## 0.20.2

### Fixed
- **The container went unhealthy (and "Use this" seemed to do nothing) when applying an Amazon match.** Reading the narrators off an Amazon product page used one regular expression over the whole page; on real pages it ran for minutes and froze the server, so health checks timed out. Narrators are now read from each author entry, every Amazon pattern is bounded, and page parsing runs off the server's main loop. The same page now takes under 2 seconds.
- **Find metadata is much faster**: providers are searched at the same time instead of one after another, and long store titles ("Title: A … Romance (… Book 1)") are shortened to the real title before searching, while results are still scored against what you typed.
- Applying a match gives up with a clear message after 45 seconds instead of hanging.

## 0.20.1

- **KOReader plugin 2.1** (installs itself from the plugin's update check): manhwa and webtoons read as one continuous vertical strip, fit to width with no gaps; Trove spots webtoon chapters by their tall pages, and any series can be set to vertical, right to left (manga) or left to right. At the end of a chapter the next one opens by itself, downloaded from Trove first; or use Tools → Trove → Next chapter.

## 0.20.0

### Moving in
- **Calibre libraries**: add the Calibre library folder (the one with `metadata.db`) as a Books library and Trove takes each book's details from Calibre instead of guessing from the files: title and sort title, authors, series and number, tags, publisher, date, description, ISBN and other identifiers, language and Calibre's cover. Books edited in Calibre are re-read on the next scan. The database is only opened read-only.
- **Settings → Email, backups & tools → Move in from another app**: bring your reading state over from **Calibre-Web** (read status and shelves, from its app.db), **Audiobookshelf** (listening progress, finished books, bookmarks, collections; with a folder mapping if its paths differ from Trove's) and **Kavita** (chapters read, want to read, ratings, collections). "Check what matches" shows what would come over, and what isn't in Trove, before anything is written. Trove's own progress wins when it's further along.

## 0.19.0

### People and series pages (Audiobookshelf-style)
- **Photos and biographies fill themselves in** for authors, narrators, comic writers and artists: Audible's author pages (via Audnexus) for audiobook people, AniList for manga creators, then Wikipedia (only articles about writers, narrators, artists and the like, so a namesake isn't used) and Open Library. A background job works through people without a photo or bio, a few at a time, and doesn't re-ask about unknown people for two weeks. Anything you set by hand stays.
- **Get bio & photo** on a person's page now asks all of those sources and replaces what's there.
- **Author pages** group a person's titles by what they did (books, narrated, written, art), with their **series as one card each**.
- **Series** in the sidebar: every series across your libraries (books, audiobooks and comics), searchable.

## 0.18.0

### Metadata sources, per library
- **Settings → Libraries → Sources** on each library: tick the providers it uses and put them in order (BookOrbit-style). Trove tries them top to bottom and takes the first confident match; "Reset to default" goes back to the built-in order for that kind of library.
- **Fill gaps from the next sources** (on by default): when the chosen match has no cover, description, publisher, page count, ISBN, series or genres, those come from the next source that confidently knows the same book.
- "Find metadata" on a book or series searches that library's sources in its order.
- New providers: **Apple Books** (ebooks and audiobooks: large covers, descriptions, genres, ratings; on by default, pick the store country) and **ComicVine** (western comics: publisher, start year, description, covers; needs a free API key).

## 0.17.0

### Tracking, per user
- **Settings → Account → Tracking**: connect your own **Hardcover**, **The StoryGraph**, **AniList** and **MangaUpdates** accounts. Each user has their own.
- When you start, finish or make progress on something, on the web, in KOReader or on a Kobo, each connected tracker that handles that kind of book is updated in the background: Hardcover and StoryGraph get books and audiobooks (status, and progress on StoryGraph), AniList and MangaUpdates get manga chapters. Progress is only re-sent when it really changes, not on every page turn.
- **Choose libraries** per tracker (all, or only some), and **keep a book or a whole series out** of tracking with the "Sync to …" switch on its page.
- Books not yet matched are matched on first sync: Hardcover by ISBN or a confident title and author search, StoryGraph by search, MangaUpdates by series name.
- Your Hardcover token is also used for your own metadata searches.
- The StoryGraph has no public API: Trove uses your browser sign-in cookie, so it's marked experimental and can stop working when StoryGraph changes its site.
- The old AniList box in Account is now part of Tracking (existing AniList connections carry over).

## 0.16.0

- Comic cards (Continue comics and other home shelves) show the **series cover** instead of the chapter's first page.

### KOReader plugin 2.0
- **Trove Home** in KOReader: a home screen with Continue reading, New chapters and Recently added from your Trove, as covers. Tap a book to download and open it (books already on the device open straight away). Swipe to page, tap a section title for the full list. A tab bar (Home, Library, Search, History, Trove) and a slim status bar with the time, battery and Wi-Fi.
- **Updates itself**: the plugin checks this server once a day (or on demand) and installs new versions from inside KOReader, checking every file before swapping it in. A new Trove release brings the new plugin with it.
- **Download for this device** (Settings → KOReader & Kobo): the plugin comes already signed in, with its own API key. Or sign in on the device with your Trove username and password.
- **No separate sync password**: the plugin's API key also works as the KOReader Progress sync password, and the plugin sets up Progress sync and the OPDS catalog with it. Your existing sync login keeps working.

## 0.15.0

- **Who can upload chapters** is now a setting. Settings → Users → Chapter uploads: only admins and users you allow, or everyone. Under a user's **Access**, "Upload chapters to comic series" can be limited to certain libraries (for example, just their own). The Upload chapters button only shows where you're allowed to use it. This is separate from "Upload books (Bookdrop)".
- **Upload a series cover** from your computer: Edit on a series page now has "…or upload a cover" next to the cover URL. (Items already had this.)

## 0.14.0

### New chapters
- A **New chapters** shelf on the home page: comic and manga chapters by **release date**, newest first, one card per series with how many came out in the last 30 days. Existing home layouts get it once, after the Continue shelves (remove it in Customize if you don't want it).
- Release dates come from where the series is followed (MangaDex `publishAt`, an extension's upload date) and from **MangaUpdates** release listings for series matched there. New downloads carry the date in their ComicInfo; chapters already in the library are dated in the background (an hourly job, a few series at a time).

### Upload chapters
- **Upload chapters** on a series page: chapter files (CBZ, CBR, CB7, ZIP, PDF, EPUB; the number is read from the file name) or **a chapter's pages as images**, which become one CBZ. Files are named like the rest (`Heat Stroke Ch. 0042.cbz`), get a ComicInfo.xml, and the library is rescanned. Needs the upload permission.

### Links
- Pasting a link in the manga request search works: a MangaDex title link finds that series; other sites' links search for the series name in the link; an image link explains what to paste instead.
- Cover images from URLs work with CDNs that turned away Trove's downloader (Lezhin's, for one), and links copied with `&amp;` in them are fixed up.

### App icon
- Trove has an app icon and a web app manifest, so **Add to Home Screen** (iOS, Android) and **Install** (Chrome, Edge) give you a proper Trove app with its own icon, full-screen without browser bars. The browser tab gets the icon too.

### API keys
- **Settings → Account → API keys**: personal keys for third-party apps and scripts. Use one as the password in OPDS apps, or as `Authorization: Bearer` / `X-Api-Key` with the API. Keys can expire, show when they were last used, and can be revoked. A key can't create or revoke keys.

## 0.13.0

A quieter home page and a new sidebar.

- **Home:** a Continue shelf with nothing in it now folds away instead of showing an empty box. If every Continue shelf is empty, one slim "Nothing in progress right now" line stands in for all of them. They come back as soon as you start something, and still show in Customize so you can move or remove them.
- **Sidebar:** reorganised into collapsible sections (Libraries, Shelves, Activity) that remember whether they're open. Libraries get a coloured badge per media type (books, audiobooks, comics, podcasts) and item counts in pills, and the current page is marked with an accent bar.
- **Collapse the sidebar** to a slim icon rail with the button next to the Trove logo (desktop). Hover an icon to see its name.
- New **In progress** link at the top of the sidebar.

## 0.12.2

Manga downloads no longer confuse other servers (Kavita, Komga…) reading the same folder.

- The extension engine now downloads into `/data/manga-downloads`, outside the library. A chapter is moved into `<library>/<Source>/<Series>/` only once its archive is complete, so half-written files never appear in the library.
- Chapters get clean names (`Heat Stroke Ch. 0012.cbz` instead of `nanachi_Episode 12.cbz`) and a ComicInfo.xml with the series and chapter number, so other servers group them under the right series.
- Chapters already downloaded with the engine's names are renamed the same way the first time the engine runs. Reading progress in Trove is kept.
- The `.trove-engine` folder inside the manga library is removed.
- Chapters already in the library aren't downloaded again.

## 0.12.1

- Back and forward buttons in the top bar, next to search (like Apple Music). Back is greyed out on the first page you opened; forward lights up after you go back.

## 0.12.0

Security release, from a full review (dependency audits, a static scan and a manual
review of auth, file and network handling). Upgrading is recommended.

### Fixed (access control)
- Editing an item's details or cover, and applying/refreshing metadata (item, series,
  library), are now **admin-only**. Before, any signed-in user could change them, including
  removing tags used for content restrictions.
- **Send to e-reader** now respects library limits, blocked tags and the download permission.
- **Kobo sync** honours each user's library limits and blocked tags, and a disabled
  account's Kobo stops syncing.
- Podcast-app feed links stop working when a user's download permission is removed, and a
  "Reset feed links" can't be undone by a stale settings save.
- Reviews and author pages no longer reveal items a restricted user can't see.

### Fixed (server-side requests and files)
- URLs that Trove fetches for you (cover URLs, podcast feeds, artwork and episode
  downloads) can no longer reach this server, the local network or cloud metadata
  addresses, are checked on every redirect, and are size-limited. If you host podcasts on
  your LAN, set `TROVE_ALLOW_PRIVATE_URLS=true`.
- Request payloads can only point at your configured Prowlarr (or real magnet links).
- Fetched "covers" that aren't images are discarded instead of stored.
- Comic pages larger than 64 MB are refused (protects against "zip bombs").
- Images from manga extension sources are only served as real image types (never HTML/SVG).

### Fixed (sign-in)
- Changing your password (or an admin resetting it) **signs out every other session**.
- **Rate limiting**: 10 failed sign-ins (web, OPDS or KOReader sync) per account or address
  lock that key for 15 minutes.
- `TROVE_OIDC_ONLY=true` now really blocks password sign-in for non-admins (admins keep it as
  a break-glass way in).
- The SSO flow is tied to the browser that started it (prevents login CSRF and linking
  someone else's SSO account to yours).
- OPDS stops accepting an old password immediately after a change.
- Two people signing up at the same moment on a fresh install can no longer both become admin.

### Hardening
- Security headers on every response: Content-Security-Policy (only Trove's own scripts),
  no framing, no MIME sniffing, no Referer.
- `access_token` values are redacted from the access log; `/health` no longer returns
  database error details.
- The container refuses to run as root (`PUID=0`) unless `TROVE_ALLOW_ROOT=true`, and
  Trove's own code is read-only to the app user.
- Build: downloads (kepubify, Suwayomi) are checksum-verified, frontend installs use the
  lockfile, CI jobs get least-privilege tokens.
- Dependencies: react-router updated and the EPUB reader's XML parser pinned to a fixed
  version (npm audit: 0 vulnerabilities).

### Changed
- When you apply series metadata whose title differs (e.g. "The Royal Bridegroom" →
  "Widower Consort"), the series takes the new title; rescans keep it.

Upgrading runs migration `0012` automatically; existing sign-ins keep working.

## 0.11.2

### Fixed
- **App freezing during scans** (metadata search stuck on "Searching…", libraries that
  couldn't be added or removed): scans and metadata lookups held the database's write lock
  for long stretches, so every other change waited. Scans now save after each file and
  lookups release the lock right after caching.
- Metadata searches give up on a provider after 25 seconds and say which one didn't answer.
- The Calibre image variant is amd64-only and optional in CI, so it can't block the
  standard image or the GitHub Release (v0.11.0's release was missing because of this).

### Added
- **Cancel a scan**: "Cancel scan" on the library in Settings → Libraries, or "Cancel" in
  Activity. It stops after the current file; whatever was already found stays.
- Removing a library while it is scanning stops the scan first. (Removing a library only
  removes it from Trove; files on disk are never touched.)
- The library list refreshes while scans run.

## 0.11.1

- **Version in the interface**: the sidebar shows the running version, and it turns into an
  "Update" badge when a newer release is published on GitHub (checked at most every 6 hours).
- **What's new** page (click the version): these release notes, with the installed version
  marked, a link to the GitHub releases, and how to update from Portainer.

## 0.11.0

A visual refresh modelled on Apple Music and BookOrbit.

- System typography (San Francisco on Apple devices), larger bold page titles.
- Translucent sidebar and top bar, sentence-case sections, accent-coloured icons.
- New default accent: Apple Music red (the other accents are still in the user menu).
- Calmer surfaces in light and dark: hairline borders, no heavy shadows.
- Segmented-control tabs, pill-style buttons.
- Album-style detail pages with large artwork.
- Home rows with "See All ›".
- Compact stat tiles, quieter empty states, a glass player bar.
- Clearer empty-library message (points to scanning and the Activity panel).

## 0.10.0

### Fixed
- **Scans that stop or never start**: a file that hangs the parser (often a damaged or
  huge PDF/CBZ) is now skipped after 90 seconds instead of stalling the scan, and
  metadata fetching after a scan runs in the background, so the next library no longer
  waits behind hundreds of lookups (that's why some libraries looked like they never
  scanned). Scans cut off by a restart are closed on startup.
- **Scan button doing nothing**: a scan left "running" by a hang or restart made the
  button silently return the dead scan. Trove now knows which scans are really running,
  closes abandoned ones and starts a fresh scan.
- **Missing covers**: PDFs get a cover rendered from page 1 (also for PDFs already in your
  library, on the next scan). When a metadata match has no artwork, Trove now looks for a
  cover by ISBN (Open Library) and from the other providers. "Find missing covers" in
  Library health fills in books matched earlier.
- **Manga covers** from extension sources show even when the extension engine is stopped.
- **Metadata search** shows why a provider failed (e.g. Google Books rate-limiting without
  an API key) instead of a silent "No matches"; connecting Google Books no longer fails
  just because it's rate-limited at that moment.

### Added
- **Activity** (top bar): scans with progress and the file being read, manga downloads,
  book/audiobook downloads, metadata fetching, imports, conversions, backups, and what
  finished recently.
- **Amazon metadata provider** (off until enabled; pick your store): descriptions,
  high-resolution covers, ISBNs, series and page counts, good for indie/Kindle-only books.
  Pauses if Amazon shows a robot check.
- **More ebook formats**: MOBI, AZW3, AZW, FB2, TXT, RTF, DOCX and DJVU are now scanned
  (title, author, description and cover read from MOBI/AZW3/FB2 files). Formats of the
  same book in one folder (`Title.epub`, `Title.pdf`, `Title.kepub.epub`) are one item.
- **Convert to EPUB / KEPUB** from a book's page (admins). KEPUB via kepubify (built in);
  EPUB from TXT built in, and from MOBI/AZW3/FB2/PDF/DOCX with the new
  `ghcr.io/slinky34/trove:latest-calibre` image (includes Calibre).
- **Music artist pages**: click an artist in Music search (or an album's artist) for their
  top songs, albums and singles, each requestable.
- **Manga download folders** follow Suwayomi's layout:
  `<manga library>/<Source (LANG)>/<Series>/<chapter>.cbz`. Existing downloads under
  `mangas/` are moved up a level automatically, keeping reading progress.
- **Podcasts** live in Requests as a tab.
- Settings sections (Account, Integrations) are collapsible.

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
