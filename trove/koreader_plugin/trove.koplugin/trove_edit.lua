--[[ Edit Home: move, resize, add and remove the tiles on page 1 of Home.

    Edit Home                                          ( Done )
    Tap a tile to move, resize or remove it
    ┌(x)────────────┐ ┌(x)───┐ ┌(x)───┐
    │ the real tiles, drawn as they are on Home, not tappable    │
    ...
    Continue reading              ‹ Earlier  Later ›  [S|M|L]  Remove
    ( + Add a widget )                                   Reset

"+ Add a widget" opens a sheet with every widget Trove has, by kind
(Not on Home, Reading, Stats, Library, Device, Decor), four to a page.

The layout is a list of { id, size }; trove_bento.lua packs it into a
4-across grid (S = 1×1, M = 2×1, L = 2×2) in list order, so "Earlier" and
"Later" move a tile by swapping it with its neighbour in the list.
]]
local Device = require("device")
local FrameContainer = require("ui/widget/container/framecontainer")
local Geom = require("ui/geometry")
local GestureRange = require("ui/gesturerange")
local HorizontalGroup = require("ui/widget/horizontalgroup")
local HorizontalSpan = require("ui/widget/horizontalspan")
local InputContainer = require("ui/widget/container/inputcontainer")
local LeftContainer = require("ui/widget/container/leftcontainer")
local CenterContainer = require("ui/widget/container/centercontainer")
local Notification = require("ui/widget/notification")
local OverlapGroup = require("ui/widget/overlapgroup")
local RightContainer = require("ui/widget/container/rightcontainer")
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")
local Screen = Device.screen

local Bento = require("trove_bento")
local ui = Bento.ui
local px, icon, text, tappable = ui.px, ui.icon, ui.text, ui.tappable
local BLACK, WHITE, GREY, LIGHT, PALE = ui.BLACK, ui.WHITE, ui.GREY, ui.LIGHT, ui.PALE

local Outline = ui.Box:extend{ thick = 4, color = BLACK, radius = 20 }
function Outline:paintTo(bb, x, y)
    bb:paintBorder(x, y, self.width, self.height, self.thick, self.color, self.radius)
end

local Dot = ui.Box:extend{}
function Dot:paintTo(bb, x, y)
    local r = math.floor(self.width / 2)
    bb:paintCircle(x + r, y + r, r, WHITE)
    bb:paintCircle(x + r, y + r, r, BLACK, math.max(2, px(2)))
end

local function pill(label, w, h, dark, on_tap, dim)
    local color = dim and LIGHT or BLACK
    local f = FrameContainer:new{ bordersize = dark and 0 or px(2), color = color, background = dark and BLACK or WHITE,
        radius = ui.round(math.floor(h / 2)), padding = 0,
        CenterContainer:new{ dimen = Geom:new{ w = w - (dark and 0 or 2 * px(2)), h = h - (dark and 0 or 2 * px(2)) },
            label and text(label, 17, { bold = true, color = dark and WHITE or (dim and LIGHT or BLACK), max_width = w - px(16) }) } }
    if dim then return f end
    return tappable(f, on_tap)
end

--- A tile in the editor: tapping its ✕ corner removes it, anywhere else selects it.
local TileTap = InputContainer:extend{ on_select = nil, on_remove = nil, close_box = nil }
function TileTap:init()
    local sz = self[1]:getSize()
    self.dimen = Geom:new{ w = sz.w, h = sz.h }
    self.ges_events = { Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } } }
end
function TileTap:onTap(_, ges)
    local cb = self.close_box
    if cb and ges and ges.pos and self.dimen.x then
        local rx, ry = ges.pos.x - self.dimen.x, ges.pos.y - self.dimen.y
        if rx >= cb.x and rx <= cb.x + cb.w and ry >= cb.y and ry <= cb.y + cb.h then
            if self.on_remove then self.on_remove() end
            return true
        end
    end
    if self.on_select then self.on_select() end
    return true
end

-- The picker ------------------------------------------------------------------------------

local TABS = {
    { key = "new", label = _("Not on Home") },
    { key = "reading", label = _("Reading") },
    { key = "stats", label = _("Stats") },
    { key = "library", label = _("Library") },
    { key = "device", label = _("Device") },
    { key = "decor", label = _("Decor") },
}

local AddSheet = InputContainer:extend{ editor = nil, tab = "new", page = 1 }

function AddSheet:init()
    self.dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.ges_events = {
        TapOutside = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        Swipe = { GestureRange:new{ ges = "swipe", range = function() return self.dimen end } },
    }
    if Device:hasKeys() then self.key_events = { Close = { { Device.input.group.Back } } } end
    self:build()
end

function AddSheet:list()
    local on = {}
    for _i, t in ipairs(self.editor.layout) do on[t.id] = true end
    local out, missing = {}, 0
    for _i, wd in ipairs(Bento.WIDGETS) do
        if not on[wd.id] or wd.id == "spacer" then
            if wd.id ~= "spacer" then missing = missing + 1 end
        end
        if (self.tab == "new" and (not on[wd.id] or wd.id == "spacer")) or wd.cat == self.tab then
            table.insert(out, wd)
        end
    end
    return out, missing
end

function AddSheet:build()
    local W, H = self.dimen.w, self.dimen.h
    local m = px(22)
    local w = W - 2 * m
    Bento.setScale(w)
    local list, missing = self:list()
    local per = 4
    local pages = math.max(1, math.ceil(#list / per))
    if self.page > pages then self.page = pages end

    local close = tappable(FrameContainer:new{ bordersize = px(2), color = BLACK, radius = ui.round(px(26)), padding = px(10),
        icon("close", px(26)) }, function() self:onClose() end)
    local head_left = VerticalGroup:new{ align = "left",
        text(_("Add a widget"), 24, { bold = true }),
        text(string.format(_("%d widgets · %d not on Home"), #Bento.WIDGETS, missing), 15, { color = GREY }) }
    local hh = math.max(head_left:getSize().h, close:getSize().h)
    local head = OverlapGroup:new{ dimen = Geom:new{ w = w, h = hh },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = hh }, head_left },
        RightContainer:new{ dimen = Geom:new{ w = w, h = hh }, close } }

    -- Tabs, the current one bold and underlined.
    local tabs = HorizontalGroup:new{ align = "top" }
    local tab_gap = px(30)
    local total = 0
    for _i, t in ipairs(TABS) do total = total + text(t.label, 16):getSize().w end
    local size = 16
    if total + (#TABS - 1) * tab_gap > w then size = 14 tab_gap = px(18) end
    for i, t in ipairs(TABS) do
        if i > 1 then table.insert(tabs, HorizontalSpan:new{ width = tab_gap }) end
        local on = t.key == self.tab
        local label = text(t.label, size, { bold = on, color = on and BLACK or GREY })
        local cell = VerticalGroup:new{ align = "left", label, VerticalSpan:new{ width = px(8) },
            on and ui.Box:extend{ paintTo = function(this, bb, x, y) bb:paintRect(x, y, this.width, this.height, BLACK) end }:new{
                width = label:getSize().w, height = px(4) } or VerticalSpan:new{ width = px(4) } }
        table.insert(tabs, tappable(cell, function() self.tab = t.key self.page = 1 self:update() end))
    end
    local rule = ui.Box:extend{ paintTo = function(this, bb, x, y) bb:paintRect(x, y, this.width, this.height, LIGHT) end }:new{
        width = w, height = math.max(1, px(1)) }

    -- Four cards: a preview in a pale box, the name, its sizes, a line about it.
    local g = px(22)
    local cw = math.floor((w - g) / 2)
    local ed = self.editor
    local grid = VerticalGroup:new{ align = "left" }
    local row
    local name_h = text("Ag", 18, { bold = true }):getSize().h
    local blurb_h = text("Ag", 15):getSize().h
    local sheet_h = math.floor(H * 0.78)
    local fixed = head:getSize().h + px(26) + tabs:getSize().h + px(22) + px(70) + 2 * m + px(30)
    local card_h = math.floor((sheet_h - fixed - g) / 2)
    local prev_h = px(124)
    for i = 1, per do
        local wd = list[(self.page - 1) * per + i]
        if (i - 1) % 2 == 0 then
            row = HorizontalGroup:new{ align = "top" }
            if i > 1 then table.insert(grid, VerticalSpan:new{ width = g }) end
            table.insert(grid, row)
        else
            table.insert(row, HorizontalSpan:new{ width = g })
        end
        if wd then
            local pw = cw - 2 * px(16)
            local ph = prev_h - 2 * px(14)
            local size = "M"
            local has_m = false
            for _j, s in ipairs(wd.sizes) do if s == "M" then has_m = true end end
            if not has_m then size = wd.sizes[1] end
            local tw = size == "S" and math.min(pw, math.floor(ed.cw)) or math.min(pw, math.floor(2 * ed.cw + ed.g))
            local th = math.min(ph, px(96))
            Bento.setEdit(true)
            local ok_p, preview = pcall(Bento.render, ed.b, wd.id, tw, th)
            Bento.setEdit(false)
            if not ok_p then preview = text(wd.name, 15) end
            local box = FrameContainer:new{ bordersize = 0, background = PALE, radius = ui.round(px(18)), padding = 0,
                CenterContainer:new{ dimen = Geom:new{ w = cw, h = prev_h }, preview } }
            local chips = HorizontalGroup:new{ align = "center" }
            for _j, s in ipairs({ "L", "M", "S" }) do
                for _k, a in ipairs(wd.sizes) do
                    if a == s then
                        table.insert(chips, HorizontalSpan:new{ width = px(6) })
                        table.insert(chips, FrameContainer:new{ bordersize = px(2), color = GREY, radius = ui.round(px(8)),
                            padding = 0, padding_left = px(6), padding_right = px(6), text(s, 13, { bold = true, color = GREY }) })
                    end
                end
            end
            local nrow = OverlapGroup:new{ dimen = Geom:new{ w = cw, h = name_h },
                LeftContainer:new{ dimen = Geom:new{ w = cw, h = name_h },
                    text(wd.name, 18, { bold = true, max_width = cw - chips:getSize().w - px(8) }) },
                RightContainer:new{ dimen = Geom:new{ w = cw, h = name_h }, chips } }
            local card = VerticalGroup:new{ align = "left", box, VerticalSpan:new{ width = px(12) }, nrow,
                text(wd.blurb, 15, { color = GREY, max_width = cw }) }
            table.insert(row, tappable(card, function() self:pick(wd) end))
        else
            table.insert(row, HorizontalSpan:new{ width = cw })
        end
    end
    if #list == 0 then
        grid = CenterContainer:new{ dimen = Geom:new{ w = w, h = 2 * card_h }, text(_("They're all on Home already."), 16, { color = GREY }) }
    end

    local function arrow(name, on, delta)
        local f = FrameContainer:new{ bordersize = 0, padding = px(10), padding_left = px(20), padding_right = px(20),
            on and icon(name, px(22)) or HorizontalSpan:new{ width = px(22) } }
        if not on then return f end
        return tappable(f, function() self.page = self.page + delta self:update() end)
    end
    local pager = CenterContainer:new{ dimen = Geom:new{ w = w, h = px(56) }, HorizontalGroup:new{ align = "center",
        arrow("chevron-left", self.page > 1, -1), HorizontalSpan:new{ width = px(30) },
        text(string.format(_("%d of %d"), self.page, pages), 17, { bold = true }), HorizontalSpan:new{ width = px(30) },
        arrow("chevron", self.page < pages, 1) } }

    local body = VerticalGroup:new{ align = "left",
        head, VerticalSpan:new{ width = px(26) }, tabs, rule, VerticalSpan:new{ width = px(22) },
        grid, VerticalSpan:new{ width = px(14) }, rule, pager }
    local sheet = FrameContainer:new{ bordersize = px(2), color = BLACK, background = WHITE, radius = ui.round(px(28)),
        padding = m, padding_bottom = m + px(10), margin = 0, width = W + 2 * px(2), body }
    local sh = sheet:getSize().h
    local top = math.max(0, H - sh + px(14))
    self.sheet_dimen = Geom:new{ x = 0, y = top, w = W, h = sh }
    self[1] = VerticalGroup:new{ align = "left", VerticalSpan:new{ width = top },
        sheet }
end

function AddSheet:update()
    self:build()
    UIManager:setDirty(self, "ui")
end

function AddSheet:pick(wd)
    if self.editor:add(wd) then self:onClose() end
end

function AddSheet:onTapOutside(_, ges)
    if self.sheet_dimen and ges.pos and not ges.pos:intersectWith(self.sheet_dimen) then return self:onClose() end
    return true
end

function AddSheet:onSwipe(_, ges)
    if ges.direction == "west" then
        local list = self:list()
        if self.page < math.ceil(#list / 4) then self.page = self.page + 1 self:update() end
    elseif ges.direction == "east" and self.page > 1 then
        self.page = self.page - 1 self:update()
    elseif ges.direction == "south" then
        self:onClose()
    end
    return true
end

function AddSheet:onClose()
    UIManager:close(self, "ui")
    UIManager:setDirty(self.editor, "ui")
    return true
end

-- The editor --------------------------------------------------------------------------------

local TroveEdit = InputContainer:extend{
    name = "trove_edit_home",
    b = nil,          -- the Home `bento` table, for drawing the tiles
    layout = nil,     -- { { id, size }, … }
    on_done = nil,    -- function(layout)
    sel = nil,        -- index of the selected tile
}

function TroveEdit:init()
    self.dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.layout = Bento.clean(self.layout)
    self.ges_events = {
        TapAnywhere = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        HoldAnywhere = { GestureRange:new{ ges = "hold", range = function() return self.dimen end } },
    }
    if Device:hasKeys() then self.key_events = { Close = { { Device.input.group.Back } } } end
    self:build()
end

function TroveEdit:onTapAnywhere(_, ges)
    -- A tap between the tiles (not on the buttons at the bottom): nothing selected.
    if self.sel and ges and ges.pos and self.bar_y and ges.pos.y < self.bar_y then
        self.sel = nil
        self:update()
    end
    return true
end
function TroveEdit:onHoldAnywhere() return true end

function TroveEdit:build()
    local W, H = self.dimen.w, self.dimen.h
    local m = px(22)
    local iw = W - 2 * m
    Bento.setScale(iw)

    local done = pill(_("Done"), px(120), px(50), true, function() self:onClose() end)
    local head_left = VerticalGroup:new{ align = "left",
        text(_("Edit Home"), 26, { bold = true }),
        text(_("Tap a tile to move, resize or remove it"), 15, { color = GREY, max_width = iw - px(150) }) }
    local hh = math.max(head_left:getSize().h, done:getSize().h)
    local head = OverlapGroup:new{ dimen = Geom:new{ w = iw, h = hh },
        LeftContainer:new{ dimen = Geom:new{ w = iw, h = hh }, head_left },
        RightContainer:new{ dimen = Geom:new{ w = iw, h = hh }, done } }

    local bar = self:controls(iw)
    local avail = H - 2 * m - hh - px(20) - bar:getSize().h - px(20)
    self.bar_y = H - m - bar:getSize().h - px(10)
    local spots, grid_m = Bento.grid(iw, avail, self.layout)
    self.cw, self.g = grid_m.cw, grid_m.g
    self.ch = (avail - 5 * grid_m.g) / 6

    local grid = OverlapGroup:new{ dimen = Geom:new{ w = iw, h = avail } }
    local d = px(30)
    for i, t in ipairs(self.layout) do
        local x, y, w, h = Bento.box(spots[i], grid_m)
        Bento.setEdit(true)
        local tile = Bento.render(self.b or {}, t.id, w, h)
        Bento.setEdit(false)
        local over = OverlapGroup:new{ dimen = Geom:new{ w = w, h = h }, tile }
        if self.sel == i then
            table.insert(over, Outline:new{ width = w, height = h, thick = px(6), radius = ui.round(px(18)) })
        end
        local dot = OverlapGroup:new{ dimen = Geom:new{ w = d, h = d }, Dot:new{ width = d, height = d },
            CenterContainer:new{ dimen = Geom:new{ w = d, h = d }, icon("close", px(16)) } }
        dot.overlap_offset = { -px(8), -px(8) }
        table.insert(over, dot)
        local hit = TileTap:new{ over,
            close_box = { x = 0, y = 0, w = d + px(4), h = d + px(4) },
            on_select = function()
                if self.sel == i then self.sel = nil else self.sel = i end
                self:update()
            end,
            on_remove = function() self:remove(i) end }
        hit.overlap_offset = { x, y }
        table.insert(grid, hit)
    end
    if #self.layout == 0 then
        table.insert(grid, CenterContainer:new{ dimen = Geom:new{ w = iw, h = avail },
            text(_("Home is empty. Tap + Add a widget."), 17, { color = GREY }) })
    end

    self[1] = FrameContainer:new{ bordersize = 0, background = WHITE, padding = m, margin = 0,
        width = W, height = H,
        VerticalGroup:new{ align = "left", head, VerticalSpan:new{ width = px(20) }, grid, VerticalSpan:new{ width = px(20) }, bar } }
end

--- The bottom bar: what to do with the selected tile, or + Add and Reset.
function TroveEdit:controls(iw)
    local bh = px(54)
    local add = pill("+ " .. _("Add a widget"), px(250), bh, true, function() self:showAdd() end)
    local sel = self.sel and self.layout[self.sel]
    if not sel then
        local reset = pill(_("Reset"), px(130), bh, false, function()
            self.layout = Bento.clean(nil)
            self.sel = nil
            self:update()
        end)
        return OverlapGroup:new{ dimen = Geom:new{ w = iw, h = bh },
            LeftContainer:new{ dimen = Geom:new{ w = iw, h = bh }, add },
            CenterContainer:new{ dimen = Geom:new{ w = iw + px(110), h = bh },
                text(string.format(_("%d tiles"), #self.layout), 15, { color = GREY }) },
            RightContainer:new{ dimen = Geom:new{ w = iw, h = bh }, reset } }
    end
    local wd = Bento.BY_ID[sel.id]
    local i = self.sel
    local gap = px(10)
    local earlier = pill("‹", px(64), bh, false, function() self:move(-1) end, i <= 1)
    local later = pill("›", px(64), bh, false, function() self:move(1) end, i >= #self.layout)
    local sizes = HorizontalGroup:new{ align = "center" }
    for _j, s in ipairs({ "S", "M", "L" }) do
        local allowed = false
        for _k, a in ipairs(wd.sizes) do if a == s then allowed = true end end
        if #sizes > 0 then table.insert(sizes, HorizontalSpan:new{ width = px(6) }) end
        if sel.size == s then
            table.insert(sizes, pill(s, px(56), bh, true, nil))
        else
            table.insert(sizes, pill(s, px(56), bh, false, function() self:resize(s) end, not allowed))
        end
    end
    local remove = pill(_("Remove"), px(120), bh, false, function() self:remove(i) end)
    local right = HorizontalGroup:new{ align = "center", earlier, HorizontalSpan:new{ width = gap }, later,
        HorizontalSpan:new{ width = gap * 2 }, sizes, HorizontalSpan:new{ width = gap * 2 }, remove }
    local lw = iw - right:getSize().w - px(12)
    local label = VerticalGroup:new{ align = "left",
        text(wd.name, 17, { bold = true, max_width = math.max(px(40), lw) }),
        text(string.format(_("Tile %d of %d"), i, #self.layout), 13, { color = GREY, max_width = math.max(px(40), lw) }) }
    return OverlapGroup:new{ dimen = Geom:new{ w = iw, h = bh },
        LeftContainer:new{ dimen = Geom:new{ w = iw, h = bh }, label },
        RightContainer:new{ dimen = Geom:new{ w = iw, h = bh }, right } }
end

function TroveEdit:update()
    self:build()
    UIManager:setDirty(self, "ui")
end

local function full()
    Notification:notify(_("No room on Home. Make a tile smaller or remove one first."))
end

function TroveEdit:move(delta)
    local i = self.sel
    local j = i and i + delta
    if not i or j < 1 or j > #self.layout then return end
    self.layout[i], self.layout[j] = self.layout[j], self.layout[i]
    self.sel = j
    self:update()
end

function TroveEdit:resize(size)
    local t = self.sel and self.layout[self.sel]
    if not t then return end
    local old = t.size
    t.size = size
    if not Bento.fits(self.layout) then
        t.size = old
        return full()
    end
    self:update()
end

function TroveEdit:remove(i)
    table.remove(self.layout, i)
    self.sel = nil
    self:update()
end

--- Adds a widget at its usual size, or a smaller one if that doesn't fit.
function TroveEdit:add(wd)
    local tries = {}
    for _i, s in ipairs(wd.sizes) do table.insert(tries, s) end
    table.sort(tries, function(a, b2)
        if a == wd.sizes[1] then return true end
        if b2 == wd.sizes[1] then return false end
        local area = { S = 1, M = 2, L = 4 }
        return area[a] < area[b2]
    end)
    for _i, s in ipairs(tries) do
        table.insert(self.layout, { id = wd.id, size = s })
        if Bento.fits(self.layout) then
            self.sel = #self.layout
            self:update()
            return true
        end
        table.remove(self.layout)
    end
    full()
    return false
end

function TroveEdit:showAdd()
    UIManager:show(AddSheet:new{ editor = self })
end

function TroveEdit:onClose()
    UIManager:close(self, "ui")
    if self.on_done then self.on_done(self.layout) end
    return true
end

function TroveEdit:onShow() UIManager:setDirty(self, "full") end

return TroveEdit
