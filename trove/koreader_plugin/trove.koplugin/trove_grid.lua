--[[ A library as a cover grid, with sort and filter, like Trove's web library.

    ┌ ✕  Manga & Manhwa                  2 / 9 ┐
    │ [Sort: Title A–Z] [Filter: Unread] [List] │
    │ [cover] [cover] [cover]                   │
    │ [cover] [cover] [cover]                   │
    └───────────────────────────────────────────┘

Swipe (or page keys) to turn pages. Covers are fetched for the page on screen
only, then cached, so big libraries open fast.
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
local InputContainer = require("ui/widget/container/inputcontainer")
local LeftContainer = require("ui/widget/container/leftcontainer")
local OverlapGroup = require("ui/widget/overlapgroup")
local RightContainer = require("ui/widget/container/rightcontainer")
local TextBoxWidget = require("ui/widget/textboxwidget")
local TextWidget = require("ui/widget/textwidget")
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")
local Screen = Device.screen

local TroveHome = require("trove_home")
local CoverTile = TroveHome.CoverTile

local TroveGrid = InputContainer:extend{
    name = "trove_grid",
    covers_fullscreen = true,
    title = nil,
    subtitle = nil,     -- "120 titles · Unread"
    entries = nil,      -- cover entries (see Trove:entryFor)
    total = nil,        -- how many exist on the server (entries may be fewer)
    load_more = nil,    -- fn() -> appends to entries, returns true if it added any
    resolve = nil,      -- fn(entry): fetch its cover before it's drawn
    toolbar = nil,      -- { { text, callback } }
    cols = nil,
    page = 1,
    on_close = nil,
}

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
    local margin = Screen:scaleBySize(22)
    local gap = Screen:scaleBySize(14)
    local cols = self.cols or (W > H and 6 or (W >= Screen:scaleBySize(560) and 4 or 3))
    local cover_w = math.floor((W - 2 * margin - (cols - 1) * gap) / cols)
    local cover_h = math.floor(cover_w * 1.5)
    local head_h = Screen:scaleBySize(64)
    local bar_h = Screen:scaleBySize(56)
    local probe = CoverTile:new{ entry = { title = "Ag", subtitle = "Ag", progress = 50 }, width = cover_w, height = cover_h }
    local row_h = probe:getSize().h + Screen:scaleBySize(16)
    local avail = H - head_h - bar_h - Screen:scaleBySize(10)
    local rows = math.max(1, math.floor(avail / row_h))
    return { W = W, H = H, margin = margin, gap = gap, cols = cols, cover_w = cover_w, cover_h = cover_h,
        head_h = head_h, bar_h = bar_h, avail = avail, rows = rows, per_page = rows * cols }
end

function TroveGrid:pageCount(L)
    L = L or self:layout()
    local n = math.max(#(self.entries or {}), self.total or 0)
    return math.max(1, math.ceil(n / L.per_page))
end

function TroveGrid:build()
    local L = self:layout()
    local pages = self:pageCount(L)
    if self.page > pages then self.page = pages end
    local inner_w = L.W - 2 * L.margin
    local first = (self.page - 1) * L.per_page + 1
    -- Fetch the next batch from Trove when this page runs past what's loaded.
    while self.load_more and #self.entries < first + L.per_page - 1
        and #self.entries < (self.total or 0) and self.load_more() do end

    local close = Button:new{
        text = "✕", bordersize = 0, text_font_size = 24, width = Screen:scaleBySize(48),
        callback = function() self:onClose() end, show_parent = self,
    }
    local head = OverlapGroup:new{
        dimen = Geom:new{ w = inner_w, h = L.head_h },
        LeftContainer:new{ dimen = Geom:new{ w = inner_w, h = L.head_h },
            HorizontalGroup:new{ align = "center",
                close,
                HorizontalSpan:new{ width = Screen:scaleBySize(6) },
                VerticalGroup:new{ align = "left",
                    TextWidget:new{ text = self.title or "", face = Font:getFace("tfont", 26), bold = true,
                        max_width = inner_w - Screen:scaleBySize(150) },
                    self.subtitle and TextWidget:new{ text = self.subtitle, face = Font:getFace("cfont", 15),
                        fgcolor = Blitbuffer.COLOR_DARK_GRAY, max_width = inner_w - Screen:scaleBySize(150) }
                        or VerticalSpan:new{ width = 0 },
                } } },
        RightContainer:new{ dimen = Geom:new{ w = inner_w, h = L.head_h },
            TextWidget:new{ text = pages > 1 and string.format("%d / %d", self.page, pages) or "",
                face = Font:getFace("smallinfofont", 16), fgcolor = Blitbuffer.COLOR_DARK_GRAY } },
    }

    local bar = HorizontalGroup:new{ align = "center" }
    for i, t in ipairs(self.toolbar or {}) do
        if i > 1 then table.insert(bar, HorizontalSpan:new{ width = Screen:scaleBySize(10) }) end
        table.insert(bar, Button:new{
            text = t.text, radius = Screen:scaleBySize(16), bordersize = Screen:scaleBySize(1),
            text_font_size = 16, padding_h = Screen:scaleBySize(12), callback = t.callback, show_parent = self,
        })
    end

    local body = VerticalGroup:new{ align = "left" }
    if #(self.entries or {}) == 0 then
        table.insert(body, CenterContainer:new{
            dimen = Geom:new{ w = inner_w, h = L.avail },
            TextBoxWidget:new{ text = _("Nothing matches. Try another filter."), face = Font:getFace("cfont", 20),
                width = inner_w - Screen:scaleBySize(40), alignment = "center" },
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
                table.insert(row, CoverTile:new{ entry = e, width = L.cover_w, height = L.cover_h })
                any = true
            end
        end
        if not any then break end
        table.insert(body, row)
        table.insert(body, VerticalSpan:new{ width = Screen:scaleBySize(16) })
    end

    self[1] = FrameContainer:new{
        background = Blitbuffer.COLOR_WHITE, bordersize = 0, padding = 0, margin = 0,
        width = L.W, height = L.H,
        VerticalGroup:new{
            align = "center",
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.head_h }, head },
            CenterContainer:new{ dimen = Geom:new{ w = L.W, h = L.bar_h },
                LeftContainer:new{ dimen = Geom:new{ w = inner_w, h = L.bar_h }, bar } },
            VerticalSpan:new{ width = Screen:scaleBySize(10) },
            HorizontalGroup:new{
                HorizontalSpan:new{ width = L.margin },
                VerticalGroup:new{ align = "left",
                    HorizontalSpan:new{ width = inner_w }, -- keeps the grid flush left
                    body,
                    VerticalSpan:new{ width = math.max(0, L.avail - body:getSize().h) } },
                HorizontalSpan:new{ width = L.margin },
            },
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

function TroveGrid:goPage(delta)
    local pages = self:pageCount()
    local p = math.max(1, math.min(pages, self.page + delta))
    if p ~= self.page then
        self.page = p
        self:build()
        UIManager:setDirty(self, "partial")
    end
    return true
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
