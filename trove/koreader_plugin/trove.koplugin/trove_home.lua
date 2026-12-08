--[[ Trove Home: a full-screen dashboard for KOReader, styled after Trove's web Home.

    ┌ 9:41 · Wed 3 Dec           Wi-Fi · 82% ┐   status bar
    │ ◆ Good evening                   1 / 2 │   greeting + page
    │ ┌──────┐ NOW READING                   │
    │ │cover │ Title, Author                 │   "now reading" card (Bookshelf-style)
    │ │      │ ███████░░░ 64%   [Continue]   │
    │ └──────┘                               │
    │ [ 12 day streak ][ 4/24 ][ 3h 20m ]    │   stat cards (web Home cards)
    │ [Wi-Fi] [Light] [New chapters] [Sync]  │   quick actions (SimpleUI-style)
    │ Continue reading ›                     │
    │ [cover] [cover] [cover] [cover]        │   cover rows
    ├────────────────────────────────────────┤
    │ Home Library Search Highlights History Trove │
    └────────────────────────────────────────┘

Sections page with a swipe up/down (no scrolling on e-ink). Tapping a section
title lists everything in it. Tapping a cover opens the book, downloading it
from Trove first if it isn't on the device yet.
]]
local Blitbuffer = require("ffi/blitbuffer")
local Button = require("ui/widget/button")
local CenterContainer = require("ui/widget/container/centercontainer")
local Device = require("device")
local Font = require("ui/font")
local FrameContainer = require("ui/widget/container/framecontainer")
local Geom = require("ui/geometry")
local GestureRange = require("ui/gesturerange")
local HorizontalGroup = require("ui/widget/horizontalgroup")
local HorizontalSpan = require("ui/widget/horizontalspan")
local IconWidget = require("ui/widget/iconwidget")
local ImageWidget = require("ui/widget/imagewidget")
local InputContainer = require("ui/widget/container/inputcontainer")
local LeftContainer = require("ui/widget/container/leftcontainer")
local LineWidget = require("ui/widget/linewidget")
local OverlapGroup = require("ui/widget/overlapgroup")
local Widget = require("ui/widget/widget")
local RightContainer = require("ui/widget/container/rightcontainer")
local Size = require("ui/size")
local TextBoxWidget = require("ui/widget/textboxwidget")
local TextWidget = require("ui/widget/textwidget")
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")
local Screen = Device.screen
local Bento = require("trove_bento")

--- Trove red on colour screens (Kobo Libra/Clara Colour), black elsewhere.
local function accent()
    if Screen.isColorEnabled and Screen:isColorEnabled() and Blitbuffer.ColorRGB32 then
        local ok, c = pcall(Blitbuffer.ColorRGB32, 0xE8, 0x36, 0x4A, 0xFF)
        if ok and c then return c end
    end
    return Blitbuffer.COLOR_BLACK
end

--- A thin rounded progress bar. KOReader's ProgressWidget paints its fill as
--- grey even on colour screens, so this one paints colour fills itself.
local Bar = Widget:extend{ width = 100, height = 6, percentage = 0 }

function Bar:getSize() return Geom:new{ w = self.width, h = self.height } end

function Bar:paintTo(bb, x, y)
    self.dimen = Geom:new{ x = x, y = y, w = self.width, h = self.height }
    local r = math.floor(self.height / 2)
    bb:paintRoundedRect(x, y, self.width, self.height, Blitbuffer.COLOR_LIGHT_GRAY, r)
    local fw = math.floor(self.width * math.max(0, math.min(1, self.percentage)))
    if fw <= 0 then return end
    local c = accent()
    if Blitbuffer.isColor8(c) then
        bb:paintRoundedRect(x, y, math.max(fw, self.height), self.height, c, r)
    else
        bb:paintRoundedRectRGB32(x, y, math.max(fw, self.height), self.height, c, r)
    end
end

--- A small filled label (Trove red on colour screens, black elsewhere).
local function chip(text, size)
    return FrameContainer:new{
        background = accent(), bordersize = 0, radius = Bento.ui.round(Screen:scaleBySize(6)),
        padding = Screen:scaleBySize(2), padding_left = Screen:scaleBySize(8), padding_right = Screen:scaleBySize(8),
        TextWidget:new{ text = text, face = Font:getFace("smallinfofont", size or 13), bold = true, fgcolor = Blitbuffer.COLOR_WHITE },
    }
end

local function greeting()
    local h = tonumber(os.date("%H"))
    if h < 5 then return _("Good night") end
    if h < 12 then return _("Good morning") end
    if h < 18 then return _("Good afternoon") end
    return _("Good evening")
end

local function status_text()
    local parts = {}
    local ok_net, NetworkMgr = pcall(require, "ui/network/manager")
    if ok_net and NetworkMgr.isWifiOn and NetworkMgr:isWifiOn() then table.insert(parts, _("Wi-Fi")) end
    local ok_pow, powerd = pcall(function() return Device:getPowerDevice() end)
    if ok_pow and powerd and powerd.getCapacity then
        local cap = powerd:getCapacity()
        if cap then table.insert(parts, tostring(cap) .. "%" .. ((powerd.isCharging and powerd:isCharging()) and " +" or "")) end
    end
    return table.concat(parts, "  ·  ")
end

--- "Released 3 days ago" style, from an ISO date.
local function ago(iso)
    if type(iso) ~= "string" then return nil end
    local y, m, d = iso:match("^(%d+)-(%d+)-(%d+)")
    if not y then return nil end
    local t = os.time{ year = tonumber(y), month = tonumber(m), day = tonumber(d), hour = 12 }
    local days = math.floor((os.time() - t) / 86400)
    if days <= 0 then return _("today") end
    if days == 1 then return _("yesterday") end
    if days < 7 then return string.format(_("%d days ago"), days) end
    return os.date("%b %d", t)
end

-- A cover tile -----------------------------------------------------------------

local CoverTile = InputContainer:extend{
    entry = nil,      -- { title, subtitle, cover (path or nil), on_tap, on_hold }
    width = nil,
    height = nil,
}

function CoverTile:init()
    local w, h = self.width, self.height
    local cover
    if self.entry.cover then
        cover = ImageWidget:new{ file = self.entry.cover, width = w, height = h, scale_factor = 0 }
    end
    if not cover then
        cover = CenterContainer:new{
            dimen = Geom:new{ w = w, h = h },
            TextBoxWidget:new{
                text = self.entry.title or "",
                face = Font:getFace("cfont", 16),
                width = w - Screen:scaleBySize(16),
                alignment = "center",
            },
        }
    end
    local framed = FrameContainer:new{
        padding = 0,
        bordersize = Size.border.thin,
        color = Blitbuffer.COLOR_DARK_GRAY,
        background = Blitbuffer.COLOR_LIGHT_GRAY,
        width = w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = w - 2 * Size.border.thin, h = h - 2 * Size.border.thin }, cover },
    }
    local stack = { framed }
    if self.entry.badge then
        stack = OverlapGroup:new{
            dimen = Geom:new{ w = w, h = h },
            framed,
            RightContainer:new{
                dimen = Geom:new{ w = w - Screen:scaleBySize(6), h = Screen:scaleBySize(34) },
                FrameContainer:new{
                    background = accent(), bordersize = 0, radius = Bento.ui.round(Screen:scaleBySize(10)),
                    padding = Screen:scaleBySize(3), padding_left = Screen:scaleBySize(7), padding_right = Screen:scaleBySize(7),
                    TextWidget:new{ text = self.entry.badge, face = Font:getFace("smallinfofont", 13), fgcolor = Blitbuffer.COLOR_WHITE },
                },
            },
        }
        stack = { stack }
    end
    local bar = VerticalSpan:new{ width = Screen:scaleBySize(6) }
    if self.entry.progress and self.entry.progress > 0 then
        bar = VerticalGroup:new{
            VerticalSpan:new{ width = Screen:scaleBySize(4) },
            Bar:new{ width = w, height = Screen:scaleBySize(5), percentage = math.min(1, self.entry.progress / 100) },
            VerticalSpan:new{ width = Screen:scaleBySize(4) },
        }
    end
    -- Let go of the old screen's images now (their memory is outside Lua's view).
    if self[1] and self[1].free then self[1]:free() end
    require("trove_memory").afterRebuild()
    self[1] = VerticalGroup:new{
        align = "left",
        stack[1],
        bar,
        TextWidget:new{ text = self.entry.title or "", face = Font:getFace("cfont", 16), bold = true, max_width = w },
        TextWidget:new{ text = self.entry.subtitle or " ", face = Font:getFace("cfont", 14), max_width = w, fgcolor = Blitbuffer.COLOR_DARK_GRAY },
    }
    self.dimen = Geom:new{ w = w, h = self[1]:getSize().h }
    self.ges_events = {
        Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        Hold = { GestureRange:new{ ges = "hold", range = function() return self.dimen end } },
    }
end

function CoverTile:onTap()
    if self.entry.on_tap then self.entry.on_tap() end
    return true
end

function CoverTile:onHold()
    if self.entry.on_hold then self.entry.on_hold() end
    return true
end

-- Anything tappable ------------------------------------------------------------

local Tappable = InputContainer:extend{ on_tap = nil, on_hold = nil }

function Tappable:init()
    self.dimen = Geom:new{ w = self[1]:getSize().w, h = self[1]:getSize().h }
    self.ges_events = {
        Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        Hold = { GestureRange:new{ ges = "hold", range = function() return self.dimen end } },
    }
end

function Tappable:onTap() if self.on_tap then self.on_tap() end return true end
function Tappable:onHold() if self.on_hold then self.on_hold() end return true end

--- A rounded card exactly w wide (FrameContainer sizes itself to its content,
--- so the content is put in a box of the inner width first).
local function card(inner, w, pad)
    pad = pad or Screen:scaleBySize(12)
    local b = Size.border.thin
    return FrameContainer:new{
        padding = pad, bordersize = b, radius = Bento.ui.round(Screen:scaleBySize(12)),
        color = Blitbuffer.COLOR_GRAY, background = Blitbuffer.COLOR_WHITE,
        LeftContainer:new{ dimen = Geom:new{ w = w - 2 * (pad + b), h = inner:getSize().h }, inner },
    }
end

-- A tappable section title -----------------------------------------------------

local SectionTitle = InputContainer:extend{ text = nil, width = nil, on_tap = nil }

function SectionTitle:init()
    -- Let go of the old screen's images now (their memory is outside Lua's view).
    if self[1] and self[1].free then self[1]:free() end
    require("trove_memory").afterRebuild()
    self[1] = LeftContainer:new{
        dimen = Geom:new{ w = self.width, h = Screen:scaleBySize(40) },
        HorizontalGroup:new{
            TextWidget:new{ text = self.text, face = Font:getFace("tfont", 22), bold = true },
            HorizontalSpan:new{ width = Screen:scaleBySize(8) },
            TextWidget:new{ text = "›", face = Font:getFace("tfont", 22), fgcolor = Blitbuffer.COLOR_DARK_GRAY },
        },
    }
    self.dimen = Geom:new{ w = self.width, h = Screen:scaleBySize(40) }
    self.ges_events = { Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } } }
end

function SectionTitle:onTap()
    if self.on_tap then self.on_tap() end
    return true
end

-- The home screen ----------------------------------------------------------------

local TroveHome = InputContainer:extend{
    name = "trove_home",
    covers_fullscreen = true,
    is_always_active = true,
    sections = nil,   -- { { title, entries = {...}, on_more = fn } }
    cols = nil,       -- covers per row (nil = automatic)
    rows = nil,       -- rows of covers per section (nil = 2)
    message = nil,    -- shown under the greeting (offline, errors)
    tabs = nil,       -- { { text, callback } }
    hero = nil,       -- the book you're reading: a cover entry + progress, authors
    stats = nil,      -- { { value, label } } stat cards
    actions = nil,    -- { { text, callback } } quick actions
    bento = nil,      -- page 1 as a dashboard of tiles (trove_bento.lua); nil = the older layout
    page = 1,
    on_close = nil,
}

function TroveHome:init()
    self.dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.ges_events = {
        Swipe = { GestureRange:new{ ges = "swipe", range = function() return self.dimen end } },
    }
    if Device:hasKeys() then
        self.key_events = {
            NextPage = { { Device.input.group.PgFwd } },
            PrevPage = { { Device.input.group.PgBack } },
        }
    end
    self:build()
end

function TroveHome:layout()
    local W, H = self.dimen.w, self.dimen.h
    local margin = Screen:scaleBySize(22)
    local gap = Screen:scaleBySize(14)
    local cols = self.cols or (W > H and 6 or (W >= Screen:scaleBySize(560) and 4 or 3))
    local cover_w = math.floor((W - 2 * margin - (cols - 1) * gap) / cols)
    local cover_h = math.floor(cover_w * 1.5)
    local status_h = Screen:scaleBySize(30)
    local head_h = Screen:scaleBySize(62)
    local nav_h = Screen:scaleBySize(64)
    if self.bento then
        status_h, head_h, nav_h = Screen:scaleBySize(10), Screen:scaleBySize(74), Screen:scaleBySize(50)
    end
    -- A section = its title + its rows of real tiles (two unless set) + the gap under each.
    local probe = CoverTile:new{ entry = { title = "Ag", subtitle = "Ag", progress = 50 }, width = cover_w, height = cover_h }
    local rows_per = math.max(1, math.min(3, tonumber(self.rows) or 2))
    local title_h, row_h = Screen:scaleBySize(40), probe:getSize().h + Screen:scaleBySize(14)
    local section_h = title_h + rows_per * row_h
    local avail = H - status_h - head_h - nav_h
    local per_page = math.max(1, math.floor(avail / section_h))
    local L = {
        W = W, H = H, margin = margin, gap = gap, cols = cols, cover_w = cover_w, cover_h = cover_h,
        status_h = status_h, head_h = head_h, nav_h = nav_h, avail = avail, per_page = per_page,
        section_h = section_h, tile_h = probe:getSize().h, rows_per = rows_per, title_h = title_h, row_h = row_h,
    }
    if self.bento then
        -- Page 1 is all tiles; the sections start on page 2.
        self.top = nil
        L.first_page = 0
        return L
    end
    -- Page 1 starts with the dashboard (now reading, stats, actions); sections
    -- fill what's left of it, then the following pages.
    self.top = self:buildTop(L)
    local top_h = self.top and (self.top:getSize().h + Screen:scaleBySize(10)) or 0
    L.first_page = math.max(0, math.floor((avail - top_h) / section_h))
    -- Room for most of a row under the dashboard: show it with shorter covers
    -- rather than leave the space empty.
    local left = avail - top_h - L.first_page * section_h
    local short_h = left - (title_h + row_h - cover_h)
    if left >= title_h + row_h then
        -- Room for one full row (not two) under the dashboard.
        L.first_page = L.first_page + 1
        L.one_row_last = true
    elseif short_h >= cover_h * 0.6 and short_h < cover_h then
        L.first_page = L.first_page + 1
        L.short_cover_h = short_h
    end
    return L
end

function TroveHome:pageCount()
    local L = self:layout()
    local n = #(self.sections or {})
    if n <= L.first_page then return 1 end
    if self.bento then return 1 + math.ceil(n / L.per_page) end
    return 1 + math.ceil((n - L.first_page) / L.per_page)
end

--- The dashboard block at the top of page 1.
function TroveHome:buildTop(L)
    local inner_w = L.W - 2 * L.margin
    local group = VerticalGroup:new{ align = "left" }
    local any = false
    local small = Screen:scaleBySize(10)

    local hero = self.hero
    if hero then
        any = true
        local cw = math.floor(math.min(inner_w * 0.24, L.cover_w * 0.9))
        local ch = math.floor(cw * 1.5)
        local text_w = inner_w - cw - 3 * Screen:scaleBySize(12) - Screen:scaleBySize(16)
        local cover = hero.cover and ImageWidget:new{ file = hero.cover, width = cw, height = ch, scale_factor = 0 }
            or CenterContainer:new{ dimen = Geom:new{ w = cw, h = ch },
                TextBoxWidget:new{ text = hero.title or "", face = Font:getFace("cfont", 15), width = cw - small, alignment = "center" } }
        local pct = hero.progress or 0
        local info = VerticalGroup:new{ align = "left",
            chip(_("NOW READING")),
            VerticalSpan:new{ width = Screen:scaleBySize(6) },
            TextBoxWidget:new{ text = hero.title or "", face = Font:getFace("tfont", 22), bold = true, width = text_w },
            TextWidget:new{ text = hero.authors ~= "" and hero.authors or (hero.subtitle or " "),
                face = Font:getFace("cfont", 16), max_width = text_w, fgcolor = Blitbuffer.COLOR_DARK_GRAY },
            VerticalSpan:new{ width = Screen:scaleBySize(10) },
            HorizontalGroup:new{ align = "center",
                Bar:new{ width = text_w - Screen:scaleBySize(60), height = Screen:scaleBySize(8), percentage = math.min(1, pct / 100) },
                HorizontalSpan:new{ width = small },
                TextWidget:new{ text = string.format("%d%%", math.floor(pct + 0.5)), face = Font:getFace("smallinfofont", 15) },
            },
            VerticalSpan:new{ width = Screen:scaleBySize(10) },
            Button:new{ text = pct > 0 and _("Continue") or _("Start reading"), radius = Bento.ui.round(Screen:scaleBySize(8)),
                text_font_bold = true, width = math.min(text_w, Screen:scaleBySize(200)),
                callback = hero.on_tap, show_parent = self },
        }
        local row = HorizontalGroup:new{ align = "center",
            FrameContainer:new{ padding = 0, bordersize = Size.border.thin, color = Blitbuffer.COLOR_DARK_GRAY, cover },
            HorizontalSpan:new{ width = Screen:scaleBySize(16) },
            info,
        }
        table.insert(group, Tappable:new{ on_tap = hero.on_tap, on_hold = hero.on_hold, card(row, inner_w) })
        table.insert(group, VerticalSpan:new{ width = small })
    end

    if self.stats and #self.stats > 0 then
        any = true
        local n = #self.stats
        local sgap = Screen:scaleBySize(10)
        local sw = math.floor((inner_w - (n - 1) * sgap) / n)
        local row = HorizontalGroup:new{ align = "top" }
        for i, st in ipairs(self.stats) do
            if i > 1 then table.insert(row, HorizontalSpan:new{ width = sgap }) end
            local pad = Screen:scaleBySize(10)
            table.insert(row, card(VerticalGroup:new{ align = "left",
                TextWidget:new{ text = st.value or "–", face = Font:getFace("tfont", 26), bold = true,
                    max_width = sw - 2 * pad },
                TextWidget:new{ text = st.label or "", face = Font:getFace("cfont", 14), max_width = sw - 2 * pad,
                    fgcolor = Blitbuffer.COLOR_DARK_GRAY },
            }, sw, pad))
        end
        table.insert(group, row)
        table.insert(group, VerticalSpan:new{ width = small })
    end

    if self.actions and #self.actions > 0 then
        any = true
        local n = #self.actions
        local agap = Screen:scaleBySize(8)
        local aw = math.floor((inner_w - (n - 1) * agap) / n)
        local row = HorizontalGroup:new{}
        for i, a in ipairs(self.actions) do
            if i > 1 then table.insert(row, HorizontalSpan:new{ width = agap }) end
            table.insert(row, Button:new{ text = a.text, width = aw, radius = Bento.ui.round(Screen:scaleBySize(8)),
                text_font_size = 15, callback = a.callback, show_parent = self })
        end
        table.insert(group, row)
    end
    return any and group or nil
end

function TroveHome:build()
    local L = self:layout()
    local pages = self:pageCount()
    if self.page > pages then self.page = pages end
    local inner_w = L.W - 2 * L.margin

    local status = OverlapGroup:new{
        dimen = Geom:new{ w = inner_w, h = L.status_h },
        LeftContainer:new{ dimen = Geom:new{ w = inner_w, h = L.status_h },
            TextWidget:new{ text = os.date("%H:%M  ·  %a %d %b"), face = Font:getFace("smallinfofont", 15) } },
        RightContainer:new{ dimen = Geom:new{ w = inner_w, h = L.status_h },
            TextWidget:new{ text = status_text(), face = Font:getFace("smallinfofont", 15) } },
    }

    local head = OverlapGroup:new{
        dimen = Geom:new{ w = inner_w, h = L.head_h },
        LeftContainer:new{ dimen = Geom:new{ w = inner_w, h = L.head_h },
            HorizontalGroup:new{ align = "center",
                IconWidget:new{ icon = "trove", width = Screen:scaleBySize(34), height = Screen:scaleBySize(34) },
                HorizontalSpan:new{ width = Screen:scaleBySize(10) },
                TextWidget:new{ text = self.title or greeting(), face = Font:getFace("tfont", 30), bold = true } } },
        RightContainer:new{ dimen = Geom:new{ w = inner_w, h = L.head_h },
            TextWidget:new{ text = pages > 1 and string.format("%d / %d", self.page, pages) or "",
                face = Font:getFace("smallinfofont", 16), fgcolor = Blitbuffer.COLOR_DARK_GRAY } },
    }

    local body = VerticalGroup:new{ align = "left" }
    if self.message and self.sections and #self.sections > 0 and not self.bento then
        table.insert(body, TextBoxWidget:new{ text = self.message, face = Font:getFace("cfont", 15),
            width = inner_w, fgcolor = Blitbuffer.COLOR_DARK_GRAY })
        table.insert(body, VerticalSpan:new{ width = Screen:scaleBySize(6) })
    end
    local first, last
    if self.bento and self.page == 1 then
        self.bento.redraw = function() self:refresh() end
        if self.bento.layout == "classic" then
            table.insert(body, require("trove_classic").build(self.bento, inner_w, L.avail))
        else
            table.insert(body, Bento.build(self.bento, inner_w, L.avail, self.bento.tiles))
        end
        first, last = 1, 0
    elseif self.page == 1 then
        if self.top then
            table.insert(body, self.top)
            table.insert(body, VerticalSpan:new{ width = Screen:scaleBySize(10) })
        end
        first, last = 1, L.first_page
    else
        first = L.first_page + (self.page - 2) * L.per_page + 1
        last = first + L.per_page - 1
    end
    -- A page with room left over (usually the last one) gives it to its
    -- sections as more rows of covers, Recently added first, instead of
    -- leaving the page empty.
    local shown_last = math.min(#(self.sections or {}), last)
    -- Each section shows up to rows_per rows (fewer if it hasn't that many).
    local rows_of = {}
    local used = 0
    for i = first, shown_last do
        local n = #self.sections[i].entries
        rows_of[i] = math.max(1, math.min(L.rows_per, math.ceil(n / L.cols)))
        if self.page == 1 and i == L.first_page and (L.short_cover_h or L.one_row_last) then rows_of[i] = 1 end
        used = used + L.title_h + rows_of[i] * L.row_h
    end
    if self.page > 1 and shown_last >= first then
        local extra = math.max(0, math.floor((L.avail - used) / L.row_h))
        local order = {}
        for i = first, shown_last do
            if self.sections[i].kind == "recent" and self.sections[i].title == _("Recently added") then table.insert(order, 1, i)
            else table.insert(order, i) end
        end
        for _k, i in ipairs(order) do
            local want = math.max(1, math.ceil(#self.sections[i].entries / L.cols)) - rows_of[i]
            local give = math.max(0, math.min(want, extra))
            rows_of[i] = rows_of[i] + give
            extra = extra - give
        end
    end
    for i = first, shown_last do
        local section = self.sections[i]
        table.insert(body, SectionTitle:new{ text = section.title, width = inner_w, on_tap = section.on_more })
        local rows = rows_of[i] or 1
        for r = 2, rows do
            local more = HorizontalGroup:new{ align = "top" }
            for j = (r - 1) * L.cols + 1, math.min(r * L.cols, #section.entries) do
                if j > (r - 1) * L.cols + 1 then table.insert(more, HorizontalSpan:new{ width = L.gap }) end
                table.insert(more, CoverTile:new{ entry = section.entries[j], height = L.cover_h, width = L.cover_w })
            end
            section.more_rows = section.more_rows or {}
            section.more_rows[r] = more
        end
        local row = HorizontalGroup:new{ align = "top" }
        if #section.entries == 0 then
            table.insert(row, LeftContainer:new{
                dimen = Geom:new{ w = inner_w, h = L.cover_h + Screen:scaleBySize(46) },
                TextWidget:new{ text = section.empty or _("Nothing here yet."), face = Font:getFace("cfont", 18),
                    fgcolor = Blitbuffer.COLOR_DARK_GRAY },
            })
        end
        for j = 1, math.min(L.cols, #section.entries) do
            if j > 1 then table.insert(row, HorizontalSpan:new{ width = L.gap }) end
            local short = self.page == 1 and i == L.first_page and L.short_cover_h
            table.insert(row, CoverTile:new{ entry = section.entries[j], height = short or L.cover_h,
                width = short and math.floor(short / 1.5) or L.cover_w })
        end
        table.insert(body, row)
        table.insert(body, VerticalSpan:new{ width = Screen:scaleBySize(14) })
        for r = 2, rows do
            table.insert(body, section.more_rows[r])
            table.insert(body, VerticalSpan:new{ width = Screen:scaleBySize(14) })
        end
        section.more_rows = nil
    end
    if (not self.sections or #self.sections == 0) and not self.top then
        table.insert(body, CenterContainer:new{
            dimen = Geom:new{ w = inner_w, h = L.avail },
            TextBoxWidget:new{ text = self.message or _("Connect to Trove from the Trove tab to see your library here."),
                face = Font:getFace("cfont", 20), width = inner_w - Screen:scaleBySize(40), alignment = "center" },
        })
    end

    if self.bento then
        local label = self.page == 1 and (self.on_back_first and _("Dashboard") or _("Home")) or ((self.sections[first] or {}).title or "")
        -- Let go of the old screen's images now (their memory is outside Lua's view).
        if self[1] and self[1].free then self[1]:free() end
        require("trove_memory").afterRebuild()
        self[1] = FrameContainer:new{
            background = Blitbuffer.COLOR_WHITE, bordersize = 0, padding = 0, margin = 0,
            width = L.W, height = L.H,
            VerticalGroup:new{
                align = "center",
                VerticalSpan:new{ width = L.status_h },
                CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.head_h }, Bento.header(self.bento, inner_w, L.head_h) },
                HorizontalGroup:new{
                    HorizontalSpan:new{ width = L.margin },
                    VerticalGroup:new{ align = "left", body, VerticalSpan:new{ width = math.max(0, L.avail - body:getSize().h) } },
                    HorizontalSpan:new{ width = L.margin },
                },
                CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.nav_h },
                    Bento.footer(self.page, pages, label, function() self:goPage(-1) end, function() self:goPage(1) end) },
            },
        }
        return
    end
    local tabs = HorizontalGroup:new{}
    local tab_w = math.floor(L.W / math.max(1, #self.tabs))
    for _, t in ipairs(self.tabs or {}) do
        table.insert(tabs, Button:new{
            text = t.text, width = tab_w, bordersize = 0, margin = 0, radius = 0,
            text_font_bold = t.active or false, text_font_size = #self.tabs > 5 and 15 or 17,
            callback = t.callback, show_parent = self,
        })
    end

    -- Let go of the old screen's images now (their memory is outside Lua's view).
    if self[1] and self[1].free then self[1]:free() end
    require("trove_memory").afterRebuild()
    self[1] = FrameContainer:new{
        background = Blitbuffer.COLOR_WHITE, bordersize = 0, padding = 0, margin = 0,
        width = L.W, height = L.H,
        VerticalGroup:new{
            align = "center",
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.status_h }, status },
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.head_h }, head },
            HorizontalGroup:new{
                HorizontalSpan:new{ width = L.margin },
                VerticalGroup:new{
                    align = "left",
                    body,
                    VerticalSpan:new{ width = math.max(0, L.avail - body:getSize().h) },
                },
                HorizontalSpan:new{ width = L.margin },
            },
            LineWidget:new{ dimen = Geom:new{ w = L.W, h = Size.line.medium }, background = Blitbuffer.COLOR_DARK_GRAY },
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.nav_h - Size.line.medium }, tabs },
        },
    }
end

function TroveHome:refresh(sections)
    if sections then self.sections = sections end
    self:build()
    UIManager:setDirty(self, "ui")
end

function TroveHome:goPage(delta)
    if delta < 0 and self.page == 1 and self.on_back_first then
        -- The dashboard is the Bookshelf's next page: back from its first page
        -- returns to the Bookshelf.
        self.on_back_first()
        return true
    end
    local pages = self:pageCount()
    local p = math.max(1, math.min(pages, self.page + delta))
    if p ~= self.page then
        self.page = p
        self:build()
        UIManager:setDirty(self, "partial")
    end
    return true
end

function TroveHome:onSwipe(_, ges)
    local dir = ges.direction
    if dir == "north" or dir == "west" then return self:goPage(1) end
    if dir == "south" or dir == "east" then return self:goPage(-1) end
end

function TroveHome:onNextPage() return self:goPage(1) end
function TroveHome:onPrevPage() return self:goPage(-1) end

function TroveHome:onClose()
    UIManager:close(self, "full")
    if self.on_close then self.on_close() end
    return true
end

function TroveHome:onShow()
    UIManager:setDirty(self, "full")
end

TroveHome.ago = ago
TroveHome.CoverTile = CoverTile
return TroveHome
