--[[ Fonts: KOReader's interface font, the default reading font, and fonts
the Trove server offers (Settings → Reader fonts on the web), copied to the
Kobo so both KOReader and Trove can use them.

Added to the Trove plugin object by main.lua:
    require("trove_fonts")(Trove)
]]
local InfoMessage = require("ui/widget/infomessage")
local UIManager = require("ui/uimanager")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local util = require("util")
local _ = require("gettext")
local T = require("ffi/util").template

--- KOReader's interface fonts that are the regular / bold Noto Sans.
local REGULAR, BOLD = "NotoSans%-Regular", "NotoSans%-Bold"

return function(Trove)

--- Font families on this Kobo: { name, regular = path, bold = path }, by name.
function Trove:fontFamilies()
    local ok, FontList = pcall(require, "fontlist")
    if not ok then return {} end
    local files = FontList:getFontList() or {}
    local fams = {}
    for _i, path in ipairs(files) do
        local info = FontList.fontinfo and FontList.fontinfo[path]
        local fi = type(info) == "table" and info[1] or nil
        local name = fi and fi.name or (path:match("([^/]+)%.%w+$") or path):gsub("[-_ ].*$", "")
        local fam = fams[name] or { name = name }
        fams[name] = fam
        local bold = fi and fi.bold or path:lower():find("bold") ~= nil
        local italic = fi and fi.italic or path:lower():find("italic") ~= nil or path:lower():find("oblique") ~= nil
        if not italic then
            if bold then fam.bold = fam.bold or path else fam.regular = fam.regular or path end
        end
    end
    local out = {}
    for _n, fam in pairs(fams) do
        if fam.regular then table.insert(out, fam) end
    end
    table.sort(out, function(a, b) return a.name:lower() < b.name:lower() end)
    return out
end

--- Use the chosen interface font everywhere in KOReader (menus, file browser,
--- Trove). Runs when the plugin loads; a change needs a restart to reach
--- every screen.
function Trove:applyUiFont()
    local pick = self.settings:readSetting("ui_font")
    local Font = require("ui/font")
    if not Font.trove_original then
        Font.trove_original = {}
        for k, v in pairs(Font.fontmap) do Font.trove_original[k] = v end
    end
    -- Trove's own screens (Home, Bookshelf, book pages) ask for Noto Serif and
    -- Noto Sans by file name; send those to the chosen font too.
    if not Font.trove_getFace then
        Font.trove_getFace = Font.getFace
        Font.getFace = function(font_self, font, size, faceindex)
            local swap = type(font) == "string" and Font.trove_swap and Font.trove_swap[font]
            if swap then
                local ok, face = pcall(Font.trove_getFace, font_self, swap, size, faceindex)
                if ok and face then return face end
            end
            return Font.trove_getFace(font_self, font, size, faceindex)
        end
    end
    if type(pick) ~= "table" or not pick.regular then
        if Font.trove_applied then
            for k, v in pairs(Font.trove_original) do Font.fontmap[k] = v end
            Font.trove_applied, Font.trove_swap = nil, nil
            Font.faces = {}
        end
        return
    end
    local regular = pick.regular:match("([^/]+)$")
    local bold = (pick.bold or pick.regular):match("([^/]+)$")
    if Font.trove_applied == regular .. "|" .. bold then return end
    Font.trove_applied = regular .. "|" .. bold
    for k, v in pairs(Font.trove_original) do
        if type(v) == "string" then
            if v:find(BOLD) then Font.fontmap[k] = bold
            elseif v:find(REGULAR) then Font.fontmap[k] = regular
            else Font.fontmap[k] = v end
        end
    end
    Font.trove_swap = {
        ["NotoSans-Regular.ttf"] = regular, ["NotoSerif-Regular.ttf"] = regular, ["NotoSerif-Italic.ttf"] = regular,
        ["NotoSans-Bold.ttf"] = bold, ["NotoSerif-Bold.ttf"] = bold, ["NotoSerif-BoldItalic.ttf"] = bold,
    }
    Font.faces = {}
end

--- After a pick: use it now on Trove's screens and redraw them.
function Trove:uiFontChanged()
    pcall(self.applyUiFont, self)
    pcall(function() self:applyLook() end)
    if self.shelf and self.shelf.rebuild then pcall(self.shelf.rebuild, self.shelf, true) end
    if self.home then pcall(self.refreshHome, self) end
    UIManager:setDirty(nil, "full")
end

local function restart_prompt(text)
    local ConfirmBox = require("ui/widget/confirmbox")
    UIManager:show(ConfirmBox:new{
        text = text .. "\n\n" .. _("Restart KOReader now?"),
        ok_text = _("Restart"),
        ok_callback = function() UIManager:restartKOReader() end,
    })
end

function Trove:chooseUiFont(after)
    local entries = {
        { text = _("KOReader's own (Noto Sans)"), callback = function()
            self.settings:delSetting("ui_font")
            self.settings:flush()
            self:closeTopMenu()
            self:uiFontChanged()
            if after then after() end
            restart_prompt(_("Trove's screens are back to KOReader's own font now; the rest of KOReader after a restart."))
        end },
    }
    local current = self.settings:readSetting("ui_font")
    for _i, fam in ipairs(self:fontFamilies()) do
        table.insert(entries, {
            text = fam.name, mandatory = (type(current) == "table" and current.name == fam.name) and "✓" or nil,
            callback = function()
                self.settings:saveSetting("ui_font", { name = fam.name, regular = fam.regular, bold = fam.bold })
                self.settings:flush()
                self:closeTopMenu()
                self:uiFontChanged()
                if after then after() end
                restart_prompt(T(_("Trove's Home and pages use %1 now. KOReader's menus and file browser switch after a restart."), fam.name))
            end,
        })
    end
    self:pushMenu(_("Interface font"), entries)
end

--- crengine's font names (what KOReader's reading Font menu lists).
local function reading_faces()
    local ok, cre = pcall(function()
        require("document/credocument"):engineInit()
        return require("libs/libkoreader-cre")
    end)
    if not ok or not cre then return {} end
    local okf, faces = pcall(cre.getFontFaces)
    if not okf or type(faces) ~= "table" then return {} end
    table.sort(faces, function(a, b) return a:lower() < b:lower() end)
    return faces
end

function Trove:chooseReadingFont(after)
    local current = G_reader_settings:readSetting("cre_font")
    local entries = {}
    for _i, name in ipairs(reading_faces()) do
        table.insert(entries, {
            text = name, mandatory = name == current and "✓" or nil,
            callback = function()
                G_reader_settings:saveSetting("cre_font", name)
                G_reader_settings:flush()
                self:closeTopMenu()
                if after then after() end
                local doc = self.ui and self.ui.document
                if doc and self.ui.font and self.ui.font.onSetFont then
                    -- The book that's open changes now too.
                    pcall(self.ui.font.onSetFont, self.ui.font, name)
                end
                UIManager:show(InfoMessage:new{ timeout = 4,
                    text = T(_("Books open in %1 from now on. A book where you picked a font yourself keeps it."), name) })
            end,
        })
    end
    self:pushMenu(_("Reading font"), entries)
end

--- Where downloaded fonts go: the Kobo's fonts folder when KOReader reads
--- one (EXT_FONT_DIR, /mnt/onboard/fonts on a Kobo), else KOReader's own.
function Trove:fontDir()
    local ext = os.getenv("EXT_FONT_DIR")
    local dir = ext and ext:match("^[^;]+")
    if not dir or dir == "" then dir = require("datastorage"):getDataDir() .. "/fonts" end
    if lfs.attributes(dir, "mode") ~= "directory" then util.makePath(dir) end
    return dir
end

local EXT = { woff2 = "woff2", woff = "woff", opentype = "otf", truetype = "ttf" }
local WEIGHT = { [100] = "Thin", [200] = "ExtraLight", [300] = "Light", [400] = "Regular", [500] = "Medium",
                 [600] = "SemiBold", [700] = "Bold", [800] = "ExtraBold", [900] = "Black" }

--- Copy the server's reader fonts to the Kobo. Returns got, skipped, err.
function Trove:downloadServerFonts()
    local fonts, err = self.api:get("/api/v1/fonts")
    if not fonts then return 0, 0, err end
    local dir = self:fontDir()
    local got, have = 0, 0
    for _i, f in ipairs(fonts) do
        local ext = EXT[f.format] or "ttf"
        local style = (WEIGHT[tonumber(f.weight) or 400] or "Regular") .. (f.style == "italic" and "Italic" or "")
        if style == "RegularItalic" then style = "Italic" end
        local fam = tostring(f.family or "Font"):gsub("[^%w]", "")
        local path = string.format("%s/%s-%s.%s", dir, fam, style, ext)
        if lfs.attributes(path, "mode") == "file" then
            have = have + 1
        elseif self.api:download(f.url, path) then
            got = got + 1
        else
            logger.warn("Trove: couldn't download font", f.family, f.url)
        end
    end
    return got, have, nil
end

function Trove:getServerFonts(after)
    local NetworkMgr = require("ui/network/manager")
    NetworkMgr:runWhenOnline(function()
        local msg = InfoMessage:new{ text = _("Getting fonts from Trove…"), dismissable = false }
        UIManager:show(msg)
        UIManager:forceRePaint()
        local got, have, err = self:downloadServerFonts()
        UIManager:close(msg)
        if after then after() end
        if err then
            UIManager:show(InfoMessage:new{ text = T(_("Couldn't get fonts: %1"), err) })
        elseif got == 0 and have == 0 then
            UIManager:show(InfoMessage:new{ timeout = 5,
                text = _("Trove has no fonts yet. An admin can add them on the web: Settings → Email, backups & tools → Reader fonts.") })
        elseif got == 0 then
            UIManager:show(InfoMessage:new{ text = T(_("All %1 font files are already on this Kobo."), have), timeout = 4 })
        else
            restart_prompt(T(_("Copied %1 font file(s) to %2. KOReader finds new fonts after a restart; then pick them here or in a book's Font menu."),
                got, self:fontDir():match("^%.") and _("KOReader's fonts folder") or self:fontDir()))
        end
    end)
end

function Trove:showFontSettings()
    local page
    local function redraw() if page and page.refresh then page:refresh() end end
    page = self:openPage{
        title = _("Fonts"), subtitle = _("Settings"),
        make = function()
            local ui_font = self.settings:readSetting("ui_font")
            return {
                { kind = "card", items = {
                    { icon = "pen", title = _("Interface font"),
                      sub = type(ui_font) == "table" and ui_font.name or _("KOReader's own (Noto Sans)"),
                      on_tap = function() self:chooseUiFont(redraw) end },
                    { icon = "book", title = _("Reading font"),
                      sub = G_reader_settings:readSetting("cre_font") or _("KOReader's default"),
                      on_tap = function() self:chooseReadingFont(redraw) end },
                } },
                { kind = "label", text = _("From your Trove server") },
                { kind = "card", items = {
                    { icon = "download", title = _("Get fonts from Trove"),
                      sub = _("Copies the fonts your admin added on the web to this Kobo"),
                      on_tap = function() self:getServerFonts(redraw) end },
                } },
            }
        end,
    }
end

end
