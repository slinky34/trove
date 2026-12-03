--[[ Trove Home: a full-screen home for KOReader.

    ┌ 9:41                       Wi-Fi · 82% ┐   status bar
    │ Good evening                     1 / 2 │   greeting + page
    │ Continue reading                       │
    │ [cover] [cover] [cover] [cover]        │   one row per section
    │ New chapters                           │
    │ [cover] [cover] [cover] [cover]        │
    ├────────────────────────────────────────┤
    │ Home  Library  Search  History  Trove  │   tab bar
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
local RightContainer = require("ui/widget/container/rightcontainer")
local Size = require("ui/size")
local TextBoxWidget = require("ui/widget/textboxwidget")
local TextWidget = require("ui/widget/textwidget")
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")
local Screen = Device.screen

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
                    background = Blitbuffer.COLOR_BLACK, bordersize = 0, radius = Screen:scaleBySize(10),
                    padding = Screen:scaleBySize(3), padding_left = Screen:scaleBySize(7), padding_right = Screen:scaleBySize(7),
                    TextWidget:new{ text = self.entry.badge, face = Font:getFace("smallinfofont", 13), fgcolor = Blitbuffer.COLOR_WHITE },
                },
            },
        }
        stack = { stack }
    end
    self[1] = VerticalGroup:new{
        align = "left",
        stack[1],
        VerticalSpan:new{ width = Screen:scaleBySize(6) },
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

-- A tappable section title -----------------------------------------------------

local SectionTitle = InputContainer:extend{ text = nil, width = nil, on_tap = nil }

function SectionTitle:init()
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
    message = nil,    -- shown under the greeting (offline, errors)
    tabs = nil,       -- { { text, callback } }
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
    local section_h = Screen:scaleBySize(40) + cover_h + Screen:scaleBySize(54)
    local avail = H - status_h - head_h - nav_h
    local per_page = math.max(1, math.floor(avail / section_h))
    return {
        W = W, H = H, margin = margin, gap = gap, cols = cols, cover_w = cover_w, cover_h = cover_h,
        status_h = status_h, head_h = head_h, nav_h = nav_h, avail = avail, per_page = per_page,
    }
end

function TroveHome:pageCount()
    local L = self:layout()
    return math.max(1, math.ceil(#(self.sections or {}) / L.per_page))
end

function TroveHome:build()
    local L = self:layout()
    local pages = self:pageCount()
    if self.page > pages then self.page = pages end
    local inner_w = L.W - 2 * L.margin

    local status = OverlapGroup:new{
        dimen = Geom:new{ w = inner_w, h = L.status_h },
        LeftContainer:new{ dimen = Geom:new{ w = inner_w, h = L.status_h },
            TextWidget:new{ text = os.date("%H:%M"), face = Font:getFace("smallinfofont", 15) } },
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
    if self.message and self.sections and #self.sections > 0 then
        table.insert(body, TextBoxWidget:new{ text = self.message, face = Font:getFace("cfont", 15),
            width = inner_w, fgcolor = Blitbuffer.COLOR_DARK_GRAY })
        table.insert(body, VerticalSpan:new{ width = Screen:scaleBySize(6) })
    end
    local first = (self.page - 1) * L.per_page + 1
    for i = first, math.min(#(self.sections or {}), first + L.per_page - 1) do
        local section = self.sections[i]
        table.insert(body, SectionTitle:new{ text = section.title, width = inner_w, on_tap = section.on_more })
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
            table.insert(row, CoverTile:new{ entry = section.entries[j], width = L.cover_w, height = L.cover_h })
        end
        table.insert(body, row)
        table.insert(body, VerticalSpan:new{ width = Screen:scaleBySize(14) })
    end
    if not self.sections or #self.sections == 0 then
        table.insert(body, CenterContainer:new{
            dimen = Geom:new{ w = inner_w, h = L.avail },
            TextBoxWidget:new{ text = self.message or _("Connect to Trove from the Trove tab to see your library here."),
                face = Font:getFace("cfont", 20), width = inner_w - Screen:scaleBySize(40), alignment = "center" },
        })
    end

    local tabs = HorizontalGroup:new{}
    local tab_w = math.floor(L.W / math.max(1, #self.tabs))
    for _, t in ipairs(self.tabs or {}) do
        table.insert(tabs, Button:new{
            text = t.text, width = tab_w, bordersize = 0, margin = 0, radius = 0,
            text_font_bold = t.active or false, text_font_size = 17,
            callback = t.callback, show_parent = self,
        })
    end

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
return TroveHome
