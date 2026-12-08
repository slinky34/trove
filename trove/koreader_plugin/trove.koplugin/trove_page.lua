--[[ A full-screen page of rounded cards: Trove's menu, settings and pickers.

    ‹ Settings                                  (or: Neon … wifi ▭ 17:47 (q) ✕)
      Trove
    ┌──────────────────────────────────────────┐
    │ ▢  Opening Trove                       › │
    │    Home first · no shortcut              │
    │    ───────────────────────────────────── │
    │ ⟳  Sync                          (  ●)   │
    └──────────────────────────────────────────┘
    Account
    ┌──────────────────────────────────────────┐ …

`make()` returns the blocks, and is called again after every change, so
switches and segmented buttons always show the current setting. Blocks:

  { kind = "label", text = "Account" }
  { kind = "card", items = { row, segments, … } }
      row      = { icon, title, sub, on_tap, toggle = true|false, value = "4" }
      segments = { segments = { "A", "B" }, selected = 1, on_pick = fn(i), title, sub }
  { kind = "tiles", tiles = { { icon, title, sub, on_tap }, … } }   three across
  { kind = "grid", cells = { { icon, label, count, on_tap }, … } }  two across, in a card
  { kind = "choices", choices = { { art, title, sub, warn, selected, on_tap }, … } }
  { kind = "info", text = "…" }
  { kind = "note", text = "…" }   small grey centred text
]]
local CenterContainer = require("ui/widget/container/centercontainer")
local Device = require("device")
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
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")
local Screen = Device.screen

local Bento = require("trove_bento")
local ui = Bento.ui
local px, icon, text, tappable = ui.px, ui.icon, ui.text, ui.tappable
local BLACK, WHITE, GREY, LIGHT, PALE = ui.BLACK, ui.WHITE, ui.GREY, ui.LIGHT, ui.PALE

local Rect = ui.Box:extend{ color = BLACK }
function Rect:paintTo(bb, x, y) bb:paintRect(x, y, self.width, self.height, self.color) end

--- An on/off switch.
local Switch = ui.Box:extend{ on = false }
function Switch:paintTo(bb, x, y)
    local h, w = self.height, self.width
    local r = math.floor(h / 2)
    local t = math.max(2, px(2))
    if ui.folio() then
        -- Square: a black frame with a black block on the side that's on.
        bb:paintRect(x, y, w, h, BLACK)
        bb:paintRect(x + t, y + t, w - 2 * t, h - 2 * t, WHITE)
        local kw = math.floor(w / 2) - 2 * t
        local kx = self.on and (x + w - 2 * t - kw) or (x + 2 * t)
        bb:paintRect(kx, y + 2 * t, kw, h - 4 * t, self.on and BLACK or GREY)
        return
    end
    bb:paintRoundedRect(x, y, w, h, BLACK, r)
    if not self.on then bb:paintRoundedRect(x + t, y + t, w - 2 * t, h - 2 * t, WHITE, r - t) end
    local kr = r - 2 * t
    local cx = self.on and (x + w - r) or (x + r)
    bb:paintCircle(cx, y + r, kr, self.on and WHITE or BLACK)
end

local function textbox(t, size, width, opts)
    opts = opts or {}
    return TextBoxWidget:new{ text = t or "", face = ui.face(opts.font or "cfont", size), bold = opts.bold,
        width = width, fgcolor = opts.color or BLACK, bgcolor = opts.bg or WHITE, alignment = opts.align or "left" }
end

local function card(w, content, opts)
    opts = opts or {}
    local b = opts.thick and px(4) or (ui.folio() and ui.hair() or px(2))
    -- FrameContainer's own size follows its content, so pad the content to the full width.
    return FrameContainer:new{ padding = 0, margin = 0, bordersize = b,
        radius = ui.round(px(18)), color = (opts.thick or ui.folio()) and BLACK or GREY, background = opts.bg or WHITE,
        VerticalGroup:new{ align = "left", HorizontalSpan:new{ width = w - 2 * b }, content } }
end

local TrovePage = InputContainer:extend{
    name = "trove_page",
    covers_fullscreen = true,
    title = nil,
    subtitle = nil,
    make = nil,          -- fn() -> blocks
    status = false,      -- show Wi-Fi, battery and time at the top right
    on_search = nil,
    closable = false,    -- a ✕ on the right instead of ‹ on the left
    on_close = nil,
    page = 1,
}

function TrovePage:init()
    self.dimen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.ges_events = {
        Swipe = { GestureRange:new{ ges = "swipe", range = function() return self.dimen end } },
        -- Taps that miss every button stop here, not on the screen underneath.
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

-- Blocks ---------------------------------------------------------------------------------

function TrovePage:row(r, w)
    local pad = px(22)
    local icon_w = r.icon and px(30) or 0
    local gap = r.icon and px(22) or 0
    local right
    if r.toggle ~= nil then
        right = Switch:new{ width = px(60), height = px(34), on = r.toggle and true or false }
    elseif r.on_tap and r.chevron ~= false then
        right = icon("chevron", px(22))
    end
    local value = r.value and text(r.value, 18, { color = GREY }) or nil
    local right_w = (right and right:getSize().w + px(14) or 0) + (value and value:getSize().w + px(14) or 0)
    local tw = w - 2 * pad - icon_w - gap - right_w
    local col = VerticalGroup:new{ align = "left", textbox(r.title, 18, tw) }
    if r.sub and r.sub ~= "" then
        table.insert(col, VerticalSpan:new{ width = px(2) })
        table.insert(col, textbox(r.sub, 15, tw, { color = GREY }))
    end
    local h = math.max(col:getSize().h + 2 * px(15), px(60))
    local line = HorizontalGroup:new{ align = "center", HorizontalSpan:new{ width = pad } }
    if r.icon then
        table.insert(line, icon(r.icon, icon_w))
        table.insert(line, HorizontalSpan:new{ width = gap })
    end
    table.insert(line, col)
    local over = OverlapGroup:new{ dimen = Geom:new{ w = w, h = h },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = h }, line } }
    local rg = HorizontalGroup:new{ align = "center" }
    if value then table.insert(rg, value) table.insert(rg, HorizontalSpan:new{ width = px(14) }) end
    if right then table.insert(rg, right) end
    table.insert(rg, HorizontalSpan:new{ width = pad + px(4) })
    table.insert(over, RightContainer:new{ dimen = Geom:new{ w = w, h = h }, rg })
    local tap = r.on_tap
    if r.toggle ~= nil and r.on_tap then
        tap = function() r.on_tap() self:refresh() end
    end
    return tappable(over, tap), pad + icon_w + gap
end

function TrovePage:segments(s, w)
    local pad = px(22)
    local inner = w - 2 * pad
    local col = VerticalGroup:new{ align = "left" }
    if s.title then
        table.insert(col, VerticalSpan:new{ width = px(16) })
        table.insert(col, textbox(s.title, 18, inner))
        if s.sub then table.insert(col, textbox(s.sub, 15, inner, { color = GREY })) end
        table.insert(col, VerticalSpan:new{ width = px(12) })
    else
        table.insert(col, VerticalSpan:new{ width = px(16) })
    end
    local n = #s.segments
    local b = px(2)
    local cell_w = math.floor((inner - 2 * b - px(4)) / n)
    local cell_h = px(50)
    local bar = HorizontalGroup:new{ align = "center" }
    for i, label in ipairs(s.segments) do
        local on = i == s.selected
        if i > 1 then
            local next_on = on or (i - 1) == s.selected
            table.insert(bar, Rect:new{ width = math.max(1, px(1)), height = cell_h - px(16), color = next_on and WHITE or LIGHT })
        end
        local cell = FrameContainer:new{ bordersize = 0, padding = 0, radius = ui.round(px(10)), background = on and BLACK or WHITE,
            CenterContainer:new{ dimen = Geom:new{ w = cell_w - math.max(1, px(1)), h = cell_h },
                text(label, 17, { bold = on, color = on and WHITE or BLACK, max_width = cell_w - px(8) }) } }
        table.insert(bar, tappable(cell, function()
            if s.on_pick then s.on_pick(i) end
            self:refresh()
        end))
    end
    table.insert(col, FrameContainer:new{ bordersize = b, color = BLACK, radius = ui.round(px(12)), padding = px(2), bar })
    table.insert(col, VerticalSpan:new{ width = px(16) })
    return HorizontalGroup:new{ HorizontalSpan:new{ width = pad }, col }, pad
end

function TrovePage:cardBlock(blk, w)
    local inner_w = w - 2 * px(2)
    local group = VerticalGroup:new{ align = "left" }
    for i, it in ipairs(blk.items) do
        local wgt, inset
        if it.segments then wgt, inset = self:segments(it, inner_w) else wgt, inset = self:row(it, inner_w) end
        if i > 1 then
            table.insert(group, HorizontalGroup:new{ HorizontalSpan:new{ width = it.segments and px(22) or inset },
                Rect:new{ width = inner_w - (it.segments and px(22) or inset) - px(22), height = math.max(1, px(1)), color = LIGHT } })
        end
        table.insert(group, wgt)
    end
    return card(w, group)
end

function TrovePage:tilesBlock(blk, w)
    local g = px(16)
    local n = #blk.tiles
    local tw = math.floor((w - (n - 1) * g) / n)
    local hg = HorizontalGroup:new{ align = "top" }
    local heights = {}
    local made = {}
    for i, t in ipairs(blk.tiles) do
        local iw = tw - 2 * px(22) - 2 * px(2)
        local col = VerticalGroup:new{ align = "left",
            icon(t.icon, px(30)), VerticalSpan:new{ width = px(8) },
            text(t.title, 19, { bold = true, max_width = iw }),
            VerticalSpan:new{ width = px(2) },
            text(t.sub or " ", 15, { color = GREY, max_width = iw }) }
        made[i] = col
        heights[i] = col:getSize().h
    end
    local h = 0
    for _, v in ipairs(heights) do h = math.max(h, v) end
    h = h + 2 * px(16) + 2 * px(2)
    for i, t in ipairs(blk.tiles) do
        if i > 1 then table.insert(hg, HorizontalSpan:new{ width = g }) end
        local fc = FrameContainer:new{ padding = 0, bordersize = px(2), radius = ui.round(px(18)),
            color = ui.folio() and BLACK or GREY, background = WHITE,
            OverlapGroup:new{ dimen = Geom:new{ w = tw - 2 * px(2), h = h - 2 * px(2) },
                HorizontalGroup:new{ HorizontalSpan:new{ width = px(22) },
                    VerticalGroup:new{ align = "left", VerticalSpan:new{ width = px(18) }, made[i] } } } }
        table.insert(hg, tappable(fc, t.on_tap))
    end
    return hg
end

function TrovePage:gridBlock(blk, w)
    local inner_w = w - 2 * px(2)
    local cw = math.floor(inner_w / 2)
    local rows = VerticalGroup:new{ align = "left" }
    local cells = blk.cells
    for r = 1, math.ceil(#cells / 2) do
        if r > 1 then
            table.insert(rows, HorizontalGroup:new{ HorizontalSpan:new{ width = px(32) },
                Rect:new{ width = inner_w - px(64), height = math.max(1, px(1)), color = LIGHT } })
        end
        local hg = HorizontalGroup:new{ align = "center" }
        for c = 1, 2 do
            local cell = cells[(r - 1) * 2 + c]
            if c == 2 then table.insert(hg, Rect:new{ width = math.max(1, px(1)), height = px(54), color = LIGHT }) end
            if cell then
                local h = px(54)
                local left = HorizontalGroup:new{ align = "center", HorizontalSpan:new{ width = px(32) },
                    icon(cell.icon, px(30)), HorizontalSpan:new{ width = px(20) },
                    text(cell.label, 18, { max_width = cw - px(170) }) }
                local over = OverlapGroup:new{ dimen = Geom:new{ w = cw - 1, h = h },
                    LeftContainer:new{ dimen = Geom:new{ w = cw - 1, h = h }, left } }
                if cell.count then
                    table.insert(over, RightContainer:new{ dimen = Geom:new{ w = cw - px(30), h = h },
                        text(tostring(cell.count), 18, { color = GREY }) })
                end
                table.insert(hg, tappable(over, cell.on_tap))
            else
                table.insert(hg, ui.Box:new{ width = cw - 1, height = px(54) })
            end
        end
        table.insert(rows, hg)
    end
    return card(w, rows)
end

function TrovePage:choicesBlock(blk, w)
    local g = px(22)
    local cw = math.floor((w - g) / 2)
    local out = VerticalGroup:new{ align = "left" }
    local row
    for i, ch in ipairs(blk.choices) do
        if i % 2 == 1 then
            row = HorizontalGroup:new{ align = "top" }
            if i > 1 then table.insert(out, VerticalSpan:new{ width = g }) end
            table.insert(out, row)
        else
            table.insert(row, HorizontalSpan:new{ width = g })
        end
        local iw = cw - 2 * px(28)
        local col = VerticalGroup:new{ align = "left", VerticalSpan:new{ width = px(18) } }
        if ch.art then table.insert(col, ch.art) table.insert(col, VerticalSpan:new{ width = px(14) }) end
        table.insert(col, textbox(ch.title, 18, iw, { bold = true }))
        table.insert(col, VerticalSpan:new{ width = px(8) })
        if ch.warn then
            table.insert(col, HorizontalGroup:new{ align = "center", icon("warn", px(20)), HorizontalSpan:new{ width = px(8) },
                textbox(ch.warn, 15, iw - px(28), { bold = true, color = GREY }) })
        else
            table.insert(col, textbox(ch.sub or "", 15, iw, { color = GREY }))
        end
        table.insert(col, VerticalSpan:new{ width = px(18) })
        local inner = HorizontalGroup:new{ HorizontalSpan:new{ width = px(28) }, col }
        local fc = card(cw, inner, { thick = ch.selected })
        local over = OverlapGroup:new{ dimen = Geom:new{ w = cw, h = fc:getSize().h }, fc }
        if ch.selected then
            table.insert(over, RightContainer:new{ dimen = Geom:new{ w = cw - px(18), h = px(100) },
                FrameContainer:new{ bordersize = 0, background = BLACK, radius = ui.round(px(22)), padding = px(6),
                    icon("check-white", px(30)) } })
        end
        table.insert(row, tappable(over, function() if ch.on_tap then ch.on_tap() end self:refresh() end))
    end
    return out
end

function TrovePage:block(blk, w)
    if blk.kind == "label" then
        local g = VerticalGroup:new{ align = "left", VerticalSpan:new{ width = px(8) },
            ui.folio() and ui.header(blk.text, w) or text(blk.text, 17, { bold = true }), VerticalSpan:new{ width = px(4) } }
        g._label = true
        return g
    elseif blk.kind == "card" then return self:cardBlock(blk, w)
    elseif blk.kind == "tiles" then return self:tilesBlock(blk, w)
    elseif blk.kind == "grid" then return self:gridBlock(blk, w)
    elseif blk.kind == "choices" then return self:choicesBlock(blk, w)
    elseif blk.kind == "info" then
        local iw = w - 2 * px(28) - px(44)
        return FrameContainer:new{ bordersize = 0, radius = ui.round(px(18)), background = PALE, padding = px(22),
            padding_left = px(28), padding_right = w - px(28) - px(30) - px(18) - iw, HorizontalGroup:new{ align = "top", icon("info", px(30)), HorizontalSpan:new{ width = px(18) },
                textbox(blk.text, 16, iw, { bg = PALE }) } }
    elseif blk.kind == "note" then
        return textbox(blk.text, 16, w, { color = GREY, align = "center" })
    end
    return VerticalSpan:new{ width = 0 }
end

-- Layout -----------------------------------------------------------------------------------

function TrovePage:header(w, h)
    local right = self.status and Bento.status(self.on_search, nil) or HorizontalGroup:new{}
    if self.closable then
        table.insert(right, HorizontalSpan:new{ width = px(16) })
        table.insert(right, tappable(icon("close", px(26)), function() self:onClose() end))
    end
    local left = HorizontalGroup:new{ align = "center" }
    local back_w = 0
    if not self.closable then
        local back = tappable(FrameContainer:new{ bordersize = 0, padding = px(6), padding_left = 0,
            icon("chevron-left", px(30)) }, function() self:onClose() end)
        back_w = back:getSize().w + px(10)
        table.insert(left, back)
        table.insert(left, HorizontalSpan:new{ width = px(10) })
    end
    local lw = w - right:getSize().w - back_w - px(20)
    table.insert(left, VerticalGroup:new{ align = "left",
        text(self.title or "", 27, { font = "tfont", bold = true, max_width = lw }),
        self.subtitle and text(self.subtitle, 16, { color = GREY, max_width = lw }) or VerticalSpan:new{ width = 0 } })
    return OverlapGroup:new{ dimen = Geom:new{ w = w, h = h },
        LeftContainer:new{ dimen = Geom:new{ w = w, h = h }, left },
        RightContainer:new{ dimen = Geom:new{ w = w, h = h }, right } }
end

function TrovePage:build()
    local W, H = self.dimen.w, self.dimen.h
    local margin = px(22)
    local w = W - 2 * margin
    Bento.setScale(w)
    local head_h, foot_h, gap = px(80), px(46), px(18)
    local avail = H - head_h - foot_h - px(12)
    local blocks = self.make and self.make() or {}
    -- Split into pages at block boundaries.
    local pages, cur, used = {}, {}, 0
    for _, blk in ipairs(blocks) do
        local wgt = self:block(blk, w)
        local hh = wgt:getSize().h
        local need = (#cur > 0 and ((cur[#cur]._label) and px(6) or gap) or 0) + hh
        if #cur > 0 and used + need > avail then
            -- A section label goes with the card under it.
            local carry = (#cur > 1 and cur[#cur]._label) and table.remove(cur) or nil
            table.insert(pages, cur)
            cur, used, need = {}, 0, hh
            if carry then
                table.insert(cur, carry)
                used = carry:getSize().h + px(6)
            end
        end
        table.insert(cur, wgt)
        used = used + need
    end
    if #cur > 0 then table.insert(pages, cur) end
    self.pages = math.max(1, #pages)
    if self.page > self.pages then self.page = self.pages end
    local body = VerticalGroup:new{ align = "left" }
    local prev_label = false
    for i, wgt in ipairs(pages[self.page] or {}) do
        if i > 1 then table.insert(body, VerticalSpan:new{ width = prev_label and px(6) or gap }) end
        table.insert(body, wgt)
        prev_label = wgt._label
    end
    local footer = VerticalSpan:new{ width = 0 }
    if self.pages > 1 then
        footer = HorizontalGroup:new{ align = "center",
            tappable(FrameContainer:new{ bordersize = 0, padding = px(10), icon("chevron-left", px(22)) }, function() self:goPage(-1) end),
            HorizontalSpan:new{ width = px(40) },
            text(string.format(_("%d of %d"), self.page, self.pages), 18, { bold = true }),
            HorizontalSpan:new{ width = px(40) },
            tappable(FrameContainer:new{ bordersize = 0, padding = px(10), icon("chevron", px(22)) }, function() self:goPage(1) end) }
    elseif self.footer_note then
        footer = text(self.footer_note, 16, { color = GREY })
    end
    -- Let go of the old screen's images now (their memory is outside Lua's view).
    if self[1] and self[1].free then self[1]:free() end
    require("trove_memory").afterRebuild()
    self[1] = FrameContainer:new{ background = WHITE, bordersize = 0, padding = 0, margin = 0, width = W, height = H,
        VerticalGroup:new{ align = "center",
            CenterContainer:new{ dimen = Geom:new{ w = W, h = head_h }, self:header(w, head_h) },
            VerticalSpan:new{ width = px(12) },
            HorizontalGroup:new{ HorizontalSpan:new{ width = margin },
                VerticalGroup:new{ align = "left", HorizontalSpan:new{ width = w }, body,
                    VerticalSpan:new{ width = math.max(0, avail - body:getSize().h) } },
                HorizontalSpan:new{ width = margin } },
            CenterContainer:new{ dimen = Geom:new{ w = W, h = foot_h }, footer } } }
end

function TrovePage:refresh()
    self:build()
    UIManager:setDirty(self, "ui")
end

function TrovePage:goPage(delta)
    local p = math.max(1, math.min(self.pages or 1, self.page + delta))
    if p ~= self.page then
        self.page = p
        self:refresh()
    end
    return true
end

function TrovePage:onSwipe(_, ges)
    local dir = ges.direction
    if dir == "north" or dir == "west" then return self:goPage(1) end
    if dir == "south" or dir == "east" then return self:goPage(-1) end
end
function TrovePage:onTapAnywhere() return true end
function TrovePage:onHoldAnywhere() return true end
function TrovePage:onNextPage() return self:goPage(1) end
function TrovePage:onPrevPage() return self:goPage(-1) end

function TrovePage:onClose()
    UIManager:close(self, "full")
    if self.on_close then self.on_close() end
    return true
end

function TrovePage:onShow() UIManager:setDirty(self, "full") end

TrovePage.Switch = Switch

return TrovePage
