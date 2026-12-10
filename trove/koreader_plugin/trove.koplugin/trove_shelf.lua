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
local InfoMessage = require("ui/widget/infomessage")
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
    local dir = trove:coverDir()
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
        table.insert(out, { kind = "book", path = p, label = m.title, percent = m.percent, status = m.status,
            authors = m.authors })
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

-- Look ---------------------------------------------------------------------------------

--- Colours: real colour on a colour screen (the Clara Colour), matching
--- greys on a black-and-white one.
local function rgb(r, g, b)
    if Screen.isColorEnabled and Screen:isColorEnabled() and Blitbuffer.ColorRGB32 then
        return Blitbuffer.ColorRGB32(r, g, b, 0xFF)
    end
    return Blitbuffer.Color8(math.floor(0.299 * r + 0.587 * g + 0.114 * b + 0.5))
end

--- Accent colours to pick from (Settings → Home → Bookshelf colour). Strong
--- tones, because a colour e-ink screen washes pale ones out.
local ACCENTS = {
    { key = "teal", label = _("Teal"), accent = { 0x14, 0x6C, 0x74 }, tint = { 0xE4, 0xF0, 0xF0 } },
    { key = "plum", label = _("Plum"), accent = { 0x74, 0x2E, 0x6A }, tint = { 0xF2, 0xE6, 0xF0 } },
    { key = "rust", label = _("Rust"), accent = { 0xB4, 0x45, 0x1E }, tint = { 0xF8, 0xE9, 0xE1 } },
    { key = "ink", label = _("Ink"), accent = { 0x22, 0x22, 0x22 }, tint = { 0xEE, 0xEE, 0xEE } },
}
Shelf.ACCENTS = ACCENTS

--- The accent colour for a setting value ("teal", "plum"…), for other screens.
function Shelf.accentColor(key)
    local a = ACCENTS[1]
    for _i, x in ipairs(ACCENTS) do if x.key == key then a = x end end
    return rgb(a.accent[1], a.accent[2], a.accent[3])
end

--- Made-up covers for books without one: a deep colour picked from the title.
local COVER_TONES = {
    { 0x1F, 0x4E, 0x5F }, { 0x7A, 0x2E, 0x3B }, { 0x3D, 0x5A, 0x2E }, { 0x5B, 0x3A, 0x7A },
    { 0x8A, 0x55, 0x1E }, { 0x2B, 0x3A, 0x67 }, { 0x6B, 0x2D, 0x5C }, { 0x2E, 0x5E, 0x4E },
}

local function tone_for(s)
    local h = 0
    for i = 1, #(s or "") do h = (h * 31 + s:byte(i)) % 1000003 end
    local t = COVER_TONES[h % #COVER_TONES + 1]
    return rgb(t[1], t[2], t[3])
end

function Shelf:palette()
    local key = self.trove.settings:readSetting("shelf_accent") or "teal"
    local a = ACCENTS[1]
    for _i, x in ipairs(ACCENTS) do if x.key == key then a = x end end
    return {
        accent = rgb(a.accent[1], a.accent[2], a.accent[3]),
        tint = rgb(a.tint[1], a.tint[2], a.tint[3]),
        soft = rgb(0x76, 0x76, 0x76),     -- secondary text
        line = rgb(0xCF, 0xCF, 0xCF),     -- hairlines
        shade = rgb(0xB8, 0xB8, 0xB8),    -- cover shadows
    }
end

local SERIF_B, SERIF_I, SANS_B = "NotoSerif-Bold.ttf", "NotoSerif-Italic.ttf", "NotoSans-Bold.ttf"

local function is_rgb(c) return type(c) == "cdata" and Blitbuffer.isColor8 and not Blitbuffer.isColor8(c) end

local function rounded(bb, x, y, w, h, c, r)
    if is_rgb(c) then
        if r > 0 then bb:paintRoundedRectRGB32(x, y, w, h, c, r) else bb:paintRectRGB32(x, y, w, h, c) end
    elseif r > 0 then bb:paintRoundedRect(x, y, w, h, c, r)
    else bb:paintRect(x, y, w, h, c) end
end

--- Text in a colour. KOReader's TextWidget only blits grey levels, so a
--- coloured one is drawn as a white-on-black mask and tinted with the colour.
local TextWidget = require("ui/widget/textwidget")
local ColorText = TextWidget:extend{}
function ColorText:paintTo(bb, x, y)
    if not is_rgb(self.fgcolor) or not bb.colorblitFromRGB32 then return TextWidget.paintTo(self, bb, x, y) end
    local sz = self:getSize()
    local mask = Blitbuffer.new(sz.w, sz.h, Blitbuffer.TYPE_BB8)
    mask:fill(BLACK)
    local color = self.fgcolor
    self.fgcolor = WHITE
    TextWidget.paintTo(self, mask, 0, 0)
    self.fgcolor = color
    bb:colorblitFromRGB32(mask, x, y, 0, 0, sz.w, sz.h, color)
    mask:free()
end

local plain_text = text
text = function(t, size, opts)
    local w = plain_text(t, size, opts)
    if opts and is_rgb(opts.color) then
        w = ColorText:new{ text = w.text, face = w.face, bold = w.bold, fgcolor = opts.color, max_width = w.max_width }
    end
    return w
end

--- A filled rounded rectangle.
local Fill = ui.Box:extend{ color = BLACK, radius = 0 }
function Fill:paintTo(bb, x, y)
    rounded(bb, x, y, self.width, self.height, self.color, self.radius)
end

--- A rounded progress bar: a light track with the read part in the accent.
local Track = ui.Box:extend{ percentage = 0, fg = BLACK, bg = LIGHT }
function Track:paintTo(bb, x, y)
    local r = math.floor(self.height / 2)
    rounded(bb, x, y, self.width, self.height, self.bg, r)
    local fw = math.floor(self.width * math.max(0, math.min(1, self.percentage)))
    if fw > 0 then rounded(bb, x, y, math.max(fw, self.height), self.height, self.fg, r) end
end

--- Something drawn with a soft shadow down and to the right.
local function shadowed(widget, color, off)
    local sz = widget:getSize()
    local shadow = Fill:new{ width = sz.w, height = sz.h, color = color, radius = px(3) }
    shadow.overlap_offset = { off, off }
    return OverlapGroup:new{ dimen = Geom:new{ w = sz.w + off, h = sz.h + off }, shadow, widget }
end

function Shelf:statusLine(w)
    local pal = self.pal
    local twelve = G_reader_settings and G_reader_settings:isTrue("twelve_hour_clock")
    local clock = os.date(twelve and "%I:%M %p" or "%H:%M"):gsub("^0", "")
    local bits = {}
    local okl, line = pcall(self.trove.storageLine, self.trove)
    if okl and line then
        table.insert(bits, line)
    else
        local disk = util.diskUsage and util.diskUsage(self.trove:storageDir()) or nil
        if disk and disk.available then table.insert(bits, string.format("%.1f GB free", disk.available / 1073741824)) end
    end
    local okp, powerd = pcall(Device.getPowerDevice, Device)
    if okp and powerd then
        local okc, cap = pcall(powerd.getCapacity, powerd)
        if okc and cap then table.insert(bits, cap .. "%") end
    end
    local left = HorizontalGroup:new{ align = "center", text(clock, 15, { font = SANS_B }) }
    local oks, sync = pcall(self.trove.syncState, self.trove)
    if oks and sync then
        -- Synced / 3 waiting / Offline, next to the clock: tap to sync now.
        table.insert(left, HorizontalSpan:new{ width = px(16) })
        table.insert(left, tappable(HorizontalGroup:new{ align = "center", icon(sync.icon or "sync", px(16)),
            HorizontalSpan:new{ width = px(4) }, text(sync.label or "", 13, { color = pal.soft }) }, sync.on_tap))
    end
    local right = tappable(text(table.concat(bits, "  ·  "), 13, { color = pal.soft }), function() self.trove:showStorage() end)
    local wifi
    local okn, NetworkMgr = pcall(require, "ui/network/manager")
    if okn and NetworkMgr:isWifiOn() then wifi = icon("wifi", px(18)) end
    local h = math.max(left:getSize().h, px(22))
    return OverlapGroup:new{ dimen = Geom:new{ w = w, h = h },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = h }, left },
        RightContainer:new{ dimen = Geom:new{ w = w, h = h },
            HorizontalGroup:new{ align = "center", right, wifi and HorizontalSpan:new{ width = px(8) } or nil, wifi } },
    }
end

--- A book's cover, or a made-up one (title in serif on a deep colour).
function Shelf:coverWidget(found, w, h, title)
    local b = math.max(1, px(1))
    local inner
    if found and found.file then
        local ok, img = pcall(require("trove_covercache").image, found.file, w - 2 * b, h - 2 * b)
        if ok then inner = img end
    elseif found and found.image then
        local ok, img = pcall(ImageWidget.new, ImageWidget, { image = found.image, image_disposable = false,
            width = w - 2 * b, height = h - 2 * b, scale_factor = 0 })
        if ok then inner = img end
    end
    if inner then
        return FrameContainer:new{ padding = 0, bordersize = b, color = self.pal.line, background = WHITE,
            width = w, height = h, CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b, h = h - 2 * b }, inner } }
    end
    local bg = tone_for(title or "")
    local size = math.max(11, math.min(22, math.floor(w / px(9))))
    local words = TextBoxWidget:new{ text = title or "", face = face(SERIF_B, size), width = w - px(20),
        alignment = "center", fgcolor = WHITE, bgcolor = bg,
        height = math.floor(h * 0.6), height_overflow_show_ellipsis = true, height_adjust = true }
    local rule = Fill:new{ width = math.floor(w * 0.3), height = math.max(1, px(2)), color = WHITE }
    return FrameContainer:new{ padding = 0, bordersize = 0, background = bg, width = w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = w, h = h },
            VerticalGroup:new{ align = "center", rule, VerticalSpan:new{ width = px(10) }, words,
                VerticalSpan:new{ width = px(10) }, rule } } }
end

function Shelf:buildHeader(W, pad)
    local pal = self.pal
    local cur = self:currentBook()
    local panel_pad = px(18)
    local inner_w = W - 2 * pad - 2 * panel_pad
    local cover_w = math.floor(W * 0.2)
    local cover_h = math.floor(cover_w * 1.45)
    local gap = px(22)
    local right_w = inner_w - cover_w - px(6) - gap
    local col = VerticalGroup:new{ align = "left" }
    local cover
    if cur then
        local m = book_meta(cur)
        cover = shadowed(self:coverWidget(self:coverFor(cur), cover_w, cover_h, m.title), pal.shade, px(6))
        local pct = m.percent or 0
        local finished = pct >= 0.995 or m.status == "complete"
        table.insert(col, text(finished and _("LAST READ") or _("NOW READING"), 12, { font = SANS_B, color = pal.accent }))
        table.insert(col, VerticalSpan:new{ width = px(6) })
        table.insert(col, TextBoxWidget:new{ text = m.title, face = face(SERIF_B, 25), width = right_w, bgcolor = pal.tint,
            height = px(70), height_overflow_show_ellipsis = true, height_adjust = true })
        if m.authors then
            table.insert(col, VerticalSpan:new{ width = px(2) })
            table.insert(col, text(m.authors, 16, { font = SERIF_I, color = pal.soft, max_width = right_w }))
        end
        if m.series then
            local s = m.series .. (m.series_index and ("  ·  #" .. tostring(m.series_index):gsub("%.0$", "")) or "")
            table.insert(col, VerticalSpan:new{ width = px(10) })
            table.insert(col, FrameContainer:new{ bordersize = 0, background = WHITE, radius = px(12),
                padding = px(3), padding_left = px(12), padding_right = px(12),
                text(s, 13, { font = SANS_B, color = pal.accent, max_width = right_w - px(30) }) })
        end
        local tail
        if finished then
            tail = _("Finished")
        elseif m.pages and m.pages > 0 then
            local left = math.max(0, m.pages - math.floor(pct * m.pages + 0.5))
            if m.read_seconds and m.read_pages and m.read_pages > 0 and m.read_seconds > 0 then
                local mins = math.floor(m.read_seconds / m.read_pages * left / 60)
                tail = mins >= 60 and T(_("%1 h %2 min left"), math.floor(mins / 60), mins % 60) or T(_("%1 min left"), mins)
            else
                tail = T(_("%1 pages left"), left)
            end
        end
        -- Progress sits at the bottom of the panel, lined up with the cover's foot.
        local prog = VerticalGroup:new{ align = "left",
            Track:new{ width = right_w, height = px(10), percentage = finished and 1 or pct, fg = pal.accent, bg = WHITE },
            VerticalSpan:new{ width = px(8) } }
        local pct_txt = text(string.format("%d%%", math.floor((finished and 1 or pct) * 100 + 0.5)), 15, { font = SANS_B })
        local tail_txt = tail and text(tail, 14, { color = pal.soft }) or nil
        table.insert(prog, OverlapGroup:new{ dimen = Geom:new{ w = right_w, h = pct_txt:getSize().h },
            LeftContainer:new{ dimen = Geom:new{ w = right_w, h = pct_txt:getSize().h }, pct_txt },
            tail_txt and RightContainer:new{ dimen = Geom:new{ w = right_w, h = pct_txt:getSize().h }, tail_txt } or nil })
        local fill = math.max(px(8), cover_h - col:getSize().h - prog:getSize().h)
        table.insert(col, VerticalSpan:new{ width = fill })
        table.insert(col, prog)
        col:resetLayout()
        cover = tappable(cover, function() self:openBook(cur) end)
        col = tappable(col, function() self:openBook(cur) end)
    else
        cover = self:coverWidget(nil, cover_w, cover_h, "Trove")
        table.insert(col, text(_("WELCOME"), 12, { font = SANS_B, color = pal.accent }))
        table.insert(col, VerticalSpan:new{ width = px(6) })
        table.insert(col, text(_("Nothing opened yet"), 24, { font = SERIF_B }))
        table.insert(col, text(_("Pick a book below to start."), 15, { color = pal.soft }))
    end
    local row = HorizontalGroup:new{ align = "top", cover, HorizontalSpan:new{ width = gap }, col }
    local panel = FrameContainer:new{ bordersize = 0, background = pal.tint, radius = px(20),
        padding = panel_pad, width = W - 2 * pad, row }
    return VerticalGroup:new{ align = "left",
        HorizontalGroup:new{ HorizontalSpan:new{ width = pad + px(4) }, self:statusLine(W - 2 * pad - px(8)) },
        VerticalSpan:new{ width = px(12) },
        HorizontalGroup:new{ HorizontalSpan:new{ width = pad }, panel } }
end

function Shelf:buildTabs(W, pad)
    local pal = self.pal
    local h = px(50)
    local b = math.max(1, px(1.5))
    local search_w = h
    local inner_w = W - 2 * pad - search_w - px(12)
    local seg_w = math.floor((inner_w - 2 * b - 2 * px(4)) / #TABS)
    local LABELS = { home = _("Home"), recent = _("Recent"), series = _("Series"), favorites = _("Favorites") }
    local row = HorizontalGroup:new{ align = "center" }
    for _i, t in ipairs(TABS) do
        local on = self.tab == t.key
        local label = text(LABELS[t.key] or t.label, 16, { font = SANS_B, color = on and WHITE or BLACK })
        local seg = FrameContainer:new{ width = seg_w, height = h - 2 * b - 2 * px(4), padding = 0, margin = 0,
            bordersize = 0, radius = on and math.floor((h - 2 * b - 2 * px(4)) / 2) or 0,
            background = on and pal.accent or nil,
            CenterContainer:new{ dimen = Geom:new{ w = seg_w, h = h - 2 * b - 2 * px(4) }, label } }
        table.insert(row, tappable(seg, function()
            self.tab, self.page, self.path_stack = t.key, 1, {}
            self:rebuild()
        end))
    end
    local pill = FrameContainer:new{ padding = px(4), margin = 0, bordersize = b, color = pal.line,
        radius = math.floor(h / 2), background = WHITE, row }
    local search = tappable(FrameContainer:new{ padding = 0, margin = 0, bordersize = b, color = pal.line,
        radius = math.floor(h / 2), width = search_w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = search_w - 2 * b, h = h - 2 * b }, icon("search", px(24)) } },
        function() self.trove:showSearch() end)
    return HorizontalGroup:new{ align = "center", HorizontalSpan:new{ width = pad }, pill,
        HorizontalSpan:new{ width = px(12) }, search }
end

--- What's in a folder, in words: "12 books", "4 series".
local function folder_count(path)
    local folders, books = list_dir(path)
    if #folders > 0 and #books == 0 then
        return #folders == 1 and _("1 folder") or T(_("%1 folders"), #folders)
    end
    local n = #books + #folders
    return n == 1 and _("1 book") or T(_("%1 books"), n)
end

function Shelf:card(e, w, cover_h)
    local pal = self.pal
    local off = px(5)
    local cw = w - off
    local found = e.kind == "folder" and self:folderCover(e.path) or (e.kind == "book" and self:coverFor(e.path)) or nil
    local cover = self:coverWidget(found, cw, cover_h, e.label)
    local art
    if e.kind == "folder" then
        -- A little stack: two sheets peeking out behind the cover.
        local back2 = Fill:new{ width = cw, height = cover_h, color = pal.line, radius = px(3) }
        back2.overlap_offset = { off, 0 }
        local back1 = FrameContainer:new{ padding = 0, bordersize = math.max(1, px(1)), color = pal.shade,
            background = WHITE, width = cw, height = cover_h, VerticalSpan:new{ width = 0 } }
        back1.overlap_offset = { math.floor(off / 2), math.floor(off / 2) }
        cover.overlap_offset = { 0, off }
        art = OverlapGroup:new{ dimen = Geom:new{ w = w, h = cover_h + off }, back2, back1, cover }
    else
        local shot = shadowed(cover, pal.shade, math.floor(off * 0.8))
        art = VerticalGroup:new{ align = "left", VerticalSpan:new{ width = off - math.floor(off * 0.8) }, shot }
        if e.percent and e.percent > 0 and e.status ~= "complete" and e.percent < 0.995 then
            table.insert(art, VerticalSpan:new{ width = px(6) })
            table.insert(art, Track:new{ width = cw, height = px(6), percentage = e.percent, fg = pal.accent, bg = pal.line })
        end
    end
    local sub, sub_color
    if e.kind == "folder" then
        sub = folder_count(e.path)
    elseif e.status == "complete" or (e.percent or 0) >= 0.995 then
        sub, sub_color = _("Finished"), pal.accent
    elseif e.percent and e.percent > 0 then
        sub, sub_color = string.format("%d%%", math.floor(e.percent * 100 + 0.5)), pal.accent
        if e.authors then sub = sub .. "  ·  " .. e.authors end
    else
        sub = e.authors or ""
    end
    local body = VerticalGroup:new{ align = "left", art, VerticalSpan:new{ width = px(10) },
        text(e.label or "", 15, { font = SERIF_B, max_width = w }),
        VerticalSpan:new{ width = px(2) },
        text(sub ~= "" and sub or " ", 12, { color = sub_color or pal.soft, max_width = w }) }
    return tappable(body, function()
        if e.kind == "folder" then
            table.insert(self.path_stack, e.path)
            self.page = 1
            self:rebuild()
        else
            self:openBook(e.path)
        end
    end, function() self:holdMenu(e) end)
end

--- Long-press on a card: open, details, or remove it from the Kobo (a folder
--- removes everything in it, e.g. a whole manhwa series).
function Shelf:holdMenu(e)
    local ButtonDialog = require("ui/widget/buttondialog")
    local dialog
    local name = e.label or file_title(e.path)
    local function refresh()
        if e.kind == "folder" and self.path_stack[#self.path_stack] == e.path then table.remove(self.path_stack) end
        self.folder_info = {}
        self:rebuild(true)
    end
    local buttons = {}
    if e.kind == "folder" then
        table.insert(buttons, { { text = _("Open"), callback = function()
            UIManager:close(dialog)
            table.insert(self.path_stack, e.path)
            self.page = 1
            self:rebuild()
        end } })
        table.insert(buttons, { { text = T(_("Remove \"%1\" from this Kobo"), name), callback = function()
            UIManager:close(dialog)
            self.trove:confirmRemove(self.trove:filesIn(e.path), name, refresh)
        end } })
    else
        table.insert(buttons, { { text = _("Read"), callback = function()
            UIManager:close(dialog)
            self:openBook(e.path)
        end } })
        table.insert(buttons, { { text = _("Book details"), callback = function()
            UIManager:close(dialog)
            local ok, BookInfo = pcall(require, "apps/filemanager/filemanagerbookinfo")
            if ok and BookInfo then pcall(BookInfo.show, BookInfo, e.path) end
        end } })
        table.insert(buttons, { { text = _("Mark read"), callback = function()
            UIManager:close(dialog)
            -- On the Kobo (KOReader's own "finished") and in Trove.
            local ok, DocSettings = pcall(require, "docsettings")
            if ok then
                pcall(function()
                    local ds = DocSettings:open(e.path)
                    local summary = ds:readSetting("summary") or {}
                    summary.status = "complete"
                    ds:saveSetting("summary", summary)
                    ds:flush()
                end)
            end
            pcall(self.trove.reportFinished, self.trove, e.path, true)
            pcall(self.trove.flushReportsSoon, self.trove)
            UIManager:show(InfoMessage:new{ text = T(_("Marked “%1” read."), name), timeout = 2 })
            refresh()
        end } })
        table.insert(buttons, { { text = _("Remove from this Kobo"), callback = function()
            UIManager:close(dialog)
            self.trove:confirmRemove({ e.path }, name, refresh)
        end } })
    end
    dialog = ButtonDialog:new{ title = name, buttons = buttons }
    UIManager:show(dialog)
end

function Shelf:buildFooter(W, pad, h)
    local pal = self.pal
    local b = math.max(1, px(1.5))
    local d = px(52)
    local function round_btn(name, on_tap)
        return tappable(FrameContainer:new{ padding = 0, margin = 0, bordersize = b, color = pal.line,
            radius = math.floor(d / 2), width = d, height = d,
            CenterContainer:new{ dimen = Geom:new{ w = d - 2 * b, h = d - 2 * b }, icon(name, px(24)) } }, on_tap)
    end
    local function chev(name, on_tap, dim)
        local w = CenterContainer:new{ dimen = Geom:new{ w = px(64), h = h }, icon(name, px(26)) }
        if dim then return CenterContainer:new{ dimen = Geom:new{ w = px(64), h = h }, VerticalSpan:new{ width = 0 } } end
        return tappable(w, on_tap)
    end
    -- The pages of this Kobo's books, then Trove's dashboard (recently
    -- added, stats, everything from the server) as the last page.
    local first = self.page <= 1
    local mid = HorizontalGroup:new{ align = "center",
        chev("chevron-left", function() self:onPrevPage() end, first),
        CenterContainer:new{ dimen = Geom:new{ w = px(120), h = h },
            HorizontalGroup:new{ align = "center",
                text(tostring(self.page), 16, { font = SANS_B }),
                text("  /  " .. tostring(self.pages + 1), 16, { color = pal.soft }) } },
        chev("chevron", function() self:onNextPage() end, false),
    }
    return OverlapGroup:new{ dimen = Geom:new{ w = W, h = h },
        LeftContainer:new{ dimen = Geom:new{ w = W, h = h }, HorizontalGroup:new{ HorizontalSpan:new{ width = pad },
            round_btn("menu", function() self.trove:showHomeMenu() end) } },
        CenterContainer:new{ dimen = Geom:new{ w = W, h = h }, mid },
        RightContainer:new{ dimen = Geom:new{ w = W, h = h }, HorizontalGroup:new{
            round_btn("grid", function() self.trove:showDashboard() end), HorizontalSpan:new{ width = pad } } },
    }
end

function Shelf:build()
    self.pal = self:palette()
    local pal = self.pal
    local W, H = self.dimen.w, self.dimen.h
    local pad = px(22)
    local header = self:buildHeader(W, pad)
    local tabs = self:buildTabs(W, pad)
    local footer_h = px(68)
    local entries = self:entries()
    -- A heading for the grid: where you are (with a way back up) and how much is here.
    local heading
    local TITLES = { home = _("On this Kobo"), recent = _("Recently opened"), series = _("Series"), favorites = _("Favorites") }
    local count = #entries == 1 and _("1 item") or T(_("%1 items"), #entries)
    if #self.path_stack > 0 then
        local here = self.path_stack[#self.path_stack]
        heading = tappable(HorizontalGroup:new{ align = "center",
            icon("chevron-left", px(24)), HorizontalSpan:new{ width = px(8) },
            text(here:match("([^/]+)$") or here, 20, { font = SERIF_B, max_width = W - 2 * pad - px(200) }),
            HorizontalSpan:new{ width = px(12) }, text(count, 13, { color = pal.soft }) },
            function() table.remove(self.path_stack) self.page = 1 self:rebuild() end)
    else
        heading = HorizontalGroup:new{ align = "center",
            text(TITLES[self.tab] or "", 20, { font = SERIF_B }),
            HorizontalSpan:new{ width = px(12) }, text(count, 13, { color = pal.soft }) }
    end
    local top = VerticalGroup:new{ align = "left", VerticalSpan:new{ width = px(14) }, header,
        VerticalSpan:new{ width = px(18) }, tabs, VerticalSpan:new{ width = px(20) },
        HorizontalGroup:new{ align = "center", HorizontalSpan:new{ width = pad + px(4) }, heading },
        VerticalSpan:new{ width = px(14) } }
    local grid_h = H - top:getSize().h - footer_h - px(8)
    local cols = W > H and 6 or 4
    local gap = px(22)
    local card_w = math.floor((W - 2 * pad - gap * (cols - 1)) / cols)
    local cover_h = math.floor((card_w - px(5)) * 1.45)
    local probe = self:card({ kind = "book", label = "Ag", path = "" }, card_w, cover_h)
    local card_h = probe:getSize().h + px(8)
    local row_gap = px(18)
    local rows = math.max(1, math.floor((grid_h + row_gap) / (card_h + row_gap)))
    local per = rows * cols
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
        if r > 1 then table.insert(grid, VerticalSpan:new{ width = row_gap }) end
        table.insert(grid, row)
    end
    if #entries == 0 then
        local empty = {
            home = _("No books on this Kobo yet."),
            recent = _("Books you open show up here."),
            series = _("Series you download from Trove show up here."),
            favorites = _("Add books to KOReader's Favorites to see them here."),
        }
        table.insert(grid, HorizontalGroup:new{ HorizontalSpan:new{ width = pad + px(4) },
            text(empty[self.tab] or "", 16, { color = pal.soft }) })
    end
    local body = VerticalGroup:new{ align = "left", top, grid,
        VerticalSpan:new{ width = math.max(0, grid_h - grid:getSize().h) },
        VerticalSpan:new{ width = px(8) },
        self:buildFooter(W, pad, footer_h) }
    -- Let go of the old screen's images now (their memory is outside Lua's view).
    if self[1] and self[1].free then self[1]:free() end
    require("trove_memory").afterRebuild()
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
    if dir == "west" then return self:onNextPage() end
    if dir == "east" and self.page > 1 then self.page = self.page - 1 self:rebuild() return true end
    return false
end

function Shelf:onNextPage()
    if self.page < self.pages then
        self.page = self.page + 1
        self:rebuild()
    else
        -- Past the last page: the dashboard.
        self.trove:showDashboard()
    end
    return true
end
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
