--[[ Trove Home, page 1, the "Shelves" layout: plain lines instead of tiles.

      Today   Past 7 days   Day streak   Library   On device
      12 min     2h 50m          4          67          3
    ───────────────────────────────────────────────────────
    CONTINUE READING                                   ‹  ›
    ┌──────────────────────────┐ ┌──────────────────────────┐
    │ ▢  Title                 │ │ ▢  Title                 │
    │    Author     83% ━━━━░  │ │    Author     36% ━━░░░  │
    └──────────────────────────┘ └──────────────────────────┘
    DISCOVER                                        ⤮  ‹  ›
    [c] [c] [c] [c] [c]
    BROWSE
    In progress     On device  3   Libraries
    All books       Authors        Series
    Shelves         Want to read   Highlights

Built from the same `bento` table as the tiles (trove_bento.lua), plus
b.classic = { stats, continue, discover, browse } that main.lua fills in.
]]
local CenterContainer = require("ui/widget/container/centercontainer")
local FrameContainer = require("ui/widget/container/framecontainer")
local Geom = require("ui/geometry")
local HorizontalGroup = require("ui/widget/horizontalgroup")
local HorizontalSpan = require("ui/widget/horizontalspan")
local ImageWidget = require("ui/widget/imagewidget")
local LeftContainer = require("ui/widget/container/leftcontainer")
local OverlapGroup = require("ui/widget/overlapgroup")
local RightContainer = require("ui/widget/container/rightcontainer")
local TextBoxWidget = require("ui/widget/textboxwidget")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")

local Bento = require("trove_bento")
local ui = Bento.ui
local px, icon, text, tappable = ui.px, ui.icon, ui.text, ui.tappable
local BLACK, WHITE, GREY, LIGHT = ui.BLACK, ui.WHITE, ui.GREY, ui.LIGHT

local Rect = ui.Box:extend{ color = BLACK }
function Rect:paintTo(bb, x, y) bb:paintRect(x, y, self.width, self.height, self.color) end

local function hline(w, color, h) return Rect:new{ width = w, height = h or math.max(1, px(1)), color = color or LIGHT } end

local function cover(path, w, h, title)
    local b = math.max(1, px(1))
    local inner
    if path then
        local ok, img = pcall(ImageWidget.new, ImageWidget,
            { file = path, width = w - 2 * b, height = h - 2 * b, scale_factor = 0 })
        if ok then inner = img end
    end
    inner = inner or TextBoxWidget:new{ text = title or "", face = ui.face("cfont", 13), width = w - px(10),
        alignment = "center", bgcolor = LIGHT }
    return FrameContainer:new{ padding = 0, bordersize = b, color = GREY, background = LIGHT, width = w, height = h,
        CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b, h = h - 2 * b }, inner } }
end

local Classic = {}

--- "CONTINUE READING" with a short black underline, and arrows on the right.
local function section(title, w, right)
    local label = text(title:upper(), 16, { bold = true })
    local hh = label:getSize().h + px(8)
    local row = OverlapGroup:new{ dimen = Geom:new{ w = w, h = hh },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = hh }, label } }
    if right then table.insert(row, RightContainer:new{ dimen = Geom:new{ w = w, h = hh }, right }) end
    return VerticalGroup:new{ align = "left", row,
        OverlapGroup:new{ dimen = Geom:new{ w = w, h = px(4) },
            VerticalGroup:new{ VerticalSpan:new{ width = px(3) }, hline(w) },
            Rect:new{ width = label:getSize().w + px(12), height = px(4) } } }
end

--- ‹ › page arrows for a carousel; `state` holds the page.
local function arrows(state, key, pages, redraw, extra)
    local row = HorizontalGroup:new{ align = "center" }
    if extra then
        table.insert(row, extra)
        table.insert(row, HorizontalSpan:new{ width = px(26) })
    end
    if pages <= 1 then return #row > 0 and row or nil end
    local p = state[key] or 1
    local function arrow(name, on, delta)
        local w = FrameContainer:new{ bordersize = 0, padding = px(6), padding_left = px(14), padding_right = px(14),
            on and icon(name, px(18)) or HorizontalSpan:new{ width = px(18) } }
        if not on then return w end
        return tappable(w, function()
            state[key] = p + delta
            if redraw then redraw() end
        end)
    end
    table.insert(row, arrow("chevron-left", p > 1, -1))
    table.insert(row, arrow("chevron", p < pages, 1))
    return row
end

function Classic.stats(c, w)
    local cells = c.stats or {}
    local n = math.max(1, #cells)
    local cw = math.floor(w / n)
    local row = HorizontalGroup:new{ align = "center" }
    local h = px(78)
    for i, s in ipairs(cells) do
        if i > 1 then table.insert(row, Rect:new{ width = math.max(1, px(1)), height = px(44), color = LIGHT }) end
        local cell = CenterContainer:new{ dimen = Geom:new{ w = cw - (i > 1 and math.max(1, px(1)) or 0), h = h },
            VerticalGroup:new{ align = "center",
                text(s.value, 22, { bold = true, max_width = cw - px(8) }),
                text(s.label:upper(), 12, { color = GREY, max_width = cw - px(8) }) } }
        table.insert(row, tappable(cell, s.on_tap))
    end
    return VerticalGroup:new{ align = "left", hline(w), row, hline(w) }
end

function Classic.continueRow(b, c, w, h)
    local list = c.continue or {}
    local per = 2
    local pages = math.max(1, math.ceil(#list / per))
    b.state = b.state or {}
    if (b.state.cont or 1) > pages then b.state.cont = pages end
    local p = b.state.cont or 1
    local head = section(_("Continue reading"), w, arrows(b.state, "cont", pages, b.redraw))
    local gap = px(14)
    local cw = math.floor((w - gap) / 2)
    local row = HorizontalGroup:new{ align = "top" }
    if #list == 0 then
        table.insert(row, CenterContainer:new{ dimen = Geom:new{ w = w, h = h },
            text(_("Nothing in progress. Pick something from Discover."), 16, { color = GREY }) })
    end
    for i = 1, per do
        local e = list[(p - 1) * per + i]
        if e then
            if i > 1 then table.insert(row, HorizontalSpan:new{ width = gap }) end
            local pad = px(8)
            local ih = h - 2 * pad - 2
            local cov_w = math.floor(ih / 1.45)
            local tw = cw - 2 * pad - cov_w - px(14) - 2 * math.max(1, px(1))
            local pct = e.progress or 0
            local info = VerticalGroup:new{ align = "left",
                TextBoxWidget:new{ text = e.title or "", face = ui.face("cfont", 17), bold = true, width = tw,
                    height = math.floor(ih * 0.5), height_overflow_show_ellipsis = true },
                text(e.authors or e.subtitle or "", 14, { max_width = tw }) }
            local bottom = VerticalGroup:new{ align = "left",
                text(string.format(_("%d%% read"), math.floor(pct + 0.5)), 12, { color = GREY }),
                VerticalSpan:new{ width = px(4) },
                ui.Bar:new{ width = tw, height = px(6), percentage = pct / 100 } }
            local right = VerticalGroup:new{ align = "left", info,
                VerticalSpan:new{ width = math.max(0, ih - info:getSize().h - bottom:getSize().h) }, bottom }
            local card = FrameContainer:new{ bordersize = math.max(1, px(1)), color = GREY, padding = pad, radius = px(12),
                HorizontalGroup:new{ align = "top", cover(e.cover, cov_w, ih, e.title), HorizontalSpan:new{ width = px(14) },
                    right } }
            table.insert(row, tappable(card, e.on_tap, e.on_hold))
        end
    end
    return VerticalGroup:new{ align = "left", head, VerticalSpan:new{ width = px(12) }, row }
end

function Classic.discoverRow(b, c, w, h)
    local list = c.discover or {}
    local per = 5
    local pages = math.max(1, math.ceil(#list / per))
    b.state = b.state or {}
    if (b.state.disc or 1) > pages then b.state.disc = pages end
    local p = b.state.disc or 1
    local shuffle = c.on_shuffle and tappable(icon("shuffle", px(22)), c.on_shuffle) or nil
    local head = section(_("Discover"), w, arrows(b.state, "disc", pages, b.redraw, shuffle))
    local gap = px(10)
    local cw = math.floor((w - (per - 1) * gap) / per)
    local ch = math.min(h, math.floor(cw * 1.48))
    cw = math.min(cw, math.floor(ch / 1.48))
    gap = math.floor((w - per * cw) / (per - 1))
    local row = HorizontalGroup:new{ align = "top" }
    for i = 1, per do
        local e = list[(p - 1) * per + i]
        if e then
            if i > 1 then table.insert(row, HorizontalSpan:new{ width = gap }) end
            table.insert(row, tappable(cover(e.cover, cw, ch, e.title), e.on_tap, e.on_hold))
        end
    end
    if #list == 0 then table.insert(row, text(_("Nothing here yet."), 16, { color = GREY })) end
    return VerticalGroup:new{ align = "left", head, VerticalSpan:new{ width = px(12) }, row }
end

function Classic.browse(c, w)
    local cells = c.browse or {}
    local cols = 3
    local gap = px(24)
    local cw = math.floor((w - (cols - 1) * gap) / cols)
    local rh = px(46)
    local grid = VerticalGroup:new{ align = "left" }
    for r = 1, math.ceil(#cells / cols) do
        local row = HorizontalGroup:new{ align = "top" }
        for k = 1, cols do
            local cell = cells[(r - 1) * cols + k]
            if k > 1 then table.insert(row, HorizontalSpan:new{ width = gap }) end
            if cell then
                local line = OverlapGroup:new{ dimen = Geom:new{ w = cw, h = rh },
                    LeftContainer:new{ dimen = Geom:new{ w = cw, h = rh }, HorizontalGroup:new{ align = "center",
                        icon(cell.icon, px(22)), HorizontalSpan:new{ width = px(14) },
                        text(cell.label, 18, { max_width = cw - px(36) - (cell.count and px(40) or 0) }) } } }
                if cell.count then
                    table.insert(line, RightContainer:new{ dimen = Geom:new{ w = cw - px(8), h = rh },
                        text(tostring(cell.count), 16, { color = GREY }) })
                end
                table.insert(row, tappable(VerticalGroup:new{ align = "left", line, hline(cw) }, cell.on_tap))
            else
                table.insert(row, HorizontalSpan:new{ width = cw })
            end
        end
        table.insert(grid, row)
        table.insert(grid, VerticalSpan:new{ width = px(4) })
    end
    return VerticalGroup:new{ align = "left", section(_("Browse"), w), VerticalSpan:new{ width = px(6) }, grid }
end

function Classic.build(b, w, avail)
    Bento.setScale(w)
    local c = b.classic or {}
    local stats = Classic.stats(c, w)
    local browse = Classic.browse(c, w)
    local gap = px(22)
    local head_h = section("Ag", w):getSize().h + px(12)
    local left = avail - stats:getSize().h - browse:getSize().h - 3 * gap - 2 * head_h
    local cont_h = math.max(px(110), math.min(px(150), math.floor(left * 0.38)))
    local disc_h = left - cont_h - px(4)
    return VerticalGroup:new{ align = "left",
        stats, VerticalSpan:new{ width = gap },
        Classic.continueRow(b, c, w, cont_h), VerticalSpan:new{ width = gap },
        Classic.discoverRow(b, c, w, disc_h), VerticalSpan:new{ width = gap },
        browse }
end

return Classic
