--[[ A library (or shelf, series, search) as a cover grid.

    ‹ Discover                         wifi ▭ 100% 17:45  (search) (menu)
      492 books · Title A–Z
    ⇅ Title A–Z ⌄   ☰ All books ⌄   ||\ All libraries ⌄          [☰|▦]
    ─────────────────────────────────────────────────────────────────── ┬
    [cover] [cover] [cover] [cover]                                     │ #A
    Title   Title   Title   Title                                       │ BC
    24% · Wednesday   Author  …                                         │ …
                         ‹   L  17 of 42 ˄   ›

Swipe (or page keys) to turn pages; tap a letter pair on the right to jump
there (title sorts); tap "17 of 42" to type a page. Covers are fetched for
the page on screen only, then cached, so big libraries open fast.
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
local _ = require("gettext")
local Screen = Device.screen

local Bento = require("trove_bento")
local ui = Bento.ui
local px, icon, text, tappable = ui.px, ui.icon, ui.text, ui.tappable
local BLACK, WHITE, GREY, LIGHT = ui.BLACK, ui.WHITE, ui.GREY, ui.LIGHT

-- Painted bits ------------------------------------------------------------------------

local Rect = ui.Box:extend{ color = BLACK }
function Rect:paintTo(bb, x, y) bb:paintRect(x, y, self.width, self.height, self.color) end

--- The black corner with a tick on a finished book.
local Corner = ui.Box:extend{}
function Corner:paintTo(bb, x, y)
    local s = self.width
    for j = 0, s - 1 do bb:paintRect(x + j, y + j, s - j, 1, BLACK) end
end

-- Dates --------------------------------------------------------------------------------

local function parse(iso)
    if type(iso) ~= "string" then return nil end
    local y, m, d = iso:match("^(%d+)-(%d+)-(%d+)")
    if not y then return nil end
    return os.time{ year = tonumber(y), month = tonumber(m), day = tonumber(d), hour = 12 }
end

--- "Today", "Wednesday", "Sep 27" or "Jun 2025": when you last read it.
local function when(iso, month_only)
    local t = parse(iso)
    if not t then return nil end
    if month_only then return os.date("%b %Y", t) end
    local days = math.floor((os.time() - t) / 86400)
    if days <= 0 then return _("Today") end
    if days < 7 then return os.date("%A", t) end
    if os.date("%Y", t) == os.date("%Y") then return (os.date("%b %d", t):gsub(" 0", " ")) end
    return os.date("%b %Y", t)
end

-- A cover ------------------------------------------------------------------------------

local GridTile = InputContainer:extend{ entry = nil, width = nil, height = nil }

function GridTile:init()
    local e, w, h = self.entry, self.width, self.height
    local b = math.max(1, px(1))
    local cover
    if e.cover then
        cover = ImageWidget:new{ file = e.cover, width = w - 2 * b, height = h - 2 * b, scale_factor = 0 }
    else
        cover = TextBoxWidget:new{ text = e.title or "", face = ui.face("cfont", 16), width = w - px(16),
            alignment = "center", bgcolor = LIGHT }
    end
    local framed = FrameContainer:new{ padding = 0, bordersize = b, color = GREY, background = LIGHT,
        width = w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b, h = h - 2 * b }, cover } }
    local p = e.item and e.item.progress
    local pct = e.progress or (p and p.percent) or 0
    local finished = p and (p.status == "finished" or (p.percent or 0) >= 99)
    local over = OverlapGroup:new{ dimen = Geom:new{ w = w, h = h }, framed }
    if e.badge then
        table.insert(over, RightContainer:new{ dimen = Geom:new{ w = w - px(6), h = px(36) },
            FrameContainer:new{ background = BLACK, bordersize = 0, radius = px(10),
                padding = px(3), padding_left = px(8), padding_right = px(8),
                text(e.badge, 14, { bold = true, color = WHITE }) } })
    elseif finished then
        local s = math.floor(w * 0.2)
        table.insert(over, RightContainer:new{ dimen = Geom:new{ w = w, h = s },
            OverlapGroup:new{ dimen = Geom:new{ w = s, h = s }, Corner:new{ width = s, height = s },
                RightContainer:new{ dimen = Geom:new{ w = s - math.floor(s * 0.08), h = math.floor(s * 0.55) },
                    icon("check-white", math.floor(s * 0.5)) } } })
    end
    local bar
    if pct > 0 and not finished then
        bar = HorizontalGroup:new{ Rect:new{ width = math.max(px(6), math.floor(w * math.min(1, pct / 100))), height = px(7) } }
    else
        bar = VerticalSpan:new{ width = px(7) }
    end
    -- The line under the title: "24% · Wednesday", "Read · Jun 2026", or the author.
    local sub = HorizontalGroup:new{ align = "center" }
    local strong, rest
    if e.badge or not p then
        rest = e.subtitle
    elseif finished then
        strong, rest = _("Read"), when(p.last_read_at, true)
    elseif pct > 0 then
        strong = pct < 1 and "<1%" or string.format("%d%%", math.floor(pct + 0.5))
        rest = when(p.last_read_at)
    else
        rest = e.subtitle
    end
    if strong then
        local sw = text(strong, 14, { bold = true, max_width = w })
        table.insert(sub, sw)
        if rest and rest ~= "" then
            local left = w - sw:getSize().w
            if left > px(30) then table.insert(sub, text(" · " .. rest, 14, { color = GREY, max_width = left })) end
        end
    else
        table.insert(sub, text((rest and rest ~= "") and rest or " ", 14, { color = GREY, max_width = w }))
    end
    self[1] = VerticalGroup:new{ align = "left",
        over, bar, VerticalSpan:new{ width = px(6) },
        text(e.title or "", 16, { bold = true, max_width = w }),
        VerticalSpan:new{ width = px(2) },
        sub,
    }
    self.dimen = Geom:new{ w = w, h = self[1]:getSize().h }
    self.ges_events = {
        Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        Hold = { GestureRange:new{ ges = "hold", range = function() return self.dimen end } },
    }
end

function GridTile:onTap() if self.entry.on_tap then self.entry.on_tap() end return true end
function GridTile:onHold() if self.entry.on_hold then self.entry.on_hold() end return true end

-- The screen ---------------------------------------------------------------------------

local TroveGrid = InputContainer:extend{
    name = "trove_grid",
    covers_fullscreen = true,
    title = nil,
    subtitle = nil,     -- "120 titles · Unread"
    entries = nil,      -- cover entries (see Trove:entryFor)
    total = nil,        -- how many exist on the server (entries may be fewer)
    load_more = nil,    -- fn() -> appends to entries, returns true if it added any
    resolve = nil,      -- fn(entry): fetch its cover before it's drawn
    toolbar = nil,      -- { { text, icon, dropdown, callback } }
    on_list = nil,      -- fn(): switch to the list view (shows the list/grid switch)
    on_search = nil,
    on_menu = nil,
    letters = nil,      -- { { letter = "A", offset = 12 }, … } on a title sort
    cols = nil,
    page = 1,
    on_close = nil,
}

-- The jump bar's cells, two letters to a cell like a phone book.
local RAIL = { "#A", "BC", "DE", "FG", "HI", "JK", "LM", "NO", "PQ", "RS", "TU", "VW", "XYZ" }

function TroveGrid:init()
    self.dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.ges_events = {
        Swipe = { GestureRange:new{ ges = "swipe", range = function() return self.dimen end } },
    }
    if Device:hasKeys() then
        self.key_events = {
            NextPage = { { Device.input.group.PgFwd } },
            PrevPage = { { Device.input.group.PgBack } },
            Close = { { Device.input.group.Back } },
        }
    end
    self:build()
end

function TroveGrid:layout()
    local W, H = self.dimen.w, self.dimen.h
    local margin = px(22)
    local inner_w = W - 2 * margin
    Bento.setScale(inner_w)
    local gap = px(18)
    local rail_w = (self.letters and #self.letters > 1) and px(52) or 0
    local grid_w = inner_w - (rail_w > 0 and rail_w + px(14) or 0)
    local cols = self.cols or (W > H and 6 or (W >= px(560) and 4 or 3))
    local cover_w = math.floor((grid_w - (cols - 1) * gap) / cols)
    local cover_h = math.floor(cover_w * 1.48)
    local head_h, bar_h, foot_h = px(72), px(54), px(46)
    local probe = GridTile:new{ entry = { title = "Ag", subtitle = "Ag" }, width = cover_w, height = cover_h }
    local row_gap = px(14)
    local text_h = probe:getSize().h - cover_h
    local avail = H - head_h - bar_h - px(3) - px(10) - foot_h
    local rows = math.max(1, math.floor((avail + row_gap) / (cover_h + text_h + row_gap)))
    -- Shrink the covers a little (keeping their shape, with wider gaps) if
    -- that fits one more row.
    local squeezed = math.floor((avail + row_gap) / (rows + 1)) - row_gap - text_h
    local narrower = math.floor(squeezed / 1.45)
    if narrower >= math.floor(cover_w * 0.75) then
        rows, cover_h, cover_w = rows + 1, squeezed, math.min(cover_w, narrower)
        if cols > 1 then gap = math.floor((grid_w - cols * cover_w) / (cols - 1)) end
    end
    return { W = W, H = H, margin = margin, inner_w = inner_w, gap = gap, row_gap = row_gap, cols = cols,
        cover_w = cover_w, cover_h = cover_h, head_h = head_h, bar_h = bar_h, foot_h = foot_h, avail = avail,
        rows = rows, per_page = rows * cols, rail_w = rail_w, grid_w = grid_w }
end

function TroveGrid:pageCount(L)
    L = L or self:layout()
    local n = math.max(#(self.entries or {}), self.total or 0)
    return math.max(1, math.ceil(n / L.per_page))
end

--- Which letter a position in the list falls under.
function TroveGrid:letterAt(index)
    local cur
    for _, l in ipairs(self.letters or {}) do
        if l.offset <= index - 1 then cur = l.letter else break end
    end
    return cur
end

function TroveGrid:railCells()
    local starts = {}
    for _, l in ipairs(self.letters or {}) do starts[l.letter] = l.offset end
    local cells = {}
    for i, pair in ipairs(RAIL) do
        local off
        for ch in pair:gmatch(".") do
            if starts[ch] and (not off or starts[ch] < off) then off = starts[ch] end
        end
        cells[i] = { label = pair, offset = off }
    end
    return cells
end

function TroveGrid:header(L)
    local right = Bento.status(self.on_search, self.on_menu)
    local back = tappable(FrameContainer:new{ bordersize = 0, padding = px(6), padding_left = 0,
        icon("chevron-left", px(30)) }, function() self:onClose() end)
    local left_w = L.inner_w - right:getSize().w - back:getSize().w - px(20)
    local left = HorizontalGroup:new{ align = "center", back, HorizontalSpan:new{ width = px(10) },
        VerticalGroup:new{ align = "left",
            text(self.title or "", 27, { font = "tfont", bold = true, max_width = left_w }),
            self.subtitle and text(self.subtitle, 16, { color = GREY, max_width = left_w }) or VerticalSpan:new{ width = 0 } } }
    return OverlapGroup:new{ dimen = Geom:new{ w = L.inner_w, h = L.head_h },
        LeftContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.head_h }, left },
        RightContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.head_h }, right } }
end

function TroveGrid:toolbarRow(L)
    local toggle
    if self.on_list then
        local cell = px(44)
        toggle = FrameContainer:new{ bordersize = px(2), color = BLACK, radius = px(14), padding = px(3),
            HorizontalGroup:new{ align = "center",
                tappable(CenterContainer:new{ dimen = Geom:new{ w = cell + px(16), h = cell }, icon("list", px(26)) },
                    function() self.on_list() end),
                FrameContainer:new{ bordersize = 0, background = BLACK, radius = px(11), padding = 0,
                    CenterContainer:new{ dimen = Geom:new{ w = cell + px(16), h = cell }, icon("grid-white", px(26)) } } } }
    end
    local room = L.inner_w - (toggle and toggle:getSize().w + px(16) or 0)
    local function row(size, spacing)
        local bar = HorizontalGroup:new{ align = "center" }
        for i, t in ipairs(self.toolbar or {}) do
            if i > 1 then table.insert(bar, HorizontalSpan:new{ width = spacing }) end
            local g = HorizontalGroup:new{ align = "center" }
            if t.icon then
                table.insert(g, icon(t.icon, px(size + 6)))
                table.insert(g, HorizontalSpan:new{ width = px(10) })
            end
            table.insert(g, text(t.text, size, { bold = true }))
            if t.dropdown then
                table.insert(g, HorizontalSpan:new{ width = px(8) })
                table.insert(g, icon("caret", px(size)))
            end
            table.insert(bar, tappable(FrameContainer:new{ bordersize = 0, padding = 0, padding_top = px(6),
                padding_bottom = px(6), g }, t.callback))
        end
        return bar
    end
    local bar = row(18, px(34))
    if bar:getSize().w > room then bar = row(16, px(20)) end
    if bar:getSize().w > room then bar = row(14, px(12)) end
    local out = OverlapGroup:new{ dimen = Geom:new{ w = L.inner_w, h = L.bar_h },
        LeftContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.bar_h }, bar } }
    if toggle then
        table.insert(out, RightContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.bar_h }, toggle })
    end
    return out
end

function TroveGrid:rail(L, h, first)
    local cells = self:railCells()
    local cell_h = math.floor(h / #cells)
    local here = self:letterAt(first)
    local col = VerticalGroup:new{ align = "center" }
    for i, c in ipairs(cells) do
        local on = here and c.label:find(here, 1, true) ~= nil
        local label = c.label:sub(1, 1) .. "\n" .. c.label:sub(2)
        local tb = TextBoxWidget:new{ text = label, face = ui.face("cfont", 16), bold = true, alignment = "center",
            width = L.rail_w - px(4), fgcolor = on and WHITE or (c.offset and BLACK or LIGHT),
            bgcolor = on and BLACK or WHITE, line_height = 0 }
        local cell = FrameContainer:new{ bordersize = 0, padding = 0, background = on and BLACK or WHITE,
            radius = on and px(6) or 0,
            CenterContainer:new{ dimen = Geom:new{ w = L.rail_w, h = cell_h - px(1) }, tb } }
        if c.offset then
            local off = c.offset
            cell = tappable(cell, function() self:goTo(math.floor(off / L.per_page) + 1) end)
        end
        table.insert(col, cell)
        if i < #cells then table.insert(col, Rect:new{ width = L.rail_w, height = px(1), color = LIGHT }) end
    end
    return HorizontalGroup:new{ align = "top", Rect:new{ width = px(2), height = h, color = BLACK }, col }
end

function TroveGrid:footer(L, pages, first)
    local mid = HorizontalGroup:new{ align = "center" }
    if self.letters and #self.letters > 1 then
        local here = self:letterAt(first)
        if here then
            table.insert(mid, text(here, 19, { bold = true }))
            table.insert(mid, HorizontalSpan:new{ width = px(20) })
        end
    end
    table.insert(mid, text(string.format(_("%d of %d"), self.page, pages), 19, { color = GREY }))
    if pages > 1 then
        table.insert(mid, HorizontalSpan:new{ width = px(14) })
        table.insert(mid, icon("caret-up", px(18)))
    end
    local function arrow(name, on, delta)
        local w = FrameContainer:new{ bordersize = 0, padding = px(10), icon(name, px(24)) }
        return on and tappable(w, function() self:goPage(delta) end) or FrameContainer:new{ bordersize = 0, padding = px(10),
            ui.Box:new{ width = px(24), height = px(24) } }
    end
    return HorizontalGroup:new{ align = "center",
        arrow("chevron-left", self.page > 1, -1), HorizontalSpan:new{ width = px(50) },
        pages > 1 and tappable(mid, function() self:askPage(pages) end) or mid,
        HorizontalSpan:new{ width = px(50) }, arrow("chevron", self.page < pages, 1) }
end

function TroveGrid:build()
    local L = self:layout()
    local pages = self:pageCount(L)
    if self.page > pages then self.page = pages end
    local first = (self.page - 1) * L.per_page + 1
    -- Fetch the next batch from Trove when this page runs past what's loaded.
    while self.load_more and #self.entries < first + L.per_page - 1
        and #self.entries < (self.total or 0) and self.load_more() do end

    local body = VerticalGroup:new{ align = "left" }
    if #(self.entries or {}) == 0 then
        table.insert(body, CenterContainer:new{
            dimen = Geom:new{ w = L.grid_w, h = L.avail },
            TextBoxWidget:new{ text = _("Nothing matches. Try another filter."), face = ui.face("cfont", 20),
                width = L.grid_w - px(40), alignment = "center" },
        })
    end
    for r = 0, L.rows - 1 do
        local row = HorizontalGroup:new{ align = "top" }
        local any = false
        for c = 1, L.cols do
            local e = self.entries[first + r * L.cols + c - 1]
            if e then
                if self.resolve and not e.resolved then
                    self.resolve(e)
                    e.resolved = true
                end
                if c > 1 then table.insert(row, HorizontalSpan:new{ width = L.gap }) end
                table.insert(row, GridTile:new{ entry = e, width = L.cover_w, height = L.cover_h })
                any = true
            end
        end
        if not any then break end
        if r > 0 then table.insert(body, VerticalSpan:new{ width = L.row_gap }) end
        table.insert(body, row)
    end
    local grid = VerticalGroup:new{ align = "left",
        HorizontalSpan:new{ width = L.grid_w }, body,
        VerticalSpan:new{ width = math.max(0, L.avail - body:getSize().h) } }
    local middle = HorizontalGroup:new{ align = "top", grid }
    if L.rail_w > 0 then
        table.insert(middle, HorizontalSpan:new{ width = px(12) })
        table.insert(middle, self:rail(L, L.avail, first))
    end

    self[1] = FrameContainer:new{
        background = WHITE, bordersize = 0, padding = 0, margin = 0,
        width = L.W, height = L.H,
        VerticalGroup:new{
            align = "center",
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.head_h }, self:header(L) },
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.bar_h }, self:toolbarRow(L) },
            Rect:new{ width = L.inner_w, height = px(3) },
            VerticalSpan:new{ width = px(10) },
            HorizontalGroup:new{ HorizontalSpan:new{ width = L.margin }, middle },
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.foot_h }, self:footer(L, pages, first) },
        },
    }
end

--- New entries (after a sort or filter change): back to page 1.
function TroveGrid:reset(fields)
    for k, v in pairs(fields or {}) do self[k] = v end
    self.page = 1
    self:build()
    UIManager:setDirty(self, "full")
end

function TroveGrid:goTo(p)
    p = math.max(1, math.min(self:pageCount(), p))
    if p ~= self.page then
        self.page = p
        self:build()
        UIManager:setDirty(self, "partial")
    end
    return true
end

function TroveGrid:goPage(delta) return self:goTo(self.page + delta) end

function TroveGrid:askPage(pages)
    local InputDialog = require("ui/widget/inputdialog")
    local dialog
    dialog = InputDialog:new{
        title = string.format(_("Go to page (1–%d)"), pages),
        input_type = "number",
        buttons = { {
            { text = _("Cancel"), id = "close", callback = function() UIManager:close(dialog) end },
            { text = _("Go"), is_enter_default = true, callback = function()
                local n = tonumber(dialog:getInputText())
                UIManager:close(dialog)
                if n then self:goTo(math.floor(n)) end
            end },
        } },
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

function TroveGrid:onSwipe(_, ges)
    local dir = ges.direction
    if dir == "north" or dir == "west" then return self:goPage(1) end
    if dir == "south" or dir == "east" then return self:goPage(-1) end
end

function TroveGrid:onNextPage() return self:goPage(1) end
function TroveGrid:onPrevPage() return self:goPage(-1) end

function TroveGrid:onClose()
    UIManager:close(self, "full")
    if self.on_close then self.on_close() end
    return true
end

function TroveGrid:onShow()
    UIManager:setDirty(self, "full")
end

return TroveGrid
