--[[ Smaller everyday touches (plugin 3.33):

* readNext: the big "Read Ch. 12" on a series. Downloads first when needed.
* quickMenu: the same hold menu on every cover (Read, Details, Download or
  Remove, Mark read), for books and for series.
* syncState / storage line: what Home's header says about syncing and space.
* pullKoboQueue: books picked on the web with "Send to Kobo" come down at the
  next sync.

Added to the Trove plugin object by main.lua:
    require("trove_ux")(Trove, env)
]]
local DataStorage = require("datastorage")
local InfoMessage = require("ui/widget/infomessage")
local NetworkMgr = require("ui/network/manager")
local UIManager = require("ui/uimanager")
local json = require("json")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local _ = require("gettext")
local T = require("ffi/util").template

return function(Trove, env)

local human_size, pick_format, chapter_label = env.human_size, env.pick_format, env.chapter_label
local bg = env.bg

-- Next chapter ------------------------------------------------------------------------

--- The chapter (or book) to read next in a series.
function Trove:nextUp(detail, series_id)
    local all = self:seriesEntries(detail, series_id)
    for _i, e in ipairs(all) do
        if e.id == detail.continue_item_id then return e end
    end
    for _i, e in ipairs(all) do
        if not (e.progress and e.progress.status == "finished") then return e end
    end
end

--- How many unread chapters in a row, from `from_id`, are already on the Kobo.
function Trove:readyAhead(detail, series_id, from_id)
    local n = 0
    for _i, e in ipairs(self:aheadOf(detail, series_id, from_id)) do
        if not self:localPath(e) then break end
        n = n + 1
    end
    return n
end

--- Open it now, downloading it first when it isn't here (no sheet in between).
function Trove:readNext(item)
    local here = self:localPath(item)
    if here then return self:openFile(here) end
    if not pick_format(item) then return self:showBook(item) end
    self:downloadItem(item, true)
end

-- One hold menu for every cover --------------------------------------------------------

local function mark_series(self, series_id, read)
    local ok, err, queued = self.api:send("series_read:" .. series_id, "POST",
        string.format("/api/v1/series/%d/read", series_id), { read = read })
    if ok or queued then
        UIManager:show(InfoMessage:new{ text = (read and _("Marked the series read.") or _("Marked the series unread."))
            .. (queued and ("\n" .. _("Saved on the Kobo; it goes to Trove when you're online.")) or ""), timeout = 2 })
    else
        UIManager:show(InfoMessage:new{ text = T(_("Couldn't save it: %1"), err) })
    end
end

--- Read · Details · Download or Remove · Mark read. `as_series`: the cover
--- stands for a whole series (a library's collapsed series).
function Trove:quickMenu(item, as_series)
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local function close() UIManager:close(dialog) end
    local buttons = {}
    local title
    if as_series and item.series_id then
        local sid, sname = item.series_id, item.series_name
        local comic = item.media_type == "comic"
        title = sname or item.title or "?"
        table.insert(buttons, {
            { text = comic and _("Read next chapter") or _("Read next"), callback = function()
                close()
                local detail, err = self.api:getCached(string.format("/api/v1/series/%d", sid))
                local nxt = detail and self:nextUp(detail, sid)
                if nxt then self:readNext(nxt)
                else UIManager:show(InfoMessage:new{ text = err and T(_("Couldn't load the series: %1"), err) or _("Nothing left to read here."), timeout = 3 }) end
            end },
            { text = _("Open series"), callback = function() close() self:showSeries(sid, sname) end },
        })
        local here = self:seriesFiles(sid)
        local row = {
            { text = comic and _("Download chapters…") or _("Download unread"), callback = function()
                close()
                if comic then self:chooseDownload(sid, sname) else self:downloadSeries(sid, sname, true) end
            end },
        }
        if #here > 0 then
            table.insert(row, { text = T(_("Remove (%1)"), #here), callback = function()
                close()
                self:confirmRemove(here, sname or _("this series"))
            end })
        end
        table.insert(buttons, row)
        table.insert(buttons, {
            { text = _("Mark series read"), callback = function() close() mark_series(self, sid, true) end },
            { text = _("Mark unread"), callback = function() close() mark_series(self, sid, false) end },
        })
    else
        local here = self:localPath(item)
        local p = item.progress
        local finished = p and (p.status == "finished" or (p.percent or 0) >= 99)
        title = (item.media_type == "comic" and item.series_name)
            and (item.series_name .. " · " .. chapter_label(item)) or item.title or "?"
        table.insert(buttons, {
            { text = here and _("Read") or (pick_format(item) and _("Download and read") or _("Details")), callback = function()
                close()
                self:readNext(item)
            end },
            { text = _("Details"), callback = function() close() self:showBook(item) end },
        })
        local row = {}
        if here then
            table.insert(row, { text = _("Remove from Kobo"), callback = function()
                close()
                local freed = self:forgetFile(here)
                self.settings:flush()
                self:flushReportsSoon()
                UIManager:show(InfoMessage:new{ text = T(_("Removed. Freed %1; it stays in Trove."), human_size(freed)), timeout = 3 })
                if self.grid then pcall(self.grid.redraw, self.grid) end
            end })
        elseif pick_format(item) then
            table.insert(row, { text = _("Download"), callback = function() close() self:downloadItem(item, false) end })
        end
        table.insert(row, { text = finished and _("Mark unread") or _("Mark read"), callback = function()
            close()
            self:setStatus(item, finished and "unread" or "finished")
        end })
        table.insert(buttons, row)
        if item.series_id then
            table.insert(buttons, {
                { text = item.series_name and T(_("Open %1"), item.series_name) or _("Open series"), callback = function()
                    close()
                    self:showSeries(item.series_id, item.series_name)
                end },
            })
        end
    end
    table.insert(buttons, { { text = _("Cancel"), callback = close } })
    dialog = ButtonDialog:new{ title = title, buttons = buttons }
    UIManager:show(dialog)
end

-- Sync status and storage, for Home's header -------------------------------------------

--- { icon, label, on_tap } for the header: Synced / 3 waiting / Offline.
function Trove:syncState()
    if not self.api:isConnected() then return nil end
    local pending = self.api:pending()
    local wifi = NetworkMgr.isWifiOn and NetworkMgr:isWifiOn()
    local st = { on_tap = function() self:syncNow() end }
    if not wifi then
        st.icon, st.label = "cloud", pending > 0 and T(_("Offline · %1 waiting"), pending) or _("Offline")
    elseif pending > 0 then
        st.icon, st.label = "sync", T(_("%1 waiting"), pending)
    elseif self.sync_failed then
        st.icon, st.label = "warn", _("Not synced")
    else
        st.icon, st.label = "check", _("Synced")
    end
    return st
end

--- How many chapters and books Trove put on this Kobo.
function Trove:downloadCounts()
    local comics = self.settings:readSetting("comic_files") or {}
    local chapters = 0
    for _path in pairs(comics) do chapters = chapters + 1 end
    local all = 0
    for _id in pairs(self.settings:readSetting("downloads") or {}) do all = all + 1 end
    return chapters, math.max(0, all - chapters)
end

--- "4.2 GB free · 312 chapters · 18 books"
function Trove:storageLine()
    local bits = {}
    local free = self:freeSpace()
    if free then table.insert(bits, T(_("%1 free"), human_size(free))) end
    local chapters, books = self:downloadCounts()
    if chapters > 0 then table.insert(bits, T(chapters == 1 and _("%1 chapter") or _("%1 chapters"), chapters)) end
    if books > 0 then table.insert(bits, T(books == 1 and _("%1 book") or _("%1 books"), books)) end
    return #bits > 0 and table.concat(bits, " · ") or nil
end

--- Tapping the storage line: what's using space, and the cleanup tools.
function Trove:showStorage()
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local function close() UIManager:close(dialog) end
    local found, bytes = self:readChapters()
    local chapters, books = self:downloadCounts()
    local lines = { self:storageLine() or "" }
    local keep = (tonumber(self.settings:readSetting("min_free_mb")) or 1024) * 1048576
    table.insert(lines, T(_("Trove keeps at least %1 free."), human_size(keep)))
    if #found > 0 then table.insert(lines, T(_("%1 finished chapter(s) use %2."), #found, human_size(bytes))) end
    local buttons = {}
    if #found > 0 then
        table.insert(buttons, { { text = T(_("Delete finished chapters (%1)"), human_size(bytes)), callback = function()
            close() self:cleanUpReadChapters() end } })
    end
    table.insert(buttons, { { text = _("Files on this device"), callback = function() close() self:showLocalFiles() end } })
    if chapters > 0 then
        table.insert(buttons, { { text = _("Tidy chapter files into series folders"), callback = function()
            close() self:tidyComicFilesNow() end } })
    end
    table.insert(buttons, { { text = _("Close"), callback = close } })
    dialog = ButtonDialog:new{ title = _("Storage") .. "\n" .. table.concat(lines, "\n"), title_align = "left", buttons = buttons }
    UIManager:show(dialog)
    local _unused = books
end

-- Send to Kobo -------------------------------------------------------------------------

--- Books sent from the web ("Send to Kobo") come down in the background, and
--- Trove is told which arrived so they leave the queue.
function Trove:pullKoboQueue()
    if self.pulling_queue or not self.api:isConnected() then return end
    self.pulling_queue = true
    local out_file = DataStorage:getDataDir() .. "/cache/trove-queue.json"
    os.remove(out_file)
    self:inBackground(function()
        local q = self.api:get("/api/v1/koreader/queue")
        local items = {}
        for _i, id in ipairs(q and q.item_ids or {}) do
            if #items >= 60 then break end
            local it = self.api:get(string.format("/api/v1/items/%d", id))
            if it and it.id then table.insert(items, it) end
        end
        local fh = io.open(out_file, "w")
        if fh then fh:write(json.encode({ items = items })) fh:close() end
    end, function()
        self.pulling_queue = false
        local fh = io.open(out_file, "r")
        if not fh then return end
        local ok, got = pcall(json.decode, fh:read("*a"))
        fh:close()
        if not ok or type(got) ~= "table" or #(got.items or {}) == 0 then return end
        local fetch, done_ids = {}, {}
        for _i, it in ipairs(got.items) do
            if self:localPath(it) or not pick_format(it) then
                table.insert(done_ids, it.id)   -- already here, or nothing KOReader opens
            else
                table.insert(fetch, it)
            end
        end
        local function tell_trove()
            local ids = {}
            for _i, id in ipairs(done_ids) do table.insert(ids, id) end
            for _i, it in ipairs(fetch) do
                if self:localPath(it) then table.insert(ids, it.id) end
            end
            if #ids == 0 then return end
            self:inBackground(function()
                self.api:request("POST", "/api/v1/koreader/queue/done", { item_ids = ids })
            end)
        end
        if #fetch == 0 then return tell_trove() end
        logger.info("Trove: downloading", #fetch, "book(s) sent from Trove")
        local before = bg.after
        bg.after = function()
            if before then pcall(before) end
            tell_trove()
        end
        self:backgroundDownload(fetch, _("Sent from Trove"))
    end, 90)
end

end
