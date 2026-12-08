--[[ A book's own page.

    ‹  ⌂                                   wifi ▭ 17:47  ⋯
    ┌──────┐  The Silent Tide
    │      │  Iris Vale
    │ cover│  2019 · Gollancz · 320 pages
    │      │  ★ ★ ★ ★ ☆  4/5
    │      │  (Thriller) (Sea)
    │      │  41% · Today                 Reading ▾
    │      │  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
    └──────┘  [        Continue reading         ]
    The description, cut to fit (tap for all of it)…
    Similar books   More by author   More in series
    ‹ ▢ ▢ ▢ ▢ ›

Everything comes in as `book`, made by Trove:showBook:
  title, authors, meta, rating, on_rate(n), tags, status, on_status, pct, progress_note,
  primary = { text, callback }, cover, description, on_more,
  tabs = { { label, load = fn() -> entries } }   (entries as for TroveGrid)
]]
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

local Rect = ui.Box:extend{ color = BLACK }
function Rect:paintTo(bb, x, y) bb:paintRect(x, y, self.width, self.height, self.color) end

local function cover(path, w, h, title)
    local b = math.max(1, px(1))
    local inner
    if path then
        local ok, img = pcall(ImageWidget.new, ImageWidget,
            { file = path, width = w - 2 * b, height = h - 2 * b, scale_factor = 0 })
        if ok then inner = img end
    end
    local bg = ui.folio() and ui.PALE or LIGHT
    inner = inner or TextBoxWidget:new{ text = title or "", face = ui.face("serif", 16), width = w - px(16),
        alignment = "center", bgcolor = bg }
    local frame = FrameContainer:new{ padding = 0, bordersize = b, color = ui.folio() and BLACK or GREY, background = bg, width = w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b, h = h - 2 * b }, inner } }
    if not ui.folio() or w < px(120) then return frame end
    -- The folio look: the book stands a little off the page, with a solid shadow.
    local off = px(6)
    local shadow = Rect:new{ width = w, height = h }
    shadow.overlap_offset = { off, off }
    return OverlapGroup:new{ dimen = Geom:new{ w = w, h = h }, shadow, frame }
end

local function textbox(t, size, width, opts)
    opts = opts or {}
    local bold = opts.bold
    if ui.folio() and opts.font == "tfont" then bold = false end
    return TextBoxWidget:new{ text = t or "", face = ui.face(opts.font or "cfont", size), bold = bold,
        width = width, height = opts.height, height_overflow_show_ellipsis = opts.height and true or nil,
        fgcolor = opts.color or BLACK, alignment = opts.align or "left" }
end

local TroveBook = InputContainer:extend{
    name = "trove_book",
    covers_fullscreen = true,
    book = nil,
    on_home = nil,
    on_close = nil,
    tab = 1,
    shelf_page = 1,
}

function TroveBook:init()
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
    self.loaded = {}
    self:pickFirstTab()
    self:build()
end

--- Start on the first tab that has something in it.
function TroveBook:pickFirstTab()
    local tabs = self.book.tabs or {}
    for i = 1, #tabs do
        if #self:entries(i) > 0 then self.tab = i return end
    end
    self.tab = 1
end

function TroveBook:entries(i)
    local t = (self.book.tabs or {})[i]
    if not t then return {} end
    if self.loaded[i] == nil then
        local ok, list = pcall(t.load)
        self.loaded[i] = ok and list or {}
    end
    return self.loaded[i]
end

function TroveBook:header(w, h)
    local b = self.book
    local left = HorizontalGroup:new{ align = "center",
        tappable(FrameContainer:new{ bordersize = 0, padding = px(6), padding_left = 0, icon("chevron-left", px(30)) },
            function() self:onClose() end),
        HorizontalSpan:new{ width = px(24) },
    }
    if self.on_home then
        table.insert(left, tappable(FrameContainer:new{ bordersize = 0, padding = px(6), icon("home", px(30)) },
            function() self:onClose() self.on_home() end))
    end
    local right = Bento.status(nil, nil)
    if b.on_more then
        table.insert(right, HorizontalSpan:new{ width = px(16) })
        table.insert(right, tappable(icon("more", px(30)), b.on_more))
    end
    return OverlapGroup:new{ dimen = Geom:new{ w = w, h = h },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = h }, left },
        RightContainer:new{ dimen = Geom:new{ w = w, h = h }, right } }
end

function TroveBook:stars(size)
    local b = self.book
    local row = HorizontalGroup:new{ align = "center" }
    local r = b.rating or 0
    for n = 1, 5 do
        local star = icon(n <= r and "star-fill" or "star", px(size))
        table.insert(row, tappable(FrameContainer:new{ bordersize = 0, padding = 0, padding_right = px(12), star },
            function() if b.on_rate then b.on_rate(n) end end))
    end
    if r > 0 then
        table.insert(row, HorizontalSpan:new{ width = px(6) })
        table.insert(row, text(string.format("%d/5", r), 16))
    else
        table.insert(row, HorizontalSpan:new{ width = px(6) })
        table.insert(row, text(_("Tap to rate"), 15, { color = GREY }))
    end
    return row
end

function TroveBook:tags(w)
    if ui.folio() then
        -- Small capitals in a line, like a catalogue entry.
        local list = {}
        for i, t in ipairs(self.book.tags or {}) do
            if i > 5 then break end
            table.insert(list, t:upper())
        end
        return text(table.concat(list, "  ·  "), 13, { bold = true, color = GREY, max_width = w })
    end
    local row = HorizontalGroup:new{ align = "center" }
    local used = 0
    for i, t in ipairs(self.book.tags or {}) do
        local pill = FrameContainer:new{ bordersize = px(2), color = BLACK, radius = ui.round(px(10)),
            padding = px(4), padding_left = px(12), padding_right = px(12),
            text(t:upper(), 13, { bold = true, max_width = w - px(30) }) }
        local pw = pill:getSize().w + (i > 1 and px(12) or 0)
        if used + pw > w then break end
        if i > 1 then table.insert(row, HorizontalSpan:new{ width = px(12) }) end
        table.insert(row, pill)
        used = used + pw
        if i >= 4 then break end
    end
    return row
end

function TroveBook:details(w, h)
    local b = self.book
    local col = VerticalGroup:new{ align = "left",
        textbox(b.title, 25, w, { font = "tfont", bold = true, height = px(80) }),
    }
    -- Pull the title box up to what it actually needs.
    local tb = textbox(b.title, 25, w, { font = "tfont", bold = true })
    if tb:getSize().h < px(80) then col[1] = tb end
    if b.authors and b.authors ~= "" then
        table.insert(col, VerticalSpan:new{ width = px(4) })
        table.insert(col, text(b.authors, 19, { serif = true, max_width = w }))
    end
    if b.meta and b.meta ~= "" then
        table.insert(col, VerticalSpan:new{ width = px(4) })
        table.insert(col, text(b.meta, 16, { color = GREY, max_width = w }))
    end
    table.insert(col, VerticalSpan:new{ width = px(14) })
    table.insert(col, self:stars(30))
    if b.tags and #b.tags > 0 then
        table.insert(col, VerticalSpan:new{ width = px(14) })
        table.insert(col, self:tags(w))
    end
    -- Bottom part, pinned to the cover's bottom edge: progress, status, the button.
    local status = tappable(HorizontalGroup:new{ align = "center",
        text(b.status or _("Unread"), 17, { bold = true }), HorizontalSpan:new{ width = px(6) },
        icon("caret", px(16)) }, function() if b.on_status then b.on_status() end end)
    local note = text(b.progress_note or "", 16, { max_width = w - status:getSize().w - px(20) })
    local sh = math.max(status:getSize().h, note:getSize().h)
    local line = OverlapGroup:new{ dimen = Geom:new{ w = w, h = sh },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = sh }, note },
        RightContainer:new{ dimen = Geom:new{ w = w, h = sh }, status } }
    local button
    if b.primary then
        local bh = px(54)
        if ui.folio() then
            local TextWidget = require("ui/widget/textwidget")
            button = tappable(FrameContainer:new{ bordersize = 0, radius = 0, padding = 0, background = BLACK,
                CenterContainer:new{ dimen = Geom:new{ w = w, h = bh },
                    HorizontalGroup:new{ align = "center",
                        b.primary.read and icon("ribbon-white", px(20)) or HorizontalSpan:new{ width = 0 },
                        HorizontalSpan:new{ width = b.primary.read and px(12) or 0 },
                        TextWidget:new{ text = b.primary.text:upper(), face = ui.face("cfont", 17), bold = true,
                            fgcolor = WHITE, max_width = w - px(60) } } } }, b.primary.callback)
        else
        button = tappable(FrameContainer:new{ bordersize = px(3), color = BLACK, radius = ui.round(px(4)), padding = 0,
            background = WHITE,
            CenterContainer:new{ dimen = Geom:new{ w = w - 2 * px(3), h = bh },
                text(b.primary.text, 19, { bold = true, max_width = w - px(30) }) } }, b.primary.callback)
        end
    end
    local bottom = VerticalGroup:new{ align = "left", line, VerticalSpan:new{ width = px(8) },
        ui.Bar:new{ width = w, height = px(8), percentage = (b.pct or 0) / 100 } }
    if button then
        table.insert(bottom, VerticalSpan:new{ width = px(16) })
        table.insert(bottom, button)
    end
    local free = h - col:getSize().h - bottom:getSize().h
    -- Short of room, the column runs a little past the cover's bottom edge.
    return VerticalGroup:new{ align = "left", col, VerticalSpan:new{ width = math.max(px(10), free) }, bottom }
end

function TroveBook:tabRow(w)
    local tabs = self.book.tabs or {}
    if #tabs == 0 then return nil end
    local cw = math.floor(w / #tabs)
    local row = HorizontalGroup:new{ align = "bottom" }
    for i, t in ipairs(tabs) do
        local on = i == self.tab
        local cell = VerticalGroup:new{ align = "center",
            CenterContainer:new{ dimen = Geom:new{ w = cw, h = px(40) },
                text(t.label:upper(), 15, { bold = on, color = on and BLACK or GREY, max_width = cw - px(10) }) },
            on and Rect:new{ width = cw, height = px(4) } or VerticalGroup:new{
                VerticalSpan:new{ width = px(4) - math.max(1, px(1)) },
                Rect:new{ width = cw, height = math.max(1, px(1)), color = LIGHT } } }
        table.insert(row, tappable(cell, function()
            if self.tab ~= i then
                self.tab, self.shelf_page = i, 1
                self:refresh()
            end
        end))
    end
    return row
end

function TroveBook:shelf(w, h)
    local list = self:entries(self.tab)
    if #list == 0 then
        return CenterContainer:new{ dimen = Geom:new{ w = w, h = h },
            text(_("Nothing here yet."), 17, { color = GREY }) }
    end
    local arrow_w = px(34)
    local n = 4
    local gap = px(16)
    local cw = math.floor((w - 2 * arrow_w - (n + 1) * gap) / n)
    local ch = math.min(h, math.floor(cw * 1.48))
    cw = math.min(cw, math.floor(ch / 1.48))
    local pages = math.max(1, math.ceil(#list / n))
    if self.shelf_page > pages then self.shelf_page = pages end
    local first = (self.shelf_page - 1) * n
    local row = HorizontalGroup:new{ align = "center" }
    for i = 1, n do
        local e = list[first + i]
        table.insert(row, HorizontalSpan:new{ width = gap })
        if e then
            table.insert(row, tappable(cover(e.cover, cw, ch, e.title), e.on_tap, e.on_hold))
        else
            table.insert(row, HorizontalSpan:new{ width = cw })
        end
    end
    table.insert(row, HorizontalSpan:new{ width = gap })
    local function arrow(name, on, delta)
        local a = CenterContainer:new{ dimen = Geom:new{ w = arrow_w, h = ch },
            on and icon(name, px(22)) or HorizontalSpan:new{ width = px(22) } }
        if not on then return a end
        return tappable(a, function()
            self.shelf_page = self.shelf_page + delta
            self:refresh()
        end)
    end
    return CenterContainer:new{ dimen = Geom:new{ w = w, h = h },
        HorizontalGroup:new{ align = "center",
            arrow("chevron-left", self.shelf_page > 1, -1), row, arrow("chevron", self.shelf_page < pages, 1) } }
end

function TroveBook:build()
    local W, H = self.dimen.w, self.dimen.h
    local margin = px(22)
    local w = W - 2 * margin
    Bento.setScale(w)
    local b = self.book
    local head_h = px(64)
    local cover_w = math.floor(w * 0.31)
    local cover_h = math.floor(cover_w * 1.5)
    local gap = px(24)
    local top = HorizontalGroup:new{ align = "top",
        cover(b.cover, cover_w, cover_h, b.title), HorizontalSpan:new{ width = gap },
        self:details(w - cover_w - gap, cover_h) }

    local tabs = self:tabRow(w)
    local rest = H - head_h - px(10) - top:getSize().h - px(20) - px(16) - px(12)
    local natural = math.floor((w - 2 * px(34) - 5 * px(16)) / 4 * 1.48)
    local shelf_h = tabs and math.min(math.floor(rest * 0.6), natural) or 0
    local tabs_h = tabs and tabs:getSize().h + px(16) or 0
    local desc_h = rest - shelf_h - tabs_h - px(20)
    local body = VerticalGroup:new{ align = "left", top, VerticalSpan:new{ width = px(20) } }
    local desc = b.description and b.description ~= "" and b.description or _("No description.")
    local line_h = textbox("Ag", 17, w, { font = "serif" }):getSize().h
    local lines = math.max(1, math.floor(desc_h / line_h))
    local box = textbox(desc, 17, w, { font = "serif", height = lines * line_h, color = b.description and BLACK or GREY })
    table.insert(body, tappable(box, b.on_description))
    table.insert(body, VerticalSpan:new{ width = math.max(px(10), desc_h - box:getSize().h) })
    if tabs then
        table.insert(body, tabs)
        table.insert(body, VerticalSpan:new{ width = px(16) })
        table.insert(body, self:shelf(w, shelf_h))
    end

    -- Let go of the old screen's images now (their memory is outside Lua's view).
    if self[1] and self[1].free then self[1]:free() end
    require("trove_memory").afterRebuild()
    self[1] = FrameContainer:new{ background = WHITE, bordersize = 0, padding = 0, margin = 0, width = W, height = H,
        VerticalGroup:new{ align = "center",
            CenterContainer:new{ dimen = Geom:new{ w = W, h = head_h }, self:header(w, head_h) },
            VerticalSpan:new{ width = px(10) },
            HorizontalGroup:new{ HorizontalSpan:new{ width = margin },
                VerticalGroup:new{ align = "left", HorizontalSpan:new{ width = w }, body },
                HorizontalSpan:new{ width = margin } } } }
end

--- Show new values (after a rating or status change).
function TroveBook:update(fields)
    for k, v in pairs(fields or {}) do self.book[k] = v end
    self:refresh()
end

function TroveBook:refresh()
    self:build()
    UIManager:setDirty(self, "ui")
end

function TroveBook:onSwipe(_, ges)
    local list = self:entries(self.tab)
    local pages = math.max(1, math.ceil(#list / 4))
    local dir = ges.direction
    local p = self.shelf_page
    if dir == "west" or dir == "north" then p = math.min(pages, p + 1)
    elseif dir == "east" or dir == "south" then p = math.max(1, p - 1) end
    if p ~= self.shelf_page then
        self.shelf_page = p
        self:refresh()
    end
    return true
end
function TroveBook:onNextPage() return self:onSwipe(nil, { direction = "west" }) end
function TroveBook:onPrevPage() return self:onSwipe(nil, { direction = "east" }) end
function TroveBook:onTapAnywhere() return true end
function TroveBook:onHoldAnywhere() return true end

function TroveBook:onClose()
    UIManager:close(self, "full")
    if self.on_close then self.on_close() end
    return true
end

function TroveBook:onShow() UIManager:setDirty(self, "full") end

return TroveBook
