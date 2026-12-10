--[[ Trove Home, page 1: a dashboard of rounded tiles.

    Good afternoon, Name                 wifi 100% 17:42  (search) (menu)
    Monday, 19 October
    ┌──── Continue reading ────┐ ┌ Streak ┐ ┌ actions ┐
    │ cover  Title  ███░ 23%   │ ├ Week  ─┤ ├ Goal ───┤
    │        [ ▶ Resume ]      │ └────────┘ └─────────┘
    ┌ Also reading ── All N › ┐ ┌ Book finished! ──────┐
    │ ▪ title ████░░░ 46%     │ ├ Highlight of the day ┤
    ┌ Discover ─────── ⤮ ─────┐ ┌ Recently added ─ › ──┐
    │ [c] [c] [c]             │ │ [c] [c] [c]          │
    [Library] [Authors] [Series] [On device]

Built by trove_home.lua from the `bento` table main.lua fills in.
]]
local Blitbuffer = require("ffi/blitbuffer")
local CenterContainer = require("ui/widget/container/centercontainer")
local Device = require("device")
local Font = require("ui/font")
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
local TextWidget = require("ui/widget/textwidget")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local Widget = require("ui/widget/widget")
local _ = require("gettext")
local Screen = Device.screen

local ICONS = ((debug.getinfo(1, "S").source or ""):match("^@(.*/)") or "./") .. "icons/"
local BLACK, WHITE = Blitbuffer.COLOR_BLACK, Blitbuffer.COLOR_WHITE
local GREY, LIGHT = Blitbuffer.COLOR_DARK_GRAY, Blitbuffer.COLOR_LIGHT_GRAY
local PALE = Blitbuffer.gray and Blitbuffer.gray(0.08) or Blitbuffer.COLOR_GRAY_E or LIGHT

local function px(n) return Screen:scaleBySize(n) end
-- Text shrinks a little on screens where the tiles come out narrow.
local SCALE = 1
-- Home settings: tile style and interface size. "folio" is Trove's own look:
-- square corners, hairlines, serif titles. "outline", "soft" and "ink" are the
-- older rounded tiles.
local STYLE, SIZE = "folio", 1
local function folio() return STYLE == "folio" end
--- A corner radius. Every look has rounded corners again (the folio look
--- was square for a while; she asked for the curves back).
local function round(r) return r end
local function hair() return math.max(1, math.floor(px(1.5))) end
--- Border width, border colour and background for a plain tile in the chosen style.
local function plain_style()
    if STYLE == "folio" then return hair(), BLACK, WHITE end
    if STYLE == "soft" then return 0, GREY, PALE end
    if STYLE == "ink" then return px(3), BLACK, WHITE end
    return px(2), GREY, WHITE
end
local function fs(size) return math.max(8, math.floor(size * SCALE + 0.5)) end
local SERIF = { [true] = "NotoSerif-Bold.ttf", [false] = "NotoSerif-Regular.ttf" }
local function face(name, size)
    -- Big numbers and titles ("tfont") are set in serif in the folio look.
    if folio() and name == "tfont" then name = SERIF[true] end
    if name == "serif" then name = folio() and SERIF[false] or "cfont" end
    if name == "serif-bold" then name = folio() and SERIF[true] or "tfont" end
    local ok, f = pcall(Font.getFace, Font, name, fs(size))
    return ok and f or Font:getFace("cfont", fs(size))
end

local function italic(size)
    local ok, f = pcall(Font.getFace, Font, "NotoSerif-Italic.ttf", fs(size))
    return ok and f or face("cfont", size)
end

local function icon(name, size)
    return ImageWidget:new{ file = ICONS .. name .. ".svg", width = size, height = size, alpha = true }
end

local function text(t, size, opts)
    opts = opts or {}
    local font, bold = opts.font or "cfont", opts.bold
    -- Titles: serif in the folio look (the serif has a real bold, so no fake one).
    if opts.serif and folio() then font, bold = SERIF[bold and true or false], false end
    if font == "tfont" and folio() then bold = false end
    return TextWidget:new{
        text = t or "", face = face(font, size), bold = bold,
        fgcolor = opts.color or BLACK, max_width = opts.max_width,
    }
end

-- Small painted widgets ------------------------------------------------------------

local Box = Widget:extend{ width = 0, height = 0 }
function Box:getSize() return Geom:new{ w = self.width, h = self.height } end

--- A rounded progress bar, with its own colours (for the black card too).
local Bar = Box:extend{ percentage = 0, bg = LIGHT, fg = BLACK }
function Bar:paintTo(bb, x, y)
    if folio() then
        -- A hairline track with a solid rule for what's read.
        local fw = math.floor(self.width * math.max(0, math.min(1, self.percentage)))
        local t = math.max(1, math.floor(self.height / 3))
        bb:paintRect(x, y + math.floor((self.height - t) / 2), self.width, t, self.bg == LIGHT and GREY or self.bg)
        if fw > 0 then bb:paintRect(x, y, fw, self.height, self.fg) end
        return
    end
    local r = math.floor(self.height / 2)
    bb:paintRoundedRect(x, y, self.width, self.height, self.bg, r)
    local fw = math.floor(self.width * math.max(0, math.min(1, self.percentage)))
    if fw > 0 then bb:paintRoundedRect(x, y, math.max(fw, self.height), self.height, self.fg, r) end
end

--- A row of dots: filled for days you read.
local Dots = Box:extend{ days = nil }
function Dots:paintTo(bb, x, y)
    local n = #self.days
    if n == 0 then return end
    local r = math.floor(self.height / 2)
    local step = (self.width - 2 * r) / math.max(1, n - 1)
    for i, on in ipairs(self.days) do
        local cx = math.floor(x + r + (i - 1) * step)
        if folio() then
            if on then bb:paintRect(cx - r, y, 2 * r, 2 * r, BLACK)
            else bb:paintBorder(cx - r, y, 2 * r, 2 * r, math.max(1, math.floor(r / 3)), GREY) end
        elseif on then
            bb:paintCircle(cx, y + r, r, BLACK)
        else
            bb:paintCircle(cx, y + r, r, GREY, math.max(1, math.floor(r / 3)))
        end
    end
end

--- The week as bars on a baseline (today's bar black, the rest grey).
local Chart = Box:extend{ values = nil }
function Chart:paintTo(bb, x, y)
    local vals = self.values or {}
    local n = #vals
    if n == 0 then return end
    local top = 1
    for _, v in ipairs(vals) do top = math.max(top, v) end
    local slot = self.width / n
    local bw = math.max(2, math.floor(slot * 0.6))
    local base = y + self.height - px(2)
    for i, v in ipairs(vals) do
        local h = math.max(px(3), math.floor((self.height - px(4)) * v / top))
        if v <= 0 then h = px(3) end
        local bx = math.floor(x + (i - 1) * slot + (slot - bw) / 2)
        bb:paintRect(bx, base - h, bw, h, i == n and BLACK or GREY)
    end
    bb:paintRect(x, base, self.width, px(2), BLACK)
end

--- A round button: filled black when on.
local Circle = Box:extend{ on = false }
function Circle:paintTo(bb, x, y)
    local r = math.floor(math.min(self.width, self.height) / 2)
    local cx, cy = x + math.floor(self.width / 2), y + math.floor(self.height / 2)
    if folio() then
        if self.on then bb:paintRect(x, y, self.width, self.height, BLACK)
        else bb:paintBorder(x, y, self.width, self.height, hair(), BLACK) end
        return
    end
    if self.on then bb:paintCircle(cx, cy, r, BLACK) else bb:paintCircle(cx, cy, r, BLACK, math.max(2, px(2))) end
end

-- Tappable tiles ------------------------------------------------------------------------

local Tap = InputContainer:extend{ on_tap = nil, on_hold = nil }
function Tap:init()
    local sz = self[1]:getSize()
    self.dimen = Geom:new{ w = sz.w, h = sz.h }
    self.ges_events = {
        Tap = { GestureRange:new{ ges = "tap", range = function() return self.dimen end } },
        Hold = { GestureRange:new{ ges = "hold", range = function() return self.dimen end } },
    }
end
function Tap:onTap() if self.on_tap then self.on_tap() return true end end
function Tap:onHold() if self.on_hold then self.on_hold() return true end end

-- While Edit Home draws its tiles, nothing inside them reacts to taps.
local EDIT = false

local function tappable(widget, on_tap, on_hold)
    if EDIT or (not on_tap and not on_hold) then return widget end
    return Tap:new{ on_tap = on_tap, on_hold = on_hold, widget }
end

--- Drops lines from the bottom of a column (and of the column at its bottom)
--- until it is no taller than max_h, so a short tile loses its extras, not its numbers.
local function trim(group, max_h)
    for _guard = 1, 30 do
        if group:getSize().h <= max_h or #group <= 1 then return end
        local last = group[#group]
        if getmetatable(last) == VerticalGroup and #last > 1 then
            local before = last:getSize().h
            trim(last, math.max(0, last:getSize().h - (group:getSize().h - max_h)))
            last:resetLayout()
            if last:getSize().h == before then table.remove(group) end
        else
            table.remove(group)
        end
        group:resetLayout()
    end
end

--- A rounded tile exactly w × h, its content at the top left.
local function tile(w, h, content, opts)
    opts = opts or {}
    local pad = opts.pad or px(14)
    if getmetatable(content) == VerticalGroup then
        local bw = plain_style()
        if opts.dark then bw = px(2) elseif opts.pale or opts.border == false then bw = 0 end
        trim(content, h - 2 * bw - pad - px(4))
    end
    local b, color, bg = plain_style()
    if opts.dark then b, color, bg = px(2), BLACK, BLACK
    elseif opts.pale then b, color, bg = 0, GREY, PALE end
    if opts.border == false then b = 0 end
    local frame = FrameContainer:new{
        width = w, height = h, padding = 0, margin = 0, bordersize = b, radius = round(px(18)),
        color = color, background = bg,
        OverlapGroup:new{ dimen = Geom:new{ w = w - 2 * b, h = h - 2 * b },
            HorizontalGroup:new{ HorizontalSpan:new{ width = pad },
                VerticalGroup:new{ align = "left", VerticalSpan:new{ width = pad }, content } } },
    }
    return tappable(frame, opts.on_tap, opts.on_hold)
end

--- Title on the left, something (an icon, "All 12 ›") on the right.
--- A thin line, for the folio look's section headings.
local Rule = Box:extend{ color = BLACK }
function Rule:paintTo(bb, x, y) bb:paintRect(x, y, self.width, self.height, self.color) end

local function header(title, w, right, size)
    size = size or 16
    if folio() then
        -- Small capitals with a hairline under them, like a contents page.
        local small = size - 3
        local hh = px(fs(small) + 8)
        local rw = right and right:getSize().w + px(6) or 0
        local row = OverlapGroup:new{ dimen = Geom:new{ w = w, h = hh },
            LeftContainer:new{ dimen = Geom:new{ w = w, h = hh },
                text(tostring(title or ""):upper(), small, { bold = true, max_width = w - rw }) } }
        if right then table.insert(row, RightContainer:new{ dimen = Geom:new{ w = w, h = hh }, right }) end
        return VerticalGroup:new{ align = "left", row, VerticalSpan:new{ width = px(3) },
            Rule:new{ width = w, height = hair() }, VerticalSpan:new{ width = px(4) } }
    end
    local hh = px(fs(size) + 6)
    local rw = right and right:getSize().w + px(6) or 0
    local row = OverlapGroup:new{ dimen = Geom:new{ w = w, h = hh },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = hh }, text(title, size, { bold = true, max_width = w - rw }) } }
    if right then
        table.insert(row, RightContainer:new{ dimen = Geom:new{ w = w, h = hh }, right })
    end
    return row
end

local function see_all(label)
    if folio() then label = label:upper() end
    return HorizontalGroup:new{ align = "center", text(label, folio() and 13 or 15, { bold = true }), HorizontalSpan:new{ width = px(3) }, icon("chevron", px(14)) }
end

local function cover_image(path, w, h, title)
    if path then
        local ok, img = pcall(require("trove_covercache").image, path, w, h)
        if ok and img then return FrameContainer:new{ padding = 0, bordersize = 1, color = folio() and BLACK or GREY, img } end
    end
    -- No cover: a plain cloth binding with the title in serif.
    local bg = folio() and PALE or LIGHT
    return FrameContainer:new{ padding = 0, bordersize = 1, color = folio() and BLACK or GREY, background = bg,
        CenterContainer:new{ dimen = Geom:new{ w = w - 2, h = h - 2 },
            TextBoxWidget:new{ text = title or "", face = face(folio() and "serif" or "cfont", 11), width = w - px(8), alignment = "center",
                bgcolor = bg, height = h - px(8), height_overflow_show_ellipsis = true } } }
end

local Bento = {}

-- Tiles ---------------------------------------------------------------------------------

--- The folio look's "Now reading": a white page with the cover on the left,
--- the title in serif, a ruled progress line and a black Resume bar with a
--- ribbon bookmark.
local function folio_hero(b, w, h)
    local hero = b.hero
    local pad = px(16)
    local inner_w, inner_h = w - 2 * pad - px(4), h - 2 * pad - px(4)
    if not hero then
        return tile(w, h, VerticalGroup:new{ align = "left",
            header(_("Now reading"), inner_w),
            TextBoxWidget:new{ text = _("Nothing in progress. Pick something from Discover or your library."),
                face = face("serif", 17), width = inner_w },
        }, { pad = pad })
    end
    local ch = inner_h
    local cw = math.min(math.floor(ch * 0.68), math.floor(inner_w * 0.40))
    local tw = inner_w - cw - px(20)
    local pct = hero.progress or 0
    local resume = FrameContainer:new{ background = BLACK, bordersize = 0, radius = round(px(12)),
        padding = px(6), padding_left = px(14), padding_right = px(18),
        HorizontalGroup:new{ align = "center", icon("ribbon-white", px(18)), HorizontalSpan:new{ width = px(10) },
            TextWidget:new{ text = (pct > 0 and _("Resume") or _("Start")):upper(), face = face("cfont", 15), bold = true, fgcolor = WHITE } } }
    local function build_info(lines, with_sub)
        local title_size = 22
        local title = TextBoxWidget:new{ text = hero.title or "", face = face("serif-bold", title_size), width = tw }
        local line_h = text("Ag", title_size, { serif = true, bold = true }):getSize().h
        if title:getSize().h > line_h * lines then
            title = TextBoxWidget:new{ text = hero.title or "", face = face("serif-bold", title_size), width = tw,
                height = line_h * lines, height_overflow_show_ellipsis = true }
        end
        return VerticalGroup:new{ align = "left",
            header(_("Now reading"), tw),
            title,
            with_sub and TextWidget:new{ text = hero.subtitle or "", face = face("serif", 16), fgcolor = GREY, max_width = tw }
                or VerticalSpan:new{ width = 0 },
            VerticalSpan:new{ width = px(6) },
            HorizontalGroup:new{ align = "center",
                Bar:new{ width = tw - px(64), height = px(6), percentage = pct / 100 },
                HorizontalSpan:new{ width = px(10) },
                text(string.format("%d%%", math.floor(pct + 0.5)), 14, { bold = true }) },
            VerticalSpan:new{ width = px(8) },
            resume,
        }
    end
    local info
    for _i, try in ipairs({ { 2, true }, { 1, true }, { 1, false } }) do
        info = build_info(try[1], try[2])
        if info:getSize().h <= inner_h then break end
    end
    if info:getSize().h > inner_h then
        table.remove(info) table.remove(info)
        info:resetLayout()
        trim(info, inner_h)
    end
    local row = HorizontalGroup:new{ align = "top", cover_image(hero.cover, cw, ch, hero.title), HorizontalSpan:new{ width = px(20) }, info }
    return tile(w, h, row, { pad = pad, on_tap = hero.on_tap, on_hold = hero.on_hold })
end

function Bento.hero(b, w, h)
    if folio() then return folio_hero(b, w, h) end
    local hero = b.hero
    local pad = px(14)
    local inner_w, inner_h = w - 2 * pad - px(4), h - 2 * pad - px(4)
    if not hero then
        return tile(w, h, VerticalGroup:new{ align = "left",
            text(_("Continue reading"), 15, { color = LIGHT, bold = true }),
            VerticalSpan:new{ width = px(10) },
            TextBoxWidget:new{ text = _("Nothing in progress. Pick something from Discover or your library."),
                face = face("cfont", 16), fgcolor = WHITE, bgcolor = BLACK, width = inner_w },
        }, { dark = true, pad = pad })
    end
    local ch = inner_h
    local cw = math.min(math.floor(ch * 0.68), math.floor(inner_w * 0.38))
    local tw = inner_w - cw - px(18)
    local pct = hero.progress or 0
    local resume = FrameContainer:new{ background = WHITE, bordersize = 0, radius = round(px(24)),
        padding = px(8), padding_left = px(16), padding_right = px(20),
        HorizontalGroup:new{ align = "center", icon("play", px(16)), HorizontalSpan:new{ width = px(8) },
            text(pct > 0 and _("Resume") or _("Start"), 17, { bold = true }) } }
    local function build_info(lines)
        return VerticalGroup:new{ align = "left",
            text(_("Continue reading"), 14, { color = LIGHT, bold = true, max_width = tw }),
            VerticalSpan:new{ width = px(4) },
            TextBoxWidget:new{ text = hero.title or "", face = face("tfont", 19), bold = true, fgcolor = WHITE, bgcolor = BLACK,
                width = tw, height = text("Ag", 19, { font = "tfont", bold = true }):getSize().h * lines,
                height_adjust = true, height_overflow_show_ellipsis = true },
            text(hero.subtitle or "", 15, { color = LIGHT, max_width = tw }),
            VerticalSpan:new{ width = px(10) },
            HorizontalGroup:new{ align = "center",
                Bar:new{ width = tw - px(56), height = px(8), percentage = pct / 100, bg = GREY, fg = WHITE },
                HorizontalSpan:new{ width = px(8) },
                text(string.format("%d%%", math.floor(pct + 0.5)), 15, { bold = true, color = WHITE }) },
            VerticalSpan:new{ width = px(12) },
            resume,
        }
    end
    local info = build_info(2)
    if info:getSize().h > inner_h then info = build_info(1) end
    if info:getSize().h > inner_h then
        -- A short tile: no Resume button (the whole card still opens the book).
        table.remove(info) table.remove(info)
        info:resetLayout()
        trim(info, inner_h)
    end
    local row = HorizontalGroup:new{ align = "top", cover_image(hero.cover, cw, ch, hero.title), HorizontalSpan:new{ width = px(18) }, info }
    return tile(w, h, row, { dark = true, pad = pad, on_tap = hero.on_tap, on_hold = hero.on_hold })
end

function Bento.streak(b, w, h)
    local s = b.streak or { days = 0, week = {} }
    local iw = w - 2 * px(11) - px(6)
    return tile(w, h, VerticalGroup:new{ align = "left",
        header(_("Streak"), iw, icon("flame", px(20))),
        HorizontalGroup:new{ align = "bottom", text(tostring(s.days or 0), 24, { font = "tfont", bold = true }),
            HorizontalSpan:new{ width = px(5) }, text(s.days == 1 and _("day") or _("days"), 15, { color = GREY }) },
        VerticalSpan:new{ width = px(2) },
        Dots:new{ width = iw, height = px(9), days = s.week or {} },
    }, { on_tap = b.on_stats, pad = px(11) })
end

function Bento.actions(b, w, h)
    local acts = b.actions or {}
    local d = math.floor(math.min((w - px(38)) / 2, (h - px(30)) / 2, px(54)))
    local function btn(a)
        if not a then return HorizontalSpan:new{ width = d } end
        local face_icon = icon(a.icon .. (a.on and "-white" or ""), math.floor(d * 0.52))
        return tappable(OverlapGroup:new{ dimen = Geom:new{ w = d, h = d },
            Circle:new{ width = d, height = d, on = a.on },
            CenterContainer:new{ dimen = Geom:new{ w = d, h = d }, face_icon } }, a.callback)
    end
    local gap = px(14)
    local grid = VerticalGroup:new{
        HorizontalGroup:new{ btn(acts[1]), HorizontalSpan:new{ width = gap }, btn(acts[2]) },
        VerticalSpan:new{ width = px(8) },
        HorizontalGroup:new{ btn(acts[3]), HorizontalSpan:new{ width = gap }, btn(acts[4]) },
    }
    local b2, color, bg = plain_style()
    return FrameContainer:new{ width = w, height = h, padding = 0, bordersize = b2, radius = round(px(18)), color = color,
        background = bg, CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b2, h = h - 2 * b2 }, grid } }
end

function Bento.week(b, w, h)
    local wk = b.week or { text = "0m", bars = {} }
    local iw = w - 2 * px(11) - px(6)
    local head = folio()
        and VerticalGroup:new{ align = "left", header(_("Week"), iw, text(wk.text, 15, { font = "tfont", bold = true })) }
        or VerticalGroup:new{ align = "left", text(_("This week"), 16, { bold = true }), text(wk.text, 16, { bold = true }) }
    local chart_h = math.max(px(16), h - head:getSize().h - 2 * px(11) - px(10))
    return tile(w, h, VerticalGroup:new{ align = "left", head, VerticalSpan:new{ width = px(4) },
        Chart:new{ width = iw, height = chart_h, values = wk.bars } }, { on_tap = b.on_stats, pad = px(11) })
end

function Bento.goal(b, w, h)
    local g = b.goal or {}
    local iw = w - 2 * px(11) - px(6)
    local body
    if g.target and g.target > 0 then
        body = VerticalGroup:new{ align = "left",
            HorizontalGroup:new{ align = "bottom", text(tostring(g.done or 0), 24, { font = "tfont", bold = true }),
                HorizontalSpan:new{ width = px(6) },
                text(string.format(_("of %d"), g.target), 15, { color = GREY, max_width = iw - px(40) }) },
            text(g.pace and string.format(_("on pace for %d"), g.pace) or "", 14, { color = GREY, max_width = iw }),
        }
    else
        body = VerticalGroup:new{ align = "left",
            HorizontalGroup:new{ align = "bottom", text(tostring(g.done or 0), 24, { font = "tfont", bold = true }),
                HorizontalSpan:new{ width = px(6) }, text(_("finished"), 15, { color = GREY }) },
            text(_("Set a goal in Trove"), 14, { color = GREY, max_width = iw }),
        }
    end
    return tile(w, h, VerticalGroup:new{ align = "left",
        header(string.format(_("%s goal"), g.year or os.date("%Y")), iw, icon("trophy", px(20))), body }, { on_tap = b.on_stats, pad = px(11) })
end

function Bento.also(b, w, h)
    local a = b.also or { entries = {} }
    local pad = px(14)
    local iw = w - 2 * pad - px(6)
    local group = VerticalGroup:new{ align = "left",
        header(_("Also reading"), iw, (a.total or 0) > 0 and tappable(see_all(string.format(_("All %d"), a.total)), a.on_more) or nil) }
    local rows = a.entries or {}
    if #rows == 0 then
        table.insert(group, VerticalSpan:new{ width = px(10) })
        table.insert(group, TextBoxWidget:new{ text = _("Nothing else on the go."), face = face("cfont", 15), fgcolor = GREY, width = iw })
    end
    local avail = h - 2 * pad - group[1]:getSize().h - px(16)
    -- As many rows as fit (fewer when the interface size is turned up).
    local natural = text("Ag", 16, { bold = true }):getSize().h + px(4) + px(7) + px(10)
    local fit = math.max(1, math.min(3, math.floor(avail / natural)))
    local n = math.min(fit, #rows)
    local row_h = math.floor(avail / fit)
    for i = 1, n do
        local e = rows[i]
        local th = row_h - px(6)
        local tw = math.floor(th * 0.68)
        local text_w = iw - tw - px(12)
        local pct = e.progress or 0
        local pct_txt = text(string.format("%d%%", math.floor(pct + 0.5)), 13, { bold = true })
        local t1 = text(e.title or "", 16, { bold = true, serif = true, max_width = text_w })
        local t2 = text(e.subtitle or "", 13, { color = GREY, max_width = text_w })
        local line = VerticalGroup:new{ align = "left", t1 }
        if t1:getSize().h + t2:getSize().h + px(14) <= row_h and (e.subtitle or "") ~= "" then table.insert(line, t2) end
        table.insert(line, VerticalSpan:new{ width = px(4) })
        local bar_row = 
            HorizontalGroup:new{ align = "center",
                Bar:new{ width = text_w - pct_txt:getSize().w - px(10), height = px(7), percentage = pct / 100 },
                HorizontalSpan:new{ width = px(10) }, pct_txt }
        table.insert(line, bar_row)
        local r = HorizontalGroup:new{ align = "center", cover_image(e.cover, tw, th, e.title), HorizontalSpan:new{ width = px(12) }, line }
        table.insert(group, VerticalSpan:new{ width = px(4) })
        table.insert(group, tappable(r, e.on_tap, e.on_hold))
    end
    return tile(w, h, group, { pad = pad })
end

function Bento.event(b, w, h)
    local ev = b.event or { title = _("Welcome back"), text = "" }
    local pad = px(14)
    local gem = math.min(px(56), math.floor(h * 0.5))
    local bw = w - 2 * pad - gem - px(40)
    local bubble = FrameContainer:new{ bordersize = folio() and 0 or px(2), radius = round(px(14)), color = BLACK, background = WHITE,
        padding = px(5), padding_left = px(12), width = bw,
        VerticalGroup:new{ align = "left",
            text(ev.title or "", folio() and 18 or 16, { bold = true, serif = true, max_width = bw - px(26) }),
            text(ev.text or "", 13, { color = GREY, max_width = bw - px(26) }) } }
    local content = HorizontalGroup:new{ align = "center",
        ImageWidget:new{ file = ICONS .. "../trove.svg", width = gem, height = gem, alpha = true },
        HorizontalSpan:new{ width = px(12) }, bubble }
    local b2, color, bg = plain_style()
    return tappable(FrameContainer:new{ width = w, height = h, padding = 0, bordersize = b2, radius = round(px(18)), color = color,
        background = bg, CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b2, h = h - 2 * b2 }, content } }, ev.on_tap)
end

function Bento.highlight(b, w, h)
    local hl = b.highlight
    local pad = px(11)
    local iw = w - 2 * pad - px(6)
    local head = folio() and header(_("Highlight of the day"), iw, icon("quote", px(16)))
        or HorizontalGroup:new{ align = "center", icon("quote", px(16)), HorizontalSpan:new{ width = px(6) },
        text(_("Highlight of the day"), 15, { bold = true, color = GREY }) }
    if not hl then
        return tile(w, h, VerticalGroup:new{ align = "left", head, VerticalSpan:new{ width = px(10) },
            TextBoxWidget:new{ text = _("Highlights you make in KOReader or Trove show up here."), face = face("cfont", 14),
                fgcolor = GREY, bgcolor = PALE, width = iw } }, { pale = true, border = false, pad = pad })
    end
    local book = text(hl.book or "", 15, { bold = true, max_width = iw })
    local quote = "‘" .. (hl.text or "") .. "’"
    local avail = h - 2 * pad - head:getSize().h - px(12)
    local line_h = TextBoxWidget:new{ text = "Ag", face = italic(15), width = iw }:getSize().h
    local natural = TextBoxWidget:new{ text = quote, face = italic(15), width = iw }:getSize().h
    local book_h = book:getSize().h
    local show_book, quote_h = true, natural
    if natural + book_h > avail then
        quote_h = math.floor((avail - book_h) / line_h) * line_h
        if quote_h < line_h then
            show_book = false
            quote_h = math.max(line_h, math.floor(avail / line_h) * line_h)
        end
    end
    return tile(w, h, VerticalGroup:new{ align = "left", head, VerticalSpan:new{ width = px(6) },
        TextBoxWidget:new{ text = quote, face = italic(15), width = iw, bgcolor = PALE,
            height = quote_h, height_overflow_show_ellipsis = true },
        VerticalSpan:new{ width = px(6) }, show_book and book or VerticalSpan:new{ width = 0 } }, { pale = true, border = false, pad = pad, on_tap = hl.on_tap })
end

--- Three covers with their titles under a header.
local function cover_strip(title, right, entries, w, h)
    local pad = px(14)
    local iw = w - 2 * pad - px(6)
    local gap = px(12)
    local cw = math.floor((iw - 2 * gap) / 3)
    local head = header(title, iw, right)
    local title_h = text("Ag", 13, { bold = true }):getSize().h
    local ch = math.min(math.floor(cw * 1.5), h - 2 * pad - head:getSize().h - title_h - px(16))
    cw = math.min(cw, math.floor(ch / 1.45))
    local row = HorizontalGroup:new{ align = "top" }
    if ch < px(30) then entries = {} end
    for i = 1, 3 do
        local e = entries[i]
        if i > 1 then table.insert(row, HorizontalSpan:new{ width = gap }) end
        if e then
            table.insert(row, tappable(VerticalGroup:new{ align = "left",
                cover_image(e.cover, cw, ch, e.title), VerticalSpan:new{ width = px(6) },
                text(e.title or "", 13, { bold = true, serif = true, max_width = cw }) }, e.on_tap, e.on_hold))
        end
    end
    if #entries == 0 then
        table.insert(row, text(_("Nothing here yet."), 15, { color = GREY }))
    end
    return tile(w, h, VerticalGroup:new{ align = "left", head, VerticalSpan:new{ width = px(6) }, row }, { pad = pad })
end

function Bento.discover(b, w, h)
    local d = b.discover or { entries = {} }
    return cover_strip(_("Discover"), tappable(icon("shuffle", px(22)), d.on_shuffle), d.entries or {}, w, h)
end

function Bento.recent(b, w, h)
    local r = b.recent or { entries = {} }
    return cover_strip(_("Recently added"), tappable(see_all(_("See all")), r.on_more), r.entries or {}, w, h)
end

function Bento.count(c, w, h)
    local pad = px(11)
    local iw = w - 2 * pad - px(6)
    local number = HorizontalGroup:new{ align = "bottom", text(c.value or "–", 24, { font = "tfont", bold = true }),
        HorizontalSpan:new{ width = px(5) }, text(c.unit or "", 13, { color = GREY }) }
    local num_row = number
    if c.covers and #c.covers > 0 then
        local th = number:getSize().h + px(6)
        local thumbs = HorizontalGroup:new{ align = "bottom" }
        local tw = math.floor(th * 0.66)
        local room = iw - number:getSize().w - px(8)
        for i, p in ipairs(c.covers) do
            if i > 3 or thumbs:getSize().w + tw + px(3) > room then break end
            if i > 1 then table.insert(thumbs, HorizontalSpan:new{ width = px(3) }) end
            table.insert(thumbs, cover_image(p, tw, th))
            thumbs:resetLayout()
        end
        if thumbs:getSize().w + number:getSize().w + px(8) <= iw then
            num_row = OverlapGroup:new{ dimen = Geom:new{ w = iw, h = th },
                LeftContainer:new{ dimen = Geom:new{ w = iw, h = th }, number },
                RightContainer:new{ dimen = Geom:new{ w = iw, h = th }, thumbs } }
        end
    end
    local left = VerticalGroup:new{ align = "left",
        folio() and header(c.label, iw, icon(c.icon, px(18))) or
        HorizontalGroup:new{ align = "center", icon(c.icon, px(18)), HorizontalSpan:new{ width = px(6) },
            text(c.label, 16, { bold = true, max_width = iw - px(26) }) },
        VerticalSpan:new{ width = px(2) },
        num_row,
    }
    if c.sub then table.insert(left, text(c.sub, 13, { color = GREY, max_width = iw })) end
    if c.bar then
        table.insert(left, VerticalSpan:new{ width = px(4) })
        local bt = text(c.bar_text or "", 13, { color = GREY, max_width = math.floor(iw * 0.7) })
        table.insert(left, HorizontalGroup:new{ align = "center",
            Bar:new{ width = math.max(px(16), iw - bt:getSize().w - px(8)), height = px(7), percentage = c.bar },
            HorizontalSpan:new{ width = px(8) }, bt })
    end
    return tile(w, h, left, { pad = pad, on_tap = c.on_tap })
end

--- Today: minutes read today.
function Bento.today(b, w, h)
    local t = b.today or {}
    local iw = w - 2 * px(11) - px(6)
    return tile(w, h, VerticalGroup:new{ align = "left",
        header(_("Today"), iw, icon("history", px(20))),
        text(t.text or "0m", 24, { font = "tfont", bold = true, max_width = iw }),
        text(t.sub or _("read so far"), 14, { color = GREY, max_width = iw }),
    }, { on_tap = b.on_stats, pad = px(11) })
end

--- The time, the date and the battery, big.
function Bento.clock(b, w, h)
    local iw = w - 2 * px(11) - px(6)
    local ok_pow, powerd = pcall(function() return Device:getPowerDevice() end)
    local cap = ok_pow and powerd and powerd.getCapacity and powerd:getCapacity() or nil
    local body = VerticalGroup:new{ align = "left",
        text(os.date("%H:%M"), 30, { font = "tfont", bold = true, max_width = iw }),
        text((os.date("%a %d %b"):gsub(" 0", " ")), 15, { color = GREY, max_width = iw }) }
    if cap then
        table.insert(body, VerticalSpan:new{ width = px(6) })
        table.insert(body, HorizontalGroup:new{ align = "center",
            Bar:new{ width = math.max(px(20), iw - px(60)), height = px(7), percentage = cap / 100 },
            HorizontalSpan:new{ width = px(8) }, text(cap .. "%", 13, { color = GREY }) })
    end
    return tile(w, h, body, { pad = px(11) })
end

--- A page from a desk calendar.
function Bento.calendar(b, w, h)
    local b2, color, bg = plain_style()
    local day = text(tostring(tonumber(os.date("%d"))), math.min(60, math.floor(h / px(3))), { font = "tfont", bold = true })
    local body = VerticalGroup:new{ align = "center",
        text(os.date("%B"):upper(), 13, { bold = true, color = GREY }), day,
        text(os.date("%A"), 15, { color = GREY }) }
    return FrameContainer:new{ width = w, height = h, padding = 0, bordersize = b2, radius = round(px(18)), color = color,
        background = bg, CenterContainer:new{ dimen = Geom:new{ w = w - 2 * b2, h = h - 2 * b2 }, body } }
end

--- Empty space, to push the other tiles around.
function Bento.spacer(b, w, h)
    if EDIT then
        return FrameContainer:new{ width = w, height = h, padding = 0, bordersize = math.max(1, px(1)), radius = round(px(18)),
            color = LIGHT, CenterContainer:new{ dimen = Geom:new{ w = w - 2, h = h - 2 }, text(_("Empty space"), 14, { color = GREY }) } }
    end
    return Box:new{ width = w, height = h }
end

--- A few places to go, one per line.
function Bento.places(b, w, h)
    local pad = px(14)
    local iw = w - 2 * pad - px(6)
    local group = VerticalGroup:new{ align = "left", header(_("Go to"), iw) }
    local line_h = math.max(px(34), text("Ag", 16):getSize().h + px(10))
    local fit = math.max(1, math.floor((h - 2 * pad - group[1]:getSize().h - px(6)) / line_h))
    for i, p in ipairs(b.places or {}) do
        if i > fit then break end
        local row = OverlapGroup:new{ dimen = Geom:new{ w = iw, h = line_h },
            LeftContainer:new{ dimen = Geom:new{ w = iw, h = line_h }, HorizontalGroup:new{ align = "center",
                icon(p.icon, px(20)), HorizontalSpan:new{ width = px(12) }, text(p.label, 16, { max_width = iw - px(80) }) } } }
        if p.count then
            table.insert(row, RightContainer:new{ dimen = Geom:new{ w = iw, h = line_h }, text(tostring(p.count), 15, { color = GREY }) })
        end
        table.insert(group, tappable(row, p.on_tap))
    end
    return tile(w, h, group, { pad = pad })
end

function Bento.newch(b, w, h)
    local n = b.newch or { entries = {} }
    return cover_strip(_("New chapters"), tappable(see_all(_("See all")), n.on_more), n.entries or {}, w, h)
end

function Bento.want(b, w, h)
    local n = b.want or { entries = {} }
    return cover_strip(_("Want to read"), tappable(see_all(_("See all")), n.on_more), n.entries or {}, w, h)
end

local function count_tile(key)
    return function(b, w, h)
        for _i, c in ipairs(b.counts or {}) do
            if c.key == key then return Bento.count(c, w, h) end
        end
        return Bento.spacer(b, w, h)
    end
end

-- What can go on Home -------------------------------------------------------------------

--- Sizes, in cells of a 4-across grid.
Bento.SIZES = { S = { 1, 1 }, M = { 2, 1 }, L = { 2, 2 } }
Bento.MAX_ROWS = 9

--- Every widget, in picker order. sizes: the ones it can take, its usual one first.
Bento.WIDGETS = {
    { id = "hero", name = _("Continue reading"), blurb = _("The book you're on, with Resume"), cat = "reading", sizes = { "L", "M" }, fn = Bento.hero },
    { id = "also", name = _("Also reading"), blurb = _("Everything else in progress"), cat = "reading", sizes = { "L", "M" }, fn = Bento.also },
    { id = "newch", name = _("New chapters"), blurb = _("The latest chapters of series you follow"), cat = "reading", sizes = { "L", "M" }, fn = Bento.newch },
    { id = "event", name = _("Milestone"), blurb = _("Your last finished book or a new chapter"), cat = "reading", sizes = { "M", "S" }, fn = Bento.event },
    { id = "highlight", name = _("Highlight of the day"), blurb = _("A different highlight every day"), cat = "reading", sizes = { "M", "L" }, fn = Bento.highlight },
    { id = "streak", name = _("Streak"), blurb = _("Days in a row, and this week's dots"), cat = "stats", sizes = { "S", "M" }, fn = Bento.streak },
    { id = "today", name = _("Today"), blurb = _("How long you've read today"), cat = "stats", sizes = { "S", "M" }, fn = Bento.today },
    { id = "week", name = _("This week"), blurb = _("Reading time, day by day"), cat = "stats", sizes = { "S", "M" }, fn = Bento.week },
    { id = "goal", name = _("Yearly goal"), blurb = _("Books finished this year, and your pace"), cat = "stats", sizes = { "S", "M" }, fn = Bento.goal },
    { id = "discover", name = _("Discover"), blurb = _("Three you haven't started, shuffled"), cat = "library", sizes = { "L", "M" }, fn = Bento.discover },
    { id = "recent", name = _("Recently added"), blurb = _("The newest in your libraries"), cat = "library", sizes = { "L", "M" }, fn = Bento.recent },
    { id = "want", name = _("Want to read"), blurb = _("Books you've saved for later"), cat = "library", sizes = { "L", "M" }, fn = Bento.want },
    { id = "places", name = _("Go to"), blurb = _("Libraries, series, shelves and highlights"), cat = "library", sizes = { "M", "L" }, fn = Bento.places },
    { id = "count_library", name = _("Library"), blurb = _("How many titles, with the newest covers"), cat = "library", sizes = { "S", "M" }, fn = count_tile("library") },
    { id = "count_authors", name = _("Authors"), blurb = _("How many authors you have"), cat = "library", sizes = { "S", "M" }, fn = count_tile("authors") },
    { id = "count_series", name = _("Series"), blurb = _("How many series you have"), cat = "library", sizes = { "S", "M" }, fn = count_tile("series") },
    { id = "count_device", name = _("On device"), blurb = _("Books on this Kobo and free space"), cat = "device", sizes = { "S", "M" }, fn = count_tile("device") },
    { id = "actions", name = _("Quick buttons"), blurb = _("Wi-Fi, light, new chapters, refresh"), cat = "device", sizes = { "S", "M" }, fn = Bento.actions },
    { id = "clock", name = _("Clock"), blurb = _("Time, date and battery"), cat = "device", sizes = { "S", "M" }, fn = Bento.clock },
    { id = "calendar", name = _("Calendar page"), blurb = _("Today's date, big"), cat = "decor", sizes = { "S", "M" }, fn = Bento.calendar },
    { id = "spacer", name = _("Empty space"), blurb = _("A gap, to move the other tiles"), cat = "decor", sizes = { "S", "M", "L" }, fn = Bento.spacer },
}
Bento.BY_ID = {}
for _i, wd in ipairs(Bento.WIDGETS) do Bento.BY_ID[wd.id] = wd end

Bento.DEFAULT = {
    { id = "hero", size = "L" }, { id = "streak", size = "S" }, { id = "actions", size = "S" },
    { id = "week", size = "S" }, { id = "goal", size = "S" },
    { id = "also", size = "L" }, { id = "event", size = "M" }, { id = "highlight", size = "M" },
    { id = "discover", size = "L" }, { id = "recent", size = "L" },
    { id = "count_library", size = "S" }, { id = "count_authors", size = "S" }, { id = "count_series", size = "S" }, { id = "count_device", size = "S" },
}

--- The saved layout, minus anything unknown.
function Bento.clean(layout)
    local out = {}
    for _i, t in ipairs(type(layout) == "table" and layout or Bento.DEFAULT) do
        local wd = t.id and Bento.BY_ID[t.id]
        if wd then
            local size = t.size
            local ok = false
            for _j, s in ipairs(wd.sizes) do if s == size then ok = true end end
            table.insert(out, { id = t.id, size = ok and size or wd.sizes[1] })
        end
    end
    return out
end

--- Where each tile goes: the first free spot, top to bottom, left to right.
--- Returns the spots ({ col, row, cols, rows } from 0) and how many rows it takes.
function Bento.pack(layout)
    local taken, spots, rows = {}, {}, 0
    local function free(c, r, w, h)
        if c + w > 4 then return false end
        for y = r, r + h - 1 do for x = c, c + w - 1 do
            if taken[y * 4 + x] then return false end
        end end
        return true
    end
    for i, t in ipairs(layout) do
        local sz = Bento.SIZES[t.size] or Bento.SIZES.S
        local placed = false
        local r = 0
        while not placed do
            for c = 0, 3 do
                if free(c, r, sz[1], sz[2]) then
                    for y = r, r + sz[2] - 1 do for x = c, c + sz[1] - 1 do taken[y * 4 + x] = true end end
                    spots[i] = { c, r, sz[1], sz[2] }
                    rows = math.max(rows, r + sz[2])
                    placed = true
                    break
                end
            end
            r = r + 1
        end
    end
    return spots, rows
end

--- Whether a layout fits on one page.
function Bento.fits(layout)
    local _s, rows = Bento.pack(layout)
    return rows <= Bento.MAX_ROWS
end

--- Where everything goes in a body inner_w × avail: the spots, and a grid
--- { cw, g, top = { y of each row }, hs = { height of each row } }.
--- Rows holding a small (S) tile get at least px(92), so small tiles keep their
--- numbers; rows that only big tiles cross share what's left.
function Bento.grid(inner_w, avail, layout)
    local spots, rows = Bento.pack(layout)
    local g = px(14)
    local cw = (inner_w - 3 * g) / 4
    local n = math.max(rows, 6)
    local even = (avail - (n - 1) * g) / n
    local small = {}
    for i, sp in ipairs(spots) do
        if sp[3] == 1 and sp[4] == 1 then small[sp[2]] = true end
    end
    local n_small, n_big = 0, 0
    for r = 0, rows - 1 do if small[r] then n_small = n_small + 1 else n_big = n_big + 1 end end
    local hs_small, hs_big = even, even
    if n_big > 0 and rows >= n then
        local want = math.max(even, px(92))
        local big = (avail - (rows - 1) * g - n_small * want) / n_big
        if big >= want * 0.55 then
            hs_small, hs_big = want, big
        else
            -- Crowded: big rows down to their floor, the small ones share the rest.
            big = want * 0.55
            local sm = n_small > 0 and (avail - (rows - 1) * g - n_big * big) / n_small or even
            if sm > even then hs_small, hs_big = sm, big end
        end
    end
    local top, hs, y = {}, {}, 0
    for r = 0, math.max(rows, 1) - 1 do
        top[r] = y
        hs[r] = small[r] and hs_small or hs_big
        y = y + hs[r] + g
    end
    return spots, { cw = cw, g = g, top = top, hs = hs }
end

--- One tile's pixel box.
function Bento.box(spot, grid)
    local cw, g = grid.cw, grid.g
    local x = math.floor(spot[1] * (cw + g))
    local w = math.floor((spot[1] + spot[3]) * (cw + g) - g) - x
    local y = math.floor(grid.top[spot[2]])
    local last = spot[2] + spot[4] - 1
    local h = math.floor(grid.top[last] + grid.hs[last]) - y
    return x, y, w, h
end

--- Draws one widget; a broken one becomes an empty tile instead of breaking Home.
function Bento.render(b, id, w, h)
    local wd = Bento.BY_ID[id]
    local ok, widget = pcall(wd.fn, b, w, h)
    if ok and widget then return widget end
    return Bento.spacer(b, w, h)
end

function Bento.setEdit(on) EDIT = on and true or false end

-- The page ------------------------------------------------------------------------------------

--- The tiles for a body `inner_w` wide and `avail` tall.
function Bento.setScale(inner_w)
    local u1 = (inner_w - 3 * px(14)) / 4
    SCALE = math.max(0.7, math.min(1.0, u1 / px(150))) * SIZE
end

function Bento.build(b, inner_w, avail, layout)
    Bento.setScale(inner_w)
    layout = Bento.clean(layout)
    local spots, grid = Bento.grid(inner_w, avail, layout)
    local group = OverlapGroup:new{ dimen = Geom:new{ w = inner_w, h = avail } }
    for i, t in ipairs(layout) do
        local x, y, w, h = Bento.box(spots[i], grid)
        local widget = Bento.render(b, t.id, w, h)
        widget.overlap_offset = { x, y }
        table.insert(group, widget)
    end
    return group
end

--- The top: greeting and date on the left; Wi-Fi, battery, time, search and menu on the right.
--- A battery outline, filled to its charge.
local Battery = Box:extend{ level = 100 }
function Battery:paintTo(bb, x, y)
    local t = math.max(1, px(2))
    local nub = math.max(2, math.floor(self.width / 12))
    local bw = self.width - nub
    bb:paintRoundedRect(x, y, bw, self.height, BLACK, px(3))
    bb:paintRoundedRect(x + t, y + t, bw - 2 * t, self.height - 2 * t, WHITE, px(2))
    local inner = bw - 4 * t
    local fw = math.floor(inner * math.max(0, math.min(100, self.level or 0)) / 100)
    if fw > 0 then bb:paintRect(x + 2 * t, y + 2 * t, fw, self.height - 4 * t, BLACK) end
    bb:paintRect(x + bw, y + math.floor(self.height / 3), nub, self.height - 2 * math.floor(self.height / 3), BLACK)
end

--- Wi-Fi, battery, time, then search and menu buttons (the top right of Trove's screens).
function Bento.status(on_search, on_menu, on_files, sync)
    local ok_net, NetworkMgr = pcall(require, "ui/network/manager")
    local right = HorizontalGroup:new{ align = "center" }
    if sync then
        -- Synced / 3 waiting / Offline: tap to sync now.
        local g = HorizontalGroup:new{ align = "center", icon(sync.icon or "sync", px(18)), HorizontalSpan:new{ width = px(5) },
            text(sync.label or "", 14, { color = GREY }) }
        table.insert(right, tappable(FrameContainer:new{ bordersize = 0, padding = px(4), g }, sync.on_tap))
        table.insert(right, HorizontalSpan:new{ width = px(12) })
    end
    if ok_net and NetworkMgr.isWifiOn and NetworkMgr:isWifiOn() then
        table.insert(right, icon("wifi", px(18)))
        table.insert(right, HorizontalSpan:new{ width = px(10) })
    end
    local ok_pow, powerd = pcall(function() return Device:getPowerDevice() end)
    if ok_pow and powerd and powerd.getCapacity then
        local cap = powerd:getCapacity()
        if cap then
            table.insert(right, Battery:new{ width = px(26), height = px(13), level = cap })
            table.insert(right, HorizontalSpan:new{ width = px(5) })
            table.insert(right, text(tostring(cap) .. "%", 15, { color = GREY }))
        end
    end
    table.insert(right, HorizontalSpan:new{ width = px(8) })
    table.insert(right, text(os.date("%H:%M"), 15, { bold = true }))
    if on_files then
        -- Back to KOReader's file browser.
        table.insert(right, HorizontalSpan:new{ width = px(16) })
        table.insert(right, tappable(icon("folder", px(26)), on_files))
    end
    if on_search then
        table.insert(right, HorizontalSpan:new{ width = px(16) })
        table.insert(right, tappable(icon("search", px(26)), on_search))
    end
    if on_menu then
        table.insert(right, HorizontalSpan:new{ width = px(16) })
        table.insert(right, tappable(icon("menu", px(26)), on_menu))
    end
    return right
end

function Bento.header(b, inner_w, h)
    Bento.setScale(inner_w)
    local right = Bento.status(b.on_search, b.on_menu, b.on_files, b.sync)
    local left_w = inner_w - right:getSize().w - px(12)
    local line = b.message or os.date("%A, %d %B"):gsub(" 0", " ")
    if b.storage then line = line .. "  ·  " .. b.storage end
    local left = VerticalGroup:new{ align = "left",
        text(b.greeting or "", folio() and 26 or 24, { font = "tfont", bold = true, max_width = left_w }),
        tappable(text(line, 14, { color = GREY, max_width = left_w }), b.on_storage),
    }
    return OverlapGroup:new{ dimen = Geom:new{ w = inner_w, h = h },
        LeftContainer:new{ dimen = Geom:new{ w = inner_w, h = h }, left },
        RightContainer:new{ dimen = Geom:new{ w = inner_w, h = h }, right } }
end

--- The bottom: ‹  ● ○ ○  Home  ›
function Bento.footer(page, pages, label, on_prev, on_next)
    local dots = HorizontalGroup:new{ align = "center" }
    local r = px(5)
    for i = 1, pages do
        if i > 1 then table.insert(dots, HorizontalSpan:new{ width = px(10) }) end
        table.insert(dots, Dots:new{ width = 2 * r, height = 2 * r, days = { i == page } })
    end
    local prev = icon("chevron-left", px(22))
    return HorizontalGroup:new{ align = "center",
        tappable(FrameContainer:new{ bordersize = 0, padding = px(8), prev }, on_prev),
        HorizontalSpan:new{ width = px(24) }, dots, HorizontalSpan:new{ width = px(24) },
        text(folio() and (label or ""):upper() or label or "", folio() and 14 or 17, { bold = true }), HorizontalSpan:new{ width = px(24) },
        tappable(FrameContainer:new{ bordersize = 0, padding = px(8), icon("chevron", px(22)) }, on_next),
    }
end

function Bento.setStyle(style, size)
    STYLE = style or "folio"
    SIZE = tonumber(size) or 1
end

--- The drawing helpers, for the other Trove screens.
Bento.ui = { px = px, icon = icon, text = text, face = face, tappable = tappable, Box = Box, Bar = Bar,
    round = round, folio = folio, hair = hair, header = header, Rule = Rule, cover = cover_image,
    BLACK = BLACK, WHITE = WHITE, GREY = GREY, LIGHT = LIGHT, PALE = PALE }

return Bento
