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
local T = require("ffi/util").template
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

--- One bar per book or chapter: black when read, grey when started, light when not.
local Segments = ui.Box:extend{ states = nil, current = nil }
function Segments:paintTo(bb, x, y)
    local n = #self.states
    if n == 0 then return end
    local gap = n > 20 and px(3) or px(8)
    local sw = (self.width - (n - 1) * gap) / n
    local h = self.height
    for i, st in ipairs(self.states) do
        local sx = math.floor(x + (i - 1) * (sw + gap))
        local w = math.max(2, math.floor(sw))
        local color = st == "done" and BLACK or (st == "reading" and GREY or LIGHT)
        if i == self.current then
            bb:paintRoundedRect(sx - px(3), y - px(3), w + px(6), h + px(6), BLACK, math.floor(h / 2) + px(3))
            bb:paintRoundedRect(sx - px(1), y - px(1), w + px(2), h + px(2), WHITE, math.floor(h / 2) + px(1))
        end
        bb:paintRoundedRect(sx, y, w, h, color, math.floor(h / 2))
    end
end

-- Dates --------------------------------------------------------------------------------

--- How a downloaded book's cover is marked (set from the settings by
--- Trove:applyLook): style "outline" | "star" | "badge" | "none", and a colour.
local MARK = { style = "outline" }

local function is_rgb(c) return type(c) == "cdata" and Blitbuffer.isColor8 and not Blitbuffer.isColor8(c) end

--- A coloured outline around a cover.
local Outline = ui.Box:extend{ color = BLACK, thick = 4 }
function Outline:paintTo(bb, x, y)
    local t, w, h = self.thick, self.width, self.height
    local rect = is_rgb(self.color) and bb.paintRectRGB32 or bb.paintRect
    rect(bb, x, y, w, t, self.color)
    rect(bb, x, y + h - t, w, t, self.color)
    rect(bb, x, y, t, h, self.color)
    rect(bb, x + w - t, y, t, h, self.color)
end

--- A round coloured badge.
local Disc = ui.Box:extend{ color = BLACK }
function Disc:paintTo(bb, x, y)
    local r = math.floor(math.min(self.width, self.height) / 2)
    if is_rgb(self.color) then bb:paintRoundedRectRGB32(x, y, self.width, self.height, self.color, r)
    else bb:paintRoundedRect(x, y, self.width, self.height, self.color, r) end
end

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

local function TroveGrid_mark() return MARK end

local GridTile = InputContainer:extend{ entry = nil, width = nil, height = nil }

function GridTile:init()
    local e, w, h = self.entry, self.width, self.height
    local b = math.max(1, px(1))
    local cover
    if e.cover then
        cover = require("trove_covercache").image(e.cover, w - 2 * b, h - 2 * b)
    else
        cover = TextBoxWidget:new{ text = e.title or "", face = ui.face("serif", 16), width = w - px(16),
            alignment = "center", bgcolor = ui.folio() and ui.PALE or LIGHT }
    end
    local framed = FrameContainer:new{ padding = 0, bordersize = b, color = ui.folio() and BLACK or GREY,
        background = ui.folio() and ui.PALE or LIGHT,
        width = w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b, h = h - 2 * b }, cover } }
    local p = e.item and e.item.progress
    local pct = e.progress or (p and p.percent) or 0
    local finished = p and (p.status == "finished" or (p.percent or 0) >= 99)
    local over = OverlapGroup:new{ dimen = Geom:new{ w = w, h = h }, framed }
    if e.badge then
        table.insert(over, RightContainer:new{ dimen = Geom:new{ w = w - px(6), h = px(36) },
            FrameContainer:new{ background = BLACK, bordersize = 0, radius = ui.round(px(10)),
                padding = px(3), padding_left = px(8), padding_right = px(8),
                text(e.badge, 14, { bold = true, color = WHITE }) } })
    elseif finished then
        local s = math.floor(w * 0.2)
        table.insert(over, RightContainer:new{ dimen = Geom:new{ w = w, h = s },
            OverlapGroup:new{ dimen = Geom:new{ w = s, h = s }, Corner:new{ width = s, height = s },
                RightContainer:new{ dimen = Geom:new{ w = s - math.floor(s * 0.08), h = math.floor(s * 0.55) },
                    icon("check-white", math.floor(s * 0.5)) } } })
    end
    local mark = TroveGrid_mark()
    local here = e.downloaded
    if e.item and mark.here then here = mark.here(e.item) end
    if here and mark.style ~= "none" and not self.picking then
        local color = mark.color or BLACK
        if mark.style == "outline" then
            table.insert(over, Outline:new{ width = w, height = h, color = color, thick = math.max(px(4), 3) })
        else
            -- A small round badge at the bottom left: a star or a download arrow.
            local d = math.max(px(30), math.floor(w * 0.2))
            local badge = OverlapGroup:new{ dimen = Geom:new{ w = d, h = d },
                Disc:new{ width = d, height = d, color = color },
                CenterContainer:new{ dimen = Geom:new{ w = d, h = d },
                    icon(mark.style == "star" and "star-white" or "download-white", math.floor(d * 0.6)) } }
            badge.overlap_offset = { px(6), h - d - px(6) }
            table.insert(over, badge)
        end
    end
    if self.picking then
        -- Select mode: a round tick at the top left, filled when chosen.
        local d = math.max(px(34), math.floor(w * 0.22))
        local mark = FrameContainer:new{ bordersize = px(3), color = BLACK, radius = math.floor(d / 2),
            background = self.picked and BLACK or WHITE, padding = 0,
            CenterContainer:new{ dimen = Geom:new{ w = d - px(6), h = d - px(6) },
                self.picked and icon("check-white", math.floor(d * 0.55)) or VerticalSpan:new{ width = 0 } } }
        table.insert(over, FrameContainer:new{ bordersize = 0, padding = px(6), mark })
        if self.picked then
            table.insert(over, FrameContainer:new{ bordersize = px(5), color = BLACK, padding = 0,
                width = w, height = h, VerticalSpan:new{ width = 0 } })
        end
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
        text(e.title or "", 16, { bold = true, serif = true, max_width = w }),
        VerticalSpan:new{ width = px(2) },
        sub,
    }
    self.dimen = Geom:new{ w = w, h = self[1]:getSize().h }
    self.ges_events = {
        Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        Hold = { GestureRange:new{ ges = "hold", range = function() return self.dimen end } },
    }
end

function GridTile:onTap()
    if self.on_toggle then self.on_toggle() return true end
    if self.entry.on_tap then self.entry.on_tap() end
    return true
end
function GridTile:onHold()
    if self.on_toggle then self.on_toggle() return true end
    if self.entry.on_hold then self.entry.on_hold() end
    return true
end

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
    hero = nil,         -- a series: { covers, read, total, reading, states, current, next_label, next_title, next_info, on_continue }
    cols = nil,
    page = 1,
    on_close = nil,
    on_pick = nil,      -- fn(entries): adds "Select" to the toolbar; called with the chosen covers
    can_pick = nil,     -- fn(entry) -> bool: which covers can be chosen (all by default)
}

-- The jump bar's cells, two letters to a cell like a phone book.
local RAIL = { "#A", "BC", "DE", "FG", "HI", "JK", "LM", "NO", "PQ", "RS", "TU", "VW", "XYZ" }

function TroveGrid:init()
    self.dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.ges_events = {
        Swipe = { GestureRange:new{ ges = "swipe", range = function() return self.dimen end } },
        TapAnywhere = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        HoldAnywhere = { GestureRange:new{ ges = "hold", range = function() return self.dimen end } },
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
    local hero_h = self.hero and px(250) or 0
    local avail = H - head_h - hero_h - bar_h - px(3) - px(10) - foot_h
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
        rows = rows, per_page = rows * cols, rail_w = rail_w, grid_w = grid_w, hero_h = hero_h }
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
            (self.picking and text(T(_("%1 selected · tap covers to choose"), self:pickedCount()), 16, { bold = true, max_width = left_w }))
            or (self.subtitle and text(self.subtitle, 16, { color = GREY, max_width = left_w })) or VerticalSpan:new{ width = 0 } } }
    return OverlapGroup:new{ dimen = Geom:new{ w = L.inner_w, h = L.head_h },
        LeftContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.head_h }, left },
        RightContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.head_h }, right } }
end

--- The top of a series: stacked covers, how much is read, and what's next.
function TroveGrid:heroPanel(L)
    local hero = self.hero
    local h = L.hero_h - px(20)
    local ch = h - px(16)
    local cw = math.floor(ch * 0.68)
    local stack = OverlapGroup:new{ dimen = Geom:new{ w = cw + px(48), h = h } }
    local covers = hero.covers or {}
    for i = math.min(3, #covers), 1, -1 do
        local off = (i - 1) * px(16)
        local img = FrameContainer:new{ padding = 0, bordersize = math.max(1, px(1)), color = GREY, background = LIGHT,
            require("trove_covercache").image(covers[i], cw - 2, ch - 2) }
        img.overlap_offset = { off, math.max(0, px(16) - (i - 1) * px(8)) }
        table.insert(stack, img)
    end
    if #covers == 0 then
        table.insert(stack, FrameContainer:new{ padding = 0, bordersize = px(1), color = GREY, background = LIGHT,
            ui.Box:new{ width = cw - 2, height = ch - 2 } })
    end
    local rw = L.inner_w - stack:getSize().w - px(30)
    local col = VerticalGroup:new{ align = "left" }
    table.insert(col, HorizontalGroup:new{ align = "bottom",
        text(string.format(_("%d of %d read"), hero.read or 0, hero.total or 0), 25, { bold = true }),
        HorizontalSpan:new{ width = px(14) },
        (hero.reading or 0) > 0 and text(string.format(_("%d in progress"), hero.reading), 16, { color = GREY })
            or HorizontalSpan:new{ width = 0 } })
    table.insert(col, VerticalSpan:new{ width = px(14) })
    local states = hero.states or {}
    if #states > 0 and #states <= 60 then
        table.insert(col, Segments:new{ width = rw, height = px(10), states = states, current = hero.current })
        if #states <= 12 then
            local nums = HorizontalGroup:new{ align = "center" }
            local gap = px(8)
            local sw = math.floor((rw - (#states - 1) * gap) / #states)
            for i = 1, #states do
                if i > 1 then table.insert(nums, HorizontalSpan:new{ width = gap }) end
                table.insert(nums, CenterContainer:new{ dimen = Geom:new{ w = sw, h = px(26) },
                    text(tostring(i), 14, { bold = i == hero.current, color = i == hero.current and BLACK or GREY }) })
            end
            table.insert(col, VerticalSpan:new{ width = px(6) })
            table.insert(col, nums)
        end
    else
        table.insert(col, ui.Bar:new{ width = rw, height = px(10),
            percentage = (hero.total or 0) > 0 and (hero.read or 0) / hero.total or 0 })
    end
    if hero.next_title then
        table.insert(col, VerticalSpan:new{ width = px(14) })
        table.insert(col, text(hero.next_label or _("Up next"), 15, { bold = true, color = GREY, max_width = rw }))
        table.insert(col, VerticalSpan:new{ width = px(4) })
        table.insert(col, text(hero.next_title, 19, { bold = true, max_width = rw }))
        table.insert(col, VerticalSpan:new{ width = px(10) })
        local pill = FrameContainer:new{ bordersize = 0, background = BLACK, radius = ui.round(px(26)),
            padding = px(10), padding_left = px(22), padding_right = px(26),
            HorizontalGroup:new{ align = "center", icon("book-white", px(26)), HorizontalSpan:new{ width = px(10) },
                text(hero.next_action or _("Continue"), 18, { bold = true, color = WHITE }) } }
        local line = HorizontalGroup:new{ align = "center", tappable(pill, hero.on_continue) }
        if hero.next_info then
            table.insert(line, HorizontalSpan:new{ width = px(18) })
            table.insert(line, text(hero.next_info, 16, { color = GREY }))
        end
        table.insert(col, line)
        if hero.next_ready then
            -- "3 chapters ready on this Kobo" / "Downloads first"
            table.insert(col, VerticalSpan:new{ width = px(8) })
            table.insert(col, text(hero.next_ready, 15, { color = GREY, max_width = rw }))
        end
    end
    return OverlapGroup:new{ dimen = Geom:new{ w = L.inner_w, h = L.hero_h },
        LeftContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.hero_h },
            HorizontalGroup:new{ align = "center", stack, HorizontalSpan:new{ width = px(30) }, col } } }
end

function TroveGrid:toolbarRow(L)
    local toggle
    if self.on_list then
        local cell = px(44)
        toggle = FrameContainer:new{ bordersize = px(2), color = BLACK, radius = ui.round(px(14)), padding = px(3),
            HorizontalGroup:new{ align = "center",
                tappable(CenterContainer:new{ dimen = Geom:new{ w = cell + px(16), h = cell }, icon("list", px(26)) },
                    function() self.on_list() end),
                FrameContainer:new{ bordersize = 0, background = BLACK, radius = ui.round(px(11)), padding = 0,
                    CenterContainer:new{ dimen = Geom:new{ w = cell + px(16), h = cell }, icon("grid-white", px(26)) } } } }
    end
    local select_btn
    if self.on_pick and not self.picking then
        -- Its own button beside the list/grid switch, so it never folds away.
        select_btn = tappable(FrameContainer:new{ bordersize = px(2), color = BLACK, radius = ui.round(px(14)),
            padding = px(3), padding_left = px(14), padding_right = px(16),
            HorizontalGroup:new{ align = "center",
                CenterContainer:new{ dimen = Geom:new{ w = px(30), h = px(44) }, icon("check", px(24)) },
                HorizontalSpan:new{ width = px(6) }, text(_("Select"), 16, { bold = true }) } },
            function() self:startPicking() end)
    end
    local right = HorizontalGroup:new{ align = "center" }
    if select_btn then table.insert(right, select_btn) end
    if select_btn and toggle then table.insert(right, HorizontalSpan:new{ width = px(12) }) end
    if toggle then table.insert(right, toggle) end
    local right_w = right:getSize().w
    local room = L.inner_w - (right_w > 0 and right_w + px(16) or 0)
    local function row(size, spacing, items)
        local bar = HorizontalGroup:new{ align = "center" }
        for i, t in ipairs(items) do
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
    local items = self:toolbarItems()
    local bar = row(18, px(34), items)
    if bar:getSize().w > room then bar = row(16, px(20), items) end
    if bar:getSize().w > room then bar = row(16, px(24), self:toolbarFolded(items, room, 16, px(24), row)) end
    local out = OverlapGroup:new{ dimen = Geom:new{ w = L.inner_w, h = L.bar_h },
        LeftContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.bar_h }, bar } }
    if right_w > 0 then
        table.insert(out, RightContainer:new{ dimen = Geom:new{ w = L.inner_w, h = L.bar_h }, right })
    end
    return out
end

--- The toolbar: the screen's own, plus "Select"; in select mode, what to do
--- with the chosen covers.
function TroveGrid:toolbarItems()
    if not self.on_pick then return self.toolbar or {} end
    if not self.picking then return self.toolbar or {} end
    local n = self:pickedCount()
    local items = {
        { icon = "download", text = T(_("Download (%1)"), n), callback = function() self:finishPicking() end },
        { icon = "check", text = self:pageAllPicked() and _("Clear page") or _("Select page"),
            callback = function() self:pickPage() end },
        { icon = "close", text = _("Cancel"), callback = function() self:stopPicking() end },
    }
    return items
end

function TroveGrid:pickable(e)
    return e and (not self.can_pick or self.can_pick(e))
end

function TroveGrid:pickedCount()
    local n = 0
    for _e in pairs(self.picked or {}) do n = n + 1 end
    return n
end

function TroveGrid:startPicking()
    self.picking, self.picked = true, {}
    self:redraw()
end

function TroveGrid:stopPicking()
    self.picking, self.picked = false, nil
    self:redraw()
end

function TroveGrid:togglePick(e)
    if not self:pickable(e) then return end
    if self.picked[e] then self.picked[e] = nil else self.picked[e] = true end
    self:redraw()
end

--- The covers on the page that's showing.
function TroveGrid:pageEntries()
    local L = self:layout()
    local first = (self.page - 1) * L.per_page + 1
    local out = {}
    for i = first, math.min(#self.entries, first + L.per_page - 1) do
        if self:pickable(self.entries[i]) then table.insert(out, self.entries[i]) end
    end
    return out
end

function TroveGrid:pageAllPicked()
    local list = self:pageEntries()
    if #list == 0 then return false end
    for _i, e in ipairs(list) do if not self.picked[e] then return false end end
    return true
end

function TroveGrid:pickPage()
    local clear = self:pageAllPicked()
    for _i, e in ipairs(self:pageEntries()) do self.picked[e] = (not clear) or nil end
    self:redraw()
end

function TroveGrid:finishPicking()
    local chosen = {}
    for _i, e in ipairs(self.entries) do if self.picked[e] then table.insert(chosen, e) end end
    if #chosen == 0 then
        UIManager:show(require("ui/widget/infomessage"):new{ text = _("Tap covers to choose them first."), timeout = 2 })
        return
    end
    self.picking, self.picked = false, nil
    self:redraw()
    local ok, err = pcall(self.on_pick, chosen)
    if not ok then
        require("logger").warn("Trove: select download failed", err)
        UIManager:show(require("ui/widget/infomessage"):new{ text = _("Couldn't start those downloads: ") .. tostring(err) })
    end
end

function TroveGrid:redraw()
    self:build()
    UIManager:setDirty(self, "ui")
end

--- When the toolbar can't fit, keep what fits and put the rest under "More".
function TroveGrid:toolbarFolded(items, room, size, spacing, row)
    local ButtonDialog = require("ui/widget/buttondialog")
    for keep = #items - 1, 1, -1 do
        local rest = {}
        for i = keep + 1, #items do table.insert(rest, items[i]) end
        local more = { icon = "sliders", text = _("More"), dropdown = true, callback = function()
            local dlg
            local buttons = {}
            for _i, t in ipairs(rest) do
                table.insert(buttons, { { text = t.menu_text or t.text, callback = function()
                    UIManager:close(dlg)
                    if t.callback then t.callback() end
                end } })
            end
            dlg = ButtonDialog:new{ buttons = buttons }
            UIManager:show(dlg)
        end }
        local list = {}
        for i = 1, keep do table.insert(list, items[i]) end
        table.insert(list, more)
        if keep == 1 or row(size, spacing, list):getSize().w <= room then return list end
    end
    return items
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
            radius = on and ui.round(px(6)) or 0,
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

    local missing = {}
    require("trove_covercache").newScreen()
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
                    if TroveGrid.quietly then
                        -- Only covers already on the Kobo; missing ones come in the background.
                        if TroveGrid.quietly(function() self.resolve(e) end) then table.insert(missing, e) end
                    else
                        self.resolve(e)
                    end
                    e.resolved = true
                end
                if c > 1 then table.insert(row, HorizontalSpan:new{ width = L.gap }) end
                local tile = GridTile:new{ entry = e, width = L.cover_w, height = L.cover_h,
                    picking = self.picking and self:pickable(e), picked = self.picked and self.picked[e] }
                if self.picking then tile.on_toggle = function() self:togglePick(e) end end
                table.insert(row, tile)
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

    -- Let go of the old screen's images now (their memory is outside Lua's view).
    if self[1] and self[1].free then self[1]:free() end
    require("trove_memory").afterRebuild()
    self[1] = FrameContainer:new{
        background = WHITE, bordersize = 0, padding = 0, margin = 0,
        width = L.W, height = L.H,
        VerticalGroup:new{
            align = "center",
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.head_h }, self:header(L) },
            self.hero and CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.hero_h }, self:heroPanel(L) }
                or VerticalSpan:new{ width = 0 },
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.bar_h }, self:toolbarRow(L) },
            Rect:new{ width = L.inner_w, height = px(3) },
            VerticalSpan:new{ width = px(10) },
            HorizontalGroup:new{ HorizontalSpan:new{ width = L.margin }, middle,
                HorizontalSpan:new{ width = L.margin } },
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.foot_h }, self:footer(L, pages, first) },
        },
    }
    self:fetchCovers(missing, first + L.per_page, L.per_page)
    -- Getting near the end of what's loaded: fetch the next batch away from
    -- the screen, so the next page turn doesn't wait on Trove.
    if self.prefetch and self.total and #self.entries < self.total
        and #self.entries < first + 3 * L.per_page then
        pcall(self.prefetch)
    end
end

--- Fetch this page's missing covers away from the screen, plus the next
--- page's, then redraw if the same page is still showing. One batch at a time;
--- a page left behind never repaints.
function TroveGrid:fetchCovers(missing, next_first, per_page)
    self.gen = (self.gen or 0) + 1
    if not (TroveGrid.background and TroveGrid.quietly and self.resolve) then return end
    local ahead = {}
    for i = next_first, math.min(#(self.entries or {}), next_first + per_page - 1) do
        local e = self.entries[i]
        if not e.resolved and not e.cover_tried then
            if TroveGrid.quietly(function() self.resolve(e) end) then
                table.insert(ahead, e)
            else
                e.resolved = true
            end
        end
    end
    local batch = {}
    for _, e in ipairs(missing) do
        if not e.cover_tried then table.insert(batch, e) end
    end
    local redraw = #batch > 0
    for _, e in ipairs(ahead) do table.insert(batch, e) end
    if #batch == 0 then return end
    for _, e in ipairs(batch) do e.cover_tried = true end
    local gen, resolve = self.gen, self.resolve
    TroveGrid.background(function()
        for _, e in ipairs(batch) do pcall(resolve, e) end
    end, function(dropped)
        if dropped then
            -- Never ran (too much else waiting): try again next time it's shown.
            for _, e in ipairs(batch) do e.cover_tried, e.resolved = nil, false end
            return
        end
        for _, e in ipairs(batch) do
            TroveGrid.quietly(function() resolve(e) end)
            e.resolved = true
        end
        if redraw and self.gen == gen and not self.closed then
            self:build()
            UIManager:setDirty(self, "ui")
        end
    end)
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

function TroveGrid:onTapAnywhere() return true end
function TroveGrid:onHoldAnywhere() return true end
function TroveGrid:onNextPage() return self:goPage(1) end
function TroveGrid:onPrevPage() return self:goPage(-1) end

function TroveGrid:onCloseWidget()
    self.closed = true
    -- This screen is never shown again: let go of its images now.
    if self[1] and self[1].free then self[1]:free() end
    self[1] = nil
    require("trove_memory").afterRebuild()
end

function TroveGrid:onClose()
    UIManager:close(self, "full")
    if self.on_close then self.on_close() end
    return true
end

function TroveGrid:onShow()
    UIManager:setDirty(self, "full")
end

TroveGrid.when = when
function TroveGrid.setMark(m) MARK = m or { style = "outline" } end

return TroveGrid
