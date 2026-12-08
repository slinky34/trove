--[[ Syncing books that Trove didn't download: the sync sheet for the open book,
and linking the books already on the Kobo in one go.

Trove knows a file by its KOReader fingerprint (a partial MD5). A book copied
over some other way has a fingerprint Trove hasn't seen, so it asks Trove for
the likeliest matches (POST /api/v1/koreader/match), you confirm, and Trove
remembers the link (POST /api/v1/koreader/link). From then on KOReader's
progress sync, finished status and highlights land on that Trove book.

Added to the plugin object by main.lua: require("trove_link")(Trove, env).
]]
local ButtonDialog = require("ui/widget/buttondialog")
local Device = require("device")
local InfoMessage = require("ui/widget/infomessage")
local InputDialog = require("ui/widget/inputdialog")
local NetworkMgr = require("ui/network/manager")
local UIManager = require("ui/uimanager")
local lfs = require("libs/libkoreader-lfs")
local util = require("util")
local _ = require("gettext")
local T = require("ffi/util").template

local BOOK_EXT = { epub = true, kepub = true, pdf = true, cbz = true, cbr = true, mobi = true, azw3 = true,
    fb2 = true, djvu = true, zip = true }

return function(Trove, env)

local function when(ts)
    if not ts then return nil end
    local today = os.date("%Y-%m-%d")
    local day = os.date("%Y-%m-%d", ts)
    if day == today then return _("Today") end
    if day == os.date("%Y-%m-%d", os.time() - 86400) then return _("Yesterday") end
    return os.date("%b %d", ts)
end

local function item_label(it)
    if not it then return "?" end
    if it.media_type == "comic" and it.series_name then
        return it.series_name .. " · " .. env.chapter_label(it, false)
    end
    local by = table.concat(it.authors or {}, ", ")
    return (it.title or "?") .. (by ~= "" and (" · " .. by) or "")
end

local function basename(path)
    return (tostring(path or ""):match("([^/]+)$") or tostring(path or ""))
end

--- What Trove knows about one file: { item, linked = "file"|"link"|nil, guesses = { {score, item} } }.
function Trove:matchFile(file, guesses)
    local res, err = self.api:request("POST", "/api/v1/koreader/match", { files = { file }, guesses = guesses or 0 })
    if not res then return nil, err end
    return (res.results or {})[1]
end

--- The open book: its fingerprint, title and where you are in it.
function Trove:openDoc()
    local doc = self.ui and self.ui.document
    if not doc then return nil end
    local props = self.ui.doc_props or {}
    local page = self.ui.getCurrentPage and self.ui:getCurrentPage() or nil
    local total = doc.getPageCount and doc:getPageCount() or nil
    local pct = (page and total and total > 0) and math.min(1, page / total) or nil
    local authors = props.authors
    if type(authors) == "table" then authors = table.concat(authors, ", ") end
    return {
        hash = self:documentHash(),
        file = doc.file,
        title = props.display_title or props.title or basename(doc.file),
        authors = authors,
        page = page, total = total, pct = pct,
    }
end

--- Trove's copy of KOReader's position for this file, from the progress sync.
function Trove:serverPosition(hash)
    local res = self.api:request("GET", "/kosync/syncs/progress/" .. hash, nil, self:syncHeaders())
    if type(res) == "table" and res.percentage then return res end
    return nil
end

function Trove:syncInfo(doc, state)
    local kosync = G_reader_settings:readSetting("kosync") or {}
    local info = {
        title = doc.title,
        linked = state.item ~= nil,
        link_kind = state.linked,
        linked_title = state.item and T(_("Trove: %1"), item_label(state.item)) or nil,
        auto = kosync.auto_sync and true or false,
        busy = state.busy,
        note = state.note,
    }
    if doc.pct then
        info.device = string.format("%d%%", math.floor(doc.pct * 100 + 0.5))
            .. ((doc.page and doc.total) and (", " .. T(_("page %1 of %2"), doc.page, doc.total)) or "")
    end
    if state.checked == false then
        info.trove = _("Not checked yet")
    elseif state.server then
        info.trove = string.format("%d%%", math.floor((state.server.percentage or 0) * 100 + 0.5))
            .. (when(state.server.timestamp) and (" · " .. when(state.server.timestamp)) or "")
    elseif state.item and state.item.progress and (state.item.progress.percent or 0) > 0 then
        info.trove = string.format("%d%%", math.floor(state.item.progress.percent + 0.5))
    else
        info.trove = state.item and _("Not synced yet") or _("Not on Trove yet")
    end
    return info
end

--- The sheet for the book you're reading: matched or not, both positions,
--- Sync now, Open in Trove and the auto-sync switch.
function Trove:showSyncSheet()
    local doc = self:openDoc()
    if not doc or not doc.hash then return end
    if not self.api:isConnected() then return self:showConnectDialog() end
    local SyncSheet = require("trove_sync")
    local state = { checked = false }
    local sheet
    local function redraw()
        doc = self:openDoc() or doc
        sheet.open_label = state.item and _("Open in Trove") or _("Find in Trove")
        sheet:update(self:syncInfo(doc, state))
    end
    local function check()
        local m = self:matchFile({ hash = doc.hash, title = doc.title, authors = doc.authors, name = basename(doc.file) }, 0)
        state.checked = m ~= nil
        if m then
            state.item, state.linked = m.item, m.linked
            state.server = self:serverPosition(doc.hash)
        else
            state.note = _("Couldn't reach Trove.")
        end
    end
    local function push_and_pull()
        local server = state.server
        local here = doc.pct or 0
        if server and (server.percentage or 0) > here + 0.005 then
            -- Further along on Trove (another device): offer to jump there.
            local dlg
            dlg = ButtonDialog:new{
                title = T(_("Trove has you further along: %1 here, %2 on Trove."),
                    string.format("%d%%", math.floor(here * 100 + 0.5)),
                    string.format("%d%%", math.floor(server.percentage * 100 + 0.5))),
                buttons = {
                    { { text = _("Go to Trove's position"), callback = function()
                        UIManager:close(dlg)
                        self:jumpTo(server)
                        UIManager:scheduleIn(0.5, redraw)
                    end } },
                    { { text = _("Keep this position and send it"), callback = function()
                        UIManager:close(dlg)
                        self:pushPosition(doc)
                        state.server = self:serverPosition(doc.hash)
                        redraw()
                    end } },
                    { { text = _("Cancel"), callback = function() UIManager:close(dlg) end } },
                },
            }
            UIManager:show(dlg)
        else
            self:pushPosition(doc)
            pcall(self.pushAnnotations, self, true)
            state.server = self:serverPosition(doc.hash)
            state.note = T(_("Synced %1."), os.date("%H:%M"))
            redraw()
        end
    end
    local function sync()
        NetworkMgr:runWhenOnline(function()
            if not state.checked then check() end
            if state.item then return push_and_pull() end
            self:chooseMatch(doc, function(item)
                state.item, state.linked = item, "link"
                state.server = self:serverPosition(doc.hash)
                push_and_pull()
            end)
        end)
    end
    sheet = SyncSheet:new{
        info = self:syncInfo(doc, state),
        open_label = _("Open in Trove"),
        on_sync = sync,
        on_open = function()
            if state.item then
                sheet:onClose()
                self:showBook(state.item)
            else
                NetworkMgr:runWhenOnline(function()
                    self:chooseMatch(doc, function(item)
                        state.item, state.linked = item, "link"
                        redraw()
                    end)
                end)
            end
        end,
        on_auto = function()
            local kosync = G_reader_settings:readSetting("kosync") or {}
            kosync.auto_sync = not kosync.auto_sync
            G_reader_settings:saveSetting("kosync", kosync)
            G_reader_settings:flush()
            if self.ui.kosync and self.ui.kosync.settings then self.ui.kosync.settings.auto_sync = kosync.auto_sync end
            state.note = kosync.auto_sync and _("Auto-sync is on: progress goes to Trove as you read, from the next book you open.")
                or _("Auto-sync is off.")
            redraw()
        end,
        on_home = function()
            sheet:onClose()
            self:showHome()
        end,
        on_unlink = function()
            self.api:request("DELETE", "/api/v1/koreader/link/" .. doc.hash)
            state.item, state.linked, state.server = nil, nil, nil
            state.note = _("Unlinked. Tap Find in Trove to pick the right book.")
            redraw()
        end,
    }
    UIManager:show(sheet)
    -- Look it up straight after the sheet is on screen.
    UIManager:scheduleIn(0.2, function()
        if NetworkMgr:isOnline() then
            check()
            redraw()
        end
    end)
end

--- Send this position to Trove's progress sync, as KOReader's own sync would.
function Trove:pushPosition(doc)
    local progress
    if self.ui.rolling and self.ui.document.getXPointer then
        progress = self.ui.document:getXPointer()
    else
        progress = tostring(doc.page or 1)
    end
    local ok, res = pcall(self.api.request, self.api, "PUT", "/kosync/syncs/progress", {
        document = doc.hash, progress = progress, percentage = doc.pct or 0,
        device = Device.model or "Kobo", device_id = G_reader_settings:readSetting("device_id") or "trove",
    }, self:syncHeaders())
    return ok and res
end

--- Move the open book to a position from Trove (an xpointer, or a page number).
function Trove:jumpTo(server)
    local Event = require("ui/event")
    local p = server.progress
    if self.ui.rolling and type(p) == "string" and p:sub(1, 1) == "/" then
        self.ui:handleEvent(Event:new("GotoXPointer", p))
    elseif tonumber(p) then
        self.ui:handleEvent(Event:new("GotoPage", tonumber(p)))
    elseif server.percentage then
        self.ui:handleEvent(Event:new("GotoPercent", server.percentage * 100))
    end
end

--- Ask which Trove book this file is (best guesses, or a search), link it, then call done(item).
function Trove:chooseMatch(doc, done)
    local m = self:matchFile({ hash = doc.hash, title = doc.title, authors = doc.authors, name = basename(doc.file) }, 6)
    if not m then
        UIManager:show(InfoMessage:new{ text = _("Couldn't reach Trove."), timeout = 3 })
        return
    end
    if m.item then return done(m.item) end
    local function link(item)
        local res, err = self.api:request("POST", "/api/v1/koreader/link", { hash = doc.hash, item_id = item.id })
        if not res then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't link it: %1"), tostring(err)) })
            return
        end
        UIManager:show(InfoMessage:new{ text = T(_("Linked to “%1”. This copy now syncs with Trove."), item_label(item)), timeout = 3 })
        done(res.item or item)
    end
    local function search(q)
        local input
        input = InputDialog:new{
            title = _("Search Trove for this book"), input = q or "",
            buttons = { {
                { text = _("Cancel"), id = "close", callback = function() UIManager:close(input) end },
                { text = _("Search"), is_enter_default = true, callback = function()
                    local text = input:getInputText()
                    UIManager:close(input)
                    local page = self.api:request("GET", "/api/v1/items" .. self.api:query({ q = text, limit = 12 }))
                    local items = page and page.items or {}
                    if #items == 0 then
                        UIManager:show(InfoMessage:new{ text = _("Nothing in Trove matches that."), timeout = 3 })
                        return
                    end
                    local dlg
                    local rows = {}
                    for _i, it in ipairs(items) do
                        table.insert(rows, { { text = item_label(it), callback = function() UIManager:close(dlg) link(it) end } })
                    end
                    table.insert(rows, { { text = _("Cancel"), callback = function() UIManager:close(dlg) end } })
                    dlg = ButtonDialog:new{ title = _("Which one is it?"), buttons = rows }
                    UIManager:show(dlg)
                end },
            } },
        }
        UIManager:show(input)
        input:onShowKeyboard()
    end
    local dlg
    local rows = {}
    for _i, g in ipairs(m.guesses or {}) do
        table.insert(rows, { { text = item_label(g.item), callback = function() UIManager:close(dlg) link(g.item) end } })
    end
    table.insert(rows, { { text = _("Search Trove…"), callback = function() UIManager:close(dlg) search(doc.title) end } })
    table.insert(rows, { { text = _("Cancel"), callback = function() UIManager:close(dlg) end } })
    dlg = ButtonDialog:new{
        title = #(m.guesses or {}) > 0 and T(_("Which Trove book is “%1”?"), doc.title)
            or T(_("Trove has no obvious match for “%1”."), doc.title),
        buttons = rows,
    }
    UIManager:show(dlg)
end

-- All the books on the Kobo ------------------------------------------------------------

function Trove:bookFiles(limit)
    local roots = {}
    local home = G_reader_settings:readSetting("home_dir")
    if home and lfs.attributes(home, "mode") == "directory" then table.insert(roots, home) end
    local dl = self:downloadDir()
    local parent = dl and dl:match("^(.*)/[^/]+$")
    if parent and not util.arrayContains(roots, parent) and lfs.attributes(parent, "mode") == "directory" then
        table.insert(roots, parent)
    end
    local open = self.ui and self.ui.document and self.ui.document.file
    local here = open and open:match("^(.*)/[^/]+$")
    if here and not util.arrayContains(roots, here) then table.insert(roots, here) end
    if #roots == 0 then roots = { Device.home_dir or "/mnt/onboard" } end
    -- A folder inside another one would be walked twice.
    table.sort(roots, function(a, b) return #a < #b end)
    local kept = {}
    for _i, r in ipairs(roots) do
        local inside = false
        for _j, k in ipairs(kept) do if r:sub(1, #k + 1) == k .. "/" then inside = true end end
        if not inside then table.insert(kept, r) end
    end
    roots = kept
    local out, seen = {}, {}
    local function walk(dir, depth)
        if #out >= limit or depth > 8 then return end
        local ok, iter, obj = pcall(lfs.dir, dir)
        if not ok then return end
        for name in iter, obj do
            if #out >= limit then return end
            if name ~= "." and name ~= ".." and name:sub(1, 1) ~= "." and not name:match("%.sdr$") then
                local path = dir .. "/" .. name
                local mode = lfs.attributes(path, "mode")
                if mode == "directory" then
                    walk(path, depth + 1)
                elseif mode == "file" then
                    local ext = (name:match("%.([^%.]+)$") or ""):lower()
                    if BOOK_EXT[ext] and not seen[path] then
                        seen[path] = true
                        table.insert(out, path)
                    end
                end
            end
        end
    end
    for _i, r in ipairs(roots) do walk(r, 0) end
    return out
end

--- Find the books on the Kobo that Trove doesn't know, guess their Trove
--- book, and link the ones you tick.
function Trove:linkBooksOnDevice()
    if not self.api:isConnected() then return self:showConnectDialog() end
    NetworkMgr:runWhenOnline(function()
        local msg = InfoMessage:new{ text = _("Looking at the books on this Kobo…"), dismissable = false }
        UIManager:show(msg)
        UIManager:forceRePaint()
        local files = self:bookFiles(1500)
        local own = {}
        for _id, path in pairs(self.settings:readSetting("downloads") or {}) do own[path] = true end
        local batch, results = {}, {}
        local by_hash = {}
        local function flush()
            if #batch == 0 then return end
            local res = self.api:request("POST", "/api/v1/koreader/match", { files = batch, guesses = 1 })
            for _i, r in ipairs(res and res.results or {}) do table.insert(results, r) end
            batch = {}
        end
        for _i, path in ipairs(files) do
            if not own[path] then
                local ok, hash = pcall(util.partialMD5, path)
                if ok and hash and not by_hash[hash] then
                    by_hash[hash] = path
                    table.insert(batch, { hash = hash, name = basename(path) })
                    if #batch >= 100 then flush() end
                end
            end
        end
        flush()
        UIManager:close(msg)
        local known, picks = 0, {}
        for _i, r in ipairs(results) do
            if r.item then
                known = known + 1
            elseif r.guesses and r.guesses[1] then
                local g = r.guesses[1]
                table.insert(picks, { hash = r.hash, path = by_hash[r.hash], item = g.item, score = g.score,
                    on = (g.score or 0) >= 0.8 })
            end
        end
        local unmatched = #results - known - #picks
        table.sort(picks, function(a, b) return basename(a.path):lower() < basename(b.path):lower() end)
        self:showLinkPicks(picks, known, unmatched)
    end)
end

function Trove:showLinkPicks(picks, known, unmatched)
    local page
    page = self:openPage{
        title = _("Books on this Kobo"), subtitle = _("Sync status"),
        make = function()
            local blocks = {
                { kind = "info", text = T(_("Already syncing with Trove: %1. Look like books in Trove: %2 (tick the right ones and tap Link). Not in Trove: %3."),
                    known, #picks, unmatched) },
            }
            if #picks == 0 then
                table.insert(blocks, { kind = "note", text = _("Nothing left to link.") })
                return blocks
            end
            local chosen = 0
            for _i, p in ipairs(picks) do if p.on then chosen = chosen + 1 end end
            table.insert(blocks, { kind = "card", items = {
                { icon = "sync", title = chosen == 1 and _("Link 1 book") or T(_("Link %1 books"), chosen), sub = _("Their progress, status and highlights go to Trove from now on"),
                  chevron = false, on_tap = chosen > 0 and function()
                      local done, failed = 0, 0
                      for _i, p in ipairs(picks) do
                          if p.on and not p.done then
                              local res = self.api:request("POST", "/api/v1/koreader/link", { hash = p.hash, item_id = p.item.id })
                              if res then done = done + 1 p.done = true else failed = failed + 1 end
                          end
                      end
                      local left = {}
                      for _i, p in ipairs(picks) do if not p.done then table.insert(left, p) end end
                      picks = left
                      UIManager:show(InfoMessage:new{ text = (done == 1 and _("Linked 1 book.") or T(_("Linked %1 books."), done))
                          .. (failed > 0 and ("\n" .. T(_("%1 didn't go through."), failed)) or ""), timeout = 3 })
                      known = known + done
                      page:refresh()
                  end or nil },
            } })
            local rows = {}
            for _i, p in ipairs(picks) do
                table.insert(rows, { title = basename(p.path), sub = "→ " .. item_label(p.item), toggle = p.on,
                    on_tap = function() p.on = not p.on page:refresh() end })
            end
            table.insert(blocks, { kind = "label", text = _("Matches") })
            -- Cards of a few rows each, so long lists turn over page by page.
            for i = 1, #rows, 6 do
                local part = {}
                for j = i, math.min(#rows, i + 5) do table.insert(part, rows[j]) end
                table.insert(blocks, { kind = "card", items = part })
            end
            return blocks
        end,
    }
end

function Trove:onShowTroveSync()
    self:showSyncSheet()
    return true
end

end
