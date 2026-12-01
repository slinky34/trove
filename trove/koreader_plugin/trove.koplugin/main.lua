--[[
Trove for KOReader.

  * "Connect to Trove" checks your sync login, then points KOReader's built-in
    Progress sync plugin at Trove and adds Trove to the OPDS catalog list.
  * Pushes reading status (finished / reading) when you mark a book complete.
  * Pushes highlights and notes for the open book to Trove (on close, or by hand).

It talks to Trove's kosync endpoint, using the same sync username/password you
set in Trove -> Settings -> KOReader.
]]

local DataStorage = require("datastorage")
local InfoMessage = require("ui/widget/infomessage")
local LuaSettings = require("luasettings")
local MultiInputDialog = require("ui/widget/multiinputdialog")
local NetworkMgr = require("ui/network/manager")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local logger = require("logger")
local md5 = require("ffi/sha2").md5
local util = require("util")
local _ = require("gettext")
local T = require("ffi/util").template

local Trove = WidgetContainer:extend{
    name = "trove",
    is_doc_only = false,
}

local function settings()
    return LuaSettings:open(DataStorage:getSettingsDir() .. "/trove.lua")
end

function Trove:init()
    self.settings = settings()
    self.ui.menu:registerToMainMenu(self)
end

-- HTTP ---------------------------------------------------------------------

function Trove:request(method, path, body)
    local http = require("socket.http")
    local ltn12 = require("ltn12")
    local socketutil = require("socketutil")
    local json = require("json")

    local server = self.settings:readSetting("server")
    if not server then return nil, _("Not connected to Trove yet") end
    local sink = {}
    local payload = body and json.encode(body) or nil
    local headers = {
        ["Accept"] = "application/vnd.koreader.v1+json",
        ["x-auth-user"] = self.settings:readSetting("username"),
        ["x-auth-key"] = self.settings:readSetting("userkey"),
    }
    if payload then
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = tostring(#payload)
    end
    socketutil:set_timeout(socketutil.LARGE_BLOCK_TIMEOUT, socketutil.LARGE_TOTAL_TIMEOUT)
    local ok, code = http.request{
        url = server:gsub("/+$", "") .. "/kosync" .. path,
        method = method,
        headers = headers,
        source = payload and ltn12.source.string(payload) or nil,
        sink = ltn12.sink.table(sink),
    }
    socketutil:reset_timeout()
    if not ok then return nil, tostring(code) end
    local text = table.concat(sink)
    local decoded = nil
    if text ~= "" then
        local parsed_ok, result = pcall(json.decode, text)
        if parsed_ok then decoded = result end
    end
    if code ~= 200 and code ~= 201 then
        return nil, (decoded and decoded.message) or ("HTTP " .. tostring(code))
    end
    return decoded or {}
end

-- Setup --------------------------------------------------------------------

function Trove:configureBuiltins(server, username, userkey, password)
    -- Built-in Progress sync plugin.
    local kosync = G_reader_settings:readSetting("kosync") or {}
    kosync.custom_server = server:gsub("/+$", "") .. "/kosync"
    kosync.username = username
    kosync.userkey = userkey
    G_reader_settings:saveSetting("kosync", kosync)

    -- OPDS catalog entry (Trove username/password, not the sync login).
    local opds_user = self.settings:readSetting("opds_username")
    local opds_pass = self.settings:readSetting("opds_password")
    if opds_user and opds_user ~= "" then
        local servers = G_reader_settings:readSetting("opds_servers") or {}
        local url = server:gsub("/+$", "") .. "/opds"
        local found = false
        for _, s in ipairs(servers) do
            if s.url == url then
                s.username, s.password, found = opds_user, opds_pass, true
            end
        end
        if not found then
            table.insert(servers, { title = "Trove", url = url, username = opds_user, password = opds_pass })
        end
        G_reader_settings:saveSetting("opds_servers", servers)
    end
    G_reader_settings:flush()
end

function Trove:showConnectDialog()
    local dialog
    dialog = MultiInputDialog:new{
        title = _("Connect to Trove"),
        fields = {
            { text = self.settings:readSetting("server") or "", hint = "http://192.168.1.10:11881" },
            { text = self.settings:readSetting("username") or "", hint = _("Sync username (Trove → Settings → KOReader)") },
            { text = "", hint = _("Sync password"), text_type = "password" },
            { text = self.settings:readSetting("opds_username") or "", hint = _("Trove username (for the OPDS catalog, optional)") },
            { text = "", hint = _("Trove password (optional)"), text_type = "password" },
        },
        buttons = {{
            { text = _("Cancel"), id = "close", callback = function() UIManager:close(dialog) end },
            { text = _("Connect"), is_enter_default = true, callback = function()
                local f = dialog:getFields()
                UIManager:close(dialog)
                self:connect(f[1], f[2], f[3], f[4], f[5])
            end },
        }},
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

function Trove:connect(server, username, password, opds_user, opds_pass)
    server = util.trim(server or "")
    if server == "" or username == "" or password == "" then
        UIManager:show(InfoMessage:new{ text = _("Server, sync username and password are required.") })
        return
    end
    if not server:match("^https?://") then server = "http://" .. server end
    self.settings:saveSetting("server", server)
    self.settings:saveSetting("username", username)
    self.settings:saveSetting("userkey", md5(password))
    if opds_user and opds_user ~= "" then
        self.settings:saveSetting("opds_username", opds_user)
        self.settings:saveSetting("opds_password", opds_pass)
    end
    NetworkMgr:runWhenOnline(function()
        local result, err = self:request("GET", "/users/auth")
        if not result then
            UIManager:show(InfoMessage:new{ text = T(_("Trove didn't accept that login: %1"), err) })
            return
        end
        self.settings:flush()
        self:configureBuiltins(server, username, md5(password))
        UIManager:show(InfoMessage:new{
            text = _("Connected. Progress sync now uses Trove and Trove was added to the OPDS catalog. Restart KOReader to apply."),
        })
    end)
end

-- Document helpers ----------------------------------------------------------

function Trove:documentHash()
    if not self.ui.document then return nil end
    local hash = self.ui.doc_settings and self.ui.doc_settings:readSetting("partial_md5_checksum")
    if not hash then hash = util.partialMD5(self.ui.document.file) end
    return hash
end

function Trove:collectAnnotations()
    local out = {}
    local list = (self.ui.annotation and self.ui.annotation.annotations)
        or (self.ui.bookmark and self.ui.bookmark.bookmarks) or {}
    for _, a in ipairs(list) do
        if a.text or a.notes or a.note then
            local pos = a.pos0 or a.page
            table.insert(out, {
                text = a.text,
                note = a.note or a.notes,
                chapter = a.chapter,
                page = a.pageno or (type(a.page) == "number" and a.page or nil),
                locator = type(pos) == "table" and (tostring(pos.page or "") .. ":" .. tostring(pos.x or "") .. ":" .. tostring(pos.y or "")) or tostring(pos or ""),
                color = a.color,
                datetime = a.datetime,
            })
        end
    end
    return out
end

function Trove:pushAnnotations(quiet)
    local hash = self:documentHash()
    if not hash or not self.settings:readSetting("server") then return end
    local props = self.ui.doc_props or {}
    NetworkMgr:runWhenOnline(function()
        local result, err = self:request("PUT", "/trove/annotations", {
            document = hash,
            title = props.display_title or props.title,
            annotations = self:collectAnnotations(),
        })
        if not quiet then
            UIManager:show(InfoMessage:new{
                text = result and T(_("Sent %1 highlights to Trove."), result.saved or 0)
                    or T(_("Couldn't send highlights: %1"), err),
                timeout = 3,
            })
        end
        if not result then logger.warn("Trove: annotation push failed", err) end
    end)
end

function Trove:pushStatus(status)
    local hash = self:documentHash()
    if not hash or not self.settings:readSetting("server") then return end
    NetworkMgr:runWhenOnline(function()
        local result, err = self:request("PUT", "/trove/status", { document = hash, status = status })
        if not result then logger.warn("Trove: status push failed", err) end
    end)
end

-- Events ---------------------------------------------------------------------

function Trove:onCloseDocument()
    if self.settings:isTrue("push_annotations_on_close") and NetworkMgr:isOnline() then
        self:pushAnnotations(true)
    end
end

-- KOReader fires this when the book's status changes in the book status page.
function Trove:onMarkBook(status)
    self:pushStatus(status)
end

function Trove:onBookStatusChanged(status)
    self:pushStatus(status)
end

-- Menu -----------------------------------------------------------------------

function Trove:addToMainMenu(menu_items)
    menu_items.trove = {
        text = _("Trove"),
        sorting_hint = "tools",
        sub_item_table = {
            {
                text_func = function()
                    local server = self.settings:readSetting("server")
                    return server and T(_("Connected to %1"), server) or _("Connect to Trove…")
                end,
                keep_menu_open = true,
                callback = function() self:showConnectDialog() end,
            },
            {
                text = _("Send highlights for this book"),
                enabled_func = function() return self.ui.document ~= nil end,
                callback = function() self:pushAnnotations(false) end,
            },
            {
                text = _("Send highlights when closing a book"),
                checked_func = function() return self.settings:isTrue("push_annotations_on_close") end,
                callback = function()
                    self.settings:flipNilOrFalse("push_annotations_on_close")
                    self.settings:flush()
                end,
            },
            {
                text = _("Mark this book finished in Trove"),
                enabled_func = function() return self.ui.document ~= nil end,
                callback = function() self:pushStatus("complete") end,
            },
        },
    }
end

return Trove
