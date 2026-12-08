--[[ The sync sheet for the book you're reading, at the bottom of the page.

    ┌──────────────────────────────────────────────────┐
    │ ▢  Who's Your Daddy · Chapter 47               ✕ │
    │    (✓ Linked to Trove)  or  (⊘ Not matched yet)  │
    │  ┌────────────────────────────────────────────┐  │
    │  │ ▯ This device            86%, page 12 of 14 │  │
    │  │ ☁ Trove                        73% · Today  │  │
    │  └────────────────────────────────────────────┘  │
    │  [ ⟳ Sync now ]          ( Open in Trove )        │
    │  ⟳ Auto-sync                              (  ●)  │
    │    For every book                                │
    └──────────────────────────────────────────────────┘

`info` comes from Trove:syncInfo() and is refreshed with :update(info).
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
local OverlapGroup = require("ui/widget/overlapgroup")
local RightContainer = require("ui/widget/container/rightcontainer")
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local VerticalSpan = require("ui/widget/verticalspan")
local _ = require("gettext")
local Screen = Device.screen

local Bento = require("trove_bento")
local Switch = require("trove_page").Switch
local ui = Bento.ui
local px, icon, text, tappable = ui.px, ui.icon, ui.text, ui.tappable
local BLACK, WHITE, GREY, LIGHT, PALE = ui.BLACK, ui.WHITE, ui.GREY, ui.LIGHT, ui.PALE

local Rect = ui.Box:extend{ color = BLACK }
function Rect:paintTo(bb, x, y) bb:paintRect(x, y, self.width, self.height, self.color) end

local SyncSheet = InputContainer:extend{
    name = "trove_sync_sheet",
    info = nil,          -- { title, linked, linked_title, device, trove, auto, busy }
    on_sync = nil,
    on_open = nil,       -- nil when there's nothing to open
    open_label = nil,
    on_auto = nil,
    on_unlink = nil,
}

function SyncSheet:init()
    self.screen = Geom:new{ x = 0, y = 0, w = Screen:getWidth(), h = Screen:getHeight() }
    self.ges_events = {
        TapOutside = { GestureRange:new{ ges = "tap", range = function() return self.screen end } },
    }
    if Device:hasKeys() then self.key_events = { Close = { { Device.input.group.Back } } } end
    self:build()
end

local function chip(label, icon_name, dark)
    return FrameContainer:new{ bordersize = 0, radius = ui.round(px(14)), background = dark and BLACK or PALE,
        padding = px(4), padding_left = px(12), padding_right = px(14),
        HorizontalGroup:new{ align = "center", icon(icon_name, px(18)), HorizontalSpan:new{ width = px(8) },
            text(label, 15, { bold = true, color = dark and WHITE or BLACK }) } }
end

function SyncSheet:build()
    local W, H = self.screen.w, self.screen.h
    local margin = px(16)
    local w = W - 2 * margin
    local pad = px(26)
    local iw = w - 2 * pad
    Bento.setScale(w)
    local info = self.info or {}

    -- Title, the link state and the ✕.
    local close = tappable(FrameContainer:new{ bordersize = 0, padding = px(6), icon("close", px(24)) },
        function() self:onClose() end)
    local tw = iw - px(56) - close:getSize().w - px(14)
    local state = info.linked and chip(_("Linked to Trove"), "check", false) or chip(_("Not matched yet"), "unlink", false)
    local head_left = HorizontalGroup:new{ align = "top", icon("book", px(40)), HorizontalSpan:new{ width = px(16) },
        VerticalGroup:new{ align = "left",
            text(info.title or "?", ui.folio() and 21 or 19, { bold = true, serif = true, max_width = tw }),
            VerticalSpan:new{ width = px(8) },
            state,
            info.linked_title and VerticalSpan:new{ width = px(6) } or VerticalSpan:new{ width = 0 },
            info.linked_title and text(info.linked_title, 14, { color = GREY, max_width = tw }) or VerticalSpan:new{ width = 0 },
        } }
    local hh = head_left:getSize().h
    local head = OverlapGroup:new{ dimen = Geom:new{ w = iw, h = hh },
        LeftContainer:new{ dimen = Geom:new{ w = iw, h = hh }, head_left },
        RightContainer:new{ dimen = Geom:new{ w = iw, h = close:getSize().h }, close } }

    -- This device / Trove.
    local function row(icon_name, label, value)
        local rh = px(58)
        return OverlapGroup:new{ dimen = Geom:new{ w = iw - px(4), h = rh },
            LeftContainer:new{ dimen = Geom:new{ w = iw - px(4), h = rh }, HorizontalGroup:new{ align = "center",
                HorizontalSpan:new{ width = px(18) }, icon(icon_name, px(26)), HorizontalSpan:new{ width = px(16) },
                text(label, 18) } },
            RightContainer:new{ dimen = Geom:new{ w = iw - px(22), h = rh },
                text(value or "", 16, { color = GREY, max_width = math.floor(iw * 0.55) }) } }
    end
    local card = FrameContainer:new{ bordersize = ui.folio() and ui.hair() or px(2), color = ui.folio() and BLACK or LIGHT, radius = ui.round(px(16)), padding = 0,
        VerticalGroup:new{ align = "left",
            row("device", _("This device"), info.device),
            HorizontalGroup:new{ HorizontalSpan:new{ width = px(18) }, Rect:new{ width = iw - px(40), height = math.max(1, px(1)), color = LIGHT } },
            row("cloud", _("Trove"), info.trove) } }

    -- Buttons.
    local bw = math.floor((iw - px(18)) / 2)
    local bh = px(54)
    local sync = tappable(FrameContainer:new{ bordersize = 0, radius = ui.round(math.floor(bh / 2)), background = BLACK, padding = 0,
        CenterContainer:new{ dimen = Geom:new{ w = bw, h = bh }, HorizontalGroup:new{ align = "center",
            icon("sync-white", px(24)), HorizontalSpan:new{ width = px(14) },
            text(info.busy and _("Syncing…") or (info.linked and _("Sync now") or _("Match and sync")), 18,
                { bold = true, color = WHITE, max_width = bw - px(60) }) } } },
        function() if self.on_sync and not info.busy then self.on_sync() end end)
    local open = tappable(FrameContainer:new{ bordersize = px(2), color = BLACK, radius = ui.round(math.floor(bh / 2)), padding = 0,
        CenterContainer:new{ dimen = Geom:new{ w = bw - 2 * px(2), h = bh - 2 * px(2) },
            text(self.open_label or _("Open in Trove"), 18, { bold = true, max_width = bw - px(30) }) } },
        function() if self.on_open then self.on_open() end end)
    local buttons = HorizontalGroup:new{ align = "center", sync, HorizontalSpan:new{ width = px(18) }, open }

    -- Auto-sync.
    local sw = Switch:new{ width = px(60), height = px(34), on = info.auto and true or false }
    local auto_left = HorizontalGroup:new{ align = "center", icon("sync", px(26)), HorizontalSpan:new{ width = px(16) },
        VerticalGroup:new{ align = "left", text(_("Auto-sync"), 18), text(_("For every book"), 14, { color = GREY }) } }
    local ah = auto_left:getSize().h
    local auto = tappable(OverlapGroup:new{ dimen = Geom:new{ w = iw, h = ah },
        LeftContainer:new{ dimen = Geom:new{ w = iw, h = ah }, auto_left },
        RightContainer:new{ dimen = Geom:new{ w = iw, h = ah }, sw } }, function() if self.on_auto then self.on_auto() end end)

    local body = VerticalGroup:new{ align = "left",
        HorizontalSpan:new{ width = iw },
        head, VerticalSpan:new{ width = px(22) },
        card, VerticalSpan:new{ width = px(22) },
        buttons, VerticalSpan:new{ width = px(26) },
        auto }
    -- Footer: "Wrong book? Unlink it" on the left, "Trove Home ›" on the right.
    local unlink = info.linked and self.on_unlink and info.link_kind == "link"
    if unlink or self.on_home then
        local fh = text(_("Trove Home"), 16, { bold = true }):getSize().h + px(12)
        local foot = OverlapGroup:new{ dimen = Geom:new{ w = iw, h = fh } }
        if unlink then
            table.insert(foot, LeftContainer:new{ dimen = Geom:new{ w = iw, h = fh },
                tappable(text(_("Wrong book? Unlink it"), 14, { color = GREY }), self.on_unlink) })
        end
        if self.on_home then
            table.insert(foot, RightContainer:new{ dimen = Geom:new{ w = iw, h = fh },
                tappable(HorizontalGroup:new{ align = "center", icon("trove", px(24)), HorizontalSpan:new{ width = px(8) },
                    text(_("Trove Home") .. "  ›", 16, { bold = true }) }, self.on_home) })
        end
        table.insert(body, VerticalSpan:new{ width = px(18) })
        table.insert(body, foot)
    end
    if info.note then
        table.insert(body, VerticalSpan:new{ width = px(14) })
        table.insert(body, text(info.note, 14, { color = GREY, max_width = iw }))
    end
    local sheet = FrameContainer:new{ bordersize = px(2), color = ui.folio() and BLACK or GREY, background = WHITE, radius = ui.round(px(26)),
        padding = pad, padding_bottom = pad + px(10), margin = 0, body }
    local sh = sheet:getSize().h
    self.sheet_dimen = Geom:new{ x = margin, y = H - sh + px(10), w = w, h = sh }
    self[1] = VerticalGroup:new{ align = "left",
        VerticalSpan:new{ width = math.max(0, H - sh + px(10)) },
        HorizontalGroup:new{ HorizontalSpan:new{ width = margin }, sheet } }
    self.dimen = Geom:new{ x = 0, y = 0, w = W, h = H }
end

--- New values (after a sync or a match).
function SyncSheet:update(info)
    self.info = info or self.info
    self:build()
    UIManager:setDirty(self, "ui")
end

function SyncSheet:onTapOutside(_, ges)
    if self.sheet_dimen and ges.pos and not ges.pos:intersectWith(self.sheet_dimen) then
        return self:onClose()
    end
    return true
end

function SyncSheet:onClose()
    UIManager:close(self, "ui")
    return true
end

function SyncSheet:onShow() UIManager:setDirty(self, "ui") end

return SyncSheet
