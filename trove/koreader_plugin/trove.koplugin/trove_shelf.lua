--[[ Trove's start page: the book you're reading, then what's on this Kobo.

    ┌────────┐ 2:02 AM                  10.5G ▮95% ☀31% wifi
    │ cover  │ Title of the book
    │        │ Author
    │        │                         Series / #47
    │        │ First line of the description…
    └────────┘ 36% ━━━━━━━━░░░░░░░░░░░░░░░░░░░ 00:04
    [▯] HOME   RECENT   SERIES   FAVORITES          (⌕)
    ╭──────╮ ╭──────╮ ╭──────╮ ╭──────╮
    │cover │ │cover │ │cover │ │cover │
    │Manhwa│ │Series│ │Title │ │Title │
    ╰──────╯ ╰──────╯ ╰──────╯ ╰──────╯
    ☰      «   ‹    Page 1 of 1    ›   »            ▦

Everything here comes from the Kobo itself (folders, KOReader's history and
Favorites, book notes and covers already saved), so it opens instantly and
works without Wi-Fi. The ▦ button opens Trove's dashboard pages.
]]
local Blitbuffer = require("ffi/blitbuffer")
local CenterContainer = require("ui/widget/container/centercontainer")
local Device = require("device")
local FrameContainer = require("ui/widget/container/framecontainer")
local Geom = require("ui/geometry")
local GestureRange = require("ui/gesturerange")
local HorizontalGroup = require("ui/widget/horizontalgroup")
local HorizontalSpan = require("ui/widget/horizontalspan")
local ImageWidget = require("ui/widget/imagewidget")
local InputContainer = require("ui/widget/container/inputcontainer")
local LeftContainer = require("ui/widget/container/leftcontainer")
local OverlapGroup = require("ui/widget/overlapgroup")
local RightContainer = require("ui/widget/container/rightcontainer")
local TextBoxWidget = require("ui/widget/textboxwidget")
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local lfs = require("libs/libkoreader-lfs")
local util = require("util")
local _ = require("gettext")
local T = require("ffi/util").template
local Screen = Device.screen

local Bento = require("trove_bento")
local ui = Bento.ui
local px, icon, text, tappable, face = ui.px, ui.icon, ui.text, ui.tappable, ui.face
local BLACK, WHITE = Blitbuffer.COLOR_BLACK, Blitbuffer.COLOR_WHITE
local GREY, LIGHT = Blitbuffer.COLOR_DARK_GRAY, Blitbuffer.COLOR_LIGHT_GRAY

local Rect = ui.Box:extend{ color = BLACK }
function Rect:paintTo(bb, x, y) bb:paintRect(x, y, self.width, self.height, self.color) end

--- A plain progress track: a thin outline with the read part filled.
local Track = ui.Box:extend{ percentage = 0 }
function Track:paintTo(bb, x, y)
    local b = math.max(1, px(1))
    bb:paintBorder(x, y, self.width, self.height, b, GREY)
    local fw = math.floor((self.width - 2 * b) * math.max(0, math.min(1, self.percentage)))
    if fw > 0 then bb:paintRect(x + b, y + b, fw, self.height - 2 * b, GREY) end
end

local function is_book(path)
    local ok, DocumentRegistry = pcall(require, "document/documentregistry")
    return ok and DocumentRegistry:hasProvider(path) and true or false
end

local function strip_html(s)
    s = tostring(s or ""):gsub("<[^>]*>", " "):gsub("&nbsp;", " "):gsub("&amp;", "&"):gsub("&quot;", '"')
        :gsub("&#39;", "'"):gsub("&lt;", "<"):gsub("&gt;", ">"):gsub("%s+", " ")
    return util.trim(s)
end

local function file_title(path)
    return ((path:match("([^/]+)$") or path):gsub("%.[%w]+$", ""))
end

--- What the Kobo knows about a book from its KOReader notes.
local function book_meta(path)
    local meta = { file = path, title = file_title(path) }
    local ok, DocSettings = pcall(require, "docsettings")
    if not ok or not DocSettings:hasSidecarFile(path) then return meta end
    local ds = DocSettings:open(path)
    local props = ds:readSetting("doc_props") or {}
    local custom = ds:readSetting("custom_props") or {}
    local function pick(k) local v = custom[k] or props[k] return (v and v ~= "") and v or nil end
    meta.title = pick("title") or meta.title
    meta.authors = pick("authors")
    if meta.authors then meta.authors = tostring(meta.authors):gsub("\n", ", ") end
    meta.series = pick("series")
    meta.series_index = pick("series_index")
    meta.description = pick("description")
    meta.percent = tonumber(ds:readSetting("percent_finished"))
    meta.pages = tonumber(ds:readSetting("doc_pages"))
    local summary = ds:readSetting("summary") or {}
    meta.status = summary.status
    local stats = ds:readSetting("stats") or {}
    meta.read_seconds = tonumber(stats.total_time_in_sec)
    meta.read_pages = tonumber(stats.pages)
    return meta
end

local Shelf = InputContainer:extend{
    trove = nil,
    tab = "home",
    page = 1,
    on_close = nil,
}

local TABS = {
    { key = "home", label = _("HOME") },
    { key = "recent", label = _("RECENT") },
    { key = "series", label = _("SERIES") },
    { key = "favorites", label = _("FAVORITES") },
}

function Shelf:init()
    self.dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.covers = {}
    self.folder_info = {}
    self.path_stack = {}
    if Device:isTouchDevice() then
        self.ges_events = {
            Swipe = { GestureRange:new{ ges = "swipe", range = self.dimen } },
        }
    end
    if Device:hasKeys() then
        self.key_events = { Close = { { "Back" } }, NextPage = { { "RPgFwd" } }, PrevPage = { { "RPgBack" } } }
    end
    self:build()
end

-- Data ---------------------------------------------------------------------------------

--- The book to show at the top: the one open, else the last one read.
function Shelf:currentBook()
    local ok, hist = pcall(require, "readhistory")
    if not ok then return nil end
    pcall(function() hist:reload() end)
    for _i, h in ipairs(hist.hist or {}) do
        if h.file and lfs.attributes(h.file, "mode") == "file" then return h.file end
    end
end

--- A cover already on the Kobo, never from the network: Trove's saved
--- covers, a custom cover, or the one CoverBrowser extracted.
function Shelf:coverFor(path)
    if self.covers[path] ~= nil then return self.covers[path] or nil end
    local found = false
    local trove = self.trove
    local dir = require("datastorage"):getDataDir() .. "/cache/trove-covers"
    local meta = (trove.settings:readSetting("comic_files") or {})[path]
    if meta and meta.series_id then
        local p = string.format("%s/series-%s.jpg", dir, meta.series_id)
        if lfs.attributes(p, "mode") == "file" then found = { file = p } end
    end
    if not found then
        for id, p in pairs(trove.settings:readSetting("downloads") or {}) do
            if p == path then
                local c = string.format("%s/items-%s.jpg", dir, id)
                if lfs.attributes(c, "mode") == "file" then found = { file = c } end
                break
            end
        end
    end
    if not found then
        local okd, DocSettings = pcall(require, "docsettings")
        local custom = okd and DocSettings.findCustomCoverFile and DocSettings:findCustomCoverFile(path)
        if custom then found = { file = custom } end
    end
    if not found then
        local okb, BookInfoManager = pcall(require, "bookinfomanager")
        if okb and BookInfoManager then
            local okg, info = pcall(BookInfoManager.getBookInfo, BookInfoManager, path, true)
            if okg and info and info.cover_bb then found = { image = info.cover_bb } end
        end
    end
    self.covers[path] = found or false
    return found or nil
end

--- Books and folders in a folder (no hidden ones, no .sdr), folders first.
local function list_dir(dir)
    local folders, books = {}, {}
    local ok, iter, state = pcall(lfs.dir, dir)
    if not ok then return folders, books end
    for name in iter, state do
        if name:sub(1, 1) ~= "." and not name:match("%.sdr$") then
            local p = dir .. "/" .. name
            local mode = lfs.attributes(p, "mode")
            if mode == "directory" then table.insert(folders, p)
            elseif mode == "file" and is_book(p) then table.insert(books, p) end
        end
    end
    local function by_name(a, b) return a:lower() < b:lower() end
    table.sort(folders, by_name)
    table.sort(books, by_name)
    return folders, books
end

--- The first book inside a folder (a few levels down), for its cover, or nil
--- when the folder holds no books at all.
function Shelf:firstBook(dir, depth)
    if self.folder_info[dir] ~= nil then return self.folder_info[dir] or nil end
    depth = depth or 0
    local folders, books = list_dir(dir)
    local found = books[1]
    if not found and depth < 3 then
        for _i, f in ipairs(folders) do
            found = self:firstBook(f, depth + 1)
            if found then break end
        end
    end
    self.folder_info[dir] = found or false
    return found
end

--- A folder's cover: the first book inside (a few levels down) that has one.
function Shelf:folderCover(dir, depth, budget)
    budget = budget or { n = 40 }
    depth = depth or 0
    local folders, books = list_dir(dir)
    for _i, b in ipairs(books) do
        budget.n = budget.n - 1
        if budget.n < 0 then return nil end
        local c = self:coverFor(b)
        if c then return c end
    end
    if depth < 2 then
        for _i, f in ipairs(folders) do
            local c = self:folderCover(f, depth + 1, budget)
            if c then return c end
            if budget.n < 0 then return nil end
        end
    end
end

--- The cards for the open tab: { kind = "folder"|"book", path, label }.
function Shelf:entries()
    local out = {}
    local function folders_of(list)
        for _i, f in ipairs(list) do
            if self:firstBook(f) then
                table.insert(out, { kind = "folder", path = f, label = f:match("([^/]+)$") })
            end
        end
    end
    local function book(p)
        local m = book_meta(p)
        table.insert(out, { kind = "book", path = p, label = m.title, percent = m.percent, status = m.status })
    end
    if self.tab == "home" then
        local dir = self.path_stack[#self.path_stack] or self.trove:storageDir()
        local folders, books = list_dir(dir)
        folders_of(folders)
        for _i, b in ipairs(books) do book(b) end
    elseif self.tab == "series" then
        if #self.path_stack > 0 then
            local folders, books = list_dir(self.path_stack[#self.path_stack])
            folders_of(folders)
            for _i, b in ipairs(books) do book(b) end
        else
            local root = self.trove:downloadDir()
            local all = {}
            for _i, sub in ipairs({ "Series", "Manhwa" }) do
                local folders = list_dir(root .. "/" .. sub)
                for _j, f in ipairs(folders) do table.insert(all, f) end
            end
            table.sort(all, function(a, b) return a:match("([^/]+)$"):lower() < b:match("([^/]+)$"):lower() end)
            folders_of(all)
        end
    elseif self.tab == "recent" then
        local ok, hist = pcall(require, "readhistory")
        if ok then
            pcall(function() hist:reload() end)
            for _i, h in ipairs(hist.hist or {}) do
                if h.file and lfs.attributes(h.file, "mode") == "file" then book(h.file) end
                if #out >= 60 then break end
            end
        end
    elseif self.tab == "favorites" then
        local ok, rc = pcall(require, "readcollection")
        if ok and rc then
            pcall(rc._read, rc)
            local coll = rc.coll and rc.coll[rc.default_collection_name or "favorites"] or {}
            local items = {}
            for _f, it in pairs(coll) do table.insert(items, it) end
            table.sort(items, function(a, b) return (a.order or 0) < (b.order or 0) end)
            for _i, it in ipairs(items) do
                if it.file and lfs.attributes(it.file, "mode") == "file" then book(it.file) end
            end
        end
    end
    return out
end

-- Drawing ------------------------------------------------------------------------------

function Shelf:statusLine(w)
    local twelve = G_reader_settings and G_reader_settings:isTrue("twelve_hour_clock")
    local clock = os.date(twelve and "%I:%M %p" or "%H:%M"):gsub("^0", "")
    local bits = {}
    local disk = util.diskUsage and util.diskUsage(self.trove:storageDir()) or nil
    if disk and disk.available then table.insert(bits, string.format("%.1fG", disk.available / 1073741824)) end
    local okp, powerd = pcall(Device.getPowerDevice, Device)
    if okp and powerd then
        local okc, cap = pcall(powerd.getCapacity, powerd)
        if okc and cap then table.insert(bits, "▮" .. cap .. "%") end
        if Device:hasFrontlight() then
            local okf, fl = pcall(powerd.frontlightIntensity, powerd)
            if okf and fl then table.insert(bits, "☀" .. fl .. "%") end
        end
    end
    local left = text(clock, 13, { color = GREY })
    local right = text(table.concat(bits, "  "), 13, { color = GREY })
    local wifi
    local okn, NetworkMgr = pcall(require, "ui/network/manager")
    if okn and NetworkMgr:isWifiOn() then wifi = icon("wifi", px(18)) end
    local rw = right:getSize().w + (wifi and (px(24)) or 0)
    return OverlapGroup:new{ dimen = Geom:new{ w = w, h = math.max(left:getSize().h, px(20)) },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = left:getSize().h }, left },
        RightContainer:new{ dimen = Geom:new{ w = w, h = left:getSize().h },
            HorizontalGroup:new{ align = "center", right, wifi and HorizontalSpan:new{ width = px(6) } or nil, wifi } },
    }, rw
end

local function cover_widget(found, w, h, title)
    local b = math.max(1, px(1))
    local inner
    if found and found.file then
        local ok, img = pcall(ImageWidget.new, ImageWidget, { file = found.file, width = w - 2 * b, height = h - 2 * b, scale_factor = 0 })
        if ok then inner = img end
    elseif found and found.image then
        local ok, img = pcall(ImageWidget.new, ImageWidget, { image = found.image, image_disposable = false,
            width = w - 2 * b, height = h - 2 * b, scale_factor = 0 })
        if ok then inner = img end
    end
    inner = inner or TextBoxWidget:new{ text = title or "", face = face("cfont", 13), width = w - px(12),
        alignment = "center", bgcolor = LIGHT }
    return FrameContainer:new{ padding = 0, bordersize = b, color = GREY, background = LIGHT, width = w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b, h = h - 2 * b }, inner } }
end

function Shelf:buildHeader(W, pad)
    local cur = self:currentBook()
    local cover_w = math.floor(W * 0.2)
    local cover_h = math.floor(cover_w * 1.42)
    local right_w = W - 2 * pad - cover_w - px(22)
    local status = self:statusLine(right_w)
    local col = VerticalGroup:new{ align = "left", status, VerticalSpan:new{ width = px(8) } }
    local cover
    if cur then
        local m = book_meta(cur)
        cover = cover_widget(self:coverFor(cur), cover_w, cover_h, m.title)
        table.insert(col, TextBoxWidget:new{ text = m.title, face = face("tfont", 24), bold = true, width = right_w,
            height = px(66), height_overflow_show_ellipsis = true, height_adjust = true })
        if m.authors then
            table.insert(col, text(m.authors, 16, { font = "NotoSerif-Italic.ttf", max_width = right_w }))
        end
        if m.series then
            local s = m.series .. (m.series_index and (" / #" .. tostring(m.series_index):gsub("%.0$", "")) or "")
            table.insert(col, VerticalSpan:new{ width = px(4) })
            table.insert(col, RightContainer:new{ dimen = Geom:new{ w = right_w, h = px(22) },
                text(s, 13, { bold = true, max_width = right_w }) })
        end
        local desc = strip_html(m.description)
        if desc ~= "" then
            table.insert(col, TextBoxWidget:new{ text = desc, face = face("cfont", 13), width = right_w,
                height = px(20), height_overflow_show_ellipsis = true, height_adjust = true })
        end
        local pct = m.percent or 0
        local tail = ""
        if pct >= 0.995 or m.status == "complete" then
            tail = _("Finished")
        elseif m.pages and m.pages > 0 then
            local done = math.floor(pct * m.pages + 0.5)
            local left = math.max(0, m.pages - done)
            if m.read_seconds and m.read_pages and m.read_pages > 0 and m.read_seconds > 0 then
                local secs = math.floor(m.read_seconds / m.read_pages * left)
                tail = string.format("%02d:%02d", math.floor(secs / 3600), math.floor(secs % 3600 / 60))
            else
                tail = T(_("%1 left"), left)
            end
        end
        local pct_txt = text(string.format("%d%%", math.floor(pct * 100 + 0.5)), 13, { bold = true })
        local tail_txt = text(tail, 13, { bold = true })
        local track_w = right_w - pct_txt:getSize().w - tail_txt:getSize().w - px(20)
        table.insert(col, VerticalSpan:new{ width = px(10) })
        table.insert(col, HorizontalGroup:new{ align = "center", pct_txt, HorizontalSpan:new{ width = px(10) },
            Track:new{ width = math.max(px(40), track_w), height = px(16), percentage = pct },
            HorizontalSpan:new{ width = px(10) }, tail_txt })
        cover = tappable(cover, function() self:openBook(cur) end)
        col = tappable(col, function() self:openBook(cur) end)
    else
        cover = cover_widget(nil, cover_w, cover_h, "")
        table.insert(col, text(_("Nothing opened yet"), 22, { font = "tfont", bold = true }))
        table.insert(col, text(_("Pick a book below to start."), 15, { color = GREY }))
    end
    return HorizontalGroup:new{ align = "top", HorizontalSpan:new{ width = pad }, cover, HorizontalSpan:new{ width = px(22) }, col }
end

function Shelf:buildTabs(W, pad)
    local h = px(46)
    local inner_w = W - 2 * pad
    local b = math.max(1, px(1))
    local book_w, search_w = px(64), px(64)
    local tab_w = math.floor((inner_w - book_w - search_w) / #TABS)
    local row = HorizontalGroup:new{ align = "center" }
    local function cell(w, content, on, on_tap)
        local c = FrameContainer:new{ width = w, height = h, padding = 0, margin = 0, bordersize = 0,
            background = on and BLACK or WHITE,
            CenterContainer:new{ dimen = Geom:new{ w = w, h = h }, content } }
        return tappable(c, on_tap)
    end
    local cur = self:currentBook()
    table.insert(row, cell(book_w, icon("book-white", px(24)), true, function() if cur then self:openBook(cur) end end))
    for i, t in ipairs(TABS) do
        local on = self.tab == t.key
        local w = (i == #TABS) and (inner_w - book_w - search_w - tab_w * (#TABS - 1)) or tab_w
        table.insert(row, cell(w, text(t.label, 16, { bold = true, color = on and WHITE or BLACK }), on, function()
            self.tab, self.page, self.path_stack = t.key, 1, {}
            self:rebuild()
        end))
        table.insert(row, Rect:new{ width = b, height = h, color = LIGHT })
    end
    table.remove(row)
    table.insert(row, Rect:new{ width = b, height = h, color = GREY })
    table.insert(row, cell(search_w - b, icon("search", px(26)), false, function() self.trove:showSearch() end))
    local framed = FrameContainer:new{ padding = 0, margin = 0, bordersize = b, color = GREY, radius = px(8), row }
    return HorizontalGroup:new{ HorizontalSpan:new{ width = pad }, framed }
end

function Shelf:card(e, w, cover_h)
    local label_h = px(40)
    local inner_w = w - 2 * px(6)
    local found = e.kind == "folder" and self:folderCover(e.path) or (e.kind == "book" and self:coverFor(e.path)) or nil
    local cover = cover_widget(found, inner_w, cover_h, e.label)
    local label = text(e.label or "", 15, { bold = true, max_width = inner_w - px(12) })
    local right
    if e.kind == "book" and e.status == "complete" then
        right = icon("check", px(18))
    elseif e.kind == "book" and e.percent and e.percent > 0 then
        right = text(string.format("%d%%", math.floor(e.percent * 100 + 0.5)), 12, { color = GREY })
    end
    local band = OverlapGroup:new{ dimen = Geom:new{ w = inner_w, h = label_h },
        LeftContainer:new{ dimen = Geom:new{ w = inner_w, h = label_h },
            HorizontalGroup:new{ HorizontalSpan:new{ width = px(8) }, label } },
        right and RightContainer:new{ dimen = Geom:new{ w = inner_w - px(6), h = label_h }, right } or nil,
    }
    local body = FrameContainer:new{ padding = px(5), margin = 0, bordersize = math.max(1, px(1.5)), color = GREY,
        radius = px(12), background = WHITE,
        VerticalGroup:new{ align = "left", cover, band } }
    return tappable(body, function()
        if e.kind == "folder" then
            table.insert(self.path_stack, e.path)
            self.page = 1
            self:rebuild()
        else
            self:openBook(e.path)
        end
    end, function()
        if e.kind == "book" then
            local ok, BookInfo = pcall(require, "apps/filemanager/filemanagerbookinfo")
            if ok and BookInfo then pcall(BookInfo.show, BookInfo, e.path) end
        end
    end)
end

function Shelf:buildFooter(W, pad, h)
    local function btn(name, size, on_tap, dim)
        local w = icon(name, size)
        return tappable(CenterContainer:new{ dimen = Geom:new{ w = px(56), h = h }, w }, (not dim) and on_tap or nil)
    end
    local function chev(label, on_tap, dim)
        return tappable(CenterContainer:new{ dimen = Geom:new{ w = px(56), h = h },
            text(label, 26, { color = dim and LIGHT or GREY }) }, (not dim) and on_tap or nil)
    end
    local first, last = self.page <= 1, self.page >= self.pages
    local mid = HorizontalGroup:new{ align = "center",
        chev("«", function() self.page = 1 self:rebuild() end, first),
        chev("‹", function() self.page = self.page - 1 self:rebuild() end, first),
        CenterContainer:new{ dimen = Geom:new{ w = px(170), h = h },
            text(T(_("Page %1 of %2"), self.page, self.pages), 15, { color = GREY }) },
        chev("›", function() self.page = self.page + 1 self:rebuild() end, last),
        chev("»", function() self.page = self.pages self:rebuild() end, last),
    }
    return OverlapGroup:new{ dimen = Geom:new{ w = W, h = h },
        LeftContainer:new{ dimen = Geom:new{ w = W, h = h }, HorizontalGroup:new{ HorizontalSpan:new{ width = pad },
            btn("menu", px(30), function() self.trove:showHomeMenu() end) } },
        CenterContainer:new{ dimen = Geom:new{ w = W, h = h }, mid },
        RightContainer:new{ dimen = Geom:new{ w = W, h = h }, HorizontalGroup:new{
            btn("grid", px(30), function() self.trove:showDashboard() end), HorizontalSpan:new{ width = pad } } },
    }
end

function Shelf:build()
    local W, H = self.dimen.w, self.dimen.h
    local pad = px(20)
    local header = self:buildHeader(W, pad)
    local tabs = self:buildTabs(W, pad)
    local footer_h = px(64)
    -- Where you are inside a folder, with a way back up.
    local crumb
    if #self.path_stack > 0 then
        local here = self.path_stack[#self.path_stack]
        crumb = tappable(HorizontalGroup:new{ align = "center", HorizontalSpan:new{ width = pad },
            icon("chevron-left", px(22)), HorizontalSpan:new{ width = px(6) },
            text(here:match("([^/]+)$") or here, 15, { bold = true, max_width = W - 2 * pad - px(40) }) },
            function() table.remove(self.path_stack) self.page = 1 self:rebuild() end)
    end
    local top = VerticalGroup:new{ align = "left", VerticalSpan:new{ width = px(16) }, header,
        VerticalSpan:new{ width = px(16) }, tabs, VerticalSpan:new{ width = px(14) } }
    if crumb then table.insert(top, crumb) table.insert(top, VerticalSpan:new{ width = px(10) }) end
    local grid_h = H - top:getSize().h - footer_h - px(8)
    local cols = W > H and 6 or 4
    local gap = px(16)
    local card_w = math.floor((W - 2 * pad - gap * (cols - 1)) / cols)
    local cover_h = math.floor((card_w - 2 * px(6)) * 1.32)
    local card_h = cover_h + px(40) + 2 * px(6) + px(4)
    local rows = math.max(1, math.floor((grid_h + gap) / (card_h + gap)))
    local per = rows * cols
    local entries = self:entries()
    self.pages = math.max(1, math.ceil(#entries / per))
    self.page = math.max(1, math.min(self.page, self.pages))
    local grid = VerticalGroup:new{ align = "left" }
    local i0 = (self.page - 1) * per
    for r = 1, rows do
        local row = HorizontalGroup:new{ align = "top", HorizontalSpan:new{ width = pad } }
        local any = false
        for c = 1, cols do
            local e = entries[i0 + (r - 1) * cols + c]
            if e then
                any = true
                if c > 1 then table.insert(row, HorizontalSpan:new{ width = gap }) end
                table.insert(row, self:card(e, card_w, cover_h))
            end
        end
        if not any then break end
        if r > 1 then table.insert(grid, VerticalSpan:new{ width = gap }) end
        table.insert(grid, row)
    end
    if #entries == 0 then
        local empty = {
            home = _("No books on this Kobo yet."),
            recent = _("Books you open show up here."),
            series = _("Series you download from Trove show up here."),
            favorites = _("Add books to KOReader's Favorites to see them here."),
        }
        table.insert(grid, HorizontalGroup:new{ HorizontalSpan:new{ width = pad },
            text(empty[self.tab] or "", 16, { color = GREY }) })
    end
    local body = VerticalGroup:new{ align = "left", top, grid,
        VerticalSpan:new{ width = math.max(0, grid_h - grid:getSize().h) },
        VerticalSpan:new{ width = px(8) },
        self:buildFooter(W, pad, footer_h) }
    self[1] = FrameContainer:new{ width = W, height = H, padding = 0, margin = 0, bordersize = 0, background = WHITE, body }
end

function Shelf:rebuild(full)
    self.covers = {}
    self.folder_info = {}
    self:build()
    UIManager:setDirty(self, full and "full" or "ui")
end

function Shelf:refresh() self:rebuild(true) end

function Shelf:openBook(path)
    self.trove:openFile(path)
end

function Shelf:onSwipe(_arg, ges)
    local dir = ges and ges.direction
    if dir == "west" and self.page < self.pages then self.page = self.page + 1 self:rebuild() return true end
    if dir == "east" and self.page > 1 then self.page = self.page - 1 self:rebuild() return true end
    return false
end

function Shelf:onNextPage() if self.page < self.pages then self.page = self.page + 1 self:rebuild() end return true end
function Shelf:onPrevPage() if self.page > 1 then self.page = self.page - 1 self:rebuild() end return true end

function Shelf:onClose()
    if #self.path_stack > 0 then
        table.remove(self.path_stack)
        self.page = 1
        self:rebuild()
        return true
    end
    UIManager:close(self, "full")
    if self.on_close then self.on_close() end
    return true
end

function Shelf:onCloseWidget()
    if self.on_close then self.on_close() self.on_close = nil end
end

function Shelf:paintTo(bb, x, y)
    InputContainer.paintTo(self, bb, x, y)
end

return Shelf
