--[[
Trove for KOReader.

  * Trove Home: what you're reading, new chapters and recent additions from
    your Trove, as covers. Tap to download and read.
  * One sign-in: the plugin gets its own API key, and KOReader's Progress sync
    and OPDS catalog are pointed at Trove with it.
  * Sends highlights and reading status to Trove.
  * Updates itself from your Trove server.
]]

local DataStorage = require("datastorage")
local Dispatcher = require("dispatcher")
local InfoMessage = require("ui/widget/infomessage")
local Notification = require("ui/widget/notification")
local LuaSettings = require("luasettings")
local Menu = require("ui/widget/menu")
local MultiInputDialog = require("ui/widget/multiinputdialog")
local NetworkMgr = require("ui/network/manager")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local md5 = require("ffi/sha2").md5
local util = require("util")
local _ = require("gettext")
local T = require("ffi/util").template

-- Plugin modules have to be required while KOReader is loading the plugin
-- (that's when the plugin folder is on package.path).
local Api = require("trove_api")
local TroveHome = require("trove_home")
local TroveShelf = require("trove_shelf")
local TroveGrid = require("trove_grid")
local Updater = require("trove_updater")

local PLUGIN_DIR = debug.getinfo(1, "S").source:match("^@(.*/)") or "./"
local META = dofile(PLUGIN_DIR .. "_meta.lua")

-- The Trove logo as an icon ("trove") anywhere KOReader draws icons: the tab in
-- the top menu and the corner of Trove's lists. Icons are looked up by name in
-- KOReader's icon folders, so this name is pointed at the plugin's own file.
do
    local IconWidget = require("ui/widget/iconwidget")
    if not IconWidget._trove_icon then
        local orig_init = IconWidget.init
        IconWidget.init = function(widget)
            if widget.icon == "trove" and not widget.file and not widget.image then
                widget.file = PLUGIN_DIR .. "trove.svg"
                return
            end
            return orig_init(widget)
        end
        IconWidget._trove_icon = true
    end
    -- A Trove tab in the top menu, in the file browser and in books, just
    -- before KOReader's own main menu tab.
    for _, mod in ipairs({ "ui/elements/filemanager_menu_order", "ui/elements/reader_menu_order" }) do
        local ok, order = pcall(require, mod)
        if ok and type(order) == "table" and order["KOMenu:menu_buttons"] then
            local buttons = order["KOMenu:menu_buttons"]
            local present = false
            for _, b in ipairs(buttons) do if b == "trove_tab" then present = true end end
            if not present then table.insert(buttons, math.max(1, #buttons), "trove_tab") end
            order.trove_tab = { "trove_home", "trove_library", "trove_search", "trove_files", "----------------------------", "trove" }
        end
    end
end
local VERSION = META.version or "0"

-- Formats KOReader reads, best first.
local FORMATS = { "epub", "kepub", "cbz", "pdf", "djvu", "fb2", "mobi", "azw3", "azw", "txt", "rtf", "html" }

-- Shown once per KOReader session unless "return to Home after a book" is on.
local shown_this_session = false
-- Set when the user asked for the device's files: the file browser that opens
-- next shouldn't jump straight back to Trove Home.
local skip_home_once = false
-- KOReader makes a new Trove each time the file browser opens. What should
-- happen once per KOReader session, or be shared by every copy, lives here.
local session = { started = false, hello = false, net_at = 0, syncing = false, noted_home = false }
-- One background download queue for the whole session (never two at once).
local bg = {}
-- The Trove of the screen that's showing now.
local live
-- One settings file object for every copy, so none overwrites another's changes.
local shared_settings

--- Another plugin set to show its own start page when KOReader starts.
--- Only counts when that start page is actually switched on: SimpleUI (and
--- plugins like it) put their screen in KOReader's own "Start with" setting,
--- e.g. start_with = "homescreen_simpleui". Just being installed doesn't count.
local KOREADER_STARTS = { filemanager = true, history = true, favorites = true, folder_shortcuts = true, last = true }
--- Is a plugin whose folder name contains `key` still installed?
local function plugin_installed(key)
    local lfs = require("libs/libkoreader-lfs")
    key = key:lower()
    for _, dir in ipairs({ DataStorage:getDataDir() .. "/plugins", "plugins" }) do
        if lfs.attributes(dir, "mode") == "directory" then
            for name in lfs.dir(dir) do
                if name:lower():find(key, 1, true) and name:match("%.koplugin$") then return true end
            end
        end
    end
    return false
end

local function other_home_plugin(_ui)
    local sw = G_reader_settings:readSetting("start_with")
    if type(sw) ~= "string" or sw == "" or KOREADER_STARTS[sw] then return nil end
    local key = sw:find("simpleui") and "simpleui" or (sw:gsub("^homescreen_", ""))
    local ok, there = pcall(plugin_installed, key)
    if ok and not there then
        -- That plugin was uninstalled but left its start page behind:
        -- put KOReader back on the file browser (Trove Home opens over it).
        G_reader_settings:saveSetting("start_with", "filemanager")
        return nil
    end
    if key == "simpleui" then return "SimpleUI" end
    return key
end

local Trove = WidgetContainer:extend{
    name = "trove",
    is_doc_only = false,
}

--- A colour e-reader (Kobo Libra/Clara Colour…) with colour turned on.
local function color_screen()
    local Device = require("device")
    local Screen = Device.screen
    if Device.hasColorScreen and not Device:hasColorScreen() then return false end
    return Screen.isColorEnabled ~= nil and Screen:isColorEnabled() and true or false
end

local function open_settings()
    if not shared_settings then
        shared_settings = LuaSettings:open(DataStorage:getSettingsDir() .. "/trove.lua")
    end
    return shared_settings
end

function Trove:init()
    self.settings = open_settings()
    pcall(self.applyUiFont, self)
    pcall(self.applyLook, self)
    self.api = Api.new(self.settings)
    self.updater = Updater.new(self.api, self.settings, self.path, VERSION)
    self:adoptBundledConfig()
    self.ui.menu:registerToMainMenu(self)
    Dispatcher:registerAction("trove_home", {
        category = "none", event = "ShowTroveHome", title = _("Trove Home"), general = true,
    })
    Dispatcher:registerAction("trove_sync_book", {
        category = "none", event = "ShowTroveSync", title = _("Trove: sync this book"), reader = true,
    })

    live = self
    if not self.ui.document and not session.checked_files then
        session.checked_files = true
        pcall(self.checkDamagedDownloads, self)
    end
    if not self.ui.document then
        -- In the file manager: maybe open Home, maybe check for updates.
        if skip_home_once then
            skip_home_once = false
        elseif self.api:isConnected() then
            -- After every plugin has loaded, so another start page can be seen.
            UIManager:nextTick(function()
                if live ~= self or self.ui.document then return end
                local want = self.settings:readSetting("start_with_home")
                local again = self.settings:readSetting("home_after_book")
                local other = other_home_plugin(self.ui)
                if want == nil then want = not other end
                if again == nil then again = not other end
                if want and (not shown_this_session or again) then
                    shown_this_session = true
                    self:showHome()
                elseif other and self.settings:readSetting("start_with_home") == nil and not session.noted_home then
                    session.noted_home = true
                    if not self.settings:isTrue("noted_other_home") then
                        self.settings:saveSetting("noted_other_home", true)
                        self.settings:flush()
                        UIManager:show(InfoMessage:new{ timeout = 8, text = T(_("Trove found %1, which shows its own start page, so Trove Home no longer opens by itself. Open it from the Trove menu, or turn on “Open Trove Home when KOReader starts” in Trove settings (then switch off the other start page)."), other) })
                    end
                end
            end)
        end
        if not session.started and self.api:isConnected() and NetworkMgr:isOnline() then
            session.started = true
            -- Let Trove know this device is here even if Home is never opened.
            UIManager:scheduleIn(3, function()
                pcall(self.flushOutbox, self)
                pcall(self.hello, self)
            end)
            -- …and fetch new chapters of the series kept up to date.
            self:scheduleSeriesSync(10)
            if not self.settings:isTrue("tidied_v33") then
                UIManager:scheduleIn(6, function()
                    local ok, moved = pcall(self.tidyComicFiles, self)
                    if ok then
                        self.settings:saveSetting("tidied_v33", true)
                        self.settings:flush()
                        if moved and moved > 0 then
                            UIManager:show(InfoMessage:new{ text = T(_("Trove: moved %1 chapter(s) into Manhwa/<series>/, named by chapter."), moved), timeout = 4 })
                        end
                    end
                end)
            end
        end
        if not session.cleaned then
            session.cleaned = true
            UIManager:scheduleIn(20, function() pcall(self.tidyAfterUpdate, self) end)
        end
        if not session.pruned then
            session.pruned = true
            UIManager:scheduleIn(45, function()
                local me = live or self
                me:inBackground(function() me:pruneCovers() end)
            end)
        end
        if not session.update_checked and self.api:isConnected() and self.updater:dueForCheck() and NetworkMgr:isOnline() then
            session.update_checked = true
            UIManager:scheduleIn(5, function() pcall(self.checkForUpdate, self, true) end)
        end
    end
end

--- A plugin downloaded from Trove carries trove_config.lua with the server and
--- this device's key. Move it into our settings and delete the file.
function Trove:adoptBundledConfig()
    local path = self.path and (self.path .. "/trove_config.lua")
    if not path or lfs.attributes(path, "mode") ~= "file" then return end
    local ok, cfg = pcall(dofile, path)
    if ok and type(cfg) == "table" and cfg.server and cfg.api_key then
        self.settings:saveSetting("server", Api.normalize(cfg.server) or cfg.server)
        self.settings:saveSetting("api_key", cfg.api_key)
        self.settings:saveSetting("username", cfg.username)
        self.settings:flush()
        self:configureBuiltins()
        logger.info("Trove: signed in from the bundled config")
    end
    os.remove(path)
end

-- Setup ------------------------------------------------------------------------

--- Point KOReader's Progress sync and OPDS catalog at Trove, using the API key.
function Trove:configureBuiltins()
    local server = self.api:server()
    local key = self.settings:readSetting("api_key")
    local username = self.settings:readSetting("username")
    if not server or not key or not username then return end

    local kosync = G_reader_settings:readSetting("kosync") or {}
    kosync.custom_server = server .. "/kosync"
    kosync.username = username
    kosync.userkey = md5(key)  -- Trove accepts md5(api key) as the sync password
    G_reader_settings:saveSetting("kosync", kosync)

    local servers = G_reader_settings:readSetting("opds_servers") or {}
    local url = server .. "/opds"
    local found = false
    for _, s in ipairs(servers) do
        if s.url == url then
            s.username, s.password, found = username, key, true
        end
    end
    if not found then
        table.insert(servers, { title = "Trove", url = url, username = username, password = key })
    end
    G_reader_settings:saveSetting("opds_servers", servers)
    G_reader_settings:flush()
end

function Trove:showConnectDialog()
    local dialog
    dialog = MultiInputDialog:new{
        title = _("Sign in to Trove"),
        fields = {
            { text = self.settings:readSetting("server") or "", hint = "http://192.168.1.10:11881" },
            { text = self.settings:readSetting("username") or "", hint = _("Trove username") },
            { text = "", hint = _("Trove password"), text_type = "password" },
        },
        buttons = {{
            { text = _("Cancel"), id = "close", callback = function() UIManager:close(dialog) end },
            { text = _("Sign in"), is_enter_default = true, callback = function()
                local f = dialog:getFields()
                UIManager:close(dialog)
                self:connect(f[1], f[2], f[3])
            end },
        }},
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

function Trove:connect(server, username, password)
    server = util.trim(server or "")
    username = util.trim(username or "")
    if server == "" or username == "" or (password or "") == "" then
        UIManager:show(InfoMessage:new{ text = _("Server, username and password are all needed.") })
        return
    end
    if not server:match("^https?://") then server = "http://" .. server end
    server = server:gsub("/+$", "")
    NetworkMgr:runWhenOnline(function()
        local device = (require("device").model or "e-reader")
        local ok, err = self.api:signIn(server, username, password, device)
        if not ok then
            UIManager:show(InfoMessage:new{ text = T(_("Trove didn't accept that: %1"), err) })
            return
        end
        self.settings:flush()
        self:configureBuiltins()
        UIManager:show(InfoMessage:new{
            text = _("Signed in. Progress sync and the OPDS catalog now use Trove (restart KOReader to apply). Opening Trove Home…"),
            timeout = 4,
        })
        UIManager:scheduleIn(1, function() self:showHome() end)
    end)
end

function Trove:disconnect()
    self.settings:delSetting("api_key")
    self.settings:delSetting("home_cache_json")
    self.settings:flush()
    UIManager:show(InfoMessage:new{ text = _("Signed out of Trove on this device. Revoke the key in Trove → Settings → Account → API keys if you won't use it again.") })
end

-- Books -----------------------------------------------------------------------------

--- The device's own storage: /mnt/onboard on a Kobo, else KOReader's home
--- folder. Never KOReader's data folder (.adds/koreader): books hidden there
--- don't show up. A home folder that is the old "Trove" folder counts as its parent.
function Trove:storageDir()
    local Device = require("device")
    local home = Device.home_dir
    if not home or home == "" or home == "." then home = G_reader_settings:readSetting("home_dir") end
    if not home or home == "" or home == "." then home = DataStorage:getFullDataDir() end
    home = home:gsub("/+$", "")
    local parent = home:match("^(.*)/Trove$")
    return parent ~= "" and parent or home
end

function Trove:downloadDir()
    local base = self:storageDir()
    local dir = self.settings:readSetting("download_dir")
    if dir and dir:gsub("/+$", "") == base .. "/Trove" then
        -- The old default, picked by hand: downloads now go straight into storage.
        self.settings:delSetting("download_dir")
        dir = nil
    end
    if not dir then
        dir = base
        -- Plugin 3.10.3 and older could save into .adds/koreader/Trove, and
        -- 3.12 and older into <storage>/Trove. Move both up into storage, once.
        self:moveTroveFolder(DataStorage:getFullDataDir() .. "/Trove", dir, "moved_old_trove_dir")
        self:moveTroveFolder(base .. "/Trove", dir, "dropped_trove_dir")
    end
    if lfs.attributes(dir, "mode") ~= "directory" then util.makePath(dir) end
    return dir
end

--- Move everything in `old` into `new` (merging folders that exist in both;
--- a file already at the destination is left where it was). Returns true when
--- `old` was emptied and removed.
local function merge_dir(old, new)
    local mode = lfs.attributes(new, "mode")
    if mode == nil then return os.rename(old, new) and true or false end
    if mode ~= "directory" then return false end
    local names = {}
    for name in lfs.dir(old) do
        if name ~= "." and name ~= ".." then table.insert(names, name) end
    end
    local all = true
    for _, name in ipairs(names) do
        local a, b = old .. "/" .. name, new .. "/" .. name
        if lfs.attributes(a, "mode") == "directory" then
            if not merge_dir(a, b) then all = false end
        elseif lfs.attributes(b, "mode") == nil then
            if not os.rename(a, b) then all = false end
        else
            all = false
        end
    end
    if all then lfs.rmdir(old) end
    return all
end

--- Move Trove's old download folder into `new` once (flag remembers it), and
--- point what Trove and KOReader remember about those files at the new paths.
function Trove:moveTroveFolder(old, new, flag)
    -- Only the main process moves files and writes settings (never a background fork).
    if self.in_child or old == new or self.settings:isTrue(flag) then return end
    if lfs.attributes(old, "mode") ~= "directory" then return end
    local ok, err = pcall(merge_dir, old, new)
    if not ok then logger.warn("Trove: couldn't move", old, "to", new, err) end
    local function moved(path)
        if type(path) ~= "string" or path:sub(1, #old + 1) ~= old .. "/" then return path end
        if lfs.attributes(path, "mode") then return path end -- not moved (a file was already there)
        local there = new .. path:sub(#old + 1)
        return lfs.attributes(there, "mode") and there or path
    end
    local downloads, out = self.settings:readSetting("downloads") or {}, {}
    for k, v in pairs(downloads) do out[k] = moved(v) end
    self.settings:saveSetting("downloads", out)
    local comics, cout = self.settings:readSetting("comic_files") or {}, {}
    for k, v in pairs(comics) do cout[moved(k)] = v end
    self.settings:saveSetting("comic_files", cout)
    pcall(function() require("readhistory"):updateItemsByPath(old, new) end)
    pcall(function() require("readcollection"):updateItemsByPath(old, new) end)
    self.settings:saveSetting(flag, true)
    self.settings:flush()
    logger.info("Trove: moved", old, "into", new)
end

function Trove:localPath(item)
    local known = (self.settings:readSetting("downloads") or {})[tostring(item.id)]
    if known and lfs.attributes(known, "mode") == "file" then return known end
    return nil
end

local function pick_format(item)
    local have = {}
    for _, f in ipairs(item.formats or {}) do have[f:lower()] = true end
    for _, f in ipairs(FORMATS) do
        if have[f] then return f end
    end
    return nil
end

local function clean(name)
    return util.trim((tostring(name or ""):gsub('[\\/:*?"<>|%c]', " "):gsub("%s+", " "):sub(1, 120)))
end

local function num_str(n)
    n = tonumber(n)
    if not n then return nil end
    return (n % 1 == 0) and string.format("%d", n) or tostring(n)
end

--- A chapter's own name, when it has one beyond its number: "The Return" from
--- "Revenge - Chapter 12: The Return", nothing from "Part 12" or "Ch. 12".
local function chapter_name(e)
    local t = util.trim(tostring(e.official_title or e.title or ""))
    local s = e.series_name
    if s and s ~= "" and t:sub(1, #s):lower() == s:lower() then
        t = util.trim((t:sub(#s + 1):gsub("^[%s%-–—:,]+", "")))
    end
    local before
    repeat
        before = t
        for _, pat in ipairs({ "^[Vv]ol[%a]*%.?%s*[%d%.]+", "^[Cc]h[%a]*%.?%s*[%d%.]+", "^[Ee]p[%a]*%.?%s*[%d%.]+",
                               "^[Pp]art%s*[%d%.]+", "^[Ss]ide [Ss]tory%s*[%d%.]*", "^#?[%d%.]+" }) do
            t = t:gsub(pat, "")
        end
        t = util.trim((t:gsub("^[%s%-–—:,%.]+", "")))
    until t == before
    if t == "" or t:lower() == "untitled extra" then return nil end
    return t
end

--- What to call a comic part: "Chapter 12", "Volume 3", "Side story 2", plus its name.
local function chapter_label(e, with_name)
    local n = num_str(e.number or e.series_index)
    local kind = e.kind or "chapter"
    local label
    if e.side then label = n and T(_("Side story %1"), n) or _("Side story")
    elseif kind == "volume" and n then label = T(_("Volume %1"), n)
    elseif kind == "special" and not n then label = nil
    elseif n then label = T(_("Chapter %1"), n) end
    local name = with_name ~= false and chapter_name(e) or nil
    if not label then return name or e.title or "?" end
    return name and (label .. ": " .. name) or label
end

--- File name for a comic part: "Chapter 012 - The Return.cbz", so they sort in order.
local function comic_file_name(item, fmt)
    local n = tonumber(item.number or item.series_index)
    local padded = n and ((n % 1 == 0) and string.format("%03d", n) or string.format("%05.1f", n)) or nil
    local kind = item.kind or "chapter"
    local base
    if item.side then base = padded and ("Side story " .. padded) or "Side story"
    elseif kind == "volume" and padded then base = "Volume " .. padded
    elseif padded and kind ~= "special" then base = "Chapter " .. padded end
    local name = chapter_name(item)
    if base and name then base = base .. " - " .. name
    elseif not base then base = name or item.title or ("item-" .. tostring(item.id)) end
    return clean(base) .. "." .. fmt
end

--- File naming chosen in Trove (Settings → KOReader & Kobo → File naming).
local function file_name(item, fmt, prefs)
    prefs = prefs or {}
    if item.media_type == "comic" then return comic_file_name(item, fmt) end
    local base = item.title or ("item-" .. tostring(item.id))
    if item.media_type == "comic" and item.series_name and not base:find(item.series_name, 1, true) then
        base = item.series_name .. " - " .. base
    end
    if prefs.file == "index_title" and item.series_index then
        base = string.format("%05.2f - %s", item.series_index, base)
    elseif prefs.file == "author_title" and item.authors and item.authors[1] then
        base = item.authors[1] .. " - " .. base
    end
    return clean(base) .. "." .. (fmt == "kepub" and "epub" or fmt)
end

--- The folder a library's downloads go to on this device, and where that
--- choice came from: "device" (picked on this Kobo), "trove" (the default
--- set in Trove's web settings) or nil (the usual place).
function Trove:libraryDir(lib_id)
    if not lib_id then return nil end
    local key = tostring(lib_id)
    local mine = (self.settings:readSetting("library_dirs") or {})[key]
    if mine and mine ~= "" then return mine, "device" end
    local prefs = self.settings:readSetting("server_prefs") or {}
    local rel = type(prefs.library_folders) == "table" and prefs.library_folders[key] or nil
    if type(rel) == "string" and rel ~= "" and not rel:find("%.%.") then
        return self:downloadDir() .. "/" .. rel:gsub("^/+", ""), "trove"
    end
    return nil
end

function Trove:setLibraryDir(lib_id, dir)
    local dirs = self.settings:readSetting("library_dirs") or {}
    dirs[tostring(lib_id)] = dir
    self.settings:saveSetting("library_dirs", dirs)
    self.settings:flush()
end

--- Where a download goes: the library's own folder if one is set, else the
--- download folder (the device storage); then a sub-folder per series (comics) or per author or series.
function Trove:folderFor(item)
    local lib_dir = self:libraryDir(item.library_id)
    local dir = lib_dir or self:downloadDir()
    local prefs = self.settings:readSetting("server_prefs") or {}
    local sub
    if item.media_type == "comic" then
        -- Comics: Manhwa/<series>/Chapter 001 - Name.cbz (or <library folder>/<series>/…)
        local series = clean(item.series_name or "")
        series = series ~= "" and series or "Other"
        sub = lib_dir and series or ("Manhwa/" .. series)
    elseif prefs.folder == "author" and item.authors and item.authors[1] then
        sub = clean(item.authors[1])
    elseif (prefs.folder or "series") == "series" then
        -- Books: Series/<series title>/<book>, or Standalone/<book> when it isn't in a series.
        local series = clean(item.series_name or "")
        sub = series ~= "" and ("Series/" .. series) or "Standalone"
    end
    if sub and sub ~= "" then dir = dir .. "/" .. sub end
    -- Make the folder (a library folder set in Trove may not exist on the device yet).
    if lfs.attributes(dir, "mode") ~= "directory" then util.makePath(dir) end
    return dir
end

--- Once per session: tell Trove which device and plugin version this is, and
--- pick up the plugin settings made in Trove.
function Trove:hello()
    if self.in_child or self.api.cache_only or session.hello or not self.api:isConnected() then return end
    local device_id = G_reader_settings:readSetting("device_id")
    if not device_id then
        device_id = string.format("trove-%x%x", os.time(), math.random(0, 0xffffff))
        G_reader_settings:saveSetting("device_id", device_id)
    end
    local Device = require("device")
    local reply = self.api:quickly(self.api.request, self.api, "POST", "/api/v1/koreader/hello", {
        device_id = device_id, model = Device.model or (Device.isKobo and Device:isKobo() and "Kobo") or "KOReader",
        version = VERSION,
    })
    if reply and reply.settings then
        self.settings:saveSetting("server_prefs", reply.settings)
        self.settings:flush()
        session.hello = true
    end
end

--- Tap on a book: open it if it's here, otherwise show what will be
--- downloaded and where (BookOrbit-style sheet), unless that's switched off.
function Trove:openItem(item)
    local path = self:localPath(item)
    if path then return self:openFile(path) end
    if self.settings:nilOrTrue("ask_before_download") then
        return self:showBook(item)
    end
    self:downloadItem(item)
end

local STATUS_LABEL = {
    unread = _("Unread"), reading = _("Reading"), finished = _("Finished"),
    abandoned = _("Did not finish"), want_to_read = _("Want to read"),
}

local function human_size(n)
    if not n or n <= 0 then return nil end
    if n >= 1024 * 1024 * 1024 then return string.format("%.1f GB", n / 1073741824) end
    if n >= 1024 * 1024 then return string.format("%.1f MB", n / 1048576) end
    return string.format("%d KB", math.floor(n / 1024))
end

--- Holding a cover, or a book that isn't on the Kobo yet: the book's own page.
function Trove:showItemSheet(item) return self:showBook(item) end

--- The book's page: cover, details, your rating and status, the description,
--- and similar books, more by the author and more in the series.
function Trove:showBook(item)
    -- Straight away from what's saved on the Kobo; anything missing (details,
    -- covers, similar books) is fetched in the background and the page redrawn.
    local ok, page, _x, missed = self:fromSaved(function() return self:bookPage(item) end)
    if not ok or not page then
        page = self:bookPage(item)
        missed = false
    end
    self.book_page = page
    UIManager:show(page)
    self:inBackground(function()
        self:bookPage(item)
    end, function()
        if not missed or self.book_page ~= page or not UIManager:isWidgetShown(page) then return end
        local ok2, fresh = self:fromSaved(function() return self:bookPage(item) end)
        logger.info("Trove: book page redrawn with fetched details", ok2)
        if ok2 and fresh then
            self.book_page = fresh
            UIManager:close(page)
            UIManager:show(fresh)
        end
    end)
end

function Trove:bookPage(item)
    local TroveBook = require("trove_book")
    local detail = self.api:getCached(string.format("/api/v1/items/%d", item.id)) or {}
    local function fresh() return self.api:getCached(string.format("/api/v1/items/%d/review", item.id)) or {} end
    local review = fresh()
    local fmt = pick_format(item)
    local is_comic = item.media_type == "comic"
    local title = (is_comic and (item.series_name or detail.series_name)) and chapter_label(item) or item.title or "?"
    local meta = {}
    local year = detail.published_at and tostring(detail.published_at):match("^(%d%d%d%d)") or (item.year and tostring(item.year))
    if year then table.insert(meta, year) end
    if detail.publisher and detail.publisher ~= "" then table.insert(meta, detail.publisher) end
    local pages = item.page_count or detail.page_count
    if pages and pages > 1 then table.insert(meta, T(_("%1 pages"), pages)) end
    local series_name = item.series_name or detail.series_name
    local idx = item.series_index or detail.series_index
    if series_name and not is_comic then
        table.insert(meta, idx and T(_("Book %1 of %2"), num_str(idx), series_name) or series_name)
    elseif series_name then
        table.insert(meta, series_name)
    end
    local blurb = detail.description and util.trim((detail.description:gsub("<[^>]+>", " "):gsub("%s+", " "))) or nil
    if blurb == "" then blurb = nil end
    local function status_of(r)
        return r.status or (detail.progress and detail.progress.status) or (item.progress and item.progress.status)
    end
    local function primary()
        local here = self:localPath(item)
        local p = detail.progress or item.progress
        local pct = p and p.percent or 0
        if here then
            return { read = true, text = pct > 0 and pct < 99 and _("Continue reading") or _("Read"),
                callback = function() self:openFile(here) end }
        elseif fmt then
            return { text = T(_("Download (%1)"), fmt:upper()), callback = function()
                self:downloadItem(item, nil, function()
                    -- Back on the book's page, now with "Read".
                    if self.book_page and UIManager:isWidgetShown(self.book_page) then
                        UIManager:close(self.book_page)
                        self:showBook(item)
                    end
                end)
            end }
        end
        if detail.streamed or item.streamed or #(detail.formats or item.formats or {}) == 0 then
            return { text = _("Online only: no file on Trove yet"), callback = function()
                UIManager:show(InfoMessage:new{ timeout = 5, text = _(
                    "This chapter is only on its source site, so there's no file to put on the Kobo. On the web, open the series and tap \"Download all online chapters\" (admins), then it can come here.") })
            end }
        end
        return { text = _("Can't open this format"), callback = function() end }
    end
    local p = detail.progress or item.progress
    local pct = p and p.percent or 0
    local note
    if pct > 0 then
        note = string.format("%d%%", math.floor(pct + 0.5))
        local w = TroveGrid.when(p.last_read_at)
        if w then note = note .. " · " .. w end
    elseif pages and pages > 1 then
        note = T(_("%1 pages"), pages)
    end
    local page
    local function entries(list, kind)
        local out = {}
        for _i, it in ipairs(list or {}) do
            if it.id ~= item.id then
                local e = self:entryFor(it, kind)
                e.on_tap = function() self:showBook(it) end
                e.on_hold = e.on_tap
                table.insert(out, e)
            end
        end
        return out
    end
    local tabs = {
        { label = _("Similar books"), load = function()
            return entries(self.api:getCached(string.format("/api/v1/items/%d/similar", item.id), { limit = 12 }))
        end },
    }
    local author = (item.authors or {})[1]
    if author and not is_comic then
        table.insert(tabs, { label = _("More by author"), load = function()
            local page_ = self.api:getCached("/api/v1/items", { authors = author, limit = 13, sort = "published" })
            return entries(page_ and page_.items)
        end })
    end
    if item.series_id then
        table.insert(tabs, { label = is_comic and _("More chapters") or _("More in series"), load = function()
            local sdetail = self.api:getCached(string.format("/api/v1/series/%d", item.series_id)) or {}
            return entries(self:seriesEntries(sdetail, item.series_id))
        end })
    end
    local function rating_of(r) return r.rating and math.floor(r.rating + 0.5) or nil end
    page = TroveBook:new{
        book = {
            title = title,
            authors = table.concat(item.authors or {}, ", "),
            meta = table.concat(meta, " · "),
            rating = rating_of(review),
            tags = detail.tags,
            status = STATUS_LABEL[status_of(review) or "unread"] or _("Unread"),
            pct = pct,
            progress_note = note,
            cover = self:coverFor(item),
            description = blurb,
            primary = primary(),
            on_rate = function(n)
                self:setStatus(item, nil, n)
                page:update{ rating = n }
            end,
            on_status = function()
                local ButtonDialog = require("ui/widget/buttondialog")
                local dlg
                local rows = {}
                for _i, key in ipairs({ "unread", "want_to_read", "reading", "finished", "abandoned" }) do
                    table.insert(rows, { { text = STATUS_LABEL[key], callback = function()
                        UIManager:close(dlg)
                        self:setStatus(item, key)
                        page:update{ status = STATUS_LABEL[key] }
                    end } })
                end
                dlg = ButtonDialog:new{ title = _("Mark as"), buttons = rows }
                UIManager:show(dlg)
            end,
            on_description = blurb and function()
                local TextViewer = require("ui/widget/textviewer")
                UIManager:show(TextViewer:new{ title = title, text = blurb })
            end or nil,
            on_more = function() self:showItemActions(item) end,
            tabs = tabs,
        },
        on_home = function()
            self:closeMenus()
            if self.grid then self:closeGrid() end
            self:showHome()
        end,
    }
    return page
end

--- Everything you can do with an item, as a list of buttons (the ⋯ on a book's page).
function Trove:showItemActions(item)
    local ButtonDialog = require("ui/widget/buttondialog")
    local fmt = pick_format(item)
    if not fmt then
        UIManager:show(InfoMessage:new{ text = T(_("“%1” isn't in a format KOReader can open (%2)."),
            item.title or "", table.concat(item.formats or {}, ", ")) })
        return
    end
    local detail = self.api:getCached(string.format("/api/v1/items/%d", item.id)) or {}
    local size
    for _, f in ipairs(detail.files or {}) do
        if f.fmt == fmt then size = human_size(f.size_bytes) end
    end
    local folder = self:folderFor(item)
    local name = file_name(item, fmt, self.settings:readSetting("server_prefs"))
    -- The book's page already shows who wrote it and the series.
    local lines = {}
    local series_name = item.series_name or detail.series_name
    -- The next book (or chapter) in the series, when there's one after this.
    local next_up
    if item.series_id then
        local sdetail = self.api:getCached(string.format("/api/v1/series/%d", item.series_id))
        if sdetail then
            local found = false
            for _, kind in ipairs({ "volumes", "chapters", "specials", "items", "books" }) do
                for _, e in ipairs(sdetail[kind] or {}) do
                    if found and not next_up and not e.side then next_up = e end
                    if e.id == item.id then found = true end
                end
            end
        end
    end
    local here = self:localPath(item)
    table.insert(lines, T(here and _("%1%2 · on this device") or _("%1%2 · not on this device"), fmt:upper(), size and (", " .. size) or ""))
    if item.media_type == "comic" and self.settings:nilOrTrue("comic_eink") then
        table.insert(lines, (self.settings:nilOrTrue("comic_color") and color_screen())
            and _("Pages shrunk to this screen, in colour (faster)")
            or _("Pages shrunk to this screen, in grayscale (faster)"))
    end
    table.insert(lines, T(_("Save to: %1"), folder:gsub("^.*/([^/]+/[^/]+)$", "…/%1")))
    table.insert(lines, T(_("File: %1"), name))
    local review = self.api:getCached(string.format("/api/v1/items/%d/review", item.id)) or {}
    local status = review.status or (detail.progress and detail.progress.status)
    local rating = review.rating and math.floor(review.rating + 0.5) or nil
    if status and status ~= "unread" then
        table.insert(lines, T(_("Status: %1"), STATUS_LABEL[status] or status))
    end
    if rating then table.insert(lines, T(_("Your rating: %1"), string.rep("★", rating) .. string.rep("☆", 5 - rating))) end
    local dialog
    local buttons = {
        {
            { text = here and _("Read") or _("Download and read"), callback = function()
                UIManager:close(dialog)
                if here then self:openFile(here) else self:downloadItem(item, true) end
            end },
        },
        {
            { text = _("Download only"), callback = function() UIManager:close(dialog) self:downloadItem(item, false) end },
        },
    }
    if next_up then
        table.insert(buttons, {
            { text = T(_("Next: %1"), item.media_type == "comic" and chapter_label(next_up) or next_up.title or "?"), callback = function()
                UIManager:close(dialog)
                self:openItem(next_up)
            end },
        })
    end
    if here then
        table.insert(buttons, {
            { text = _("Remove from this device"), callback = function()
                UIManager:close(dialog)
                local freed = self:forgetFile(here)
                self.settings:flush()
                self:flushReportsSoon()
                UIManager:show(InfoMessage:new{ text = T(_("Removed. Freed %1; it stays in Trove."), human_size(freed)), timeout = 3 })
            end },
        })
    end
    if item.series_id and item.media_type == "comic" then
        table.insert(buttons, {
            { text = _("Download chapters ahead…"), callback = function()
                UIManager:close(dialog)
                self:chooseDownload(item.series_id, item.series_name, item.id)
            end },
        })
    elseif item.series_id then
        table.insert(buttons, {
            { text = item.series_name and T(_("Download all books in %1"), item.series_name) or _("Download all books in this series"), callback = function()
                UIManager:close(dialog)
                self:downloadSeries(item.series_id, item.series_name, false)
            end },
        })
    end
    table.insert(buttons, {
        { text = status == "want_to_read" and _("✓ Want to read") or _("Want to read"), callback = function()
            UIManager:close(dialog)
            self:setStatus(item, status == "want_to_read" and "unread" or "want_to_read")
        end },
        { text = _("Rate…"), callback = function() UIManager:close(dialog) self:rateItem(item, rating) end },
    })
    table.insert(buttons, {
        { text = _("Change download folder"), callback = function() UIManager:close(dialog) self:chooseDownloadDir() end },
        { text = _("Cancel"), callback = function() UIManager:close(dialog) end },
    })
    dialog = ButtonDialog:new{
        title = (item.media_type == "comic" and series_name and chapter_label(item) or item.title or "?") .. "\n" .. table.concat(lines, "\n"),
        title_align = "left",
        buttons = buttons,
    }
    UIManager:show(dialog)
end

--- Reading status and star rating in Trove (BookOrbit-style), from the device.
function Trove:setStatus(item, status, rating)
    local body = { item_ids = { item.id } }
    if status then body.status = status end
    if rating then body.rating = rating end
    local key = string.format("%s:%d", rating and "rating" or "status", item.id)
    local ok, err, queued = self.api:send(key, "POST", "/api/v1/items/status", body)
    local done = rating and T(_("Rated %1 ★"), rating) or T(_("Marked “%1”."), STATUS_LABEL[status] or status)
    if ok or queued then
        UIManager:show(InfoMessage:new{ text = queued and (done .. "\n" .. _("Saved on the Kobo; it goes to Trove when you're online."))
            or done, timeout = queued and 3 or 2 })
    else
        UIManager:show(InfoMessage:new{ text = T(_("Couldn't save it: %1"), err) })
    end
end

function Trove:rateItem(item, current)
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local row = {}
    for n = 1, 5 do
        table.insert(row, { text = string.rep("★", n), callback = function()
            UIManager:close(dialog)
            self:setStatus(item, nil, n)
        end })
    end
    dialog = ButtonDialog:new{
        title = T(_("Rate “%1”"), item.title or "") .. (current and ("\n" .. T(_("Now: %1 ★"), current)) or ""),
        buttons = { { row[1], row[2], row[3] }, { row[4], row[5] },
            { { text = _("Cancel"), callback = function() UIManager:close(dialog) end } } },
    }
    UIManager:show(dialog)
end

function Trove:chooseDownloadDir()
    local PathChooser = require("ui/widget/pathchooser")
    UIManager:show(PathChooser:new{
        select_file = false,
        path = self:downloadDir(),
        onConfirm = function(dir)
            self.settings:saveSetting("download_dir", dir)
            self.settings:flush()
            UIManager:show(InfoMessage:new{ text = T(_("Trove downloads go to %1"), dir), timeout = 3 })
        end,
    })
end

--- The page width to ask Trove to shrink comic pages to (the short side of the screen).
local function screen_width()
    local Screen = require("device").screen
    return math.min(Screen:getWidth(), Screen:getHeight())
end

--- Query string for the comic page shrink: screen width, and colour when the
--- screen shows it (grayscale would throw the colours away).
function Trove:einkQuery()
    local q = "&eink_width=" .. screen_width()
    if self.settings:nilOrTrue("comic_color") and color_screen() then q = q .. "&eink_color=1" end
    return q
end

--- Download one item to its place on the device, no UI. Returns the path, or
--- nil and an error.
--- Where an item downloads to on this device, and the URL to fetch it from.
function Trove:downloadTarget(item)
    local fmt = pick_format(item)
    if not fmt then return nil, nil, _("not in a format KOReader can open") end
    local dest = self:folderFor(item) .. "/" .. file_name(item, fmt, self.settings:readSetting("server_prefs"))
    local url = string.format("/api/v1/items/%d/file?fmt=%s&download=true", item.id, fmt)
    if item.media_type == "comic" and (fmt == "cbz" or fmt == "zip") and self.settings:nilOrTrue("comic_eink") then
        url = url .. self:einkQuery()
    end
    return dest, url
end

--- Remember a finished download: where it is, and for comics, its series.
function Trove:recordDownload(item, dest)
    local downloads = self.settings:readSetting("downloads") or {}
    downloads[tostring(item.id)] = dest
    self.settings:saveSetting("downloads", downloads)
    -- What the reader needs to know about a comic file: its series, for the
    -- reading mode and "next chapter".
    if item.media_type == "comic" then
        local meta = self.settings:readSetting("comic_files") or {}
        meta[dest] = { id = item.id, series_id = item.series_id, number = item.number or item.series_index,
                       series = item.series_name, kind = item.kind, side = item.side,
                       title = item.official_title or item.title }
        self.settings:saveSetting("comic_files", meta)
        pcall(self.saveSeriesCover, self, item, dest)
    end
    self.settings:flush()
end

--- Download one item to its place on the device, no UI. Returns the path, or
--- nil and an error. This blocks the screen while it runs: for downloads the
--- reader didn't ask for just now, use backgroundDownload.
function Trove:fetchItem(item)
    local dest, url, why = self:downloadTarget(item)
    if not dest then return nil, why end
    local ok, err = self.api:download(url, dest)
    if not ok then return nil, err end
    self:recordDownload(item, dest)
    return dest
end

--- Download in a separate process, one item at a time, so KOReader stays
--- usable: used for chapters kept ahead and for series kept up to date.
--- Items already here or already queued are skipped.
--- Network work off the main screen: `work` runs in a separate process (a copy
--- of KOReader that only talks to Trove and fills the saved answers and covers
--- on disk), and `done` runs here once it has finished, so taps keep working
--- meanwhile. Without fork, `work` just runs here.
---
--- Only one of these runs at a time (the rest wait their turn): every one is a
--- full copy of KOReader in memory, and several at once, next to a book and
--- other plugins, can run a Kobo out of memory. If the copy can't be made
--- (usually memory is short), the work is skipped instead of run here, where
--- it would freeze the screen.
local forks = { busy = false, queue = {} }
--- Free memory in MB (MemAvailable), or nil where it can't be read.
local function free_mb()
    local fh = io.open("/proc/meminfo", "r")
    if not fh then return nil end
    local text = fh:read("*a")
    fh:close()
    local kb = text:match("MemAvailable:%s*(%d+)") or text:match("MemFree:%s*(%d+)")
    return kb and math.floor(tonumber(kb) / 1024) or nil
end

--- A background process copies KOReader's memory as it starts: never start
--- one when the Kobo is short (a big webtoon page or a cover grid open),
--- since running out can freeze the whole device rather than only KOReader.
local function room_for_child()
    local mb = free_mb()
    if mb and mb < 80 then
        logger.warn("Trove: only", mb, "MB free; not starting background work now")
        return false
    end
    return true
end

function forks.drain()
    if forks.busy then return end
    local job = table.remove(forks.queue, 1)
    if job then job.self:inBackground(job.work, job.done, job.timeout) end
end

function Trove:inBackground(work, done, timeout)
    if forks.busy then
        if #forks.queue >= 8 then
            -- Too much waiting: the oldest is dropped, and told so (done(true)).
            local dropped = table.remove(forks.queue, 1)
            if dropped.done then pcall(dropped.done, true) end
        end
        table.insert(forks.queue, { self = self, work = work, done = done, timeout = timeout })
        return
    end
    if not room_for_child() then
        if done then pcall(done, true) end
        return
    end
    forks.busy = true
    local function next_job()
        forks.busy = false
        forks.drain()
    end
    local ffiutil = require("ffi/util")
    local pid = ffiutil.runInSubProcess(function()
        self.in_child = true
        pcall(work)
    end)
    if not pid then
        logger.warn("Trove: couldn't start a background process; skipping that work")
        if done then pcall(done) end
        return next_job()
    end
    local started = os.time()
    local function poll()
        if not ffiutil.isSubProcessDone(pid) then
            if os.time() - started > (timeout or 120) then
                ffiutil.terminateSubProcess(pid)
            else
                return UIManager:scheduleIn(0.3, poll)
            end
        end
        if done then pcall(done) end
        next_job()
    end
    UIManager:scheduleIn(0.3, poll)
end

--- Build a screen from what's already on the Kobo only: saved answers and
--- covers, no network. Returns what `build` returned and whether anything was missing.
function Trove:fromSaved(build)
    self.api.cache_only, self.covers_offline = true, true
    self.api.cache_missed, self.cover_missed = false, false
    local ok, a, b = pcall(build)
    self.api.cache_only, self.covers_offline = false, false
    local missed = self.api.cache_missed or self.cover_missed
    if not ok then logger.warn("Trove: building from saved failed", a) end
    return ok, a, b, missed
end

function Trove:backgroundDownload(items, label)
    bg.queue = bg.queue or {}
    bg.ids = bg.ids or {}
    for _i, it in ipairs(items or {}) do
        if it and it.id and not bg.ids[it.id] and not self:localPath(it) then
            bg.ids[it.id] = true
            table.insert(bg.queue, it)
        end
    end
    if bg.running or #bg.queue == 0 then return end
    bg.running, bg.got, bg.names = true, 0, {}
    local ffiutil = require("ffi/util")
    local function finish()
        bg.running = false
        bg.ids = {}
        local me = live or self
        if me.grid then pcall(me.grid.redraw, me.grid) end
        local after = bg.after
        bg.after = nil
        if after then pcall(after) end
        if bg.got > 0 then
            local names = {}
            for n in pairs(bg.names) do table.insert(names, n) end
            UIManager:show(Notification:new{
                text = T(_("Trove: downloaded %1 new item(s) of %2"), bg.got, table.concat(names, ", ")) })
            if me.home then pcall(me.refreshHome, me) end
        end
    end
    local step
    step = function()
        local item = table.remove(bg.queue, 1)
        if not item then return finish() end
        if not NetworkMgr:isOnline() or not self:roomToDownload() then
            bg.queue = {}
            return finish()
        end
        local dest, url = self:downloadTarget(item)
        if not dest or lfs.attributes(dest, "mode") == "file" then return step() end
        if forks.busy then
            -- Another background job is running: only one at a time.
            table.insert(bg.queue, 1, item)
            return UIManager:scheduleIn(2, step)
        end
        if not room_for_child() then
            bg.queue = {}
            return finish()
        end
        local api = self.api
        forks.busy = true
        local pid = ffiutil.runInSubProcess(function() api:download(url, dest) end)
        if not pid then forks.busy = false end
        if not pid then
            -- Couldn't start a separate process (memory is short): stop here
            -- rather than download on the main screen and freeze it. What's
            -- left is picked up by the next check.
            logger.warn("Trove: couldn't start a background download; stopping the queue")
            bg.queue = {}
            return finish()
        end
        local started = os.time()
        local function poll()
            if not ffiutil.isSubProcessDone(pid) then
                if os.time() - started > 600 then
                    ffiutil.terminateSubProcess(pid)
                    forks.busy = false
                    os.remove(dest .. ".part")
                    return UIManager:scheduleIn(0.2, step)
                end
                return UIManager:scheduleIn(0.5, poll)
            end
            forks.busy = false
            forks.drain()
            if lfs.attributes(dest, "mode") == "file" then
                self:recordDownload(item, dest)
                bg.got = bg.got + 1
                bg.names[item.series_name or label or item.title or "?"] = true
                local me = live or self
                if me.grid and UIManager:isWidgetShown(me.grid) then pcall(me.grid.redraw, me.grid) end
            end
            UIManager:scheduleIn(0.2, step)
        end
        UIManager:scheduleIn(0.5, poll)
    end
    step()
end

--- Download one book. open_after: true opens it, false doesn't, nil follows
--- the "Open books after downloading" setting (off by default).
function Trove:downloadItem(item, open_after, done)
    if open_after == nil then open_after = self.settings:isTrue("open_after_download") end
    if not pick_format(item) then
        UIManager:show(InfoMessage:new{ text = T(_("“%1” isn't in a format KOReader can open (%2)."),
            item.title or "", table.concat(item.formats or {}, ", ")) })
        return
    end
    NetworkMgr:runWhenOnline(function()
        local msg = InfoMessage:new{ text = T(_("Downloading “%1”…"), item.title or ""), dismissable = false }
        UIManager:show(msg)
        UIManager:forceRePaint()
        local dest, err = self:fetchItem(item)
        UIManager:close(msg)
        if not dest then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't download it: %1"), err) })
            return
        end
        if self.grid then self.grid:redraw() end
        if open_after then
            self:openFile(dest)
        else
            if done then done(dest) end
            UIManager:show(InfoMessage:new{ text = T(_("Downloaded “%1”."), item.title or ""), timeout = 2 })
        end
    end)
end

--- Covers chosen in a grid's select mode: download the books, and every
--- chapter or book of a chosen series, that aren't on the Kobo yet.
function Trove:downloadPicked(entries, after)
    NetworkMgr:runWhenOnline(function()
        local todo, seen, online, here = {}, {}, 0, 0
        local function add(it)
            if seen[it.id] then return end
            seen[it.id] = true
            if self:localPath(it) then here = here + 1
            elseif pick_format(it) and not (it.streamed and #(it.formats or {}) == 0) then table.insert(todo, it)
            else online = online + 1 end
        end
        for _i, e in ipairs(entries) do
            local sid = e.pick_series or e.sid
            if sid then
                local detail = self.api:get(string.format("/api/v1/series/%d", sid))
                if detail then
                    for _j, it in ipairs(self:seriesEntries(detail, sid)) do add(it) end
                end
            elseif e.item then
                add(e.item)
            end
        end
        if #todo == 0 then
            UIManager:show(InfoMessage:new{ timeout = 4, text = online > 0
                and T(_("Nothing to download: %1 already here, %2 have no file KOReader can open."), here, online)
                or _("Everything you chose is already on this device.") })
            return
        end
        -- In the background, one at a time, so the Kobo stays usable (and
        -- doesn't freeze) while a big selection comes down.
        bg.after = after
        self:backgroundDownload(todo, _("your selection"))
        local text = T(_("Downloading %1 in the background. Covers get their mark as each one arrives."), #todo)
        if here > 0 then text = text .. "\n" .. T(_("%1 were already here."), here) end
        if online > 0 then text = text .. "\n" .. T(_("%1 have no file KOReader can open."), online) end
        UIManager:show(InfoMessage:new{ text = text, timeout = 5 })
    end)
end

-- Whole series ---------------------------------------------------------------------

--- Every volume, chapter and special of a series detail, in reading order.
function Trove:seriesEntries(detail, series_id)
    local out = {}
    for _, kind in ipairs({ "volumes", "chapters", "specials" }) do
        for _, e in ipairs(detail[kind] or {}) do
            e.series_id = e.series_id or series_id
            e.series_name = e.series_name or detail.name
            e.media_type = e.media_type or detail.media_type or "comic"
            table.insert(out, e)
        end
    end
    return out
end

--- Which of these still need downloading: (to download, online-only on Trove).
function Trove:missing(entries, unread_only)
    local todo, online = {}, 0
    for _, e in ipairs(entries) do
        local finished = e.progress and e.progress.status == "finished"
        if not self:localPath(e) and not (unread_only and finished) then
            if pick_format(e) then table.insert(todo, e) else online = online + 1 end
        end
    end
    return todo, online
end

--- Download several items one after another. With a label, a "3 of 12" note
--- shows as it goes. Returns how many came down and how many failed.
--- Free space where downloads go, in bytes (nil if the device can't say).
function Trove:freeSpace()
    local disk = util.diskUsage and util.diskUsage(self:downloadDir()) or nil
    return disk and disk.available or nil
end

--- Is there room for another download? Keeps at least "min_free_mb" (1 GB by
--- default) free: a Kobo that runs out of space crashes and can reset itself.
--- When space is short, finished chapters are deleted first (they stay in
--- Trove), unless that's switched off.
function Trove:roomToDownload()
    local free = self:freeSpace()
    if not free then return true end
    local need = (tonumber(self.settings:readSetting("min_free_mb")) or 1024) * 1048576
    if free >= need then self.warned_full = false return true end
    if self.settings:nilOrTrue("clean_when_full") then
        local found = self:readChapters()
        for _i, file in ipairs(found) do
            self:forgetFile(file, true)
            if (self:freeSpace() or 0) >= need then break end
        end
        self.settings:flush()
        self:flushReportsSoon()
        free = self:freeSpace() or 0
        if free >= need then return true end
    end
    if not self.warned_full then
        self.warned_full = true
        UIManager:show(InfoMessage:new{ text = T(_("Trove stopped downloading: only %1 is free on this device.\n\nDelete some books or finished chapters to make room. Trove keeps at least %2 free so KOReader doesn't crash."),
            human_size(free), human_size(need)) })
    end
    return false
end

function Trove:downloadMany(items, label, limit)
    local done, failed, msg = 0, 0, nil
    local total = limit and math.min(limit, #items) or #items
    for i = 1, total do
        if label then
            if msg then UIManager:close(msg) end
            msg = InfoMessage:new{ text = T(_("Downloading %1\n%2 of %3…"), label, i, total), dismissable = false }
            UIManager:show(msg)
            UIManager:forceRePaint()
        end
        if not self:roomToDownload() then break end
        if self:fetchItem(items[i]) then done = done + 1 else failed = failed + 1 end
    end
    if msg then UIManager:close(msg) end
    return done, failed
end

--- Comics downloaded in grayscale on a colour screen: fetch them again in colour.
function Trove:redownloadComicsInColour()
    NetworkMgr:runWhenOnline(function()
        local meta = self.settings:readSetting("comic_files") or {}
        local items = {}
        for path, m in pairs(meta) do
            if m.id and lfs.attributes(path, "mode") == "file" then
                local detail = self.api:get(string.format("/api/v1/items/%d", m.id))
                if detail then table.insert(items, detail) end
            end
        end
        if #items == 0 then
            UIManager:show(InfoMessage:new{ text = _("No downloaded comics to redo."), timeout = 3 })
            return
        end
        local done, failed = self:downloadMany(items, _("comics in colour"))
        UIManager:show(InfoMessage:new{ text = failed > 0
            and T(_("Redownloaded %1 chapter(s) in colour. %2 failed."), done, failed)
            or T(_("Redownloaded %1 chapter(s) in colour."), done), timeout = 4 })
    end)
end

-- Tidying: chapters into Manhwa/<series>/ ------------------------------------------

--- Move a downloaded file, with KOReader's reading data, history and collections.
local function move_book(old, new)
    local dir = new:match("^(.*)/[^/]+$")
    if dir and lfs.attributes(dir, "mode") ~= "directory" then util.makePath(dir) end
    local ok_ds, DocSettings = pcall(require, "docsettings")
    local old_sdr = ok_ds and DocSettings.getSidecarDir and DocSettings:getSidecarDir(old) or nil
    local ok, err = os.rename(old, new)
    if not ok then return false, err end
    if ok_ds and DocSettings.updateLocation then
        pcall(DocSettings.updateLocation, old, new)
    elseif old_sdr and lfs.attributes(old_sdr, "mode") == "directory" then
        pcall(os.rename, old_sdr, DocSettings:getSidecarDir(new))
    end
    pcall(function() require("readhistory"):updateItem(old, new) end)
    pcall(function() require("readcollection"):updateItem(old, new) end)
    return true
end

--- Put chapters downloaded before plugin 3.3 where new ones go, with chapter
--- names: Manhwa/<series>/Chapter 012 - Name.cbz. Returns how many moved.
function Trove:tidyComicFiles()
    local meta = self.settings:readSetting("comic_files") or {}
    local downloads = self.settings:readSetting("downloads") or {}
    local details, moved, failed = {}, 0, 0
    local old_dirs = {}
    local paths = {}
    for path in pairs(meta) do table.insert(paths, path) end
    for _, path in ipairs(paths) do
        local m = meta[path]
        if m and m.id and lfs.attributes(path, "mode") == "file" then
            local entry
            if m.series_id then
                local key = tostring(m.series_id)
                if details[key] == nil then
                    details[key] = self.api:isConnected() and self.api:getCached(string.format("/api/v1/series/%d", m.series_id)) or false
                end
                if details[key] then
                    for _, e in ipairs(self:seriesEntries(details[key], m.series_id)) do
                        if e.id == m.id then entry = e break end
                    end
                end
            end
            local item = entry or { id = m.id, media_type = "comic", series_id = m.series_id, series_name = m.series,
                                    number = m.number, kind = m.kind, side = m.side, title = m.title }
            item.media_type = "comic"
            if item.series_name or m.series then
                item.series_name = item.series_name or m.series
                local ext = path:match("%.([^./]+)$") or "cbz"
                local dest = self:folderFor(item) .. "/" .. comic_file_name(item, ext)
                if dest ~= path and lfs.attributes(dest, "mode") == nil then
                    if move_book(path, dest) then
                        meta[path] = nil
                        meta[dest] = { id = m.id, series_id = m.series_id, number = item.number or m.number,
                                       series = item.series_name, kind = item.kind, side = item.side,
                                       title = item.official_title or item.title }
                        for id, p in pairs(downloads) do if p == path then downloads[id] = dest end end
                        old_dirs[path:match("^(.*)/[^/]+$") or ""] = true
                        moved = moved + 1
                    else
                        failed = failed + 1
                    end
                end
            end
        end
    end
    self.settings:saveSetting("comic_files", meta)
    self.settings:saveSetting("downloads", downloads)
    self.settings:flush()
    -- Folders left empty by the move.
    for dir in pairs(old_dirs) do pcall(lfs.rmdir, dir) end
    return moved, failed
end

function Trove:tidyComicFilesNow()
    NetworkMgr:runWhenOnline(function()
        local msg = InfoMessage:new{ text = _("Tidying chapter files…"), dismissable = false }
        UIManager:show(msg)
        UIManager:forceRePaint()
        local moved, failed = self:tidyComicFiles()
        UIManager:close(msg)
        UIManager:show(InfoMessage:new{ text = (moved == 0 and failed == 0)
            and _("Every chapter is already in its series folder.")
            or T(_("Moved %1 chapter(s) into their series folders, with their chapter names."), moved)
                .. (failed > 0 and ("\n" .. T(_("%1 couldn't be moved."), failed)) or ""), timeout = 5 })
    end)
end

-- Freeing space: chapters already read ----------------------------------------------

local function is_finished(file)
    local ok, DocSettings = pcall(require, "docsettings")
    if not ok or not DocSettings:hasSidecarFile(file) then return false end
    local ds = DocSettings:open(file)
    local summary = ds:readSetting("summary") or {}
    local pct = ds:readSetting("percent_finished") or 0
    return summary.status == "complete" or pct >= 0.98
end

--- Delete one downloaded chapter, its reading data and Trove's notes about it.
--- Before a finished chapter is deleted, tell Trove it's read. Queued on the
--- device (the outbox), so it goes the moment there's Wi-Fi even if the
--- chapter was deleted offline; nothing has to be synced one by one.
function Trove:reportFinished(file, finished)
    if not self.api or not self.api:isConnected() then return end
    local id = ((self.settings:readSetting("comic_files") or {})[file] or {}).id
    if not id then
        for k, path in pairs(self.settings:readSetting("downloads") or {}) do
            if path == file then id = tonumber(k) break end
        end
    end
    local hash
    local ok, DocSettings = pcall(require, "docsettings")
    if ok and DocSettings:hasSidecarFile(file) then
        local ds = DocSettings:open(file)
        local summary = ds:readSetting("summary") or {}
        local pct = tonumber(ds:readSetting("percent_finished")) or 0
        if summary.status == "complete" or pct >= 0.99 then finished = true end
        hash = ds:readSetting("partial_md5_checksum")
    end
    if not finished then return end
    if not hash then
        local okh, h = pcall(util.partialMD5, file)
        hash = okh and h or nil
    end
    if not id and not hash then return end
    self.api:queue("docstatus:" .. (hash or ("item" .. id)), "PUT", "/kosync/trove/status",
        { document = hash, item_id = id, status = "complete" }, self:syncHeaders())
    self.report_flush = true
end

--- Send the read chapters queued by reportFinished, shortly after a clean-up.
function Trove:flushReportsSoon()
    if not self.report_flush then return end
    self.report_flush = false
    if NetworkMgr:isOnline() then
        UIManager:scheduleIn(2, function() pcall(self.flushOutbox, self) end)
    end
end

--- A zip-based book (CBZ, EPUB) ends with a "PK\5\6" record; a file cut
--- short (the Kobo forced off mid-write) doesn't, and KOReader then says
--- "No reader engine for this file". Read only the file's last few KB.
local function zip_looks_whole(path)
    local fh = io.open(path, "rb")
    if not fh then return true end
    local size = fh:seek("end")
    if not size or size < 22 then fh:close() return false end
    fh:seek("set", math.max(0, size - 4096))
    local tail = fh:read("*a") or ""
    fh:close()
    return tail:find("PK\5\6", 1, true) ~= nil
end

--- Once per start: Trove downloads that are damaged are removed, so they
--- download again (series kept up to date) or can be fetched from Trove, and
--- KOReader is kept from reopening one at start.
function Trove:checkDamagedDownloads()
    local downloads = self.settings:readSetting("downloads") or {}
    local bad = {}
    for id, path in pairs(downloads) do
        if type(path) == "string" and lfs.attributes(path, "mode") == "file" then
            local ext = (path:match("%.([%w]+)$") or ""):lower()
            if (ext == "cbz" or ext == "epub" or ext == "zip") and not zip_looks_whole(path) then
                table.insert(bad, { id = id, path = path })
            end
        end
    end
    if #bad == 0 then return end
    local last = G_reader_settings:readSetting("lastfile")
    local names = {}
    for _i, b in ipairs(bad) do
        logger.warn("Trove: damaged download, removing", b.path)
        os.remove(b.path)
        downloads[b.id] = nil
        if last == b.path then G_reader_settings:delSetting("lastfile") end
        table.insert(names, (b.path:match("([^/]+)$") or b.path))
    end
    self.settings:saveSetting("downloads", downloads)
    self.settings:flush()
    G_reader_settings:flush()
    UIManager:scheduleIn(2, function()
        UIManager:show(InfoMessage:new{
            text = T(_("Trove removed %1 damaged download(s), probably cut short when the Kobo was forced off. Download them again from Trove (chapters of series kept up to date come back by themselves):\n%2"),
                #bad, table.concat(names, "\n")),
        })
    end)
end

function Trove:forgetFile(file, finished)
    local size = lfs.attributes(file, "size") or 0
    pcall(self.reportFinished, self, file, finished)
    os.remove(file)
    local ok, DocSettings = pcall(require, "docsettings")
    if ok then pcall(function() DocSettings:open(file):purge() end) end
    local meta = self.settings:readSetting("comic_files") or {}
    meta[file] = nil
    self.settings:saveSetting("comic_files", meta)
    local downloads = self.settings:readSetting("downloads") or {}
    for id, path in pairs(downloads) do
        if path == file then downloads[id] = nil end
    end
    self.settings:saveSetting("downloads", downloads)
    return size
end

--- Delete these files from the Kobo (with their reading notes and Trove's
--- records), then any folders the deletion left empty. Read ones are reported
--- to Trove first. Returns how many were removed and the bytes freed.
function Trove:removeFiles(files)
    local n, freed, dirs = 0, 0, {}
    for _i, file in ipairs(files) do
        if lfs.attributes(file, "mode") == "file" then
            freed = freed + (self:forgetFile(file) or 0)
            pcall(function() require("readhistory"):removeItemByPath(file) end)
            pcall(function() require("readcollection"):removeItem(file) end)
            n = n + 1
            dirs[file:match("^(.*)/[^/]+$") or ""] = true
        end
    end
    self.settings:flush()
    self:flushReportsSoon()
    -- Empty folders go too (a series folder, then Manhwa/ stays).
    local keep = { [self:storageDir()] = true, [self:downloadDir()] = true,
                   [self:downloadDir() .. "/Manhwa"] = true, [self:downloadDir() .. "/Series"] = true,
                   [self:downloadDir() .. "/Standalone"] = true }
    for dir in pairs(dirs) do
        local d = dir
        while d and d ~= "" and not keep[d] do
            local empty = true
            for name in lfs.dir(d) do
                if name ~= "." and name ~= ".." then
                    local p = d .. "/" .. name
                    if name:match("%.sdr$") or name == "cover.jpg" or name == ".cover.jpg" then
                        pcall(function()
                            if lfs.attributes(p, "mode") == "directory" then
                                for f in lfs.dir(p) do if f ~= "." and f ~= ".." then os.remove(p .. "/" .. f) end end
                                lfs.rmdir(p)
                            else os.remove(p) end
                        end)
                    else
                        empty = false
                    end
                end
            end
            if not empty or not lfs.rmdir(d) then break end
            d = d:match("^(.*)/[^/]+$")
        end
    end
    return n, freed
end

--- Every book file under a folder (a few levels down).
function Trove:filesIn(dir, out, depth)
    out, depth = out or {}, depth or 0
    if depth > 4 then return out end
    local ok, iter, state = pcall(lfs.dir, dir)
    if not ok then return out end
    for name in iter, state do
        if name:sub(1, 1) ~= "." and not name:match("%.sdr$") then
            local p = dir .. "/" .. name
            local mode = lfs.attributes(p, "mode")
            if mode == "directory" then self:filesIn(p, out, depth + 1)
            elseif mode == "file" and name ~= "cover.jpg" and (name:match("%.[%w]+$") or "") ~= ".jpg" then
                table.insert(out, p)
            end
        end
    end
    return out
end

--- The files of a Trove series that are on the Kobo.
function Trove:seriesFiles(series_id)
    local out, seen = {}, {}
    for path, m in pairs(self.settings:readSetting("comic_files") or {}) do
        if m.series_id == series_id and lfs.attributes(path, "mode") == "file" then
            table.insert(out, path) seen[path] = true
        end
    end
    local detail = self.api:getCached(string.format("/api/v1/series/%d", series_id))
    if type(detail) == "table" then
        for _i, e in ipairs(self:seriesEntries(detail, series_id)) do
            local p = self:localPath(e)
            if p and not seen[p] then table.insert(out, p) seen[p] = true end
        end
    end
    table.sort(out)
    return out
end

--- Ask, then delete these files. `what` names them ("Heat Stroke").
function Trove:confirmRemove(files, what, after)
    if #files == 0 then
        UIManager:show(InfoMessage:new{ text = _("Nothing of this is on the Kobo."), timeout = 3 })
        return
    end
    local size = 0
    for _i, f in ipairs(files) do size = size + (lfs.attributes(f, "size") or 0) end
    local ConfirmBox = require("ui/widget/confirmbox")
    UIManager:show(ConfirmBox:new{
        text = T(_("Remove %1 from this Kobo?\n\n%2 file(s), %3. It all stays in Trove; read chapters are marked read there first."),
            what, #files, human_size(size)),
        ok_text = _("Remove"),
        ok_callback = function()
            local n, freed = self:removeFiles(files)
            UIManager:show(InfoMessage:new{ text = T(_("Removed %1 file(s), freed %2."), n, human_size(freed)), timeout = 3 })
            if after then after() end
        end,
    })
end

--- Finished comic chapters: the ones Trove downloaded, plus any comic file in
--- the folders Trove downloads chapters to (Manhwa/ and each library's own
--- folder), in case the plugin's notes were reset. Never the rest of storage.
function Trove:readChapters()
    local files = {}
    for file in pairs(self.settings:readSetting("comic_files") or {}) do files[file] = true end
    local function walk(dir, depth)
        if depth > 3 then return end
        for name in lfs.dir(dir) do
            if name ~= "." and name ~= ".." then
                local path = dir .. "/" .. name
                local mode = lfs.attributes(path, "mode")
                if mode == "directory" and not name:match("%.sdr$") then
                    walk(path, depth + 1)
                elseif mode == "file" and name:lower():match("%.cb[zrt7]$") then
                    files[path] = true
                end
            end
        end
    end
    local roots, seen = { self:downloadDir() .. "/Manhwa" }, {}
    local prefs = self.settings:readSetting("server_prefs") or {}
    local ids = {}
    for k in pairs(self.settings:readSetting("library_dirs") or {}) do ids[k] = true end
    for k in pairs(type(prefs.library_folders) == "table" and prefs.library_folders or {}) do ids[k] = true end
    for k in pairs(ids) do
        local d = self:libraryDir(k)
        if d then table.insert(roots, d) end
    end
    for _i, root in ipairs(roots) do
        if not seen[root] and lfs.attributes(root, "mode") == "directory" then
            seen[root] = true
            pcall(walk, root, 0)
        end
    end
    local found, bytes = {}, 0
    for file in pairs(files) do
        if lfs.attributes(file, "mode") == "file" and is_finished(file) then
            table.insert(found, file)
            bytes = bytes + (lfs.attributes(file, "size") or 0)
        end
    end
    table.sort(found)
    return found, bytes
end

function Trove:cleanUpReadChapters()
    local found, bytes = self:readChapters()
    if #found == 0 then
        UIManager:show(InfoMessage:new{ text = _("No finished chapters on this device."), timeout = 3 })
        return
    end
    local ConfirmBox = require("ui/widget/confirmbox")
    UIManager:show(ConfirmBox:new{
        text = T(_("Delete %1 finished chapter(s) from this device?\nThat frees %2.\n\nThey stay in Trove, and your progress there is kept."),
            #found, human_size(bytes)),
        ok_text = _("Delete"),
        ok_callback = function()
            local freed = 0
            for _, file in ipairs(found) do freed = freed + self:forgetFile(file, true) end
            self.settings:flush()
            self:flushReportsSoon()
            UIManager:show(InfoMessage:new{ text = T(_("Freed %1."), human_size(freed)), timeout = 3 })
        end,
    })
end

function Trove:followedSeries()
    return self.settings:readSetting("follow_series") or {}
end

function Trove:setFollowSeries(series_id, name, on, unread_only, ahead)
    local f = self:followedSeries()
    f[tostring(series_id)] = on and { name = name, unread_only = unread_only or false, ahead = ahead } or nil
    self.settings:saveSetting("follow_series", f)
    self.settings:flush()
end

--- Download a series (all of it, or what's unread), then keep it up to date.
--- Book series talk about books, comic series about chapters.
function Trove:downloadSeries(series_id, name, unread_only)
    NetworkMgr:runWhenOnline(function()
        local detail, err = self.api:get(string.format("/api/v1/series/%d", series_id))
        if not detail then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load the series: %1"), err) })
            return
        end
        local sname = detail.name or name or ""
        local books = detail.media_type and detail.media_type ~= "comic"
        local entries = self:seriesEntries(detail, series_id)
        local todo, online = self:missing(entries, unread_only)
        self:setFollowSeries(series_id, sname, true, unread_only)
        local later = books and _("New books in this series will download when the Kobo checks in.")
            or _("New chapters will download when the Kobo checks in.")
        if #todo == 0 then
            local text
            if online > 0 then
                text = books
                    and T(_("%1 book(s) in “%2” have no e-book file in Trove (only audiobook or online), so they can't be downloaded."), online, sname)
                    or T(_("Everything downloadable is already here. %1 chapter(s) are online-only on Trove: download them there first."), online)
            elseif books and #entries <= 1 then
                text = T(_("This is the only book of “%1” in your Trove library, and it's already on this device."), sname)
            elseif books then
                text = T(_("All %1 books of “%2” are already on this device."), #entries, sname)
            else
                text = _("Every chapter is already on this device.")
            end
            UIManager:show(InfoMessage:new{ text = text .. "\n" .. later, timeout = 6 })
            return
        end
        local done, failed = self:downloadMany(todo, sname)
        local text = books and T(_("Downloaded %1 of %2 books from “%3”."), done, #todo, sname)
            or T(_("Downloaded %1 of %2 from “%3”."), done, #todo, sname)
        if failed > 0 then text = text .. "\n" .. T(_("%1 failed: try again later."), failed) end
        if online > 0 then
            text = text .. "\n" .. (books and T(_("%1 have no e-book file in Trove."), online)
                or T(_("%1 are online-only on Trove."), online))
        end
        UIManager:show(InfoMessage:new{ text = text .. "\n" .. later, timeout = 6 })
    end)
end

--- Chapters from a starting point on that aren't read or on this device yet,
--- in reading order. Starts at `from_id`, else where you are in the series
--- (the chapter you're reading, or the first unread one).
function Trove:aheadOf(detail, series_id, from_id)
    local all = self:seriesEntries(detail, series_id)
    local start = from_id or detail.continue_item_id
    local i0 = 1
    if start then
        for i, e in ipairs(all) do if e.id == start then i0 = i break end end
    else
        for i, e in ipairs(all) do
            if not (e.progress and e.progress.status == "finished") then i0 = i break end
        end
    end
    local out = {}
    for i = i0, #all do
        local e = all[i]
        if not (e.progress and e.progress.status == "finished") then table.insert(out, e) end
    end
    return out
end

--- The next `count` unread chapters (all of them when count is nil): download
--- the ones not here yet. Returns what came down, what failed, what was asked for.
--- The chapters in the "keep N ahead" window that aren't on the device yet.
function Trove:aheadTodo(detail, series_id, count, from_id)
    local todo, n = {}, 0
    for _i, e in ipairs(self:aheadOf(detail, series_id, from_id)) do
        if count and n >= count then break end
        if pick_format(e) then
            n = n + 1
            if not self:localPath(e) then table.insert(todo, e) end
        end
    end
    return todo
end

function Trove:fetchAhead(detail, series_id, count, from_id, label)
    local window = {}
    for _, e in ipairs(self:aheadOf(detail, series_id, from_id)) do
        if count and #window >= count then break end
        if pick_format(e) then table.insert(window, e) end
    end
    local todo = {}
    for _, e in ipairs(window) do
        if not self:localPath(e) then table.insert(todo, e) end
    end
    local done, failed = self:downloadMany(todo, label)
    return done, failed, #window
end

--- Download the next 5, the next 10 or every chapter ahead, and keep that many
--- ahead on the Kobo as you read (count nil = all, including new ones).
function Trove:downloadAhead(series_id, name, count, from_id)
    NetworkMgr:runWhenOnline(function()
        local detail, err = self.api:get(string.format("/api/v1/series/%d", series_id))
        if not detail then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load the series: %1"), err) })
            return
        end
        local sname = detail.name or name or ""
        self:setFollowSeries(series_id, sname, true, true, count or "all")
        local done, failed, wanted = self:fetchAhead(detail, series_id, count, from_id, sname)
        local text
        if wanted == 0 then
            text = _("You've read every chapter that's in Trove. New ones will download when the Kobo checks in.")
        elseif done == 0 and failed == 0 then
            text = T(_("The next %1 chapter(s) are already on this device."), wanted)
        else
            text = T(_("Downloaded %1 chapter(s) from “%2”."), done, sname)
            if failed > 0 then text = text .. "\n" .. T(_("%1 failed: try again later."), failed) end
        end
        text = text .. "\n\n" .. (count
            and T(_("Trove keeps the next %1 chapters on the Kobo as you read. Turn it off with “Kept up to date” on the series."), count)
            or _("New chapters will download when the Kobo checks in."))
        UIManager:show(InfoMessage:new{ text = text, timeout = 7 })
        if self.grid or (self.menus and #self.menus > 0) then pcall(self.refreshOpenSeries, self, series_id, sname) end
    end)
end

--- Reopen a series screen that's showing, so ✓ marks and counts are current.
function Trove:refreshOpenSeries(series_id, sname)
    if self.open_series ~= series_id then return end
    self:closeGrid()
    self:closeMenus()
    self:showSeries(series_id, sname)
end

--- How much of a comic series to download: the next 5, the next 10, every
--- chapter ahead, or the whole series.
function Trove:chooseDownload(series_id, name, from_id)
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local function pick(fn) return function() UIManager:close(dialog) fn() end end
    dialog = ButtonDialog:new{
        title = T(_("Download from “%1”"), name or "") .. "\n" .. (from_id
            and _("Counting from this chapter.") or _("Counting from where you are.")),
        title_align = "left",
        buttons = {
            {
                { text = _("Next 5 chapters"), callback = pick(function() self:downloadAhead(series_id, name, 5, from_id) end) },
                { text = _("Next 10 chapters"), callback = pick(function() self:downloadAhead(series_id, name, 10, from_id) end) },
            },
            {
                { text = _("All chapters ahead"), callback = pick(function() self:downloadAhead(series_id, name, nil, from_id) end) },
            },
            {
                { text = _("Whole series"), callback = pick(function() self:downloadSeries(series_id, name, false) end) },
            },
            {
                { text = _("Cancel"), callback = function() UIManager:close(dialog) end },
            },
        },
    }
    UIManager:show(dialog)
end

--- After a chapter closes: top up a series kept N chapters ahead, right away.
function Trove:topUpAhead(series_id)
    local f = self:followedSeries()[tostring(series_id)]
    if not f or type(f.ahead) ~= "number" or not self.api:isConnected() or not NetworkMgr:isOnline() then return end
    -- All in the background: closing a chapter mustn't freeze the Kobo while
    -- Trove is asked about the series or the next chapters download.
    local path = string.format("/api/v1/series/%d", series_id)
    self:inBackground(function() self.api:getCached(path) end, function()
        self.api.cache_only = true
        local ok, detail = pcall(self.api.getCached, self.api, path)
        self.api.cache_only = false
        if not ok or not detail then return end
        self:backgroundDownload(self:aheadTodo(detail, series_id, f.ahead), detail.name or f.name)
    end, 60)
end

--- One small request for every series kept up to date: each one's entries in
--- reading order, only the fields used here, and read chapters left out
--- unless the whole series is kept. { [series id] = detail } or nil, err.
function Trove:followedDetails(follows)
    local list = {}
    for sid, f in pairs(follows) do
        -- Read chapters are never fetched again: they were removed from the
        -- Kobo after reading on purpose (or are read already).
        table.insert(list, { id = tonumber(sid), all = false })
    end
    local r, err = self.api:request("POST", "/api/v1/koreader/followed", { series = list })
    if type(r) == "table" and type(r.series) == "table" then return r.series end
    return nil, err
end

--- What to download for each followed series, at most `budget` in all.
--- Returns { { items = {...}, name = "..." }, ... } and the count.
function Trove:followedTodo(follows, details, budget)
    local plan, total = {}, 0
    for sid, f in pairs(follows) do
        if budget <= 0 then break end
        local detail = details[tostring(sid)]
        if type(detail) == "table" then
            local todo
            if type(f.ahead) == "number" then
                todo = self:aheadTodo(detail, tonumber(sid), math.min(f.ahead, budget))
            else
                todo = self:missing(self:seriesEntries(detail, tonumber(sid)), true)
            end
            local some = {}
            for i = 1, math.min(#todo, budget) do some[i] = todo[i] end
            if #some > 0 then
                table.insert(plan, { items = some, name = detail.name or f.name or "?" })
                total = total + #some
                budget = budget - #some
            end
        end
    end
    return plan, total
end

--- Check every series kept up to date and download what's new. One request
--- to Trove for all of them, then the downloads run in the background so the
--- Kobo stays usable. Quiet unless asked from the menu.
function Trove:syncFollowedSeries(manual)
    if session.syncing or not self.api:isConnected() then return end
    self.last_sync = os.time()
    local follows = self:followedSeries()
    if next(follows) == nil then
        if manual then UIManager:show(InfoMessage:new{ text = _("No series are kept up to date yet. Open a series and pick “Download all” or “Keep up to date”."), timeout = 5 }) end
        return
    end
    if not manual then
        local last = self.settings:readSetting("last_series_sync") or 0
        if os.time() - last < 30 * 60 then return end
    end
    local function finish(details, err)
        session.syncing = false
        if not details then
            if manual then UIManager:show(InfoMessage:new{ text = T(_("Couldn't check for new chapters: %1"), err or "?"), timeout = 5 }) end
            return
        end
        self.settings:saveSetting("last_series_sync", os.time())
        self.settings:flush()
        local plan, total = self:followedTodo(follows, details, 60)
        for _i, p in ipairs(plan) do self:backgroundDownload(p.items, p.name) end
        if manual then
            if total == 0 then
                UIManager:show(InfoMessage:new{ text = _("Nothing new in the series you keep up to date."), timeout = 3 })
            else
                local names = {}
                for _i, p in ipairs(plan) do table.insert(names, T(_("%1 (%2)"), p.name, #p.items)) end
                UIManager:show(InfoMessage:new{
                    text = T(_("Found %1 new chapter(s) or book(s). Downloading in the background, so you can keep reading:\n%2"),
                        total, table.concat(names, "\n")),
                    timeout = 6 })
            end
        end
    end
    session.syncing = true
    if manual then
        local msg = InfoMessage:new{ text = _("Checking for new chapters and books…"), dismissable = false }
        UIManager:show(msg)
        UIManager:forceRePaint()
        local ok, details, err = pcall(self.followedDetails, self, follows)
        UIManager:close(msg)
        return finish(ok and details or nil, ok and err or details)
    end
    -- Automatic: ask in a background process, so even a slow answer never
    -- freezes the Kobo; the answer comes back through a file.
    local file = DataStorage:getDataDir() .. "/cache/trove-followed.json"
    os.remove(file)
    self:inBackground(function()
        local details = self:followedDetails(follows)
        if details then
            local fh = io.open(file .. ".part", "w")
            if fh then
                fh:write(require("json").encode(details))
                fh:close()
                os.rename(file .. ".part", file)
            end
        end
    end, function()
        local details
        local fh = io.open(file, "r")
        if fh then
            local text = fh:read("*a")
            fh:close()
            os.remove(file)
            local ok, decoded = pcall(require("json").decode, text)
            if ok and type(decoded) == "table" then details = Api.denull(decoded) end
        end
        finish(details)
    end, 180)
end

--- Run the check soon, but never in the middle of a book (downloads block the screen).
function Trove:scheduleSeriesSync(delay)
    UIManager:scheduleIn(delay or 8, function()
        local ReaderUI = require("apps/reader/readerui")
        if ReaderUI.instance then
            self.sync_after_close = true
            return
        end
        pcall(self.syncFollowedSeries, self, false)
    end)
end

function Trove:onNetworkConnected()
    if not (self.api and self.api:isConnected()) then return end
    -- Everything done offline goes up together as soon as Wi-Fi is back:
    -- reading status and ratings (the outbox) and where you are in every
    -- downloaded book (one batch), with no "Sync now" per book. Even when
    -- Wi-Fi blinks, changes still waiting are sent; the rest runs at most
    -- every 2 minutes.
    local waiting = self.api:pending() > 0
    if not waiting and os.time() - session.net_at < 120 then return end
    session.net_at = os.time()
    UIManager:scheduleIn(2, function() self:syncAfterReconnect() end)
    pcall(self.hello, self)
    self:scheduleSeriesSync(8)
    UIManager:scheduleIn(15, function() pcall(self.pullKoboQueue, self) end)
end

function Trove:syncAfterReconnect()
    if self.reconnect_syncing or self.sync_now_running then return end
    local ReaderUI = require("apps/reader/readerui")
    if ReaderUI.instance then
        -- In the middle of a book: only send what's waiting (as before 3.33.1)
        -- and leave the progress batch, which works on files in the
        -- background, for when the book is closed.
        pcall(self.flushOutbox, self)
        self.reconnect_after_close = true
        return
    end
    self.reconnect_syncing = true
    local sent_changes = 0
    local ok_flush, sent = pcall(function()
        local n = self.api:pending()
        if n == 0 then return 0 end
        local got = self.api:flush()
        return got
    end)
    if ok_flush and type(sent) == "number" then sent_changes = sent end
    local ok = pcall(self.syncProgress, self, function(pushed, pulled, err)
        self.reconnect_syncing = false
        self.last_sync = os.time()
        self.sync_failed = err and true or false
        local bits = {}
        if sent_changes > 0 then table.insert(bits, T(_("%1 change(s) made offline sent"), sent_changes)) end
        if not err and pushed > 0 then table.insert(bits, T(_("%1 book(s) synced"), pushed)) end
        if not err and pulled > 0 then table.insert(bits, T(_("%1 updated from Trove"), pulled)) end
        if #bits > 0 then
            UIManager:show(Notification:new{ text = _("Trove: back online. ") .. table.concat(bits, ", ") .. "." })
        end
        if self.home then pcall(self.refreshHome, self) end
        if self.shelf then pcall(self.shelf.refresh, self.shelf) end
    end)
    if not ok then self.reconnect_syncing = false end
end

--- Chapters show the series cover in the file browser, SimpleUI and history
--- instead of their first page: KOReader uses a cover.jpg in the book's
--- sidecar folder (.sdr) as its custom cover.
function Trove:saveSeriesCover(item, dest)
    if not item.series_id then return end
    local ok_ds, DocSettings = pcall(require, "docsettings")
    if not ok_ds or not DocSettings.getSidecarDir then return end
    local sdr = DocSettings:getSidecarDir(dest)
    if lfs.attributes(sdr, "mode") ~= "directory" then util.makePath(sdr) end
    local cached = self:coverPath("series", item.series_id)
    if not cached then return end
    local src = io.open(cached, "rb")
    if not src then return end
    local data = src:read("*a")
    src:close()
    local out = io.open(sdr .. "/cover.jpg", "wb")
    if out then
        out:write(data)
        out:close()
    end
    -- Drop the cached cover KOReader already pulled from the first page.
    local ok_bim, BookInfoManager = pcall(require, "bookinfomanager")
    if ok_bim and BookInfoManager and BookInfoManager.deleteBookInfo then
        pcall(BookInfoManager.deleteBookInfo, BookInfoManager, dest)
    end
end

function Trove:openFile(path)
    self:closeMenus()
    self:closeGrid()
    if self.home then
        UIManager:close(self.home)
        self.home = nil
    end
    self:closeShelf()
    require("apps/reader/readerui"):showReader(path)
end

-- Home ----------------------------------------------------------------------------

--- Covers are saved small (about 40% of the screen's width): full-size
--- covers, decoded for a whole grid at once, ran the Kobo out of memory.
--- The first time, the old full-size ones are cleared out.
function Trove:coverDir()
    local dir = DataStorage:getDataDir() .. "/cache/trove-covers-small"
    if lfs.attributes(dir, "mode") ~= "directory" then
        util.makePath(dir)
        local old = DataStorage:getDataDir() .. "/cache/trove-covers"
        if lfs.attributes(old, "mode") == "directory" then
            pcall(function()
                for name in lfs.dir(old) do
                    if name:match("%.jpg$") then os.remove(old .. "/" .. name) end
                end
            end)
        end
    end
    return dir
end

-- The cover grid draws only covers already on the Kobo and hands the missing
-- ones to these: a check that never touches the network, and a background job.
TroveGrid.quietly = function(fn)
    local me = live
    if not me then fn() return false end
    local was_off, was_missed = me.covers_offline, me.cover_missed
    me.covers_offline, me.cover_missed = true, false
    local ok, err = pcall(fn)
    local missed = me.cover_missed
    me.covers_offline, me.cover_missed = was_off, was_missed
    if not ok then logger.warn("Trove: cover check failed", err) end
    return missed
end
TroveGrid.background = function(work, done)
    local me = live
    if not me then return end
    me:inBackground(work, done, 90)
end

--- Keep the saved covers from growing forever: past 800, the ones least
--- recently used go until 600 are left. Runs in the background.
function Trove:pruneCovers()
    local dir = self:coverDir()
    local files = {}
    for name in lfs.dir(dir) do
        if name:match("%.jpg$") then
            local path = dir .. "/" .. name
            table.insert(files, { path = path, at = lfs.attributes(path, "access") or 0 })
        end
    end
    if #files <= 800 then return end
    table.sort(files, function(a, b) return a.at < b.at end)
    for i = 1, #files - 600 do os.remove(files[i].path) end
end

function Trove:coverWidth()
    local Screen = require("device").screen
    return math.max(240, math.min(600, math.floor(Screen:getWidth() * 0.4)))
end

function Trove:coverPath(kind, id)
    local dir = self:coverDir()
    local path = string.format("%s/%s-%d.jpg", dir, kind, id)
    if lfs.attributes(path, "mode") == "file" then return path end
    if self.covers_offline then
        -- Drawing a screen right away: fetch the missing cover in the background instead.
        self.cover_missed = true
        return nil
    end
    -- Only skip when Wi-Fi is plainly off: isOnline() can say no on a home
    -- network that has no route to the wider internet, even though Trove is right there.
    if NetworkMgr.isWifiOn and not NetworkMgr:isWifiOn() and not NetworkMgr:isConnected() then return nil end
    if self.cover_failures and self.cover_failures > 3 then return nil end
    local ok = self.api:download(string.format("/api/v1/%s/%d/cover?w=%d", kind == "series" and "series" or "items", id, self:coverWidth()), path)
    if not ok then self.cover_failures = (self.cover_failures or 0) + 1 end
    return ok and path or nil
end

--- The cover to show for an item: the series cover for comic chapters.
function Trove:coverFor(item)
    return (item.media_type == "comic" and item.series_id) and self:coverPath("series", item.series_id)
        or (item.has_cover and self:coverPath("items", item.id)) or nil
end

function Trove:entryFor(item, kind, lazy)
    local subtitle, badge
    if kind == "continue" then
        local pct = item.progress and item.progress.percent
        subtitle = item.media_type == "comic" and chapter_label(item) or table.concat(item.authors or {}, ", ")
        badge = pct and pct > 0 and string.format("%d%%", math.floor(pct + 0.5)) or nil
    elseif kind == "new" then
        local n = item.series_index
        local label = n and T(_("Chapter %1"), num_str(n)) or item.title
        subtitle = label .. (TroveHome.ago(item.released_at) and (" · " .. TroveHome.ago(item.released_at)) or "")
        local extra = (item.series_item_count or 1) - 1
        badge = extra > 0 and ("+" .. extra) or nil
    elseif item.media_type == "comic" and item.series_name then
        subtitle = chapter_label(item)
    else
        subtitle = table.concat(item.authors or {}, ", ")
        if subtitle == "" then subtitle = item.series_name or "" end
    end
    local title = (item.media_type == "comic" and item.series_name) or item.title
    local cover = not lazy and self:coverFor(item) or nil
    return {
        title = title,
        subtitle = subtitle,
        badge = badge,
        cover = cover,
        downloaded = self:localPath(item) ~= nil,
        on_tap = function() self:openItem(item) end,
        on_hold = function() self:quickMenu(item) end,
        progress = item.progress and item.progress.percent or nil,
        authors = table.concat(item.authors or {}, ", "),
        item = item,
    }
end

--- The home sections you've switched on (Trove settings → Home sections).
local HOME_SECTIONS = {
    { key = "tiles", label = _("Dashboard tiles on page 1"), default = true },
    { key = "hero", label = _("Now reading card"), default = true },
    { key = "stats", label = _("Reading stats (streak, goal, this week)"), default = true },
    { key = "actions", label = _("Quick actions (Wi-Fi, light, new chapters)"), default = true },
    { key = "continue", label = _("Continue reading"), default = true },
    { key = "new", label = _("New chapters"), default = true },
    { key = "recent", label = _("Recently added"), default = true },
    { key = "want", label = _("Want to read"), default = false },
    { key = "shelves", label = _("Pinned Trove shelves"), default = true },
}

function Trove:sectionOn(key)
    local on = self.settings:readSetting("home_sections") or {}
    if on[key] ~= nil then return on[key] end
    for _, s in ipairs(HOME_SECTIONS) do if s.key == key then return s.default end end
    return false
end

--- Fetch the home sections from Trove. Each list is kept on the device, so Home
--- still opens (with what was there last time) without Wi-Fi.
function Trove:loadSections()
    self.cover_failures = 0
    pcall(self.hello, self)
    local data, first_err, stale = { continue = {}, new = {}, recent = {}, want = {} }, nil, false
    -- The Home tiles that need a list even when its row below is turned off.
    local tile_on = {}
    if self:sectionOn("tiles") then
        for _i, t in ipairs(require("trove_bento").clean(self.settings:readSetting("home_tiles"))) do tile_on[t.id] = true end
    end
    local TILE_FOR = { new = "newch", want = "want", recent = "recent" }
    local function fetch(key, path, params, pick)
        if not self:sectionOn(key) and not tile_on[TILE_FOR[key] or ""] then return end
        local got, err, old = self.api:getCached(path, params)
        if got then
            data[key] = pick and pick(got) or got
            stale = stale or old
        end
        if err and not first_err then first_err = err end
    end
    fetch("continue", "/api/v1/dashboard/continue", { limit = 12 })
    fetch("new", "/api/v1/dashboard/new-chapters", { days = 30, limit = 12 })
    fetch("recent", "/api/v1/items", { sort = "added", order = "desc", collapse_series = "true", limit = 24, home = "true" },
        function(page) data.library_total = page.total return page.items end)
    -- The library's size counts the libraries left off Home too.
    if data.library_total then
        local all = self.api:getCached("/api/v1/items", { collapse_series = "true", limit = 1 })
        data.library_total = all and all.total or data.library_total
    end
    -- Recently added = the last week (at least a few, so it's never empty).
    if data.recent and #data.recent > 0 then
        local week_ago = os.date("!%Y-%m-%dT%H:%M:%S", os.time() - 7 * 86400)
        local kept = {}
        for i, it in ipairs(data.recent) do
            if i <= 6 or (type(it.added_at) == "string" and it.added_at >= week_ago) then table.insert(kept, it) end
        end
        data.recent = kept
    end
    fetch("want", "/api/v1/want-to-read", { home = "true" })
    if self:sectionOn("stats") then
        local got = self.api:getCached("/api/v1/stats", { days = 7 })
        self.home_stats = got and self:statCards(got) or nil
    else
        self.home_stats = nil
    end
    local shelf_rows = {}
    if self:sectionOn("shelves") then
        local shelves = self.api:getCached("/api/v1/shelves") or {}
        for _, sh in ipairs(shelves) do
            if sh.pinned and #shelf_rows < 3 then
                local page = self.api:getCached(string.format("/api/v1/shelves/%d/items", sh.id), { limit = 12, home = "true" })
                if page and page.items and #page.items > 0 then
                    table.insert(shelf_rows, { shelf = sh, items = page.items })
                end
            end
        end
    end
    if first_err then
        self.home_message = stale and T(_("Offline: showing what was saved. (%1)"), first_err)
            or T(_("Couldn't reach Trove: %1"), first_err)
    else
        self.home_message = nil
    end

    -- Comics: one card per series in Continue reading.
    local seen, cont = {}, {}
    for _, it in ipairs(data.continue or {}) do
        if not (it.media_type == "comic" and it.series_id and seen[it.series_id]) then
            if it.series_id then seen[it.series_id] = true end
            if it.media_type ~= "podcast" and it.media_type ~= "audiobook" then table.insert(cont, it) end
        end
    end
    local function list(items, kind)
        local out = {}
        for _, it in ipairs(items or {}) do
            if it.media_type ~= "podcast" and it.media_type ~= "audiobook" then
                table.insert(out, self:entryFor(it, kind))
            end
        end
        return out
    end
    local sections = {}
    -- The book to pick up again: the dashboard's big card (and not again in the row below).
    self.home_hero = nil
    local cont_row = cont
    if self:sectionOn("hero") and cont[1] then
        self.home_hero = self:entryFor(cont[1], "continue")
        cont_row = { unpack(cont, 2) }
    end
    if self:sectionOn("continue") and (#cont_row > 0 or not self.home_hero) then
        table.insert(sections, { title = _("Continue reading"), entries = list(cont_row, "continue"), raw = cont,
            kind = "continue", empty = _("Nothing in progress.") })
    end
    if self:sectionOn("new") and #(data.new or {}) > 0 then
        table.insert(sections, { title = _("New chapters"), entries = list(data.new, "new"), raw = data.new, kind = "new" })
    end
    if self:sectionOn("recent") then
        table.insert(sections, { title = _("Recently added"), entries = list(data.recent, "recent"), raw = data.recent, kind = "recent" })
    end
    if self:sectionOn("want") then
        table.insert(sections, { title = _("Want to read"), entries = list(data.want, "want"), raw = data.want, kind = "want" })
    end
    for _, row in ipairs(shelf_rows) do
        table.insert(sections, { title = row.shelf.name, entries = list(row.items, "recent"), raw = row.items, kind = "recent" })
    end

    if self.settings:isTrue("hide_empty_sections") then
        local kept = {}
        for _, s in ipairs(sections) do if #s.entries > 0 then table.insert(kept, s) end end
        sections = kept
    end
    for _, s in ipairs(sections) do
        s.on_more = function() self:showList(s.title, s.raw, s.kind) end
    end
    self.home_bento = nil
    if self:sectionOn("tiles") then
        local ok, bento = pcall(self.buildBento, self, cont, data)
        if ok then self.home_bento = bento else logger.warn("Trove: home tiles failed", bento) end
    end
    return sections
end

local function greeting_text()
    local h = tonumber(os.date("%H"))
    if h < 5 then return _("Good night") end
    if h < 12 then return _("Good morning") end
    if h < 18 then return _("Good afternoon") end
    return _("Good evening")
end

local function duration(secs)
    local h, m = math.floor(secs / 3600), math.floor((secs % 3600) / 60)
    return h > 0 and string.format("%dh %02dm", h, m) or string.format("%dm", m)
end

--- Page 1 of Home as tiles (trove_bento.lua): what's on the go, the week,
--- the goal, a highlight, something to discover and what's new.
function Trove:buildBento(cont, data)
    local b = {}
    local name = self.settings:readSetting("username")
    b.greeting = greeting_text() .. ((name and name ~= "") and (", " .. name:gsub("^%l", string.upper)) or "")
    b.message = self.home_message
    b.on_search = function() self:showSearch() end
    b.on_files = function() self:showLocalFiles() end
    b.sync = self:syncState()
    b.storage = self:storageLine()
    b.on_storage = function() self:showStorage() end
    b.on_menu = function() self:showHomeMenu() end
    b.on_stats = function() self:showTroveMenu() end
    b.hero = self.home_hero or (cont[1] and self:entryFor(cont[1], "continue")) or nil
    if b.hero and cont[1] and not self:flag("hero_opens", true) then
        local first = cont[1]
        b.hero.on_tap = function() self:showBook(first) end
    end
    b.tiles = self.settings:readSetting("home_tiles")

    -- Streak, the week and the goal, from /stats.
    local st = self.api:getCached("/api/v1/stats", { days = 7 }) or {}
    local by_day = {}
    for _, d in ipairs(st.days or {}) do if d.day then by_day[d.day] = d.seconds or 0 end end
    local week, bars, total = {}, {}, 0
    for i = 6, 0, -1 do
        local secs = by_day[os.date("%Y-%m-%d", os.time() - i * 86400)] or 0
        table.insert(week, secs > 0)
        table.insert(bars, secs)
        total = total + secs
    end
    b.streak = { days = st.streak and st.streak.current or 0, week = week }
    local today_secs = by_day[os.date("%Y-%m-%d")] or 0
    b.today = { text = today_secs > 0 and duration(today_secs) or _("Not yet"),
        sub = today_secs > 0 and _("read today") or _("nothing read today") }
    b.week = { text = duration(total), bars = bars }
    local goal = st.goal or {}
    local yday = tonumber(os.date("%j")) or 1
    local year_days = (tonumber(os.date("%Y")) % 4 == 0) and 366 or 365
    b.goal = { done = goal.done or 0, target = goal.target, year = goal.year or os.date("%Y"),
               pace = (goal.done or 0) > 0 and math.floor((goal.done or 0) / yday * year_days + 0.5) or nil }

    local Event = require("ui/event")
    local Device = require("device")
    local wifi_on = NetworkMgr.isWifiOn and NetworkMgr:isWifiOn()
    b.actions = {
        { icon = "wifi", on = wifi_on, callback = function()
            UIManager:broadcastEvent(Event:new("ToggleWifi"))
            UIManager:scheduleIn(4, function() if self.home then self:refreshHome() end end)
        end },
        { icon = "moon", callback = function()
            if Device.hasFrontlight and Device:hasFrontlight() then UIManager:broadcastEvent(Event:new("ShowFlDialog")) end
        end },
        { icon = "cloud", callback = function() self:syncNow() end },
        { icon = "sync", callback = function() self:refreshHome() end },
    }

    -- Also reading: the rest of what's in progress.
    local also = {}
    for i = 2, math.min(4, #cont) do
        local e = self:entryFor(cont[i], "continue")
        table.insert(also, e)
    end
    b.also = { entries = also, total = #cont, on_more = function() self:showList(_("Continue reading"), cont, "continue") end }

    -- The latest thing to celebrate: a book finished this fortnight, else new chapters.
    local done = self.api:getCached("/api/v1/dashboard/recent-finished", { limit = 1 })
    local last = done and done[1]
    if last and last.progress and last.progress.finished_at then
        local y, m, d = tostring(last.progress.finished_at):match("^(%d+)-(%d+)-(%d+)")
        if y and os.time() - os.time{ year = tonumber(y), month = tonumber(m), day = tonumber(d), hour = 12 } > 14 * 86400 then
            last = nil
        end
    end
    if last then
        local comic = last.media_type == "comic"
        b.event = { title = comic and _("Chapter finished!") or _("Book finished!"),
            text = comic and ((last.series_name or "") .. " · " .. chapter_label(last, false)) or (last.title or ""),
            on_tap = function() self:showItemSheet(last) end }
    elseif data.new and data.new[1] then
        local n = data.new[1]
        b.event = { title = _("New chapter!"), text = (n.series_name or n.title or ""),
            on_tap = function() self:openItem(n) end }
    else
        b.event = { title = _("Welcome back"), text = os.date("%A") }
    end

    -- Highlight of the day: a different one each day.
    local hls = self.api:getCached("/api/v1/highlights")
    if type(hls) == "table" and #hls > 0 then
        local pickable = {}
        for _, h in ipairs(hls) do if h.text and h.text ~= "" then table.insert(pickable, h) end end
        local h = pickable[(yday % math.max(1, #pickable)) + 1]
        if h then
            b.highlight = { text = h.text:gsub("%s+", " "), book = h.book, on_tap = function()
                local item = self.api:getCached(string.format("/api/v1/items/%d", h.item_id))
                if item then self:openItem(item) end
            end }
        end
    end

    -- Discover: three you haven't started, picked at random.
    local function covers3(items, kind)
        local out = {}
        for _, it in ipairs(items or {}) do
            if #out >= 3 then break end
            if it.media_type ~= "podcast" and it.media_type ~= "audiobook" then
                local e = self:entryFor(it, kind)
                if it.media_type == "comic" and it.series_name then e.title = it.series_name end
                table.insert(out, e)
            end
        end
        return out
    end
    local pool = self.discover_pool
    if not pool then
        local page = self.api:getCached("/api/v1/items", { sort = "random", collapse_series = "true", unread_only = "true", limit = 10 })
        pool = page and page.items or {}
        self.discover_pool = pool
    end
    b.discover = { entries = covers3(pool, "recent"), on_shuffle = function()
        local page = self.api:get("/api/v1/items", { sort = "random", collapse_series = "true", unread_only = "true", limit = 10 })
        if page and page.items then self.discover_pool = page.items end
        self:refreshHome()
    end }
    b.recent = { entries = covers3(data.recent, "recent"), on_more = function()
        self:showList(_("Recently added"), data.recent, "recent") end }
    b.newch = { entries = covers3(data.new, "new"), on_more = function()
        self:showList(_("New chapters"), data.new or {}, "new") end }
    b.want = { entries = covers3(data.want, "want"), on_more = function() self:showWantToRead() end }

    -- Counts along the bottom.
    local authors = self.api:getCached("/api/v1/authors", { limit = 3 }) or {}
    local series = self.api:getCached("/api/v1/series", { limit = 1 }) or {}
    local names = {}
    for _, a in ipairs(authors.items or {}) do table.insert(names, a.name) end
    local here = 0
    for _, path in pairs(self.settings:readSetting("downloads") or {}) do
        if lfs.attributes(path, "mode") == "file" then here = here + 1 end
    end
    local disk = util.diskUsage and util.diskUsage(self:downloadDir()) or {}
    local libs = self.api:getCached("/api/v1/libraries") or {}
    self.home_counts = { library = data.library_total, authors = authors.total, series = series.total, here = here,
        libraries = type(libs) == "table" and #libs or nil }
    local recent_covers = {}
    for _, e in ipairs(b.recent.entries) do if e.cover then table.insert(recent_covers, e.cover) end end
    b.counts = {
        { key = "library", icon = "library", label = _("Library"), value = tostring(data.library_total or #(data.recent or {})), unit = _("titles"),
          covers = recent_covers, on_tap = function() self:showLibraryItems({ id = nil, name = nil }) end },
        { key = "authors", icon = "pen", label = _("Authors"), value = tostring(authors.total or #names), unit = _("authors"),
          sub = #names > 0 and (table.concat(names, ", ") .. "…") or nil, on_tap = function() self:showLibrary() end },
        { key = "series", icon = "layers", label = _("Series"), value = tostring(series.total or 0), unit = _("series"),
          on_tap = function() self:showAllSeries() end },
        { key = "device", icon = "device", label = _("On device"), value = tostring(here), unit = here == 1 and _("book here") or _("books here"),
          bar = (disk.total and disk.used) and (disk.used / disk.total) or nil,
          bar_text = disk.available and T(_("%1 free"), disk.available >= 10 * 1073741824
              and string.format("%d GB", math.floor(disk.available / 1073741824)) or human_size(disk.available)) or nil,
          on_tap = function() self:closeHome() self:showHistory() end },
    }

    b.places = {
        { icon = "shelves", label = _("Libraries"), count = self.home_counts.libraries, on_tap = function() self:showLibrary() end },
        { icon = "layers", label = _("Series"), count = series.total, on_tap = function() self:showAllSeries() end },
        { icon = "folder", label = _("Shelves"), on_tap = function() self:showShelves() end },
        { icon = "star", label = _("Want to read"), on_tap = function() self:showWantToRead() end },
        { icon = "quote", label = _("Highlights"), on_tap = function() self:showHighlights() end },
        { icon = "device", label = _("On device"), count = here, on_tap = function() self:closeHome() self:showHistory() end },
    }

    -- The "Shelves" layout (Home settings → Starting layout) uses the same
    -- numbers, laid out as plain lines.
    b.layout = self.settings:readSetting("home_layout") or "tiles"
    if b.layout == "classic" then
        local today = by_day[os.date("%Y-%m-%d")] or 0
        local cont_entries, disc_entries = {}, {}
        for i = 1, math.min(10, #cont) do table.insert(cont_entries, self:entryFor(cont[i], "continue")) end
        for _i, it in ipairs(pool) do
            if it.media_type ~= "podcast" and it.media_type ~= "audiobook" then
                local e = self:entryFor(it, "recent")
                if it.media_type == "comic" and it.series_name then e.title = it.series_name end
                table.insert(disc_entries, e)
            end
        end
        local streak = st.streak and st.streak.current or 0
        b.classic = {
            stats = {
                { value = today > 0 and duration(today) or _("Not yet"), label = _("Today"), on_tap = b.on_stats },
                { value = duration(total), label = _("Past 7 days"), on_tap = b.on_stats },
                { value = tostring(streak), label = _("Day streak"), on_tap = b.on_stats },
                { value = tostring(data.library_total or 0), label = _("Library"),
                  on_tap = function() self:showLibraryItems({ id = nil, name = nil }) end },
                { value = tostring(here), label = _("On device"), on_tap = function() self:closeHome() self:showHistory() end },
            },
            continue = cont_entries,
            discover = disc_entries,
            on_shuffle = b.discover.on_shuffle,
            browse = {
                { icon = "bookmark", label = _("In progress"), count = #cont > 0 and #cont or nil,
                  on_tap = function() self:showList(_("Continue reading"), cont, "continue") end },
                { icon = "device", label = _("On device"), count = here,
                  on_tap = function() self:closeHome() self:showHistory() end },
                { icon = "shelves", label = _("Libraries"), count = self.home_counts.libraries,
                  on_tap = function() self:showLibrary() end },
                { icon = "book", label = _("All books"),
                  on_tap = function() self:showLibraryItems({ id = nil, name = nil }) end },
                { icon = "pen", label = _("Authors"), on_tap = function() self:showLibrary() end },
                { icon = "layers", label = _("Series"), count = series.total,
                  on_tap = function() self:showAllSeries() end },
                { icon = "folder", label = _("Shelves"), on_tap = function() self:showShelves() end },
                { icon = "star", label = _("Want to read"), on_tap = function() self:showWantToRead() end },
                { icon = "quote", label = _("Highlights"), on_tap = function() self:showHighlights() end },
            },
        }
    end
    return b
end

--- Stat cards from Trove's /stats (the same numbers as the web Home).
function Trove:statCards(st)
    local cards = {}
    local streak = st.streak and st.streak.current or 0
    table.insert(cards, { value = tostring(streak), label = streak == 1 and _("day streak") or _("day streak"), accent = streak > 0 })
    local goal = st.goal or {}
    if goal.target and goal.target > 0 then
        table.insert(cards, { value = string.format("%d / %d", goal.done or 0, goal.target),
            label = T(_("goal for %1"), goal.year or os.date("%Y")), accent = (goal.done or 0) >= goal.target })
    else
        table.insert(cards, { value = tostring(goal.done or 0), label = T(_("finished in %1"), goal.year or os.date("%Y")) })
    end
    local secs = 0
    for _, d in ipairs(st.days or {}) do secs = secs + (d.seconds or 0) end
    local h, m = math.floor(secs / 3600), math.floor((secs % 3600) / 60)
    table.insert(cards, { value = h > 0 and string.format("%dh %02dm", h, m) or string.format("%dm", m), label = _("read this week") })
    return cards
end

function Trove:homeActions()
    local Event = require("ui/event")
    local Device = require("device")
    local wifi_on = NetworkMgr.isWifiOn and NetworkMgr:isWifiOn()
    local actions = {
        { text = wifi_on and _("Wi-Fi on") or _("Wi-Fi off"), callback = function()
            UIManager:broadcastEvent(Event:new("ToggleWifi"))
            UIManager:scheduleIn(4, function() if self.home then self:refreshHome() end end)
        end },
    }
    if Device.hasFrontlight and Device:hasFrontlight() then
        table.insert(actions, { text = _("Light"), callback = function()
            UIManager:broadcastEvent(Event:new("ShowFlDialog"))
        end })
    end
    table.insert(actions, { text = _("Sync"), callback = function() self:syncNow() end })
    table.insert(actions, { text = _("Refresh"), callback = function() self:refreshHome() end })
    return actions
end

function Trove:tabs(active)
    return {
        { text = _("Home"), active = active == "home", callback = function() self:refreshHome() end },
        { text = _("Library"), callback = function() self:showLibrary() end },
        { text = _("Search"), callback = function() self:showSearch() end },
        { text = _("Highlights"), callback = function() self:showHighlights() end },
        { text = _("History"), callback = function() self:closeHome() self:showHistory() end },
        { text = _("Trove"), callback = function() self:showTroveMenu() end },
    }
end

--- Your highlights from Trove (any reader), newest first; tap one to open its book.
function Trove:showHighlights()
    if not self.api:isConnected() then return self:showConnectDialog() end
    UIManager:nextTick(function()
        local rows, err = self.api:getCached("/api/v1/highlights")
        if not rows then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load highlights: %1"), err) })
            return
        end
        local entries = {}
        for i, h in ipairs(rows) do
            if i > 300 then break end
            local text = (h.text or h.note or ""):gsub("%s+", " ")
            if #text > 140 then text = text:sub(1, 137) .. "…" end
            table.insert(entries, {
                text = "“" .. text .. "”",
                mandatory = h.book and (#h.book > 24 and h.book:sub(1, 22) .. "…" or h.book) or nil,
                callback = function()
                    local item = self.api:getCached(string.format("/api/v1/items/%d", h.item_id))
                    if item then self:openItem(item) end
                end,
            })
        end
        self:pushMenu(_("Highlights"), entries, T(_("%1 highlights and notes"), #rows))
    end)
end

--- Trove's start page (Home settings → Starting layout → Bookshelf): the
--- book you're reading and what's on this Kobo. Its ▦ button opens the
--- dashboard pages on top.
function Trove:usesShelf()
    return (self.settings:readSetting("home_layout") or "shelf") == "shelf"
end

function Trove:showHome()
    if self:usesShelf() then
        if self.shelf then
            self.shelf:refresh()
            return
        end
        return self:showBookshelf()
    end
    return self:showDashboard()
end

function Trove:showBookshelf()
    self:applyLook()
    if self.shelf then return self.shelf:refresh() end
    local shelf
    shelf = TroveShelf:new{ trove = self, on_close = function() if self.shelf == shelf then self.shelf = nil end end }
    self.shelf = shelf
    UIManager:show(shelf, "full")
end

function Trove:closeShelf()
    if self.shelf then
        local s = self.shelf
        self.shelf = nil
        UIManager:close(s, "full")
    end
end

function Trove:showDashboard()
    self:applyLook()
    if self.home then return self:refreshHome() end
    if not self.api:isConnected() then
        self.home = TroveHome:new{ sections = {}, tabs = self:tabs("home"), on_close = function() self.home = nil end,
            on_back_first = self:dashboardBack() }
        UIManager:show(self.home)
        return
    end
    -- Open straight away from what was saved last time, then bring it up to
    -- date in the background (the first open ever still waits for Trove).
    local quick = self.settings:nilOrTrue("home_saved_first") and NetworkMgr:isOnline()
    local msg
    if not quick then
        msg = InfoMessage:new{ text = _("Loading Trove…"), dismissable = false }
        UIManager:show(msg)
        UIManager:forceRePaint()
    end
    self.api.cache_first, self.api.served_from_cache, self.api.cache_missed = quick, false, false
    local ok, sections = pcall(self.loadSections, self)
    local refresh_after = quick and self.api.served_from_cache
    self.api.cache_first = false
    if msg then UIManager:close(msg) end
    if not ok then
        logger.warn("Trove: home failed", sections)
        sections = {}
    end
    self.home = TroveHome:new{
        sections = sections, tabs = self:tabs("home"),
        hero = ok and self.home_hero or nil, stats = ok and self.home_stats or nil,
        bento = ok and self.home_bento or nil,
        actions = self:sectionOn("actions") and self:homeActions() or nil,
        message = not ok and T(_("Couldn't reach Trove: %1"), tostring(sections)) or self.home_message,
        cols = self.settings:readSetting("home_cols"),
        rows = self.settings:readSetting("home_rows"),
        on_close = function() self.home = nil end,
        on_back_first = self:dashboardBack(),
    }
    UIManager:show(self.home)
    if refresh_after then
        UIManager:scheduleIn(0.5, function() if self.home then self:refreshHome() end end)
    end
end

--- Bring Home up to date. Trove is asked in the background (lists and covers
--- land on disk), then Home is redrawn from those in a blink, so a tap on
--- Resume or a book never waits behind the refresh.
function Trove:refreshHome()
    if not self.home then
        if self.shelf then return self.shelf:refresh() end
        return self:showHome()
    end
    if self.home_refreshing then
        self.home_refresh_again = true
        return
    end
    self.home_refreshing = true
    self:inBackground(function()
        self.api.cache_first = false
        self:loadSections()
    end, function()
        self.home_refreshing = false
        if self.home then
            local ok, sections = self:fromSaved(function() return self:loadSections() end)
            if ok and self.home then
                self.home.message = self.home_message
                self.home.hero = self.home_hero
                self.home.stats = self.home_stats
                self.home.bento = self.home_bento
                self.home.actions = self:sectionOn("actions") and self:homeActions() or nil
                self.home:refresh(sections)
            end
        end
        if self.home_refresh_again then
            self.home_refresh_again = false
            if self.home then self:refreshHome() end
        end
    end)
end

--- With the Bookshelf as the start page, the dashboard is its next page:
--- going back from the dashboard's first page closes it, showing the Bookshelf.
function Trove:dashboardBack()
    if (self.settings:readSetting("home_layout") or "shelf") ~= "shelf" then return nil end
    return function()
        self:closeHome()
        if not self.shelf then self:showBookshelf() end
    end
end

function Trove:closeHome()
    if self.home then
        -- "full": repaint what's underneath (the file browser) right away.
        UIManager:close(self.home, "full")
        self.home = nil
    end
end

--- KOReader's own file browser (the books on this device). From inside a book,
--- close the book the way KOReader's Home button does.
function Trove:showLocalFiles()
    self:closeMenus()
    self:closeHome()
    self:closeShelf()
    local ReaderUI = require("apps/reader/readerui")
    if ReaderUI.instance then
        skip_home_once = true
        ReaderUI.instance:onHome()
        return
    end
    local FileManager = require("apps/filemanager/filemanager")
    if not FileManager.instance then
        FileManager:showFiles(G_reader_settings:readSetting("home_dir"))
    end
end

--- Lists opened from Home are kept so they can all be closed when a book opens
--- (otherwise they'd still be stacked under the reader).
function Trove:pushMenu(title, entries, subtitle)
    if #entries == 0 then table.insert(entries, { text = _("Nothing here."), dim = true }) end
    local menu
    menu = Menu:new{
        title = title,
        subtitle = subtitle,
        item_table = entries,
        is_borderless = true,
        is_popout = false,
        covers_fullscreen = true,
        title_bar_left_icon = "trove",
        onLeftButtonTap = function() self:closeMenus() end,
        close_callback = function()
            UIManager:close(menu)
            for i, m in ipairs(self.menus or {}) do
                if m == menu then table.remove(self.menus, i) break end
            end
        end,
    }
    self.menus = self.menus or {}
    table.insert(self.menus, menu)
    UIManager:show(menu)
    return menu
end

function Trove:closeTopMenu()
    local m = self.menus and self.menus[#self.menus]
    if m then m.close_callback() end
end

function Trove:closeMenus()
    for i = #(self.menus or {}), 1, -1 do UIManager:close(self.menus[i]) end
    self.menus = {}
end

--- A saved answer right away when there is one (no wait on Wi-Fi), with a
--- fresh copy fetched in the background for next time; else the network.
function Trove:getFast(path, params)
    local was = self.api.cache_first
    self.api.cache_first, self.api.served_from_cache = true, false
    local data, err = self.api:getCached(path, params)
    local saved = self.api.served_from_cache
    self.api.cache_first, self.api.served_from_cache = was, false
    if saved then
        self:inBackground(function() self.api:getCached(path, params) end, nil, 60)
    end
    return data, err
end

--- Browse your Trove: libraries → books and series (A–Z) → chapters. Tapping a
--- book downloads it (if needed) and opens it.
function Trove:showLibrary()
    if not self.api:isConnected() then return self:showConnectDialog() end
    UIManager:nextTick(function()
        local libs, err = self:getFast("/api/v1/libraries")
        if not libs then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't reach Trove: %1"), err) })
            return
        end
        local entries = { { text = _("Discover: all libraries"), callback = function()
            self:showLibraryItems({ id = nil, name = nil }) end } }
        for _, l in ipairs(libs) do
            if l.enabled ~= false and l.media_type ~= "podcast" and l.media_type ~= "audiobook" then
                table.insert(entries, {
                    text = l.name,
                    mandatory = l.item_count and tostring(l.item_count) or nil,
                    callback = function() self:showLibraryItems(l) end,
                })
            end
        end
        table.insert(entries, { text = _("Want to read"), callback = function() self:showWantToRead() end })
        table.insert(entries, { text = _("Shelves & reading lists"), callback = function() self:showShelves() end })
        table.insert(entries, {
            text = _("Files on this device"), separator = false,
            callback = function() self:showLocalFiles() end,
        })
        self:pushMenu(_("Trove library"), entries)
    end)
end

--- Your Trove shelves, including imported reading lists (.cbl).
function Trove:showShelves()
    UIManager:nextTick(function()
        local shelves, err = self:getFast("/api/v1/shelves")
        if not shelves then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load shelves: %1"), err) })
            return
        end
        local entries = {}
        for _, sh in ipairs(shelves) do
            table.insert(entries, {
                text = (sh.pinned and "★ " or "") .. (sh.name or "?"),
                mandatory = sh.count and tostring(sh.count) or nil,
                callback = function() self:showShelf(sh) end,
            })
        end
        if #entries == 0 then
            table.insert(entries, { text = _("No shelves yet: make one in Trove, or import a reading list there."), enabled = false })
        end
        self:pushMenu(_("Shelves & reading lists"), entries)
    end)
end

--- One shelf as covers, in its own order, with "download all" for a reading list.
function Trove:showShelf(sh)
    UIManager:nextTick(function()
        local msg = InfoMessage:new{ text = _("Loading…"), dismissable = false }
        UIManager:show(msg)
        UIManager:forceRePaint()
        local page, err = self.api:getCached(string.format("/api/v1/shelves/%d/items", sh.id), { limit = 500 })
        UIManager:close(msg)
        if not page then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load the shelf: %1"), err) })
            return
        end
        local hide_audio = (self.settings:readSetting("server_prefs") or {}).hide_audiobooks ~= false
        local items = {}
        for _, it in ipairs(page.items or {}) do
            if not (hide_audio and (it.media_type == "audiobook" or it.media_type == "podcast")) then table.insert(items, it) end
        end
        local entries, todo = {}, {}
        for _, it in ipairs(items) do
            local e = self:entryFor(it, "library", true)
            if it.media_type == "comic" then
                e.title = it.series_name or it.title or "?"
                e.subtitle = it.title or ""
            end
            table.insert(entries, e)
            if not self:localPath(it) and pick_format(it) and not (it.streamed and #(it.formats or {}) == 0) then
                table.insert(todo, it)
            end
        end
        local toolbar = {}
        if #todo > 0 then
            table.insert(toolbar, { icon = "download", text = T(_("Download all (%1)"), #todo), callback = function()
                NetworkMgr:runWhenOnline(function()
                    local done, failed = self:downloadMany(todo, sh.name)
                    -- Reopen so the counts and ✓ marks are current.
                    self:showShelf(sh)
                    UIManager:show(InfoMessage:new{ text = T(_("Downloaded %1 from “%2”."), done, sh.name or "")
                        .. (failed > 0 and ("\n" .. T(_("%1 failed: try again later."), failed)) or ""), timeout = 5 })
                end)
            end })
        end
        local here = 0
        for _, it in ipairs(items) do if self:localPath(it) then here = here + 1 end end
        self:closeGrid()
        local grid = TroveGrid:new{
            title = sh.name or _("Shelf"),
            subtitle = T(_("%1 titles · %2 on this device"), #items, here),
            entries = entries,
            resolve = function(e) e.cover = self:coverFor(e.item) end,
            toolbar = toolbar,
            on_pick = function(chosen) self:downloadPicked(chosen, function() self:showShelf(sh) end) end,
            on_search = function() self:showSearch() end,
            on_menu = function() self:showHomeMenu() end,
            cols = self.settings:readSetting("home_cols"),
            rows = self.settings:readSetting("home_rows"),
            on_close = function() self.grid = nil end,
        }
        self.grid = grid
        UIManager:show(grid)
    end)
end

function Trove:itemEntry(it)
    local count = it.series_item_count or 1
    local is_series = it.series_id and (count > 1 or it.media_type == "comic")
    local name = (is_series and it.series_name) or it.title or "?"
    local mandatory
    if is_series then
        mandatory = T(_("%1 ›"), count)
    elseif it.progress and it.progress.percent and it.progress.percent > 0 then
        mandatory = string.format("%d%%", math.floor(it.progress.percent + 0.5))
    end
    return {
        text = (not is_series and self:localPath(it) and "✓ " or "") .. name,
        mandatory = mandatory,
        callback = function()
            if is_series then self:showSeries(it.series_id, it.series_name) else self:openItem(it) end
        end,
    }
end

local SORTS = {
    { key = "title", order = "asc", label = _("Title A–Z") },
    { key = "title", order = "desc", label = _("Title Z–A") },
    { key = "added", order = "desc", label = _("Recently added") },
    { key = "published", order = "desc", label = _("Newest published") },
    { key = "published", order = "asc", label = _("Oldest published") },
    { key = "series", order = "asc", label = _("Series") },
    { key = "random", order = "asc", label = _("Random") },
    -- A series moves to the top when it gets a new chapter.
    { key = "updated", order = "desc", label = _("Recently updated"), comics = true },
}
local FILTERS = {
    { key = nil, label = _("All books") },
    { key = "unread", label = _("Unread") },
    { key = "reading", label = _("Reading") },
    { key = "finished", label = _("Finished") },
    { key = "want_to_read", label = _("Want to read") },
    { key = "local", label = _("On this device") },
}

--- How a library is shown (sort, filter, genre, covers or list), remembered per library.
function Trove:libView(lib)
    local all = self.settings:readSetting("library_views") or {}
    local v = all[tostring(lib.id or "all")] or {}
    v.sort = v.sort or 1
    if v.covers == nil then v.covers = true end
    return v
end

function Trove:saveLibView(lib, v)
    local all = self.settings:readSetting("library_views") or {}
    all[tostring(lib.id or "all")] = v
    self.settings:saveSetting("library_views", all)
    self.settings:flush()
end

function Trove:libQuery(lib, v, offset)
    local sort = SORTS[v.sort] or SORTS[1]
    local q = { library_id = lib.id, sort = sort.key, order = sort.order, collapse_series = "true",
        limit = 200, offset = offset or 0 }
    if sort.key == "title" and (offset or 0) == 0 then q.letters = "true" end
    if not lib.id and (self.settings:readSetting("server_prefs") or {}).hide_audiobooks ~= false then
        q.media_types = "book,comic"
    end
    if v.filter and v.filter ~= "local" then q.statuses = v.filter end
    if v.genre then q.tags = v.genre end
    return q
end

function Trove:libEntry(it)
    local count = it.series_item_count or 1
    local is_series = it.series_id and (count > 1 or it.media_type == "comic")
    local e = self:entryFor(it, "library", true)
    e.title = (is_series and it.series_name) or it.title or "?"
    if is_series then
        e.badge = tostring(count)
        if it.media_type == "comic" then e.subtitle = T(_("%1 chapters"), count) end
        e.on_tap = function() self:showSeries(it.series_id, it.series_name) end
        e.on_hold = function() self:quickMenu(it, true) end
        e.pick_series = it.series_id
    end
    return e
end

function Trove:closeGrid()
    if self.grid then
        UIManager:close(self.grid, "full")
        self.grid = nil
    end
end

--- A library: a cover grid (or a list) with sort and filter.
function Trove:showLibraryItems(lib, offset)
    local v = self:libView(lib)
    if not v.covers then return self:showLibraryList(lib, offset) end
    UIManager:nextTick(function()
        -- A library seen before opens at once from what was saved; only a
        -- first visit waits (and says so).
        local q = self:libQuery(lib, v, 0)
        local page, err, msg
        local was = self.api.cache_only
        self.api.cache_only = true
        page = self.api:getCached("/api/v1/items", q)
        self.api.cache_only = was
        if page then
            self:inBackground(function() self.api:getCached("/api/v1/items", q) end, nil, 60)
        else
            msg = InfoMessage:new{ text = _("Loading…"), dismissable = false }
            UIManager:show(msg)
            UIManager:forceRePaint()
            page, err = self.api:getCached("/api/v1/items", q)
            UIManager:close(msg)
        end
        if not page then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load the library: %1"), err) })
            return
        end
        local only_local = v.filter == "local"
        local loaded = 0
        local function add(items, into)
            for _, it in ipairs(items or {}) do
                loaded = loaded + 1
                if not only_local or self:localPath(it) then table.insert(into, self:libEntry(it)) end
            end
        end
        local entries = {}
        add(page.items, entries)
        local total = page.total or #entries
        -- The next batch, asked for away from the screen when the reader nears
        -- the end of what's loaded; load_more then reads the saved answer.
        local prefetched, prefetching = {}, false
        local function prefetch()
            if prefetching or only_local or loaded >= total or prefetched[loaded] then return end
            prefetching = true
            local at = loaded
            self:inBackground(function()
                self.api:getCached("/api/v1/items", self:libQuery(lib, v, at))
            end, function(dropped)
                prefetching = false
                if not dropped then prefetched[at] = true end
            end, 60)
        end
        local function load_more()
            if loaded >= total then return false end
            local was = self.api.cache_first
            self.api.cache_first = prefetched[loaded] or was
            local more = self.api:getCached("/api/v1/items", self:libQuery(lib, v, loaded))
            self.api.cache_first = was
            if not more or #(more.items or {}) == 0 then total = loaded return false end
            add(more.items, entries)
            return true
        end
        if only_local then
            -- Only what's on this device: gather it all now (the count is unknown until then).
            while load_more() do end
        end
        local sort = SORTS[v.sort] or SORTS[1]
        local subtitle = (only_local and T(_("%1 on this device"), #entries) or T(lib.media_type == "comic" and _("%1 series") or _("%1 books"), total))
            .. " · " .. sort.label
        local filter_label = FILTERS[1].label
        for _, f in ipairs(FILTERS) do
            if f.key and f.key == v.filter then filter_label = f.label end
        end
        if v.genre then filter_label = v.filter and (filter_label .. " · " .. v.genre) or v.genre end
        local function reopen()
            self:closeGrid()
            self:showLibraryItems(lib)
        end
        local toolbar = {
            { icon = "sort", text = sort.label, dropdown = true, callback = function() self:pickSort(lib, v, reopen) end },
            { icon = "filter", text = filter_label, dropdown = true, callback = function() self:pickFilter(lib, v, reopen) end },
            { icon = "shelves", text = lib.id and lib.name or _("All libraries"), dropdown = true,
                callback = function() self:pickLibrary(lib) end },
        }
        self:closeGrid()
        local grid = TroveGrid:new{
            title = lib.id and lib.name or _("Discover"),
            subtitle = subtitle,
            entries = entries,
            total = not only_local and total or nil,
            load_more = load_more,
            prefetch = prefetch,
            resolve = function(e) e.cover = self:coverFor(e.item) end,
            toolbar = toolbar,
            letters = not only_local and page.letters or nil,
            on_pick = function(chosen) self:downloadPicked(chosen) end,
            on_list = function()
                v.covers = false
                self:saveLibView(lib, v)
                self:closeGrid()
                self:showLibraryList(lib)
            end,
            on_search = function() self:showSearch() end,
            on_menu = function() self:showHomeMenu() end,
            cols = self.settings:readSetting("home_cols"),
            rows = self.settings:readSetting("home_rows"),
            on_close = function() self.grid = nil end,
        }
        self.grid = grid
        UIManager:show(grid)
    end)
end

--- Switch the grid to another library, or all of them.
function Trove:pickLibrary(current)
    local libs = self.api:getCached("/api/v1/libraries") or {}
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local function go(l)
        UIManager:close(dialog)
        self:closeGrid()
        self:showLibraryItems(l)
    end
    local buttons = { { {
        text = (current.id == nil and "● " or "") .. _("All libraries"),
        callback = function() go({ id = nil, name = nil }) end,
    } } }
    for _, l in ipairs(libs) do
        if l.enabled ~= false and l.media_type ~= "podcast" and l.media_type ~= "audiobook" then
            table.insert(buttons, { {
                text = (current.id == l.id and "● " or "") .. (l.name or "?"),
                callback = function() go(l) end,
            } })
        end
    end
    dialog = ButtonDialog:new{ title = _("Library"), buttons = buttons }
    UIManager:show(dialog)
end

function Trove:pickSort(lib, v, done)
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local buttons = {}
    for i, s in ipairs(SORTS) do
        if s.comics and lib.id and lib.media_type ~= "comic" then goto skip end
        table.insert(buttons, { {
            text = (v.sort == i and "● " or "") .. s.label,
            callback = function()
                UIManager:close(dialog)
                v.sort = i
                self:saveLibView(lib, v)
                done()
            end,
        } })
        ::skip::
    end
    dialog = ButtonDialog:new{ title = _("Sort by"), buttons = buttons }
    UIManager:show(dialog)
end

function Trove:pickFilter(lib, v, done)
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local buttons = {}
    for _, f in ipairs(FILTERS) do
        table.insert(buttons, { {
            text = (v.filter == f.key and "● " or "") .. f.label,
            callback = function()
                UIManager:close(dialog)
                v.filter = f.key
                self:saveLibView(lib, v)
                done()
            end,
        } })
    end
    table.insert(buttons, { {
        text = v.genre and T(_("Genre: %1 ▾"), v.genre) or _("Genre ▾"),
        callback = function()
            UIManager:close(dialog)
            self:pickGenre(lib, v, done)
        end,
    } })
    dialog = ButtonDialog:new{ title = _("Show"), buttons = buttons }
    UIManager:show(dialog)
end

function Trove:pickGenre(lib, v, done)
    local facets = self.api:getCached("/api/v1/facets", { library_id = lib.id }) or {}
    local entries = {
        { text = (v.genre == nil and "● " or "") .. _("Any genre"), callback = function()
            self:closeTopMenu()
            v.genre = nil
            self:saveLibView(lib, v)
            done()
        end },
    }
    for _, g in ipairs(facets.tags or {}) do
        table.insert(entries, { text = (v.genre == g and "● " or "") .. g, callback = function()
            self:closeTopMenu()
            v.genre = g
            self:saveLibView(lib, v)
            done()
        end })
    end
    self:pushMenu(_("Genre"), entries)
end

--- The same library as a plain text list (faster on big libraries).
function Trove:showLibraryList(lib, offset)
    offset = offset or 0
    local v = self:libView(lib)
    UIManager:nextTick(function()
        local page, err = self:getFast("/api/v1/items", self:libQuery(lib, v, offset))
        if not page then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load the library: %1"), err) })
            return
        end
        local entries = {}
        if offset == 0 then
            table.insert(entries, { text = _("▦ Show covers"), callback = function()
                v.covers = true
                self:saveLibView(lib, v)
                self:closeTopMenu()
                self:showLibraryItems(lib)
            end })
            table.insert(entries, { text = T(_("⇅ Sort: %1"), (SORTS[v.sort] or SORTS[1]).label), callback = function()
                self:pickSort(lib, v, function() self:closeTopMenu() self:showLibraryList(lib) end)
            end })
            table.insert(entries, { text = _("⧩ Filter"), separator = true, callback = function()
                self:pickFilter(lib, v, function() self:closeTopMenu() self:showLibraryList(lib) end)
            end })
        end
        for _, it in ipairs(page.items or {}) do
            if v.filter ~= "local" or self:localPath(it) then table.insert(entries, self:itemEntry(it)) end
        end
        local shown = offset + #(page.items or {})
        if page.total and shown < page.total then
            table.insert(entries, {
                text = T(_("More… (%1 of %2)"), shown, page.total),
                callback = function() self:showLibraryList(lib, shown) end,
            })
        end
        self:pushMenu(lib.name or _("All libraries"), entries, page.total and T(_("%1 titles"), page.total) or nil)
    end)
end

--- Series pages as covers or a list. Books default to covers, comics (where
--- every chapter shares a cover) to the list; the choice is remembered.
function Trove:seriesUsesCovers(detail)
    local views = self.settings:readSetting("series_views") or {}
    local kind = (detail.media_type == "comic" or (detail.chapters and #detail.chapters > 0)) and "comic" or "book"
    local v = views[kind]
    if v == nil then return kind == "book", kind end
    return v, kind
end

function Trove:setSeriesView(kind, covers)
    local views = self.settings:readSetting("series_views") or {}
    views[kind] = covers
    self.settings:saveSetting("series_views", views)
    self.settings:flush()
end

function Trove:showSeriesGrid(detail, series_id, name, kind)
    local all = self:seriesEntries(detail, series_id)
    local todo, online = self:missing(all, false)
    local unread = self:missing(all, true)
    local sname = detail.name or name
    local followed = self:followedSeries()[tostring(series_id)] ~= nil
    local entries = {}
    self.open_series = series_id
    local is_comic = (detail.media_type or "comic") == "comic"
    for _i, e in ipairs(all) do
        local entry = self:entryFor(e, "library", true)
        local done = e.progress and e.progress.status == "finished"
        if is_comic then
            entry.title = chapter_label(e, false)
            local nm = chapter_name(e)
            entry.subtitle = (nm or "") .. (done and ((nm and " · " or "") .. _("Finished")) or "")
        else
            entry.title = string.format("%d. %s", #entries + 1, e.title or "?")
            entry.subtitle = e.side and _("Side story") or (done and _("Read")) or _("Not started")
        end
        entry.dim = e.streamed and #(e.formats or {}) == 0 or nil
        table.insert(entries, entry)
    end
    local function reopen()
        self:closeGrid()
        self:showSeries(series_id, sname)
    end
    local toolbar = {}
    if #todo > 0 and is_comic then
        table.insert(toolbar, { icon = "download", text = _("Download…"), callback = function()
            self:chooseDownload(series_id, sname) end })
    elseif #todo > 0 then
        table.insert(toolbar, { icon = "download", text = T(_("All (%1)"), #todo),
            menu_text = T(_("Download all books (%1)"), #todo), callback = function()
            self:closeGrid() self:downloadSeries(series_id, sname, false) end })
        if #unread > 0 and #unread < #todo then
            table.insert(toolbar, { icon = "download", text = T(_("Unread (%1)"), #unread),
                menu_text = T(_("Download unread books (%1)"), #unread), callback = function()
                self:closeGrid() self:downloadSeries(series_id, sname, true) end })
        end
    end
    table.insert(toolbar, { text = followed and _("★ Up to date") or _("☆ Keep up to date"), callback = function()
        self:setFollowSeries(series_id, sname, not followed, false)
        reopen()
    end })
    do
        local on_kobo = self:seriesFiles(series_id)
        if #on_kobo > 0 then
            table.insert(toolbar, { icon = "trash", text = T(_("Remove (%1)"), #on_kobo),
                menu_text = T(_("Remove from this Kobo (%1)"), #on_kobo), callback = function()
                    self:confirmRemove(on_kobo, sname or _("this series"), reopen) end })
        end
    end
    local here = #all - #todo - online
    -- The panel at the top: covers, how much is read, and what's next.
    local states, read, reading, current, covers = {}, 0, 0, nil, {}
    for i, e in ipairs(all) do
        local p = e.progress
        local done = p and (p.status == "finished" or (p.percent or 0) >= 99)
        if done then read = read + 1 table.insert(states, "done")
        elseif p and (p.percent or 0) > 0 then reading = reading + 1 table.insert(states, "reading")
        else table.insert(states, "none") end
        if e.id == detail.continue_item_id then current = i end
        if #covers < 3 then
            local c = self:coverFor(e)
            if c then table.insert(covers, c) end
        end
    end
    local nxt = current and all[current]
    local hero = { covers = covers, read = read, total = #all, reading = reading, states = states, current = current }
    if nxt then
        local p = nxt.progress
        local pct = p and p.percent or 0
        hero.next_label = is_comic and _("Up next") or T(_("Up next · Book %1"), current)
        hero.next_title = is_comic and chapter_label(nxt) or (nxt.title or "?")
        hero.next_action = pct > 0 and _("Continue") or _("Start")
        hero.next_info = pct > 0 and (string.format("%d%%", math.floor(pct + 0.5))
            .. (TroveGrid.when(p.last_read_at) and (" · " .. TroveGrid.when(p.last_read_at)) or "")) or nil
        hero.on_continue = function() self:readNext(nxt) end
        if is_comic then
            hero.next_action = T(pct > 0 and _("Continue %1") or _("Read %1"), chapter_label(nxt, false))
            local ready = self:readyAhead(detail, series_id, nxt.id)
            local status = self:localPath(nxt) and (ready > 1 and T(_("%1 chapters ready on this Kobo"), ready) or _("On this Kobo"))
                or (pick_format(nxt) and _("Downloads first") or _("Online only"))
            hero.next_ready = status
        end
    end
    table.insert(toolbar, 1, { icon = "layers", text = T(is_comic and _("Chapters  %1") or _("Reading order  %1"), #all) })
    local authors = {}
    for _i, e in ipairs(all) do
        for _i, a in ipairs(e.authors or {}) do
            if #authors < 2 and not util.arrayContains(authors, a) then table.insert(authors, a) end
        end
    end
    local sub = {}
    if #authors > 0 then table.insert(sub, table.concat(authors, ", ")) end
    table.insert(sub, is_comic and T(_("%1 chapters"), #all) or T(_("%1 books"), #all))
    table.insert(sub, T(_("%1 on this device"), here))
    self:closeGrid()
    local grid = TroveGrid:new{
        title = sname or _("Series"),
        subtitle = table.concat(sub, " · "),
        hero = hero,
        entries = entries,
        resolve = function(e) e.cover = self:coverFor(e.item) end,
        toolbar = toolbar,
        on_pick = function(chosen) self:downloadPicked(chosen, reopen) end,
        can_pick = function(e) return e.item and not self:localPath(e.item) end,
        on_list = function()
            self:setSeriesView(kind, false)
            reopen()
        end,
        on_search = function() self:showSearch() end,
        on_menu = function() self:showHomeMenu() end,
        cols = self.settings:readSetting("home_cols"),
        rows = self.settings:readSetting("home_rows"),
        on_close = function() self.grid = nil end,
    }
    self.grid = grid
    UIManager:show(grid)
end

--- Every series, as covers.
function Trove:showAllSeries()
    UIManager:nextTick(function()
        local page, err = self.api:getCached("/api/v1/series", { limit = 500 })
        if not page then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load series: %1"), err) })
            return
        end
        local hide_audio = (self.settings:readSetting("server_prefs") or {}).hide_audiobooks ~= false
        local kinds = {}
        for _i, l in ipairs(self.api:getCached("/api/v1/libraries") or {}) do kinds[l.id] = l.media_type end
        local entries = {}
        for _i, sr in ipairs(page.items or {}) do
            local kind = sr.media_type or kinds[sr.library_id]
            if not (hide_audio and (kind == "audiobook" or kind == "podcast")) then
                local comic = kind == "comic"
                table.insert(entries, {
                    title = sr.name or "?",
                    subtitle = T(comic and _("%1 chapters · %2 read") or _("%1 books · %2 read"), sr.item_count or 0, sr.read_count or 0),
                    badge = tostring(sr.item_count or 0),
                    sid = sr.id, has_cover = sr.has_cover,
                    on_tap = function() self:showSeries(sr.id, sr.name) end,
                })
            end
        end
        self:closeGrid()
        local grid = TroveGrid:new{
            title = _("Series"),
            subtitle = T(_("%1 series"), #entries),
            entries = entries,
            resolve = function(e) e.cover = e.has_cover and self:coverPath("series", e.sid) or nil end,
            on_pick = function(chosen) self:downloadPicked(chosen) end,
            on_search = function() self:showSearch() end,
            on_menu = function() self:showHomeMenu() end,
            cols = self.settings:readSetting("home_cols"),
            rows = self.settings:readSetting("home_rows"),
            on_close = function() self.grid = nil end,
        }
        self.grid = grid
        UIManager:show(grid)
    end)
end

function Trove:showSeries(series_id, name)
    UIManager:nextTick(function()
        local detail, err = self.api:getCached(string.format("/api/v1/series/%d", series_id))
        if not detail then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't load the series: %1"), err) })
            return
        end
        local covers, kind = self:seriesUsesCovers(detail)
        if covers then return self:showSeriesGrid(detail, series_id, name, kind) end
        local entries = {}
        local all = self:seriesEntries(detail, series_id)
        local todo, online = self:missing(all, false)
        local unread = self:missing(all, true)
        local sname = detail.name or name
        local followed = self:followedSeries()[tostring(series_id)] ~= nil
        self.open_series = series_id
        local is_comic = (detail.media_type or "comic") == "comic"
        local nxt = self:nextUp(detail, series_id)
        if nxt and is_comic then
            local ready = self:readyAhead(detail, series_id, nxt.id)
            local pct = nxt.progress and nxt.progress.percent or 0
            table.insert(entries, {
                text = T(pct > 0 and _("▶ Continue %1") or _("▶ Read %1"), chapter_label(nxt)),
                mandatory = self:localPath(nxt) and (ready > 1 and T(_("%1 ready"), ready) or _("on Kobo")) or _("downloads first"),
                bold = true, separator = true,
                callback = function() self:readNext(nxt) end,
            })
        end
        if #todo > 0 and is_comic then
            table.insert(entries, { text = T(_("⇩ Download chapters… (%1 not on this device)"), #todo),
                callback = function() self:chooseDownload(series_id, sname) end })
        elseif #todo > 0 then
            table.insert(entries, { text = T(_("⇩ Download all books (%1)"), #todo),
                callback = function() self:closeMenus() self:downloadSeries(series_id, sname, false) end })
            if #unread > 0 and #unread < #todo then
                table.insert(entries, { text = T(_("⇩ Download unread books (%1)"), #unread),
                    callback = function() self:closeMenus() self:downloadSeries(series_id, sname, true) end })
            end
        end
        local follow = self:followedSeries()[tostring(series_id)]
        table.insert(entries, {
            text = (follow and type(follow.ahead) == "number")
                and T(_("★ Kept up to date: the next %1 chapters stay on the Kobo (tap to stop)"), follow.ahead)
                or followed and (is_comic and _("★ Kept up to date: new chapters download on their own (tap to stop)")
                    or _("★ Kept up to date: new books in this series download on their own (tap to stop)"))
                or (is_comic and _("☆ Keep up to date: download new chapters when the Kobo checks in")
                    or _("☆ Keep up to date: download new books in this series when the Kobo checks in")),
            separator = true,
            callback = function()
                self:setFollowSeries(series_id, sname, not followed, false)
                self:closeMenus()
                self:showSeries(series_id, sname)
            end,
        })
        local on_kobo = self:seriesFiles(series_id)
        if #on_kobo > 0 then
            table.insert(entries, {
                text = is_comic and T(_("🗑 Remove downloaded chapters (%1 on this Kobo)"), #on_kobo)
                    or T(_("🗑 Remove downloaded books (%1 on this Kobo)"), #on_kobo),
                callback = function()
                    self:confirmRemove(on_kobo, sname or _("this series"), function()
                        self:closeMenus()
                        self:showSeries(series_id, sname)
                    end)
                end,
            })
        end
        table.insert(entries, {
            text = _("▦ Show as covers"),
            separator = true,
            callback = function()
                self:setSeriesView(kind, true)
                self:closeMenus()
                self:showSeries(series_id, sname)
            end,
        })
        for _, e in ipairs(all) do
            do
                local pct = e.progress and e.progress.percent
                local done = e.progress and e.progress.status == "finished"
                table.insert(entries, {
                    text = (self:localPath(e) and "✓ " or "") .. (is_comic and chapter_label(e) or ((e.title or "?") .. (e.side and " · side story" or ""))),
                    mandatory = done and "✔" or (pct and pct > 0 and string.format("%d%%", math.floor(pct + 0.5))) or nil,
                    dim = e.streamed and #(e.formats or {}) == 0 or nil,
                    callback = function() self:openItem(e) end,
                })
            end
        end
        local sub = {}
        local here = #all - #todo - online
        table.insert(sub, T(_("%1 on this device"), here))
        if online > 0 then table.insert(sub, T(_("%1 online-only"), online)) end
        self:pushMenu(detail.name or name or _("Series"), entries, table.concat(sub, " · "))
    end)
end

function Trove:showWantToRead()
    UIManager:nextTick(function()
        local items = self.api:getCached("/api/v1/want-to-read")
        local entries = {}
        for _, it in ipairs(items or {}) do table.insert(entries, self:itemEntry(it)) end
        self:pushMenu(_("Want to read"), entries)
    end)
end

function Trove:showHistory()
    self:closeMenus()
    self:closeHome()
    local ReaderUI = require("apps/reader/readerui")
    if ReaderUI.instance then
        -- KOReader's history works from the reader too.
        local ui = ReaderUI.instance
        if ui.history and ui.history.onShowHist then ui.history:onShowHist() end
        return
    end
    local FileManager = require("apps/filemanager/filemanager")
    if not FileManager.instance then FileManager:showFiles(G_reader_settings:readSetting("home_dir")) end
    local fm = FileManager.instance
    if fm and fm.history and fm.history.onShowHist then fm.history:onShowHist() end
end

--- Everything in a section (or search results) as a list.
function Trove:showList(title, items, kind)
    local entries = {}
    local hide_audio = (self.settings:readSetting("server_prefs") or {}).hide_audiobooks ~= false
    for _, it in ipairs(items or {}) do
      if not (hide_audio and (it.media_type == "audiobook" or it.media_type == "podcast")) then
        local mandatory
        if kind == "new" and it.series_index then
            mandatory = (TroveHome.ago(it.released_at) or "")
        elseif it.progress and it.progress.percent and it.progress.percent > 0 then
            mandatory = string.format("%d%%", math.floor(it.progress.percent + 0.5))
        end
        local name = (it.media_type == "comic" and it.series_name and (it.series_name .. " · " .. (it.title or ""))) or it.title
        table.insert(entries, {
            text = (self:localPath(it) and "✓ " or "") .. (name or "?"),
            mandatory = mandatory,
            callback = function() self:openItem(it) end,
        })
      end
    end
    self:pushMenu(title, entries)
end

function Trove:showSearchResults(q, items)
    if self.settings:readSetting("search_covers") == false then
        return self:showList(T(_("“%1”"), q), items, "search")
    end
    local hide_audio = (self.settings:readSetting("server_prefs") or {}).hide_audiobooks ~= false
    local entries = {}
    for _, it in ipairs(items) do
        if not (hide_audio and (it.media_type == "audiobook" or it.media_type == "podcast")) then
            table.insert(entries, self:libEntry(it))
        end
    end
    self:closeGrid()
    local grid = TroveGrid:new{
        title = T(_("“%1”"), q),
        subtitle = T(_("%1 results"), #entries),
        entries = entries,
        resolve = function(e) e.cover = self:coverFor(e.item) end,
        toolbar = {
            { icon = "search", text = _("New search"), callback = function() self:closeGrid() self:showSearch() end },
        },
        on_pick = function(chosen) self:downloadPicked(chosen) end,
        on_list = function()
            self.settings:saveSetting("search_covers", false)
            self.settings:flush()
            self:closeGrid()
            self:showList(T(_("“%1”"), q), items, "search")
        end,
        on_search = function() self:closeGrid() self:showSearch() end,
        on_menu = function() self:showHomeMenu() end,
        cols = self.settings:readSetting("home_cols"),
        rows = self.settings:readSetting("home_rows"),
        on_close = function() self.grid = nil end,
    }
    self.grid = grid
    UIManager:show(grid)
end

function Trove:showSearch()
    local InputDialog = require("ui/widget/inputdialog")
    local dialog
    dialog = InputDialog:new{
        title = _("Search Trove"),
        input_hint = _("Title, author or series"),
        buttons = {{
            { text = _("Cancel"), id = "close", callback = function() UIManager:close(dialog) end },
            { text = _("Search"), is_enter_default = true, callback = function()
                local q = util.trim(dialog:getInputText() or "")
                UIManager:close(dialog)
                if q == "" then return end
                NetworkMgr:runWhenOnline(function()
                    local page, err = self.api:get("/api/v1/items", { q = q, limit = 60 })
                    if not page then
                        UIManager:show(InfoMessage:new{ text = T(_("Search failed: %1"), err) })
                        return
                    end
                    self:showSearchResults(q, page.items or {})
                end)
            end },
        }},
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

function Trove:showTroveMenu()
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local update = self.settings:readSetting("update_available")
    local waiting = self.api:pending()
    local buttons = {
        {{ text = _("Refresh"), callback = function() UIManager:close(dialog) self:refreshHome() end }},
        {{ text = _("Sync reading progress and new chapters"), callback = function()
            UIManager:close(dialog)
            self:syncNow()
        end }},
        {{ text = update and T(_("Install update %1"), update) or _("Check for updates"),
           callback = function() UIManager:close(dialog) self:checkForUpdate(false) end }},
        {{ text = _("Repair the plugin"), callback = function() UIManager:close(dialog) self:repairPlugin() end }},
        {{ text = self.api:isConnected() and T(_("Signed in to %1"), self.api:server()) or _("Sign in to Trove…"),
           callback = function() UIManager:close(dialog) self:showConnectDialog() end }},
        {{ text = _("Files on this device"), callback = function() UIManager:close(dialog) self:showLocalFiles() end }},
        {{ text = _("Clean up read chapters"), callback = function() UIManager:close(dialog) self:cleanUpReadChapters() end }},
        {{ text = _("Close Trove Home"), callback = function() UIManager:close(dialog) self:closeHome() end }},
    }
    if waiting > 0 then
        table.insert(buttons, 2, {{ text = T(_("Send %1 change(s) made offline"), waiting), callback = function()
            UIManager:close(dialog)
            NetworkMgr:runWhenOnline(function() self:flushOutbox() end)
        end }})
    end
    dialog = ButtonDialog:new{ title = T(_("Trove plugin %1"), VERSION), buttons = buttons }
    UIManager:show(dialog)
end

function Trove:testConnection()
    if not self.api:isConnected() then
        UIManager:show(InfoMessage:new{ text = _("Not signed in to Trove yet.") })
        return
    end
    local msg = InfoMessage:new{ text = T(_("Checking %1…"), self.api:server()), dismissable = false }
    UIManager:show(msg)
    UIManager:forceRePaint()
    local who, err, code = self.api:get("/api/v1/koreader/whoami")
    UIManager:close(msg)
    if who then
        session.hello = false
        pcall(self.hello, self)
        UIManager:show(InfoMessage:new{ text = T(_("Connected to %1 as %2. Server plugin version %3."),
            self.api:server(), who.username or "?", who.plugin_version or "?") })
    else
        local hint = code == 401 and _("The device's key was refused: sign in again from the Trove tab.")
            or _("Check the server address and that this device can reach it.")
        UIManager:show(InfoMessage:new{ text = T(_("Couldn't reach %1: %2\n\n%3"), self.api:server(), err or "?", hint) })
    end
end

-- Updates ---------------------------------------------------------------------------

function Trove:checkForUpdate(quiet)
    NetworkMgr:runWhenOnline(function()
        local latest, err = self.updater:check()
        if latest == nil then
            if not quiet then UIManager:show(InfoMessage:new{ text = T(_("Couldn't check for updates: %1"), err) }) end
            return
        end
        if latest == false then
            if not quiet then UIManager:show(InfoMessage:new{ text = T(_("Trove plugin %1 is up to date."), VERSION), timeout = 3 }) end
            return
        end
        local ConfirmBox = require("ui/widget/confirmbox")
        UIManager:show(ConfirmBox:new{
            text = T(_("Trove plugin %1 is available (you have %2).\n\n%3"), latest.version, VERSION,
                latest.notes ~= "" and latest.notes or ""),
            ok_text = _("Update"),
            cancel_text = _("Later"),
            ok_callback = function() self:installUpdate(latest) end,
        })
    end)
end

--- Once per new version: clear what older versions or a broken update left
--- behind (see trove_cleanup.lua).
function Trove:tidyAfterUpdate()
    if self.settings:readSetting("cleaned_version") == VERSION then return end
    local fixed, restart = require("trove_cleanup").run(self.path, self.settings, false)
    if restart then return self:askRestartForCopy() end
    self.settings:saveSetting("cleaned_version", VERSION)
    self.settings:flush()
    if #fixed > 0 then
        UIManager:show(InfoMessage:new{ timeout = 5,
            text = T(_("Trove tidied up after the update:\n• %1"), table.concat(fixed, "\n• ")) })
    end
end

function Trove:askRestartForCopy()
    local ConfirmBox = require("ui/widget/confirmbox")
    UIManager:show(ConfirmBox:new{
        text = _("There were two copies of the Trove plugin, which makes it freeze. The older one (this one) is switched off. Restart KOReader now to use the newer one?"),
        ok_text = _("Restart"),
        ok_callback = function() UIManager:restartKOReader() end,
    })
end

--- Repair: the full cleanup, then every plugin file downloaded again from
--- Trove (even when the version is the same), then a restart.
function Trove:repairPlugin()
    local msg = InfoMessage:new{ text = _("Repairing the Trove plugin…"), dismissable = false }
    UIManager:show(msg)
    UIManager:forceRePaint()
    local fixed, restart = require("trove_cleanup").run(self.path, self.settings, true)
    if restart then
        UIManager:close(msg)
        return self:askRestartForCopy()
    end
    local reinstalled, err
    if self.api:isConnected() and NetworkMgr:isOnline() then
        local latest
        latest, err = self.api:get("/api/v1/koreader/plugin/latest")
        if latest then reinstalled, err = self.updater:install(latest) end
    else
        err = _("not online")
    end
    UIManager:close(msg)
    self.settings:saveSetting("cleaned_version", VERSION)
    self.settings:flush()
    local lines = {}
    for _, f in ipairs(fixed) do table.insert(lines, "• " .. f) end
    if #lines == 0 then table.insert(lines, _("• nothing broken found on the Kobo")) end
    table.insert(lines, reinstalled and _("• every plugin file downloaded again from Trove")
        or T(_("• couldn't download the plugin again (%1)"), err or "?"))
    local ConfirmBox = require("ui/widget/confirmbox")
    UIManager:show(ConfirmBox:new{
        text = T(_("Repair finished:\n%1\n\nRestart KOReader now?"), table.concat(lines, "\n")),
        ok_text = _("Restart"),
        ok_callback = function() UIManager:restartKOReader() end,
    })
end

function Trove:installUpdate(latest)
    local msg = InfoMessage:new{ text = _("Updating the Trove plugin…"), dismissable = false }
    UIManager:show(msg)
    UIManager:forceRePaint()
    local ok, err = self.updater:install(latest)
    UIManager:close(msg)
    if not ok then
        UIManager:show(InfoMessage:new{ text = T(_("The update didn't install: %1\nThe current version is untouched."), err) })
        return
    end
    local ConfirmBox = require("ui/widget/confirmbox")
    UIManager:show(ConfirmBox:new{
        text = T(_("Trove plugin updated to %1. Restart KOReader now to use it?"), latest.version),
        ok_text = _("Restart"),
        ok_callback = function() UIManager:restartKOReader() end,
    })
end

-- Document helpers (highlights, status) ---------------------------------------------

function Trove:syncHeaders()
    local username = self.settings:readSetting("username")
    local key = self.settings:readSetting("api_key")
    return { ["x-auth-user"] = username, ["x-auth-key"] = key and md5(key) or nil,
             ["Accept"] = "application/vnd.koreader.v1+json" }
end

function Trove:documentHash()
    if not self.ui.document then return nil end
    local hash = self.ui.doc_settings and self.ui.doc_settings:readSetting("partial_md5_checksum")
    if not hash then hash = util.partialMD5(self.ui.document.file) end
    return hash
end

function Trove:collectAnnotations()
    local out = {}
    local list = (self.ui.annotation and self.ui.annotation.annotations)
        or (self.ui.bookmark and self.ui.bookmark.bookmarks) or {}
    for _, a in ipairs(list) do
        if a.text or a.notes or a.note then
            local pos = a.pos0 or a.page
            table.insert(out, {
                text = a.text,
                note = a.note or a.notes,
                chapter = a.chapter,
                page = a.pageno or (type(a.page) == "number" and a.page or nil),
                locator = type(pos) == "table" and (tostring(pos.page or "") .. ":" .. tostring(pos.x or "") .. ":" .. tostring(pos.y or "")) or tostring(pos or ""),
                color = a.color,
                datetime = a.datetime,
            })
        end
    end
    return out
end

function Trove:pushAnnotations(quiet)
    local hash = self:documentHash()
    if not hash or not self.api:isConnected() then return end
    local props = self.ui.doc_props or {}
    local result, err, queued = self.api:send("annotations:" .. hash, "PUT", "/kosync/trove/annotations", {
        document = hash,
        title = props.display_title or props.title,
        annotations = self:collectAnnotations(),
    }, self:syncHeaders())
    if not quiet then
        UIManager:show(InfoMessage:new{
            text = result and T(_("Sent %1 highlights to Trove."), result.saved or 0)
                or queued and _("Highlights saved on the Kobo; they go to Trove when you're online.")
                or T(_("Couldn't send highlights: %1"), err),
            timeout = 3,
        })
    end
end

function Trove:pushStatus(status)
    local hash = self:documentHash()
    if not hash or not self.api:isConnected() then return end
    self.api:send("docstatus:" .. hash, "PUT", "/kosync/trove/status", { document = hash, status = status }, self:syncHeaders())
end

--- Where a downloaded book is on this Kobo, from its KOReader notes.
local function local_state(path)
    local ok, DocSettings = pcall(require, "docsettings")
    if not ok then return nil end
    local state = { percentage = 0, updated = 0 }
    if DocSettings:hasSidecarFile(path) then
        local ds = DocSettings:open(path)
        local summary = ds:readSetting("summary") or {}
        state.percentage = tonumber(ds:readSetting("percent_finished")) or 0
        state.status = summary.status
        local pos = ds:readSetting("last_xpointer") or ds:readSetting("last_page")
        state.progress = pos and tostring(pos) or nil
        state.document = ds:readSetting("partial_md5_checksum")
        local file = DocSettings:findSidecarFile(path)
        state.updated = file and lfs.attributes(file, "modification") or 0
        if state.percentage == 0 and not state.status then state.updated = 0 end
    end
    state.document = state.document or util.partialMD5(path)
    return state
end

--- Move a book that isn't open to where Trove has it.
local function apply_trove(path, entry)
    local DocSettings = require("docsettings")
    local ds = DocSettings:open(path)
    local summary = ds:readSetting("summary") or {}
    local pct = math.max(0, math.min(100, tonumber(entry.percent) or 0))
    if entry.status == "complete" then
        summary.status = "complete"
        ds:saveSetting("percent_finished", math.max(tonumber(ds:readSetting("percent_finished")) or 0, pct / 100))
    else
        summary.status = entry.status or (pct > 0 and "reading") or nil
        ds:saveSetting("percent_finished", pct / 100)
        local pos = entry.progress
        if type(pos) == "string" and pos:sub(1, 1) == "/" then
            ds:saveSetting("last_xpointer", pos)
            ds:delSetting("trove_resume_percent")
        elseif tonumber(pos) and not ds:readSetting("last_xpointer") then
            ds:saveSetting("last_page", tonumber(pos))
            ds:delSetting("trove_resume_percent")
        else
            -- No exact spot: jump to the percentage when the book opens.
            ds:saveSetting("trove_resume_percent", pct)
        end
    end
    summary.modified = os.date("%Y-%m-%d")
    ds:saveSetting("summary", summary)
    ds:saveSetting("trove_web_resume_checked", true)
    ds:flush()
end

--- Two-way reading sync for every Trove book on this Kobo: whichever side was
--- read last wins. Newer Kobo positions go to Trove; newer Trove positions
--- (read on the web, marked finished there) move the book here. The book
--- that's open now is only sent, never moved. Runs in the background;
--- `done(sent, pulled, err)` runs here afterwards.
function Trove:syncProgress(done)
    if not self.api:isConnected() then
        if done then done(0, 0, _("not signed in")) end
        return
    end
    local open_file = self.ui and self.ui.document and self.ui.document.file
    if open_file and self.ui.saveSettings then pcall(self.ui.saveSettings, self.ui) end
    local downloads = self.settings:readSetting("downloads") or {}
    local out_file = DataStorage:getDataDir() .. "/cache/trove-sync-result.json"
    os.remove(out_file)
    local headers = self:syncHeaders()
    local device = require("device").model
    self:inBackground(function()
        local books, paths = {}, {}
        for id, path in pairs(downloads) do
            if #books >= 600 then break end
            if type(path) == "string" and lfs.attributes(path, "mode") == "file" then
                local okst, st = pcall(local_state, path)
                if okst and st and st.document then
                    st.item_id = tonumber(id)
                    if st.status ~= "complete" and st.status ~= "abandoned" and st.status ~= "reading" then st.status = nil end
                    table.insert(books, st)
                    paths[tonumber(id)] = path
                end
            end
        end
        local result, err = self.api:request("POST", "/kosync/trove/sync",
            { now = os.time(), device = device, books = books }, headers)
        local summary = { sent = 0, pulled = 0, err = err }
        if result then
            summary.sent = tonumber(result.sent) or 0
            for _i, e in ipairs(result.books or {}) do
                local path = paths[tonumber(e.item_id)]
                if e.result == "trove" and path and path ~= open_file and not e.unread then
                    if pcall(apply_trove, path, e) then summary.pulled = summary.pulled + 1 end
                end
            end
        end
        local dir = DataStorage:getDataDir() .. "/cache"
        if lfs.attributes(dir, "mode") ~= "directory" then util.makePath(dir) end
        local fh = io.open(out_file, "w")
        if fh then fh:write(require("json").encode(summary)) fh:close() end
    end, function()
        local summary
        local fh = io.open(out_file, "r")
        if fh then
            local ok, got = pcall(require("json").decode, fh:read("*a"))
            fh:close()
            if ok and type(got) == "table" then summary = got end
        end
        summary = summary or { sent = 0, pulled = 0, err = _("timed out") }
        local err = summary.err
        if type(err) ~= "string" then err = nil end
        if done then done(tonumber(summary.sent) or 0, tonumber(summary.pulled) or 0, err) end
    end, 90)
end

--- Send changes saved while offline. Quiet unless something went.
function Trove:flushOutbox()
    if not self.api:isConnected() or self.api:pending() == 0 then return end
    local sent, left = self.api:flush()
    if sent > 0 then
        UIManager:show(InfoMessage:new{ text = T(_("Trove: sent %1 change(s) made offline."), sent)
            .. (left > 0 and ("\n" .. T(_("%1 still waiting."), left)) or ""), timeout = 3 })
    end
end

-- Comics: reading modes and the next chapter -----------------------------------------
-- Modes per series: "auto" (webtoon when pages are tall strips), "webtoon"
-- (continuous vertical scroll, fit to width, no gaps), "rtl" (manga) or "ltr".

function Trove:comicMeta()
    local doc = self.ui.document
    if not doc or not doc.file then return nil end
    local meta = (self.settings:readSetting("comic_files") or {})[doc.file]
    return meta
end

function Trove:seriesMode(series_id)
    local modes = self.settings:readSetting("series_modes") or {}
    return modes[tostring(series_id)] or "auto"
end

function Trove:setSeriesMode(series_id, mode)
    local modes = self.settings:readSetting("series_modes") or {}
    modes[tostring(series_id)] = mode
    self.settings:saveSetting("series_modes", modes)
    self.settings:flush()
    self:applyComicMode()
end

--- Webtoon chapters are tall strips; the first page is often a credits card, so
--- look at the first few pages and go vertical when most of them are tall.
local function looks_like_webtoon(doc)
    local ok_n, n = pcall(function() return doc:getPageCount() end)
    n = ok_n and n or 1
    local tall, seen = 0, 0
    for page = 1, math.min(n, 6) do
        local ok, dims = pcall(function() return doc:getNativePageDimensions(page) end)
        if ok and dims and dims.w and dims.w > 0 then
            seen = seen + 1
            if dims.h / dims.w >= 2.2 then tall = tall + 1 end
        end
    end
    return seen > 0 and tall * 2 >= seen
end

--- A comic file Trove has no record of (its records were lost, say after a
--- reset of the e-reader): still a chapter in Trove's download folder, so it
--- gets the same reading mode, keyed by its series folder.
function Trove:guessComic()
    local file = self.ui.document and self.ui.document.file
    if not file or not file:lower():match("%.cb[zr7]$") then return nil end
    local base = self:downloadDir():gsub("/+$", "")
    if file:sub(1, #base + 1) ~= base .. "/" then return nil end
    return { series_id = "dir:" .. (file:match("^(.*)/[^/]+$") or file) }
end

function Trove:applyComicMode()
    local meta = self:comicMeta() or self:guessComic()
    if not meta or not self.ui.paging then return end
    local Event = require("ui/event")
    local mode = self:seriesMode(meta.series_id)
    if mode == "auto" then
        mode = looks_like_webtoon(self.ui.document) and "webtoon" or "page"
    end
    logger.info("Trove: comic reading mode", mode, "for series", meta.series_id)
    local view, ds = self.ui.view, self.ui.doc_settings
    if mode == "webtoon" then
        self.ui:handleEvent(Event:new("SetZoomMode", "pagewidth"))
        if view.page_gap then view.page_gap.height = 0 end
        ds:saveSetting("kopt_page_gap_height", 0)
        self.ui.document.configurable.page_scroll = 1
        ds:saveSetting("kopt_page_scroll", 1)
        self.ui:handleEvent(Event:new("SetScrollMode", true))
        view.inverse_reading_order = false
    else
        if view.page_scroll then
            self.ui.document.configurable.page_scroll = 0
            ds:saveSetting("kopt_page_scroll", 0)
            self.ui:handleEvent(Event:new("SetScrollMode", false))
        end
        view.inverse_reading_order = (mode == "rtl")
        ds:saveSetting("inverse_reading_order", mode == "rtl")
    end
    UIManager:setDirty(view.dialog or "all", "full")
end

--- The next chapter (or volume) after the open one, from Trove. Skips chapters
--- that are only streamed from a source and have no file to download.
function Trove:nextChapter(meta)
    local detail = self.api:getCached(string.format("/api/v1/series/%d", meta.series_id))
    if type(detail) ~= "table" then return nil end
    local list = {}
    for _, kind in ipairs({ "volumes", "chapters", "specials" }) do
        for _, e in ipairs(detail[kind] or {}) do table.insert(list, e) end
    end
    local found = false
    for _, e in ipairs(list) do
        if found and not e.streamed and #(e.formats or {}) > 0 then return e end
        if e.id == meta.id then found = true end
    end
    return nil
end

--- The open chapter is done: mark it finished here (KOReader's own status, so it
--- counts offline) and queue "read" for Trove, sent whenever there's Wi-Fi.
function Trove:markOpenFinished()
    local ui = self.ui
    local doc = ui and ui.document
    if not doc or not doc.file or not ui.doc_settings then return end
    if ui.status and ui.status.markBook then
        pcall(ui.status.markBook, ui.status, true)
    else
        local summary = ui.doc_settings:readSetting("summary") or {}
        summary.status = "complete"
        summary.modified = os.date("%Y-%m-%d", os.time())
        ui.doc_settings:saveSetting("summary", summary)
    end
    pcall(function() ui.doc_settings:flush() end)
    pcall(self.reportFinished, self, doc.file, true)
    self.settings:flush()
    self:flushReportsSoon()
end

--- The next chapter of this series that is already on the device, without
--- asking Trove: in the order of the series as last saved from Trove, else by
--- chapter number. Returns path, meta or nil.
function Trove:nextLocalChapter(meta, file)
    local files = self.settings:readSetting("comic_files") or {}
    local here = {}
    for path, m in pairs(files) do
        if m.series_id == meta.series_id and path ~= file and m.id ~= meta.id
                and lfs.attributes(path, "mode") == "file" then
            here[m.id] = { path = path, meta = m }
        end
    end
    if next(here) == nil then return nil end
    -- The saved copy of the series page knows the real order (extras included).
    local ok, detail = self:fromSaved(function()
        return self.api:getCached(string.format("/api/v1/series/%d", meta.series_id))
    end)
    if ok and type(detail) == "table" then
        local found = false
        for _, e in ipairs(self:seriesEntries(detail, meta.series_id)) do
            if found and here[e.id] then return here[e.id].path, here[e.id].meta end
            if e.id == meta.id then found = true end
        end
        if found then return nil end
    end
    -- No saved order: the next chapter number up (main story before extras).
    local cur = tonumber(meta.number)
    if not cur then return nil end
    local best
    for _, h in pairs(here) do
        local n = tonumber(h.meta.number)
        if n and n > cur and (not best or n < best.n
                or (n == best.n and best.meta.side and not h.meta.side)) then
            best = { n = n, path = h.path, meta = h.meta }
        end
    end
    if best then return best.path, best.meta end
    return nil
end

--- Once the next chapter is open, delete the one just read (if that's on).
function Trove:dropFinishedSoon(finished)
    if not finished or not self.settings:nilOrTrue("delete_read_chapters") then return end
    UIManager:scheduleIn(2, function()
        local ReaderUI = require("apps/reader/readerui")
        local open = ReaderUI.instance and ReaderUI.instance.document and ReaderUI.instance.document.file
        if open ~= finished and lfs.attributes(finished, "mode") == "file" then
            self:forgetFile(finished, true)
            self.settings:flush()
            self:flushReportsSoon()
        end
    end)
end

local function close_end_dialog()
    local top = UIManager:getTopmostVisibleWidget()
    if top and top.name == "end_document" then UIManager:close(top) end
end

function Trove:openNextChapter(quiet)
    local meta = self:comicMeta()
    if not meta or not meta.series_id then return false end
    local finished = self.ui.document and self.ui.document.file
    -- Already on the device: open it straight away, no Wi-Fi needed.
    local path, nmeta = self:nextLocalChapter(meta, finished)
    if path then
        logger.info("Trove: next chapter on device", path)
        close_end_dialog()
        UIManager:show(InfoMessage:new{ text = T(_("Next: %1"), (nmeta and nmeta.title) or ""), timeout = 1 })
        UIManager:scheduleIn(0.3, function()
            local ReaderUI = require("apps/reader/readerui")
            if ReaderUI.instance and ReaderUI.instance.switchDocument then
                ReaderUI.instance:switchDocument(path)
            else
                self:openFile(path)
            end
            self:dropFinishedSoon(finished)
        end)
        return true
    end
    if not NetworkMgr:isOnline() then
        UIManager:show(InfoMessage:new{
            text = _("The next chapter isn't on this Kobo yet. Turn on Wi-Fi to get it."), timeout = 4 })
        return false
    end
    -- Ask Trove in the background (a slow server can't freeze the reader),
    -- then work from the saved answer.
    local ui = self.ui
    UIManager:show(InfoMessage:new{ text = _("Looking for the next chapter…"), timeout = 2 })
    self:inBackground(function()
        self.api:getCached(string.format("/api/v1/series/%d", meta.series_id))
    end, function()
        if self.ui ~= ui or not ui.document or ui.document.file ~= finished then return end
        local _ok, nxt = self:fromSaved(function() return self:nextChapter(meta) end)
        nxt = type(nxt) == "table" and nxt or nil
        logger.info("Trove: next chapter after", meta.id, "is", nxt and nxt.id)
        if not nxt then
            if not quiet then
                UIManager:show(InfoMessage:new{ text = _("That was the last chapter in Trove."), timeout = 3 })
            end
            return
        end
        -- Close KOReader's own end-of-book dialog: we're moving on.
        close_end_dialog()
        UIManager:show(InfoMessage:new{
            text = T(_("Next: %1"), nxt.title or ""), timeout = 1,
        })
        UIManager:scheduleIn(0.5, function()
            self:downloadItem(nxt, true)
            self:dropFinishedSoon(finished)
        end)
    end, 30)
    return true
end

--- Pinch to zoom out and spread to zoom in on comics and manhwa (KOReader's
--- own pinch only changes the font size, which does nothing on a CBZ), and a
--- double tap back to fitting the width.
function Trove:addComicZoom()
    if not (self.ui and self.ui.paging and self.ui.registerTouchZones) or self.ui.trove_zoom then return end
    self.ui.trove_zoom = true
    local Event = require("ui/event")
    local full = { ratio_x = 0, ratio_y = 0, ratio_w = 1, ratio_h = 1 }
    local function zoom(dir)
        if not self:comicMeta() then return false end
        local cfg = self.ui.document and self.ui.document.configurable
        local genus, ztype = cfg and cfg.zoom_mode_genus, cfg and cfg.zoom_mode_type
        -- Keep zoom between half and twice the fitted size: a webtoon strip
        -- is very tall, and rendering it much larger runs the Kobo out of memory.
        local z = self.ui.zooming
        if z and z.zoom then
            if z.zoom_mode ~= "free" or not self.ui.trove_zoom_base then self.ui.trove_zoom_base = z.zoom end
            local base = self.ui.trove_zoom_base
            if dir == "in" and z.zoom * 1.333333 > base * 2 then return true end
            if dir == "out" and z.zoom * 0.75 < base * 0.5 then return true end
        end
        self.ui:handleEvent(Event:new("Zoom", dir))
        -- KOReader's free zoom leaves the bottom menu's zoom settings empty,
        -- and opening that menu then crashes (koptoptions show_func): put
        -- back what was there. The zoom itself stays.
        if cfg then
            cfg.zoom_mode_genus = cfg.zoom_mode_genus or genus
            cfg.zoom_mode_type = cfg.zoom_mode_type or ztype
        end
        self:fixZoomMenu()
        return true
    end
    self.ui:registerTouchZones({
        { id = "trove_comic_pinch", ges = "pinch", screen_zone = full,
          overrides = { "pinch_gesture" }, handler = function() return zoom("out") end },
        { id = "trove_comic_spread", ges = "spread", screen_zone = full,
          overrides = { "spread_gesture" }, handler = function() return zoom("in") end },
    })
end

--- The bottom menu's zoom settings must never be empty (a book left in free
--- zoom by a pinch has none, and the menu crashes): fill in fit-to-width.
function Trove:fixZoomMenu()
    local doc = self.ui and self.ui.document
    local cfg = doc and doc.configurable
    if not cfg or (cfg.zoom_mode_genus ~= nil and cfg.zoom_mode_type ~= nil) then return end
    local genus, ztype
    local z = self.ui.zooming
    if z and z.mode_to_combo then
        local ok, g, t = pcall(z.mode_to_combo, z, "pagewidth")
        if ok then genus, ztype = g, t end
    end
    cfg.zoom_mode_genus = cfg.zoom_mode_genus or genus or 4
    cfg.zoom_mode_type = cfg.zoom_mode_type or ztype or 1
end

--- KOReader's bottom menu crashes (koptoptions.lua:172, comparing nil) when a
--- zoom in "free" mode has cleared the zoom setting it reads, and KOReader's
--- own pinch zoom does that. Fill the setting in just before the menu opens.
local config_guarded = false
function Trove:guardConfigMenu()
    if config_guarded then return end
    local ok, ReaderConfig = pcall(require, "apps/reader/modules/readerconfig")
    if not ok or type(ReaderConfig) ~= "table" then return end
    config_guarded = true
    for _, name in ipairs({ "onShowConfigMenu", "onTapShowConfigMenu", "onSwipeShowConfigMenu" }) do
        local orig = ReaderConfig[name]
        if type(orig) == "function" then
            ReaderConfig[name] = function(rc, ...)
                local doc = rc.ui and rc.ui.document
                local cfg = doc and doc.configurable
                if cfg and rc.ui.paging and (cfg.zoom_mode_genus == nil or cfg.zoom_mode_type == nil) then
                    local genus, ztype
                    local z = rc.ui.zooming
                    if z and z.mode_to_combo then
                        local okc, g, t = pcall(z.mode_to_combo, z, "pagewidth")
                        if okc then genus, ztype = g, t end
                    end
                    cfg.zoom_mode_genus = cfg.zoom_mode_genus or genus or 4
                    cfg.zoom_mode_type = cfg.zoom_mode_type or ztype or 1
                end
                return orig(rc, ...)
            end
        end
    end
end

--- Back to fitting the page width (after zooming in or out).
function Trove:fitComicWidth()
    local Event = require("ui/event")
    self.ui:handleEvent(Event:new("SetZoomMode", "pagewidth"))
end

function Trove:onReaderReady()
    if self.ui and self.ui.paging then
        UIManager:nextTick(function() pcall(self.fixZoomMenu, self) end)
    end
    -- Trove no longer changes how comics are read (zoom, scroll, pinch): that
    -- is all KOReader's own again. Only a reading mode picked by hand for a
    -- series (Trove menu) is still applied.
    local meta = self:comicMeta()
    local picked = meta and (self.settings:readSetting("series_modes") or {})[tostring(meta.series_id)]
    if picked and picked ~= "auto" then
        UIManager:nextTick(function() pcall(self.applyComicMode, self) end)
    end
    pcall(self.guardConfigMenu, self)
    UIManager:nextTick(function()
        if not pcall(self.applyTroveResume, self) and not self:comicMeta() then pcall(self.resumeFromWeb, self) end
    end)
end

--- A position the last sync brought from Trove without an exact spot: jump
--- there once. Returns true when it did (or there was nothing for comics).
function Trove:applyTroveResume()
    local ds = self.ui and self.ui.doc_settings
    local pct = ds and tonumber(ds:readSetting("trove_resume_percent"))
    if not pct then error("none") end
    ds:delSetting("trove_resume_percent")
    if pct >= 1 and pct <= 99 then
        self.ui:handleEvent(require("ui/event"):new("GotoPercent", pct))
        UIManager:show(InfoMessage:new{
            text = T(_("Picked up where you left off in Trove (%1%)."), math.floor(pct + 0.5)), timeout = 3 })
    end
    return true
end

--- A Trove book opened here for the first time: if it was started elsewhere
--- (the web reader), jump to that spot instead of page 1. Asked once per book,
--- in the background, and only while the reader is still at the very start.
function Trove:resumeFromWeb()
    local ui = self.ui
    local doc = ui and ui.document
    local ds = ui and ui.doc_settings
    if not doc or not doc.file or not ds then return end
    if ds:readSetting("percent_finished") or ds:isTrue("trove_web_resume_checked") then return end
    local id
    for k, v in pairs(self.settings:readSetting("downloads") or {}) do
        if v == doc.file then id = tonumber(k) break end
    end
    if not id or not self.api:isConnected() then return end
    ds:saveSetting("trove_web_resume_checked", true)
    local path = string.format("/api/v1/items/%d", id)
    local function at_start()
        local cur, total
        if doc.info and doc.info.has_pages then
            cur, total = ui.paging and ui.paging.current_page, doc:getPageCount()
        else
            cur, total = doc:getCurrentPage(), doc:getPageCount()
        end
        return cur and total and total > 0 and (cur - 1) / total < 0.02
    end
    self:inBackground(function() self.api:getCached(path) end, function()
        if self.ui ~= ui or ui.document ~= doc then return end
        local ok, item = self:fromSaved(function() return self.api:getCached(path) end)
        local pct = ok and type(item) == "table" and item.progress and tonumber(item.progress.percent)
        if not pct or pct < 1 or pct > 99 or not at_start() then return end
        local Event = require("ui/event")
        ui:handleEvent(Event:new("GotoPercent", pct))
        UIManager:show(InfoMessage:new{
            text = T(_("Picked up where you left off in Trove (%1%)."), math.floor(pct + 0.5)), timeout = 3 })
    end, 30)
end

function Trove:onEndOfBook()
    if self:comicMeta() and self.settings:nilOrTrue("comic_auto_next") then
        -- Reaching the end counts as read, online or not.
        pcall(self.markOpenFinished, self)
        self:openNextChapter(true)
    end
end

-- Events -------------------------------------------------------------------------------

--- Trove Home opens by itself unless another plugin draws a start page.
function Trove:homeDefault()
    return not other_home_plugin(self.ui)
end

function Trove:onShowTroveHome()
    self:showHome()
    return true
end

function Trove:onCloseDocument()
    if self.settings:nilOrTrue("push_annotations_on_close") and NetworkMgr:isOnline() then
        self:pushAnnotations(true)
    end
    local meta = self:comicMeta()
    if meta and meta.series_id then
        local sid = meta.series_id
        -- After KOReader has closed the book (and sent its progress).
        UIManager:scheduleIn(4, function() pcall(self.topUpAhead, self, sid) end)
    end
    if self.sync_after_close then
        self.sync_after_close = false
        self:scheduleSeriesSync(3)
    end
    if self.reconnect_after_close then
        self.reconnect_after_close = false
        UIManager:scheduleIn(6, function()
            if NetworkMgr:isOnline() then pcall(self.syncAfterReconnect, self) end
        end)
    end
end

function Trove:onMarkBook(status) self:pushStatus(status) end
function Trove:onBookStatusChanged(status) self:pushStatus(status) end

-- Menu ----------------------------------------------------------------------------------

function Trove:addToMainMenu(menu_items)
    local function toggle(key, default_on)
        return {
            checked_func = function()
                if default_on then return self.settings:nilOrTrue(key) end
                return self.settings:isTrue(key)
            end,
            callback = function()
                if default_on then self.settings:flipNilOrTrue(key) else self.settings:flipNilOrFalse(key) end
                self.settings:flush()
            end,
        }
    end
    local function with(t, extra) for k, v in pairs(extra) do t[k] = v end return t end
    if self.ui.document then
        -- In a book, the Trove icon opens this book's sync sheet straight away
        -- (Trove Home and the rest are a tap away from the sheet).
        menu_items.trove_tab = { icon = "trove", remember = false, callback = function()
            if self.ui.menu and self.ui.menu.onTapCloseMenu then self.ui.menu:onTapCloseMenu() end
            UIManager:nextTick(function() self:showSyncSheet() end)
        end }
    else
        menu_items.trove_tab = { icon = "trove" }
    end
    menu_items.trove_home = { text = _("Trove Home"), callback = function() self:showHome() end }
    menu_items.trove_library = { text = _("Browse Trove library"), callback = function() self:showLibrary() end }
    menu_items.trove_search = { text = _("Search Trove"), callback = function() self:showSearch() end }
    menu_items.trove_files = { text = _("Files on this device"), callback = function() self:showLocalFiles() end }
    if self.ui.document then
        menu_items.trove_sync_book = { text = _("Trove: sync this book"), sorting_hint = "tools",
            callback = function() self:showSyncSheet() end }
    end
    menu_items.trove = {
        text = _("Trove settings"),
        sorting_hint = "tools",
        sub_item_table = {
            {
                text = _("Open the Trove settings screen"),
                callback = function() self:showSettings() end,
            },
            {
                text_func = function()
                    return self.api:isConnected() and T(_("Signed in to %1"), self.api:server()) or _("Sign in to Trove…")
                end,
                keep_menu_open = true,
                callback = function() self:showConnectDialog() end,
            },
            with({ text = _("Open Trove Home when KOReader starts") }, toggle("start_with_home", self:homeDefault())),
            with({ text = _("Back to Trove Home after closing a book") }, toggle("home_after_book", self:homeDefault())),
            with({ text = _("Hide empty sections") }, toggle("hide_empty_sections", false)),
            with({ text = _("Open Home from the saved copy, then update it") }, toggle("home_saved_first", true)),
            {
                text = _("Home sections"),
                sub_item_table_func = function()
                    local items = {}
                    for _, sec in ipairs(HOME_SECTIONS) do
                        table.insert(items, {
                            text = sec.label,
                            checked_func = function() return self:sectionOn(sec.key) end,
                            callback = function()
                                local on = self.settings:readSetting("home_sections") or {}
                                on[sec.key] = not self:sectionOn(sec.key)
                                self.settings:saveSetting("home_sections", on)
                                self.settings:flush()
                                if self.home then self:refreshHome() end
                            end,
                        })
                    end
                    return items
                end,
            },
            {
                text = _("Covers per row"),
                sub_item_table_func = function()
                    local items = {}
                    for _, n in ipairs({ 0, 3, 4, 5, 6 }) do
                        table.insert(items, {
                            text = n == 0 and _("Automatic") or tostring(n),
                            radio = true,
                            checked_func = function() return (self.settings:readSetting("home_cols") or 0) == n end,
                            callback = function()
                                self.settings:saveSetting("home_cols", n > 0 and n or nil)
                                self.settings:flush()
                                if self.home then self:closeHome() self:showHome() end
                            end,
                        })
                    end
                    return items
                end,
            },
            {
                text = _("Test connection to Trove"),
                keep_menu_open = true,
                callback = function() self:testConnection() end,
            },
            {
                text = _("Comics: reading mode for this series"),
                enabled_func = function() return self:comicMeta() ~= nil end,
                sub_item_table_func = function()
                    local meta = self:comicMeta()
                    local items = {}
                    for _, m in ipairs({
                        { "auto", _("Automatic (vertical for webtoon strips)") },
                        { "webtoon", _("Vertical scroll (webtoon, manhwa)") },
                        { "rtl", _("Right to left (manga)") },
                        { "ltr", _("Left to right") },
                    }) do
                        table.insert(items, {
                            text = m[2],
                            radio = true,
                            checked_func = function() return meta and self:seriesMode(meta.series_id) == m[1] end,
                            callback = function() if meta then self:setSeriesMode(meta.series_id, m[1]) end end,
                        })
                    end
                    return items
                end,
            },
            with({ text = _("Comics: go to the next chapter at the end") }, toggle("comic_auto_next", true)),
            with({ text = _("Comics: shrink pages for this screen (faster page turns)") }, toggle("comic_eink", true)),
            with({ text = _("Comics: keep colour on colour screens") }, toggle("comic_color", true)),
            {
                text = _("Redownload my comics in colour"),
                enabled_func = function() return color_screen() and self.settings:nilOrTrue("comic_color") end,
                callback = function() self:redownloadComicsInColour() end,
            },
            with({ text = _("Ask before downloading (show the download sheet)") }, toggle("ask_before_download", true)),
            with({ text = _("Open books after downloading") }, toggle("open_after_download", false)),
            {
                text_func = function()
                    local found, bytes = self:readChapters()
                    return #found > 0 and T(_("Clean up read chapters (%1, %2)"), #found, human_size(bytes))
                        or _("Clean up read chapters")
                end,
                keep_menu_open = true,
                callback = function() self:cleanUpReadChapters() end,
            },
            {
                text = _("Tidy chapter files into series folders"),
                callback = function() self:tidyComicFilesNow() end,
            },
            with({ text = _("Comics: delete a chapter once I move on to the next") }, toggle("delete_read_chapters", true)),
            {
                text_func = function()
                    local n = self.api:pending()
                    return n > 0 and T(_("Send %1 change(s) made offline"), n) or _("Nothing waiting to send")
                end,
                enabled_func = function() return self.api:pending() > 0 end,
                keep_menu_open = true,
                callback = function()
                    NetworkMgr:runWhenOnline(function() self:flushOutbox() end)
                end,
            },
            {
                text = _("Check for new chapters now"),
                callback = function() NetworkMgr:runWhenOnline(function() self:syncFollowedSeries(true) end) end,
            },
            {
                text_func = function()
                    local n = 0
                    for _ in pairs(self:followedSeries()) do n = n + 1 end
                    return T(_("Series kept up to date (%1)"), n)
                end,
                sub_item_table_func = function()
                    local items = {}
                    for sid, f in pairs(self:followedSeries()) do
                        table.insert(items, {
                            text = (f.name or sid) .. (f.unread_only and _(" · unread only") or ""),
                            checked_func = function() return self:followedSeries()[sid] ~= nil end,
                            callback = function()
                                local on = self:followedSeries()[sid] == nil
                                self:setFollowSeries(tonumber(sid), f.name, on, f.unread_only)
                            end,
                        })
                    end
                    if #items == 0 then table.insert(items, { text = _("None yet: open a series and pick Download all."), enabled = false }) end
                    return items
                end,
            },
            { text = _("Download folder…"), keep_menu_open = true, callback = function() self:chooseDownloadDir() end },
            {
                text = _("Next chapter"),
                enabled_func = function() return self:comicMeta() ~= nil end,
                callback = function() self:openNextChapter(false) end,
            },
            with({ text = _("Send highlights when closing a book") }, toggle("push_annotations_on_close", true)),
            {
                text = _("Send highlights for this book now"),
                enabled_func = function() return self.ui.document ~= nil end,
                callback = function() self:pushAnnotations(false) end,
            },
            {
                text = _("Mark this book finished in Trove"),
                enabled_func = function() return self.ui.document ~= nil end,
                callback = function() self:pushStatus("complete") end,
            },
            {
                text_func = function()
                    local u = self.settings:readSetting("update_available")
                    return u and T(_("Install update %1"), u) or T(_("Check for updates (you have %1)"), VERSION)
                end,
                callback = function() self:checkForUpdate(false) end,
            },
            {
                text = _("Repair the plugin"),
                help_text = _("Clears leftovers from older versions or a broken update, switches off a second copy of the plugin, and downloads every plugin file again."),
                callback = function() self:repairPlugin() end,
                separator = true,
            },
            with({ text = _("Check for updates daily") }, toggle("auto_update_check", true)),
            {
                text = _("Sign out of Trove"),
                enabled_func = function() return self.api:isConnected() end,
                callback = function() self:disconnect() end,
            },
        },
    }
end

require("trove_fonts")(Trove)
require("trove_settings")(Trove, { HOME_SECTIONS = HOME_SECTIONS, VERSION = VERSION, human_size = human_size })
require("trove_link")(Trove, { chapter_label = chapter_label })
require("trove_ux")(Trove, { human_size = human_size, pick_format = pick_format, chapter_label = chapter_label,
    STATUS_LABEL = STATUS_LABEL, bg = bg })

return Trove
