--[[ The ☰ menu sheet and the Settings pages, as card screens (trove_page.lua).

Added to the Trove plugin object by main.lua:
    require("trove_settings")(Trove, env)
where env carries what lives in main.lua (HOME_SECTIONS, VERSION, helpers).
]]
local InfoMessage = require("ui/widget/infomessage")
local NetworkMgr = require("ui/network/manager")
local Notification = require("ui/widget/notification")
local UIManager = require("ui/uimanager")
local _ = require("gettext")
local T = require("ffi/util").template

local TrovePage = require("trove_page")

return function(Trove, env)

local SIZES = { 1.0, 1.05, 1.1, 1.15, 1.2 }
local STYLES = { { "folio", _("Trove (square, serif)") }, { "outline", _("Outline") }, { "soft", _("Soft") }, { "ink", _("Ink") } }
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
    require("trove_bento").setStyle(self.settings:readSetting("tile_style") or "folio",
        self.settings:readSetting("ui_size") or 1)
    -- How covers of books already on the Kobo are marked in Trove's grids.
    local ok, Shelf = pcall(require, "trove_shelf")
    require("trove_grid").setMark{
        style = self.settings:readSetting("downloaded_mark") or "outline",
        color = ok and Shelf.accentColor(self.settings:readSetting("shelf_accent") or "teal") or nil,
        here = function(item) return self:localPath(item) ~= nil end,
    }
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
                { icon = "grid", title = _("Customize"), sub = _("Edit Home"),
                  on_tap = go(function() self:editHome() end) },
            }
            -- "Back to book" only when Trove was opened from inside a book;
            -- from Home it's "Continue reading" the last book instead.
            local open_doc = self.ui and self.ui.document and self.ui.document.file
            if open_doc then
                table.insert(tiles, { icon = "book", title = _("Back to book"),
                    sub = (open_doc:match("([^/]+)$") or ""):gsub("%.%w+$", ""),
                    on_tap = go(function() self:closeHome() end) })
            elseif last then
                table.insert(tiles, { icon = "book", title = _("Continue reading"),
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
                    { icon = "device", label = _("File browser"), count = c.here,
                      on_tap = go(function() self:showLocalFiles() end) },
                } },
                { kind = "card", items = {
                    { icon = "sliders", title = _("Settings"), sub = _("Opening, sync, Home, downloads, comics, fonts"),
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

--- Send offline changes, sync reading progress both ways, fetch new
--- chapters, then redraw Home.
function Trove:syncNow()
    if self.sync_now_running then return end
    NetworkMgr:runWhenOnline(function()
        self.sync_now_running = true
        pcall(self.flushOutbox, self)
        local msg = InfoMessage:new{ text = _("Syncing reading progress with Trove…"), timeout = 30 }
        UIManager:show(msg)
        local ok = pcall(self.syncProgress, self, function(sent, pulled, err)
            UIManager:close(msg)
            self.sync_now_running = false
            self.last_sync = os.time()
            self.sync_failed = err and true or false
            pcall(self.pullKoboQueue, self)
            local text
            if err then
                text = T(_("Couldn't sync reading progress: %1"), err)
            elseif sent + pulled == 0 then
                text = _("Reading progress is in sync with Trove.")
            else
                text = T(_("Reading progress synced: %1 sent to Trove, %2 updated from Trove."), sent, pulled)
            end
            UIManager:show(Notification:new{ text = text })
            if next(self:followedSeries()) ~= nil then pcall(self.syncFollowedSeries, self, true) end
            if self.home then self:refreshHome() end
        end)
        if not ok then
            UIManager:close(msg)
            self.sync_now_running = false
            if self.home then self:refreshHome() end
        end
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
                if st[1] == (self.settings:readSetting("tile_style") or "folio") then table.insert(look, st[2]) end
            end
            table.insert(look, (string.format("%.2fx", self.settings:readSetting("ui_size") or 1):gsub("0x$", "x")))
            local waiting = self.api:pending()
            return {
                { kind = "card", items = {
                    { icon = "door", title = _("Opening Trove"),
                      sub = (self:flag("start_with_home", self:homeDefault()) and _("Home when KOReader starts") or _("File browser first"))
                          .. " · " .. (self:currentShortcut() and _("shortcut set") or _("no shortcut")),
                      on_tap = function() self:showOpeningSettings() end },
                    { icon = "sync", title = _("Sync"), sub = _("Offline changes, new chapters, series kept up to date"),
                      on_tap = function() self:showSyncStatus() end },
                    { icon = "grid", title = _("Home"), sub = table.concat(look, ", "),
                      on_tap = function() self:showHomeSettings() end },
                    { icon = "download", title = _("Downloads"), sub = self:downloadDir(),
                      on_tap = function() self:showDownloadSettings() end },
                    { icon = "layers", title = _("Comics"), sub = _("Reading direction, next chapter, colour"),
                      on_tap = function() self:showComicSettings() end },
                    { icon = "pen", title = _("Fonts"), sub = _("KOReader's interface and reading fonts"),
                      on_tap = function() self:showFontSettings() end },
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
                    { icon = "sliders", title = _("Shortcut"),
                      sub = (self:currentShortcut() or { title = _("No shortcut") }).title,
                      on_tap = function() self:showShortcutSettings() end },
                    { icon = "door", title = _("Open Trove Home when KOReader starts"),
                      toggle = self:flag("start_with_home", self:homeDefault()),
                      on_tap = function() self:flipFlag("start_with_home", self:homeDefault()) end },
                    { icon = "book", title = _("Back to Trove Home after closing a book"),
                      toggle = self:flag("home_after_book", self:homeDefault()),
                      on_tap = function() self:flipFlag("home_after_book", self:homeDefault()) end },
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

-- Shortcut ---------------------------------------------------------------------------------

--- Where a gesture can open Trove Home. `books`: only while reading.
local SHORTCUTS = {
    { key = "hold_top_left_corner", title = _("In books: hold the top-left corner"), books = true,
      dots = { { 0.12, 0.1, ring = true } } },
    { key = "tap_right_bottom_corner", title = _("Tap the bottom-right corner"), dots = { { 0.88, 0.9 } } },
    { key = "two_finger_tap_top_right_corner", title = _("Two-finger tap, top right"), dots = { { 0.74, 0.1 }, { 0.88, 0.13 } } },
    { key = "tap_top_right_corner", title = _("In books: tap the top-right corner"), books = true, dots = { { 0.88, 0.1 } } },
}

--- A little e-reader with the spot to touch.
local function device_art(dots, crossed)
    local Bento = require("trove_bento")
    local ui = Bento.ui
    local px = ui.px
    local Art = ui.Box:extend{}
    function Art:paintTo(bb, x, y)
        local w, h = self.width, self.height
        local t = math.max(2, px(3))
        bb:paintRoundedRect(x, y, w, h, ui.BLACK, px(10))
        bb:paintRoundedRect(x + t, y + t, w - 2 * t, h - 2 * t, ui.WHITE, px(8))
        local sx, sy, sw, sh = x + px(7), y + px(8), w - px(14), h - px(18)
        bb:paintBorder(sx, sy, sw, sh, math.max(1, px(1)), ui.GREY)
        for i = 0, 5 do
            local lw = (i == 5) and math.floor(sw * 0.45) or math.floor(sw * 0.8)
            bb:paintRect(sx + px(5), sy + px(9) + i * px(9), lw, math.max(2, px(2)), ui.LIGHT)
        end
        if crossed then
            for k = 0, math.floor(sw * 0.5) do
                local cx = sx + math.floor(sw * 0.25) + k
                local dy = math.floor(k * (sh * 0.4) / (sw * 0.5))
                bb:paintRect(cx, sy + math.floor(sh * 0.3) + dy, px(2), px(2), ui.GREY)
                bb:paintRect(cx, sy + math.floor(sh * 0.7) - dy, px(2), px(2), ui.GREY)
            end
        end
        local r = px(6)
        for _i, d in ipairs(dots or {}) do
            local cx, cy = x + math.floor(w * d[1]), y + math.floor(h * d[2])
            bb:paintCircle(cx, cy, r, ui.BLACK)
            if d.ring then bb:paintCircle(cx, cy, r + px(5), ui.BLACK, math.max(2, px(2))) end
        end
    end
    return Art:new{ width = px(54), height = px(76) }
end

--- KOReader's gesture settings: { gesture_fm = {…}, gesture_reader = {…} } and a save function.
function Trove:gestureData()
    local g = self.ui and self.ui.gestures
    if g and g.data then
        return g.data, function()
            g.updated = true
            if g.constructor and g.constructor.settings then g.constructor.settings:flush()
            elseif g.settings and g.settings.flush then g.settings:flush() end
        end
    end
    local DataStorage = require("datastorage")
    local LuaSettings = require("luasettings")
    local file = LuaSettings:open(DataStorage:getSettingsDir() .. "/gestures.lua")
    file.data.gesture_fm = file.data.gesture_fm or {}
    file.data.gesture_reader = file.data.gesture_reader or {}
    return file.data, function() file:flush() end
end

--- The shortcut that opens Home now (a SHORTCUTS entry), or nil.
function Trove:currentShortcut()
    local data = self:gestureData()
    for _i, sc in ipairs(SHORTCUTS) do
        local r = data.gesture_reader and data.gesture_reader[sc.key]
        local f = data.gesture_fm and data.gesture_fm[sc.key]
        if (r and r.trove_home) or (f and f.trove_home) then return sc end
    end
end

--- What a gesture does now, in words ("Toggle bookmark"), or nil.
local function action_name(gesture)
    if type(gesture) ~= "table" or gesture.trove_home then return nil end
    local ok, Dispatcher = pcall(require, "dispatcher")
    if ok and Dispatcher.menuTextFunc then
        local ok2, name = pcall(Dispatcher.menuTextFunc, Dispatcher, gesture)
        if ok2 and name and name ~= "" then return name end
    end
    return _("another action")
end

function Trove:setShortcut(choice)
    local data, save = self:gestureData()
    local backup = self.settings:readSetting("shortcut_backup") or {}
    -- Take Trove off the old spot and give back what was there before.
    for _i, sc in ipairs(SHORTCUTS) do
        for _j, section in ipairs({ "gesture_reader", "gesture_fm" }) do
            local cur = data[section] and data[section][sc.key]
            if cur and cur.trove_home then
                local old = backup[section .. ":" .. sc.key]
                data[section][sc.key] = (type(old) == "table" and next(old)) and old or nil
            end
        end
    end
    backup = {}
    if choice then
        local sections = choice.books and { "gesture_reader" } or { "gesture_reader", "gesture_fm" }
        for _j, section in ipairs(sections) do
            data[section] = data[section] or {}
            local old = data[section][choice.key]
            if old then backup[section .. ":" .. choice.key] = old end
            data[section][choice.key] = { trove_home = true }
        end
    end
    self.settings:saveSetting("shortcut_backup", backup)
    self.settings:flush()
    save()
end

function Trove:showShortcutSettings()
    self:openPage{
        title = _("Shortcut"), subtitle = _("Choose where to open Trove"),
        make = function()
            local data = self:gestureData()
            local cur = self:currentShortcut()
            local choices = {}
            for _i, sc in ipairs(SHORTCUTS) do
                local warn
                local selected = cur == sc
                if not selected then
                    local r = action_name(data.gesture_reader and data.gesture_reader[sc.key])
                    local f = not sc.books and action_name(data.gesture_fm and data.gesture_fm[sc.key])
                    if r and f and r ~= f then warn = T(_("Replaces %1 and %2"), r, f)
                    elseif r then warn = T(_("In books, replaces %1"), r)
                    elseif f then warn = T(_("In files, replaces %1"), f) end
                end
                table.insert(choices, { art = device_art(sc.dots), title = sc.title, sub = _("Free"), warn = warn,
                    selected = selected, on_tap = function() self:setShortcut(sc) end })
            end
            table.insert(choices, { art = device_art({}, true), title = _("No shortcut"), sub = _("Menu only"),
                selected = cur == nil, on_tap = function() self:setShortcut(nil) end })
            local blocks = {
                { kind = "choices", choices = choices },
                { kind = "info", text = _("Top-left hold and top-right tap work in books only. The others also work in the file browser. Whatever the spot did before comes back when you pick another one.") },
            }
            if G_reader_settings:isTrue("ignore_hold_corners") then
                table.insert(blocks, { kind = "note", text = _("Holding corners is turned off in KOReader (Taps and gestures), so the top-left hold won't work until you turn it back on.") })
            end
            return blocks
        end,
    }
end

--- Edit Home: move, resize, add and remove the tiles on page 1.
function Trove:editHome()
    if not self.home_bento then pcall(self.loadSections, self) end
    local TroveEdit = require("trove_edit")
    UIManager:show(TroveEdit:new{
        b = self.home_bento or {},
        layout = self.settings:readSetting("home_tiles"),
        on_done = function(layout)
            self.settings:saveSetting("home_tiles", layout)
            -- Editing the tiles means you want them: tiles on, and the tile
            -- layout unless the Bookshelf comes first (the tiles are behind ▦).
            if self.settings:readSetting("home_layout") == "classic" then
                self.settings:saveSetting("home_layout", "tiles")
            end
            local on = self.settings:readSetting("home_sections") or {}
            on.tiles = true
            self.settings:saveSetting("home_sections", on)
            self.settings:flush()
            if self.home then self:refreshHome() end
        end,
    })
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
            local style = self.settings:readSetting("tile_style") or "folio"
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
                { kind = "card", items = {
                    { icon = "grid", title = _("Customize Home"), sub = _("Move, resize, add and remove widgets"),
                      on_tap = function() self:editHome() end },
                    { icon = "book", title = _("Tap Continue reading"),
                      sub = _("Opens the book when it is on this device (off: its page)"),
                      toggle = self:flag("hero_opens", true),
                      on_tap = function() self:flipFlag("hero_opens", true) redraw_home() end },
                } },
                { kind = "label", text = _("Look") },
                { kind = "card", items = {
                    { segments = { _("Bookshelf"), _("Tiles"), _("Shelves") },
                      selected = ({ shelf = 1, tiles = 2, classic = 3 })[self.settings:readSetting("home_layout") or "shelf"] or 1,
                      title = _("Starting layout"),
                      sub = _("Bookshelf: your book and this Kobo's folders (▦ opens the dashboard). Tiles or Shelves: the dashboard first."),
                      on_pick = function(i)
                          local layout = ({ "shelf", "tiles", "classic" })[i]
                          self.settings:saveSetting("home_layout", layout)
                          self.settings:flush()
                          if layout == "shelf" then
                              if self.home then self:closeHome() end
                              self:showBookshelf()
                          else
                              self:closeShelf()
                              redraw_home()
                          end
                      end },
                    { segments = { _("Teal"), _("Plum"), _("Rust"), _("Ink") },
                      selected = ({ teal = 1, plum = 2, rust = 3, ink = 4 })[self.settings:readSetting("shelf_accent") or "teal"] or 1,
                      title = _("Bookshelf colour"),
                      sub = _("The accent on the Bookshelf and for marking downloaded books (grey on a black-and-white screen)"),
                      on_pick = function(i)
                          self.settings:saveSetting("shelf_accent", ({ "teal", "plum", "rust", "ink" })[i])
                          self.settings:flush()
                          self:applyLook()
                          if self.shelf then self.shelf:refresh() end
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
                    { segments = { "1", "2", "3" }, selected = self.settings:readSetting("home_rows") or 2,
                      title = _("Rows per section"),
                      on_pick = function(i)
                          self.settings:saveSetting("home_rows", i)
                          self.settings:flush()
                          redraw_home()
                      end },
                } },
                { kind = "label", text = _("What Home shows") },
                { kind = "card", items = sections },
                { kind = "card", items = {
                    { icon = "rotate", title = _("Reset Home"), sub = _("Back to the starting sections, tiles, outline and 1.0x"),
                      chevron = false, on_tap = function()
                          for _, k in ipairs({ "home_sections", "tile_style", "ui_size", "home_cols", "hide_empty_sections", "home_layout", "home_tiles", "hero_opens" }) do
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
                    { icon = "folder", title = _("Download folder"),
                      sub = self:downloadDir() .. (self:freeSpace() and ("  ·  " .. T(_("%1 free"), env.human_size(self:freeSpace()))) or ""),
                      on_tap = function() self:chooseDownloadDir() UIManager:scheduleIn(1, function() page:refresh() end) end },
                    { icon = "shelves", title = _("Folder for each library"), sub = _("Where each Trove library saves"),
                      on_tap = function() self:showLibraryFolders() end },
                    { icon = "download", title = _("Ask before downloading"), sub = _("Show the book's page first"),
                      toggle = self:flag("ask_before_download", true),
                      on_tap = function() self:flipFlag("ask_before_download", true) end },
                    { segments = { _("Outline"), _("Star"), _("Badge"), _("None") },
                      selected = ({ outline = 1, star = 2, badge = 3, none = 4 })[self.settings:readSetting("downloaded_mark") or "outline"] or 1,
                      title = _("Mark books on this Kobo"),
                      sub = _("How covers of downloaded books stand out in the library, in the Bookshelf colour"),
                      on_pick = function(i)
                          self.settings:saveSetting("downloaded_mark", ({ "outline", "star", "badge", "none" })[i])
                          self.settings:flush()
                          self:applyLook()
                          if self.grid then self.grid:redraw() end
                      end },
                    { icon = "book", title = _("Open books after downloading"), sub = _("Off: a book stays on its page once it's here"),
                      toggle = self:flag("open_after_download", false),
                      on_tap = function() self:flipFlag("open_after_download", false) end },
                } },
                { kind = "label", text = _("Comics") },
                { kind = "card", items = {
                    { title = _("Shrink pages for this screen"), sub = _("Smaller files, faster page turns"),
                      toggle = self:flag("comic_eink", true), on_tap = function() self:flipFlag("comic_eink", true) end },
                    { title = _("Keep colour on colour screens"),
                      toggle = self:flag("comic_color", true), on_tap = function() self:flipFlag("comic_color", true) end },
                    { title = _("Delete a chapter once I move on to the next"),
                      toggle = self:flag("delete_read_chapters", true),
                      on_tap = function() self:flipFlag("delete_read_chapters", true) end },
                    { title = _("Make room when storage is nearly full"),
                      sub = T(_("Deletes finished chapters first; keeps %1 free"), env.human_size((tonumber(self.settings:readSetting("min_free_mb")) or 1024) * 1048576)),
                      toggle = self:flag("clean_when_full", true), on_tap = function() self:flipFlag("clean_when_full", true) end },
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

--- One row per library: where its downloads go. Tap to pick a folder on
--- this device; "Use Trove's setting" goes back to the web default.
function Trove:showLibraryFolders()
    local page
    page = self:openPage{
        title = _("Folder for each library"), subtitle = _("Downloads"),
        make = function()
            local libs = self.api:getCached("/api/v1/libraries") or {}
            local hide_audio = (self.settings:readSetting("server_prefs") or {}).hide_audiobooks ~= false
            local home = self:downloadDir()
            local items = {}
            for _i, lib in ipairs(libs) do
                if lib.media_type ~= "podcast" and not (hide_audio and lib.media_type == "audiobook") then
                    local dir, from = self:libraryDir(lib.id)
                    local shown = dir or (lib.media_type == "comic" and (home .. "/Manhwa/<series>") or home)
                    local where = from == "device" and _("set on this device") or from == "trove" and _("from Trove") or _("usual place")
                    table.insert(items, { icon = lib.media_type == "comic" and "layers" or "book", title = lib.name,
                        sub = shown .. " · " .. where,
                        on_tap = function() self:pickLibraryFolder(lib, function() page:refresh() end) end })
                end
            end
            if #items == 0 then
                return { { kind = "info", title = _("No libraries yet"), text = _("Sign in to Trove and open Home once, then come back here.") } }
            end
            return {
                { kind = "note", text = _("Trove's web settings (KOReader → Where each library saves) set the defaults. A folder you pick here wins on this device.") },
                { kind = "card", items = items },
            }
        end,
    }
end

function Trove:pickLibraryFolder(lib, done)
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    dialog = ButtonDialog:new{
        title = lib.name,
        buttons = {
            { { text = _("Choose a folder on this device…"), callback = function()
                UIManager:close(dialog)
                local PathChooser = require("ui/widget/pathchooser")
                UIManager:show(PathChooser:new{
                    select_file = false,
                    path = self:libraryDir(lib.id) or self:downloadDir(),
                    onConfirm = function(dir)
                        self:setLibraryDir(lib.id, dir)
                        if done then done() end
                    end,
                })
            end } },
            { { text = _("Use Trove's setting"), callback = function()
                UIManager:close(dialog)
                self:setLibraryDir(lib.id, nil)
                if done then done() end
            end } },
            { { text = _("Cancel"), callback = function() UIManager:close(dialog) end } },
        },
    }
    UIManager:show(dialog)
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
                    { icon = "rotate", title = _("Repair the plugin"),
                      sub = _("Clears leftovers from older versions and downloads every plugin file again"), chevron = false,
                      on_tap = function() self:repairPlugin() end },
                    { icon = "user", title = _("Signed in to"), sub = self.api:isConnected() and self.api:server() or _("Not signed in"),
                      on_tap = function() self:showConnectDialog() end },
                } },
                { kind = "info", text = _("Swipe or use the page buttons to turn pages. Hold a cover for its details. On Home, the ☰ button opens this menu and the magnifier searches your Trove.") },
            }
        end,
    }
end

end
