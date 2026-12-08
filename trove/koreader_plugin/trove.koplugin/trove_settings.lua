--[[ The ☰ menu sheet and the Settings pages, as card screens (trove_page.lua).

Added to the Trove plugin object by main.lua:
    require("trove_settings")(Trove, env)
where env carries what lives in main.lua (HOME_SECTIONS, VERSION, helpers).
]]
local NetworkMgr = require("ui/network/manager")
local UIManager = require("ui/uimanager")
local _ = require("gettext")
local T = require("ffi/util").template

local TrovePage = require("trove_page")

return function(Trove, env)

local SIZES = { 1.0, 1.05, 1.1, 1.15, 1.2 }
local STYLES = { { "outline", _("Outline") }, { "soft", _("Soft") }, { "ink", _("Ink") } }
local COLS = { 0, 3, 4, 5, 6 }

local function host(url)
    return (tostring(url or ""):gsub("^%a+://", ""):gsub("/.*$", ""))
end

local function ago(t)
    if not t then return nil end
    local s = os.time() - t
    if s < 60 then return _("just now") end
    if s < 3600 then return T(_("%1 min ago"), math.floor(s / 60)) end
    if s < 86400 then return T(_("%1 h ago"), math.floor(s / 3600)) end
    return os.date("%b %d", t)
end

--- A switch that reads and flips one plugin setting.
function Trove:flag(key, default_on)
    if default_on then return self.settings:nilOrTrue(key) end
    return self.settings:isTrue(key)
end

function Trove:flipFlag(key, default_on)
    if default_on then self.settings:flipNilOrTrue(key) else self.settings:flipNilOrFalse(key) end
    self.settings:flush()
end

function Trove:openPage(fields)
    local page = TrovePage:new(fields)
    UIManager:show(page)
    return page
end

--- Tile style and interface size, applied before Trove screens are drawn.
function Trove:applyLook()
    require("trove_bento").setStyle(self.settings:readSetting("tile_style") or "outline",
        self.settings:readSetting("ui_size") or 1)
end

function Trove:lastBook()
    local ok, hist = pcall(require, "readhistory")
    if not ok or not hist then return nil end
    pcall(function() hist:reload() end)
    for _, h in ipairs(hist.hist or {}) do
        if h.file and require("libs/libkoreader-lfs").attributes(h.file, "mode") == "file" then return h end
    end
end

-- The ☰ sheet --------------------------------------------------------------------------

function Trove:showHomeMenu()
    self:applyLook()
    local name = self.settings:readSetting("username") or _("Trove")
    name = name:gsub("^%l", string.upper)
    local page
    local function go(fn) return function() page:onClose() fn() end end
    page = self:openPage{
        title = name,
        subtitle = self.api:isConnected() and (host(self.api:server())
            .. (self.last_sync and (" · " .. T(_("Synced %1"), ago(self.last_sync))) or "")) or _("Not signed in"),
        status = true, closable = true,
        on_search = go(function() self:showSearch() end),
        make = function()
            local waiting = self.api:pending()
            local c = self.home_counts or {}
            local last = self:lastBook()
            local tiles = {
                { icon = "sync", title = _("Sync now"),
                  sub = waiting > 0 and T(_("%1 waiting"), waiting) or _("Up to date"),
                  on_tap = go(function() self:syncNow() end) },
                { icon = "grid", title = _("Customize"), sub = _("Home settings"),
                  on_tap = function() self:showHomeSettings() end },
            }
            if last then
                table.insert(tiles, { icon = "book", title = _("Back to book"),
                    sub = (last.text or last.file:match("([^/]+)$") or ""):gsub("%.%w+$", ""),
                    on_tap = go(function() self:closeHome() self:openFile(last.file) end) })
            else
                table.insert(tiles, { icon = "search", title = _("Search"), sub = _("Your Trove"),
                    on_tap = go(function() self:showSearch() end) })
            end
            return {
                { kind = "tiles", tiles = tiles },
                { kind = "label", text = _("Go to") },
                { kind = "grid", cells = {
                    { icon = "library", label = _("Library"), count = c.library,
                      on_tap = go(function() self:showLibraryItems({ id = nil, name = nil }) end) },
                    { icon = "shelves", label = _("Libraries"), count = c.libraries,
                      on_tap = go(function() self:showLibrary() end) },
                    { icon = "layers", label = _("Series"), count = c.series,
                      on_tap = go(function() self:showAllSeries() end) },
                    { icon = "folder", label = _("Shelves"), on_tap = go(function() self:showShelves() end) },
                    { icon = "bookmark", label = _("Want to read"), on_tap = go(function() self:showWantToRead() end) },
                    { icon = "quote", label = _("Highlights"), on_tap = go(function() self:showHighlights() end) },
                    { icon = "device", label = _("On device"), count = c.here,
                      on_tap = go(function() self:showLocalFiles() end) },
                } },
                { kind = "card", items = {
                    { icon = "sliders", title = _("Settings"), sub = _("Opening, sync, Home, downloads, comics"),
                      on_tap = function() self:showSettings() end },
                    { icon = "pulse", title = _("Sync status"),
                      sub = waiting > 0 and T(_("%1 waiting"), waiting) or _("Nothing waiting"),
                      on_tap = function() self:showSyncStatus() end },
                    { icon = "help", title = _("Help & about"), sub = T(_("Version %1"), env.VERSION),
                      on_tap = function() self:showAbout() end },
                } },
            }
        end,
    }
end

--- Send offline changes, fetch new chapters, then redraw Home.
function Trove:syncNow()
    NetworkMgr:runWhenOnline(function()
        pcall(self.flushOutbox, self)
        pcall(self.syncFollowedSeries, self, true)
        self.last_sync = os.time()
        if self.home then self:refreshHome() end
    end)
end

-- Settings -------------------------------------------------------------------------------

function Trove:showSettings()
    self:applyLook()
    self:openPage{
        title = _("Settings"), subtitle = _("Trove"),
        footer_note = T(_("Trove for KOReader %1"), env.VERSION),
        make = function()
            local look = {}
            for _, st in ipairs(STYLES) do
                if st[1] == (self.settings:readSetting("tile_style") or "outline") then table.insert(look, st[2]) end
            end
            table.insert(look, (string.format("%.2fx", self.settings:readSetting("ui_size") or 1):gsub("0x$", "x")))
            local waiting = self.api:pending()
            return {
                { kind = "card", items = {
                    { icon = "door", title = _("Opening Trove"),
                      sub = (self:flag("start_with_home", true) and _("Home when KOReader starts") or _("File browser first"))
                          .. " · " .. (self:flag("home_after_book", true) and _("Home after a book") or _("stay in files")),
                      on_tap = function() self:showOpeningSettings() end },
                    { icon = "sync", title = _("Sync"), sub = _("Offline changes, new chapters, series kept up to date"),
                      on_tap = function() self:showSyncStatus() end },
                    { icon = "grid", title = _("Home"), sub = table.concat(look, ", "),
                      on_tap = function() self:showHomeSettings() end },
                    { icon = "download", title = _("Downloads"), sub = self:downloadDir(),
                      on_tap = function() self:showDownloadSettings() end },
                    { icon = "layers", title = _("Comics"), sub = _("Reading direction, next chapter, colour"),
                      on_tap = function() self:showComicSettings() end },
                } },
                { kind = "label", text = _("Account") },
                { kind = "card", items = {
                    { icon = "user", title = self.settings:readSetting("username") or _("Not signed in"),
                      sub = self.api:isConnected() and host(self.api:server()) or _("Tap to sign in"),
                      on_tap = function() self:showConnectDialog() end },
                } },
                { kind = "label", text = _("Help") },
                { kind = "card", items = {
                    { icon = "pulse", title = _("Sync status"),
                      sub = waiting > 0 and T(_("%1 changes waiting"), waiting) or _("Nothing waiting"),
                      on_tap = function() self:showSyncStatus() end },
                    { icon = "help", title = _("About & updates"), sub = T(_("Version %1"), env.VERSION),
                      on_tap = function() self:showAbout() end },
                } },
            }
        end,
    }
end

function Trove:showOpeningSettings()
    self:openPage{
        title = _("Opening Trove"), subtitle = _("Settings"),
        make = function()
            return {
                { kind = "card", items = {
                    { icon = "door", title = _("Open Trove Home when KOReader starts"),
                      toggle = self:flag("start_with_home", true),
                      on_tap = function() self:flipFlag("start_with_home", true) end },
                    { icon = "book", title = _("Back to Trove Home after closing a book"),
                      toggle = self:flag("home_after_book", true),
                      on_tap = function() self:flipFlag("home_after_book", true) end },
                    { icon = "history", title = _("Show the saved Home first, then update it"),
                      sub = _("Opens instantly, even without Wi-Fi"),
                      toggle = self:flag("home_saved_first", true),
                      on_tap = function() self:flipFlag("home_saved_first", true) end },
                } },
                { kind = "info", text = _("You can also open Trove Home from the KOReader menu, or give it a gesture in KOReader's Gesture manager (Trove Home is listed under General).") },
            }
        end,
    }
end

function Trove:showHomeSettings()
    self:applyLook()
    local page
    local function redraw_home()
        self:applyLook()
        if self.home then self:refreshHome() end
    end
    page = self:openPage{
        title = _("Home"), subtitle = _("Settings"),
        make = function()
            local style = self.settings:readSetting("tile_style") or "outline"
            local style_i, size_i, cols_i = 1, 1, 1
            for i, st in ipairs(STYLES) do if st[1] == style then style_i = i end end
            for i, sz in ipairs(SIZES) do if math.abs(sz - (self.settings:readSetting("ui_size") or 1)) < 0.001 then size_i = i end end
            for i, n in ipairs(COLS) do if n == (self.settings:readSetting("home_cols") or 0) then cols_i = i end end
            local sections = {}
            for _, sec in ipairs(env.HOME_SECTIONS) do
                table.insert(sections, { title = sec.label, toggle = self:sectionOn(sec.key), on_tap = function()
                    local on = self.settings:readSetting("home_sections") or {}
                    on[sec.key] = not self:sectionOn(sec.key)
                    self.settings:saveSetting("home_sections", on)
                    self.settings:flush()
                    redraw_home()
                end })
            end
            table.insert(sections, { title = _("Hide empty sections"), toggle = self:flag("hide_empty_sections", false),
                on_tap = function() self:flipFlag("hide_empty_sections", false) redraw_home() end })
            return {
                { kind = "label", text = _("Look") },
                { kind = "card", items = {
                    { segments = { _("Tiles"), _("Shelves") },
                      selected = (self.settings:readSetting("home_layout") == "classic") and 2 or 1,
                      title = _("Starting layout"), sub = _("How the first page of Home is laid out"),
                      on_pick = function(i)
                          self.settings:saveSetting("home_layout", i == 2 and "classic" or "tiles")
                          self.settings:flush()
                          redraw_home()
                      end },
                    { segments = { _("Outline"), _("Soft"), _("Ink") }, selected = style_i, title = _("Tile style"),
                      on_pick = function(i)
                          self.settings:saveSetting("tile_style", STYLES[i][1])
                          self.settings:flush()
                          redraw_home()
                      end },
                    { segments = { "1.0x", "1.05x", "1.1x", "1.15x", "1.2x" }, selected = size_i, title = _("Interface size"),
                      sub = _("Text and controls across Trove"),
                      on_pick = function(i)
                          self.settings:saveSetting("ui_size", SIZES[i])
                          self.settings:flush()
                          redraw_home()
                      end },
                    { segments = { _("Auto"), "3", "4", "5", "6" }, selected = cols_i, title = _("Covers per row"),
                      on_pick = function(i)
                          self.settings:saveSetting("home_cols", COLS[i] > 0 and COLS[i] or nil)
                          self.settings:flush()
                          redraw_home()
                      end },
                } },
                { kind = "label", text = _("What Home shows") },
                { kind = "card", items = sections },
                { kind = "card", items = {
                    { icon = "rotate", title = _("Reset Home"), sub = _("Back to the starting sections, tiles, outline and 1.0x"),
                      chevron = false, on_tap = function()
                          for _, k in ipairs({ "home_sections", "tile_style", "ui_size", "home_cols", "hide_empty_sections", "home_layout" }) do
                              self.settings:delSetting(k)
                          end
                          self.settings:flush()
                          redraw_home()
                          page:refresh()
                      end },
                } },
            }
        end,
    }
end

function Trove:showDownloadSettings()
    local page
    page = self:openPage{
        title = _("Downloads"), subtitle = _("Settings"),
        make = function()
            local found, bytes = self:readChapters()
            return {
                { kind = "card", items = {
                    { icon = "folder", title = _("Download folder"), sub = self:downloadDir(),
                      on_tap = function() self:chooseDownloadDir() end },
                    { icon = "download", title = _("Ask before downloading"), sub = _("Show the book's page first"),
                      toggle = self:flag("ask_before_download", true),
                      on_tap = function() self:flipFlag("ask_before_download", true) end },
                } },
                { kind = "label", text = _("Comics") },
                { kind = "card", items = {
                    { title = _("Shrink pages for this screen"), sub = _("Smaller files, faster page turns"),
                      toggle = self:flag("comic_eink", true), on_tap = function() self:flipFlag("comic_eink", true) end },
                    { title = _("Keep colour on colour screens"),
                      toggle = self:flag("comic_color", true), on_tap = function() self:flipFlag("comic_color", true) end },
                    { title = _("Delete a chapter once I move on to the next"),
                      toggle = self:flag("delete_read_chapters", false),
                      on_tap = function() self:flipFlag("delete_read_chapters", false) end },
                    { title = _("Redownload my comics in colour"), on_tap = function() self:redownloadComicsInColour() end },
                } },
                { kind = "card", items = {
                    { icon = "rotate", title = _("Clean up read chapters"),
                      sub = #found > 0 and T(_("%1 chapters, %2"), #found, env.human_size(bytes)) or _("Nothing to clean up"),
                      on_tap = function() self:cleanUpReadChapters() UIManager:scheduleIn(1, function() page:refresh() end) end },
                    { icon = "folder", title = _("Tidy chapter files into series folders"),
                      on_tap = function() self:tidyComicFilesNow() end },
                } },
            }
        end,
    }
end

function Trove:showComicSettings()
    self:openPage{
        title = _("Comics"), subtitle = _("Settings"),
        make = function()
            local meta = self:comicMeta()
            local blocks = {
                { kind = "card", items = {
                    { icon = "layers", title = _("Go to the next chapter at the end"),
                      toggle = self:flag("comic_auto_next", true),
                      on_tap = function() self:flipFlag("comic_auto_next", true) end },
                } },
            }
            if meta then
                local modes = { "auto", "webtoon", "rtl", "ltr" }
                local cur = 1
                for i, m in ipairs(modes) do if self:seriesMode(meta.series_id) == m then cur = i end end
                table.insert(blocks, { kind = "card", items = {
                    { segments = { _("Auto"), _("Vertical"), _("Right to left"), _("Left to right") }, selected = cur,
                      title = _("Reading direction for this series"), sub = _("Auto picks vertical for webtoon strips"),
                      on_pick = function(i) self:setSeriesMode(meta.series_id, modes[i]) end },
                } })
            else
                table.insert(blocks, { kind = "info", text = _("Open a comic chapter to set the reading direction for its series.") })
            end
            return blocks
        end,
    }
end

function Trove:showSyncStatus()
    local page
    page = self:openPage{
        title = _("Sync status"), subtitle = _("Settings"),
        make = function()
            local waiting = self.api:pending()
            local series = {}
            for sid, f in pairs(self:followedSeries()) do
                table.insert(series, { title = f.name or tostring(sid),
                    sub = type(f.ahead) == "number" and T(_("Keeps the next %1 chapters on the Kobo"), f.ahead)
                        or (f.ahead == "all" and _("Keeps every chapter ahead")) or _("Downloads new chapters"),
                    toggle = true, on_tap = function() self:setFollowSeries(sid, f.name, false, false) end })
            end
            table.sort(series, function(a, b) return a.title:lower() < b.title:lower() end)
            local blocks = {
                { kind = "card", items = {
                    { icon = "sync", title = _("Changes made offline"),
                      sub = waiting > 0 and T(_("%1 waiting: tap to send now"), waiting) or _("Nothing waiting"),
                      chevron = false, on_tap = waiting > 0 and function()
                          NetworkMgr:runWhenOnline(function() self:flushOutbox() page:refresh() end)
                      end or nil },
                    { icon = "cloud", title = _("Check for new chapters now"),
                      sub = self.last_sync and T(_("Last synced %1"), ago(self.last_sync)) or nil, chevron = false,
                      on_tap = function() self:syncNow() end },
                    { icon = "pulse", title = _("Test connection to Trove"), chevron = false,
                      on_tap = function() self:testConnection() end },
                    { icon = "book", title = _("Link books already on this Kobo"),
                      sub = _("Books you copied over yourself, so they sync too"),
                      on_tap = function() self:linkBooksOnDevice() end },
                } },
                { kind = "label", text = T(_("Series kept up to date (%1)"), #series) },
            }
            if #series > 0 then
                table.insert(blocks, { kind = "card", items = series })
            else
                table.insert(blocks, { kind = "info", text = _("Open a comic series and pick “Download…” or “Keep up to date” to have new chapters arrive on their own.") })
            end
            return blocks
        end,
    }
end

function Trove:showAbout()
    self:openPage{
        title = _("Help & about"), subtitle = T(_("Version %1"), env.VERSION),
        make = function()
            local update = self.settings:readSetting("update_available")
            return {
                { kind = "card", items = {
                    { icon = "download", title = update and T(_("Install update %1"), update) or _("Check for updates"),
                      sub = _("The plugin updates itself from your Trove server"), chevron = false,
                      on_tap = function() self:checkForUpdate(false) end },
                    { icon = "user", title = _("Signed in to"), sub = self.api:isConnected() and self.api:server() or _("Not signed in"),
                      on_tap = function() self:showConnectDialog() end },
                } },
                { kind = "info", text = _("Swipe or use the page buttons to turn pages. Hold a cover for its details. On Home, the ☰ button opens this menu and the magnifier searches your Trove.") },
            }
        end,
    }
end

end
