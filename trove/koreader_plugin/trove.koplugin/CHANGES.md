# Trove plugin for KOReader

## 3.36.1

- Home leaves out the libraries you turned off for the home screen in Trove.

## 3.36.0

- **Comic reading settings rolled back to KOReader's own:** Trove no longer switches comics to fit-to-width or continuous scroll on open, and no longer takes over pinch to zoom. A reading mode picked by hand for a series (Trove menu) still applies. The "fit to width again" menu item is gone.
- **No more crash opening the bottom menu after zooming:** KOReader's own zoom can clear a setting its bottom menu reads (koptoptions.lua:172, "attempt to compare nil with number"); Trove fills it in just before that menu opens.

## 3.35.2

- **Webtoon panels line up again after a reset:** a reset of the e-reader can lose the plugin's record of which files are Trove comic chapters, and those chapters then opened with KOReader's own zoom (cropping each page's margins separately, which shifts panels sideways where a panel spans two pages). Comic files in Trove's download folder now get the Trove reading mode (fit to width, continuous scroll for webtoons) even without that record.

## 3.35.1

- **Libraries open at once:** the library list, a library's covers and shelves now open straight from what Trove saved last time, with no wait on the server, and a fresh copy is fetched in the background for next time. Only the first visit to a library waits (and says "Loading…").

## 3.35.0

- **Damaged downloads are cleaned up at start:** a chapter or book cut short when the Kobo was forced off made KOReader say "No reader engine for this file or invalid file" (at every start, if it was the last book). Trove now checks its downloads when KOReader starts, removes damaged ones (and KOReader's "last book" if it was one), and says which; chapters of series kept up to date download again by themselves.

## 3.34.4

- **Easier on the Kobo's memory** (after a whole-device freeze): Trove runs only one background job at a time (sync, new-chapter check, a download), never starts one when the Kobo has less than 80 MB free, and pinch zoom on comics stays between half and twice the fitted size, since a webtoon strip rendered much larger can use up all the memory.

## 3.34.3

- **Fixed a crash after pinch-zooming a comic:** opening the bottom menu's zoom tab after a pinch crashed KOReader ("koptoptions.lua:172: attempt to compare nil with number"). KOReader's free zoom left that tab's settings empty; Trove now fills them back in after a pinch, and when a book opens that was left that way.

## 3.34.2

- **Steadier while reading:** when Wi-Fi comes back in the middle of a book, only waiting status changes are sent; the full progress sync from 3.33.1 now waits until you close the book.

## 3.34.1

- **No more re-downloading chapters you've read:** for a series kept up to date as a whole, the check downloaded again every read chapter that had been removed from the Kobo after reading (25 at a time), and called them new. It now only fetches chapters you haven't read.

## 3.34.0

- **Checking for new chapters and books is much faster:** one small request to Trove for every series you keep up to date, instead of the whole page of every series one by one (slow to fetch and slow for the Kobo to read). The new chapters then download in the background, so you can keep reading while they come in; a note says when they're done.

## 3.33.2

- **Pinch to zoom on manhwa, manga and comics:** pinch to zoom out, spread to zoom in. KOReader's own pinch only changes the font size, which does nothing on a CBZ (one of the plugins you removed probably handled pinching before). To get back to fitting the width, reopen the chapter or use Trove → "Comics: fit to width again".

## 3.33.1

- **Back online, everything syncs by itself:** when the Kobo reconnects to Wi-Fi, everything you did offline goes to Trove in one go: reading status and ratings, plus where you are in every downloaded book, without opening each book or tapping Sync now. A short note says what was sent. Changes still waiting go up even if the Wi-Fi blinked a minute ago.

## 3.33.0

- **Faster browsing:** covers you've just seen stay in memory, already shrunk to their tile, so paging back and forth and reopening a library no longer decodes every picture again. The next batch of a big library is fetched in the background before you reach it.
- **Sync status in the header** of Home (both the bookshelf and the dashboard): Synced, "3 waiting", or Offline. Tap it to sync now.
- **Big Next chapter button** on manhwa and manga series: "Read Ch. 12" downloads the chapter first when it isn't on the Kobo yet, and says how many chapters ahead are ready on the Kobo.
- **One hold menu on every cover:** Read, Details, Download or Remove, Mark read (and Open series). On a series cover: Read next chapter, Download, Remove, Mark series read. Books on the home bookshelf also get Mark read.
- **Storage line on Home** ("4.2 GB free · 312 chapters · 18 books"). Tap it for what's using space and the clean-up tools.
- **Send to Kobo:** books you pick on the web with "Send to Kobo" download at the next sync (needs Trove 0.35.72).

## 3.32.0

- **Recently updated** sort for manga and comic libraries: the series that got a new chapter most recently comes first. Pick it from the sort menu at the top of the library (needs Trove 0.35.70).

## 3.31.1

- Updating the plugin is sturdier: files that haven't changed are copied from the installed plugin instead of downloaded again, and each download is tried up to 4 times before the update gives up. A short Wi-Fi drop used to stop the whole update with "HTTP wantread".

## 3.31.0

- Uninstalling SimpleUI, Bookshelf or another start-page plugin no longer leaves Trove thinking it is still there. If KOReader's "Start with" setting points at a plugin that is gone, Trove sets it back to the file browser and opens Trove Home as usual.

## 3.30.1

- End of a manhwa chapter, online: looking up the next chapter now happens in the background (with a "Looking for the next chapter…" note) instead of on the screen thread, the same way the rest of the plugin talks to the server. A slow or dropped Wi-Fi connection can no longer freeze KOReader there.
- A chapter that only exists on its source site now shows "Online only: no file on Trove yet" and explains how to get it, instead of "Can't open this format".

## 3.30.0

- The interface font you pick (Settings → Fonts) now shows on Trove's own screens too: the Bookshelf, the dashboard tiles, book and series pages. They asked for Noto Serif / Noto Sans by name, so the font change never reached them. It applies right away; KOReader's own menus still switch after a restart.

## 3.29.0

- Remove downloads from the Kobo: long-press any book or folder on the Bookshelf (a manhwa series folder, or Manhwa itself) for Read / Remove from this Kobo. A Trove series page also has "Remove downloaded chapters". Asks first, says how much space it frees, marks read chapters read in Trove before deleting, and tidies empty folders, history and collections. Everything stays in Trove.

## 3.28.0

- Home dashboard: each section shows two rows of covers instead of one, so you page through fewer screens. Settings → Home → Rows per section picks 1, 2 or 3.

## 3.27.0

- Manhwa and comics: reaching the end of a chapter marks it finished (even offline; Trove hears about it next time there's Wi-Fi) and opens the next chapter that's already on the Kobo, with no Wi-Fi needed. If the next one isn't downloaded yet, it says so; online it still downloads it as before.

## 3.26.0

- After each update, the plugin clears out anything that could keep it failing (once, about 20 seconds after start):
  - a second copy of the plugin in KOReader's plugins folder (an old zip unzipped next to the new one) is switched off by renaming it, keeping the newer copy, since two copies fight over every event;
  - files an older version had that this one no longer ships;
  - a half-finished update;
  - unfinished downloads and broken covers (fetched again when shown);
  - settings left in a shape older versions used.
- New **Repair the plugin** (Help & about, and the Trove menu): runs the full cleanup, also checks every saved cover and list, downloads every plugin file again from Trove, then offers a restart.
- Updates are safer: the files being replaced are kept aside until every new file is in place, and put back if a move fails, so an update can't leave a mix of two versions.

## 3.25.0

- Cover grids show straight away with the covers already on the Kobo. Missing covers download in the background (this page's and the next page's, in one go) and fill in when they arrive. Before, each missing cover was downloaded while the screen waited, which froze page turns on a slow connection.
- If you've moved on to another page before they arrive, the old page isn't redrawn.
- Memory is handed back as you browse: a little after every redraw, and a full pass every few redraws in short slices that wait until you stop tapping. Image memory is invisible to Lua's collector, so before this it could pile up until the Kobo ran out.
- A closed cover grid lets go of its images right away.
- Saved covers are capped: past 800, the least recently used are deleted until 600 remain (checked in the background a minute after start).

## 3.24.0

- Fixes the crash with the bomb screen ("cannot allocate memory for new bb") while browsing covers. Covers are now saved at about 40% of the screen's width instead of full size, which uses roughly a quarter of the memory per cover. The old full-size covers are cleared out the first time, and the small ones come down as you browse.
- When a Trove screen redraws (next page, refresh, switching layouts), the old screen's images are released right away instead of waiting for Lua's garbage collector, which doesn't see image memory and let it pile up.

## 3.23.2

- Only one background job runs at a time; the rest wait their turn. Each is a full copy of KOReader in memory, and several at once next to an open book and other plugins could run the Kobo out of memory and force a restart.
- If the Kobo can't start a background job (usually memory is short), Trove now skips it. Before, it did the work on the main screen instead, which froze KOReader until the downloads or server calls finished.
- A server call that timed out is no longer tried a second time, which had doubled the wait whenever the server was slow.

## 3.23.1

- Trove Home only steps aside when another plugin's start screen is actually on (SimpleUI's "Start with Home Screen", which it keeps in KOReader's own Start with setting). Having SimpleUI installed with its start screen off no longer stops Trove Home from opening.

## 3.23.0

- Works alongside SimpleUI and other plugins that draw their own start page. When one is installed, Trove Home no longer opens by itself or after every book (that fought SimpleUI's own home screen). Trove says so once; you can still turn “Open Trove Home when KOReader starts” back on in Trove settings.
- Trove's start-up jobs (saying hello to the server, sending saved highlights, checking kept-up-to-date series, the update check) now run once per KOReader session instead of every time the file browser opens, and at most every 2 minutes when Wi-Fi reconnects.
- Behind-the-scenes calls to Trove (hello, highlights and status on closing a book, the offline outbox) give up after a few seconds instead of a minute or more, and don't retry, so a slow or unreachable server can't freeze the Kobo. Anything that fails is kept and sent later.
- Only one background download queue runs at a time across the whole session, and every part of Trove shares one settings file, so changes no longer overwrite each other.

## 3.22.1

- Select → Download no longer locks up the Kobo. The chosen books download in the background one at a time, so you can keep browsing, and each cover gets its downloaded mark as it arrives. If starting the downloads fails, Trove says why instead of crashing.

## 3.22.0

- Books already on the Kobo stand out in the library, search, shelf and series grids. Settings → Downloads → "Mark books on this Kobo" picks a coloured outline (the default), a small star, a download badge, or nothing. The mark uses the Bookshelf colour (Plum for purple), and appears as soon as a download finishes.

## 3.21.1

- The dashboard (now reading, recently added, discover, stats) is the Bookshelf's next page: swipe or tap › past the last Bookshelf page to open it, and swipe back or tap ‹ on its first page to return. The Bookshelf stays the start page and only shows what's on the Kobo, so it works offline.

## 3.21.0

- **A prettier Bookshelf start page.** The book you're reading sits in a soft coloured panel with a shadowed cover, serif title, italic author, a series pill and a rounded progress bar with time left. Tabs are a rounded pill, the grid has a heading with a count, folders look like little stacks with "12 books" under them, and the footer has round buttons. Books without a cover get a made-up one: the title in serif on a deep colour picked from the title.
- Colour on the Clara Colour and other colour screens: Settings → Home → Bookshelf colour picks Teal, Plum, Rust or Ink. Black-and-white screens show the same design in greys.

## 3.20.0

- **Select.** Library, search, shelf, series and chapter grids have a Select button beside the list/grid switch. Tap covers to choose them (or Select page), then Download. A chosen series downloads every book or chapter of it that isn't on the Kobo yet.
- Downloading one book no longer opens it straight away: it stays on the book's page, which now says Read. Settings → Downloads → "Open books after downloading" brings the old way back. "Download and read" and moving on to the next chapter still open it.
- A slow or dropped connection no longer fails with "Search failed: wantread". Trove tries once more, and if it still can't reach the server it says so in words.

## 3.19.1

- Deleted chapters count as read. Before Trove deletes a finished chapter (moving on to the next one, Clean up read chapters, or making room), it tells Trove the chapter is read. Without Wi-Fi it's kept on the Kobo and sent when you're back online.

## 3.19.0

- **Bookshelf start page.** Home opens as a bookshelf: the book you're reading on top (cover, title, author, series, progress, time left), tabs for Home, Recent, Series and Favorites, and folder and book cards with covers. It only reads the Kobo, so it's fast and works offline. Hold a book for its details. ▦ opens the full Trove dashboard, and Settings → Home → Starting layout switches to Tiles or Shelves. With Trove set to open when KOReader starts, it can replace other start-page plugins.
- **Fonts** (Settings → Fonts): pick KOReader's interface font and the default reading font, and copy the fonts your admin added on the web to the Kobo ("Get fonts from Trove"). A new interface font needs a restart, which Trove offers.
- Rounded corners are back on tiles and cards.
- A finished book says "Finished" instead of "0 left".

## 3.18.1

- The ☰ menu says "Back to book" only when you opened Trove from inside a book. From Home it says "Continue reading" and opens your last book.

## 3.18.0

- **Book series say books.** "Download the whole series" on a book is now "Download all books in <series>", and the note afterwards counts books. When the series has only that one book in your Trove library, it says so instead of talking about chapters. The series menu and keep-up-to-date wording also say books for book series.

## 3.17.0

- **Sync means sync.** The cloud button on Home (and Sync in the menu) now syncs reading progress both ways for every Trove book on your Kobo, then checks for new chapters and refreshes Home. Whichever side you read last wins: what you read on the Kobo goes to Trove, and a book you read further or marked finished on the web is updated on the Kobo (it opens at the web spot next time). The book that's open is only sent, never moved. A short note says how many went each way.

## 3.16.0

- **Pick up where you left off on the web.** The first time you open a Trove book on the Kobo, the plugin asks Trove how far you got in the web reader and jumps there, with a short "Picked up where you left off" note. This only happens while you're still on the first page, so it never moves you once you've started reading on the Kobo. It's checked in the background.
- Safer: the one-time folder move never runs from a background task, and Recently added asks for fewer books at once.

## 3.15.0

- **Recently added fills its page.** On Home, Recently added now holds what was added in the last week (always at least a few), and a page with room left over shows more rows of covers instead of empty space. Recently added gets the extra rows first. Tap the title for the whole list.

## 3.14.0

- **Books in a series go under Series/.** A book in a series downloads to `Series/<series title>/`, and one that isn't in a series goes to `Standalone/`. Manhwa chapters still go to `Manhwa/<series>/`. With a library folder set, the same layout sits inside it.

## 3.13.0

- **No more Trove folder.** Downloads go straight into the e-reader's storage (/mnt/onboard on a Kobo): `Manhwa/<series>/`, `<series>/` and `Standalone/` sit at the top level, next to your other books. The first time the plugin runs, everything in the old `Trove/` folder moves up one level (reading history and collections follow). A file that already exists in the new place is left where it was, and the Trove folder is removed once it's empty.
- Cleaning up finished chapters only looks in Trove's chapter folders (`Manhwa/` and each library's own folder), never the rest of storage.

## 3.12.1

- **Back to the file browser from Home.** A folder button at the top of Trove Home (next to search) closes Home and shows KOReader's file browser. In the Trove menu (≡) the same thing is now called "File browser".

## 3.12.0

- **Books sorted by series.** By default a book now downloads to `Trove/<Series>/`, or `Trove/Standalone/` when it isn't part of a series. Comics, manga and manhwa still go to `Trove/Manhwa/<Series>/`. A library folder set in Trove keeps the same layout inside it. Books already on the Kobo stay where they are.

## 3.11.1

- **Downloads into a new library folder work.** When a library's folder (set in Trove or on the Kobo) didn't exist yet, downloads failed with "No such file or directory". The folder is now made first.

## 3.11.0

- **Trove's own look.** A new default style, "Trove (square, serif)": square corners and thin black frames, titles and big numbers in serif, section headings in small capitals with a rule underneath, a black Resume bar with a ribbon bookmark, book pages with the cover standing off the page on a solid shadow, tags as a catalogue line and the description in serif. Library grids, the Trove menu, settings and the sync sheet follow it. The rounded styles (Outline, Soft, Ink) are still under Settings → Home → Tile style.

## 3.10.4

- **Downloads land on the Kobo's storage again.** After a fresh KOReader install (no home folder set yet), books and chapters were saved inside KOReader's own folder, `.adds/koreader/Trove`. They now go to `/mnt/onboard/Trove`, and anything already saved in the old place is moved there once, with your progress and Trove's record of each file kept. A folder you picked yourself under Settings → Downloads is left as it is.

## 3.10.3

- **Resume and book pages open straight away.** Home used to bring itself up to date on the main screen right after it opened, so a tap on Resume or a book waited until every list and cover had come back from Trove. That now happens in a separate process and Home redraws when it's done. A book's page opens at once from what's saved on the Kobo and fills in missing details, covers and similar books a moment later. Checking followed series and topping up chapters ahead also ask Trove in the background.

## 3.10.2

- **Never fills the Kobo.** Before every download Trove checks free space and keeps at least 1 GB free (a Kobo that runs out of space crashes and can reset itself). When space runs short it deletes finished chapters first (they stay in Trove, with your progress); if that's not enough it stops and says how much is free. Switch: Settings → Downloads → “Make room when storage is nearly full”. The Download folder row shows the free space.
- “Delete a chapter once I move on to the next” is now on by default.

## 3.10.1

- **No more freezing after a chapter.** Chapters kept ahead (Next 5 / Next 10) and series kept up to date now download in a separate process, one at a time, while you keep reading. Before, closing a chapter downloaded the next ones on the main screen, which froze KOReader until they were all done. A small note says when they've arrived.

## 3.10.0

- **A folder for each library.** Trove's web settings (Settings → KOReader → Where each library saves) set a folder inside the Trove folder for each of your libraries, for example Books or Webtoons. On the Kobo, Settings → Downloads → Folder for each library shows where each library saves, and lets you pick any folder on the device instead ("Use Trove's setting" goes back to the web default). Comics still get a folder per series inside it. "Tidy chapter files into series folders" moves chapters already on the device to the new place.

## 3.9.1

- **Trove icon in a book opens the sync sheet.** In a book, tapping the Trove icon in the top menu now shows this book's sync sheet straight away. The sheet has a new “Trove Home ›” link at the bottom. In the file browser the Trove tab is unchanged.

## 3.9.0

- **Edit Home.** Menu → Customize (or Home settings → Customize Home) shows your Home tiles with a ✕ on each. Tap a tile to select it, then move it earlier or later (‹ ›), make it S, M or L, or remove it. “+ Add a widget” opens a sheet with every widget, by kind: Not on Home, Reading, Stats, Library, Device and Decor, four to a page with a preview of each. New widgets: Today (time read today), New chapters, Want to read, Go to (libraries, series, shelves, highlights), Clock (time, date, battery), Calendar page and Empty space. Done saves it; Reset goes back to the usual layout.
- **Shortcut.** Settings → Opening Trove → Shortcut: hold the top-left corner (in books), tap the bottom-right corner, two-finger tap top right, tap the top-right corner (in books), or no shortcut. It says what a spot does now before you take it, and gives it back when you choose another.
- **Tap Continue reading.** Home settings has a switch for the big Continue reading card: on opens the book, off opens its page.
- Small tiles that are too short now drop their extra lines (names, pace, free space) instead of running past the edge.

## 3.8.0

- **Sync books Trove didn't download.** A book you copied onto the Kobo yourself (or a different copy of one that's in Trove) can now sync too. While reading, open the menu → “Trove: sync this book” (or give it a gesture: it's in the gesture actions as “Trove: sync this book”). The sheet shows whether it's linked to Trove, where you are here and on Trove, and has Sync now, Open in Trove and an Auto-sync switch for every book. If Trove doesn't know the file yet, Match and sync suggests the Trove book (from the title, or the series and chapter in a name like “Series - Ch.47 [..].cbz”) or lets you search; once you pick it, its progress, finished status and highlights land on that Trove book. If Trove is further along than this copy, it asks whether to jump there.
- **Link everything at once.** Settings → Sync status → “Link books already on this Kobo” looks through the books on the device, shows the likely Trove match for each one Trove doesn't recognise (the confident ones ticked already), and links the ones you leave ticked.

## 3.7.0

- **Book page.** Tapping a book that isn't on the Kobo (or holding any cover) opens its own page: the cover, title, authors, year, publisher and series; five stars you tap to rate it; its genres; how far you are and a status dropdown (Unread, Want to read, Reading, Finished, Did not finish); a Download (EPUB) or Read button; the description (tap for all of it); and three rows of covers to flip through: Similar books, More by author and More in series. The ⋯ button has the rest (download only, next in series, the whole series, remove from this device, download folder).
- **Shelves layout for Home.** Home settings → Starting layout → Shelves swaps the tiles on page 1 for plain lines: Today, Past 7 days, Day streak, Library and On device along the top; Continue reading cards with ‹ ›; a Discover row of covers (shuffle, ‹ ›); and a Browse list (In progress, On device, Libraries, All books, Authors, Series, Shelves, Want to read, Highlights).

## 3.6.0

- **New menu.** The ☰ button on Home opens a sheet with your name, server and last sync; Sync now, Customize and Back to book (or Search) tiles; a Go to grid (Library, Libraries, Series, Shelves, Want to read, Highlights, On device) with counts; and Settings, Sync status and Help & about.
- **Settings pages.** Settings are now card pages with switches: Opening, Sync, Home, Downloads and Comics, plus your account. Sync status shows changes waiting, the last sync and the series you keep up to date (each with its own switch).
- **Home look.** Home settings → Tile style (Outline, Soft or Ink), Interface size (1.0x, 1.1x, 1.2x), covers per row, which sections show, and Reset Home.
- **Series pages.** A series opens with its covers stacked, “1 of 7 read · 3 in progress” with a bar for each book, “Up next · Book 6” with Continue (or Start) and where you left off, then the reading order as a numbered cover grid. Download all, Download unread and Keep up to date sit in the toolbar (under More when they don't fit).
- **Series browse.** The Series count on Home opens a cover grid of every series, with how many books each has.

## 3.5.0

- **New library browse screen.** Libraries, shelves, series and search results open in a redesigned cover grid: a header with Wi-Fi, battery, time, search and menu; Sort, Filter and Library dropdowns; a list/grid switch; three rows of covers with a progress bar, “24% · Wednesday” or “Read · Jun 2026” under each, and a black corner tick on finished books; an A–Z bar on the right to jump by letter (title sorts); and a footer with the current letter and “17 of 42” (tap it to type a page).
- **Discover: all libraries.** Browse every library at once from the Trove library menu, or switch library from the grid's Library dropdown.

## 3.4.0

- **Tile dashboard Home.** Page 1 of Home is now a tile layout: a greeting with the date, Wi-Fi, battery and time; a big “Continue reading” card with Resume; your reading streak; this week's reading chart; your yearly goal and pace; quick buttons (Wi-Fi, frontlight, sync followed series, refresh); what else you're reading; a card for the last chapter or book you finished; a highlight of the day; Discover (tap shuffle for new picks) and Recently added; and Library, Authors, Series and On device counts. The section pages follow after it. Turn it off with Home settings → “Dashboard tiles on page 1”.

## 3.3.0

- **Download chapters ahead.** A comic series' “Download chapters…” (and “Download chapters ahead…” on a chapter's sheet) offers the next 5, the next 10, all chapters ahead, or the whole series. Picking 5 or 10 keeps that many unread chapters on the Kobo: each time you close a chapter, Trove tops it back up.
- **Called chapters.** Chapters show as “Chapter 12: Name” (or “Volume 3”, “Side story 2”) in series lists, covers, the chapter sheet and Home, rather than their raw file titles.
- **Tidy folders.** Comics download to Trove/Manhwa/<series>/ as “Chapter 012 - Name.cbz”. Chapters already on the Kobo move there once, with their reading progress and history (or use “Tidy chapter files into series folders” in Trove settings).

## 3.2.0

- **Works offline.** Marking a book Want to read, rating it, finishing it and sending highlights no longer need Wi-Fi. Changes made offline wait on the Kobo and go to Trove the next time it's online. The Trove tab shows “Send N changes made offline” while any are waiting.
- **Free up space.** “Clean up read chapters” (Trove tab, or Trove settings) shows how many finished chapters are on the Kobo and the space they take, and deletes them. They stay in Trove with your progress. Optional: “Comics: delete a chapter once I move on to the next”. The book sheet also has “Remove from this device”.
- **Covers in search and series.** Search results open as a cover grid. Series pages can too (“Show as covers”, or “List” to go back); book series start as covers and comic series as a list.
- **Shelves & reading lists** in the library, each as covers in its own order, with “Download all” for what isn't on the Kobo yet.
- **Book sheet:** shows “Book 2 of …”, the start of the description, and a “Next: …” button for the next book or chapter.
- **Faster Home.** Home opens straight away from what it saved last time, then updates itself. Turn it off under Trove settings → Home.

## 3.1.0

- **Manhwa in colour on colour Kobos.** Shrunk comic pages kept only grey before. On a colour screen (Libra Colour, Clara Colour) they now keep their colours. Turn it off under Trove settings → “Comics: keep colour on colour screens”. “Redownload my comics in colour” fetches chapters you already have again.
- **Libraries as covers.** A library opens as a cover grid, like Trove's web library. Swipe to turn pages. **Sort** by title, recently added, published date, series or random. **Filter** by unread, reading, finished, want to read, on this device, or genre. Each library remembers its choice, and **List** switches back to the text list.

## 3.0.0

One plugin in place of BookOrbit, SimpleUI and Bookshelf.

- **Whole series:** a series now starts with “Download all” and “Download unread”, and the book sheet has “Download the whole series”. Downloads run one after another with a count.
- **New chapters on their own:** series you download (or mark “Keep up to date”) get their new chapters when KOReader starts on Wi-Fi, when Wi-Fi connects, or from “Check for new chapters”. Never in the middle of a book.
- **Dashboard Home**, like Trove's web Home: date and time, a big “Now reading” card with progress and Continue, stat cards (day streak, yearly goal, time read this week), quick actions (Wi-Fi, light, new chapters, refresh), progress bars under covers, and your pinned Trove shelves as rows.
- **Colour:** Trove red for progress bars, badges and labels on colour screens.
- **Rate and mark from the device:** hold a cover (or open the book sheet) to rate it 1–5 stars or add it to Want to read.
- **Highlights tab:** every highlight and note you've made in Trove or KOReader; tap one to open its book.
- Every new Home block can be switched off under Trove settings → Home sections.

## 2.5.1

- The device checks in with Trove as soon as KOReader starts on Wi-Fi (and on Test connection), so it shows under Users and KOReader & Kobo without opening Trove Home first.

## 2.5.0

- Shows up under Settings → KOReader & Kobo in Trove with its device name and plugin version, so you can see every device, when it last synced and what it last read.
- File naming set in Trove: save downloads straight in the Trove folder or in a folder per author or series, and name files by title, "01.00 - Title" or "Author - Title".
- Audiobooks stay out of search results (Trove setting).

## 2.4.1

- https:// servers go through KOReader's own web client, the same one its OPDS and progress-sync use.

## 2.4.0

- Faster manhwa: chapters download with their pages shrunk to your screen's width and in grayscale, so page turns and scrolling no longer wait on huge colour images. (Tools → Trove settings to turn it off.)
- Downloaded chapters show the series cover (in the file browser, history and SimpleUI) instead of their first page.
- Tapping a book that isn't on the device opens a download sheet: format and size, where it will be saved and the file name, with Download and read, Download only, Details and Change download folder. Switch the sheet off in Trove settings to download straight away.

## 2.3.0

- Fixed: a server address typed without http:// (like 192.168.1.10:11881) made every request fail with "invalid host 'nil'", leaving Home empty. Addresses are now completed automatically.
- Works without Wi-Fi: Home, Library lists and series open with what was there last time, and say they're offline. Books you've downloaded open as always.
- If Trove can't be reached, Home now says why instead of showing empty shelves. New "Test connection to Trove" in Trove settings checks the server and the device's key.
- Customize Home: choose which sections show (Continue reading, New chapters, Recently added, Want to read) and how many covers per row.
- Covers load on home networks that KOReader thinks are "offline" (no internet, but Trove is reachable).

## 2.2.0

- Library now browses your Trove: pick a library, then a book or a series (A–Z) and its chapters. Tap to download and read. Your device's own files are under "Files on this device".
- A Trove tab with the Trove logo in KOReader's top menu (in the file browser and while reading): Trove Home, Browse, Search, Files on this device and settings.
- The Trove logo on Trove Home and in Trove's lists.
- History and Files work from inside a book too.

## 2.1.0

- Manhwa and webtoons read as one continuous vertical strip: fit to width, no gaps between pages. Trove spots webtoon chapters by their tall pages; set any series to vertical, right to left (manga) or left to right from Tools → Trove → reading mode.
- At the end of a chapter the next one opens by itself (downloading it from Trove first). Turn it off in Tools → Trove, or use "Next chapter" any time.

## 2.0.0

- Trove Home: a home screen with Continue reading, New chapters and Recently added from your Trove, as covers. Tap a book to download it and start reading; books already on the device open straight away.
- A tab bar (Home, Library, Search, History, Trove menu) and a slim status bar with the time, battery and Wi-Fi.
- Sign in once with your Trove account (or download the plugin from Trove already signed in). Progress sync is set up for you, no separate sync password needed.
- Updates itself: checks your Trove server once a day and installs new versions from inside KOReader.
- Still sends highlights and reading status to Trove.
