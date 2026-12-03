--[[ Talking to Trove over HTTP(S). Every call carries the device's API key. ]]
local json = require("json")
local logger = require("logger")
local ltn12 = require("ltn12")
local socketutil = require("socketutil")

local Api = {}
Api.__index = Api

--- JSON null comes back as a sentinel (json.null, a function); turn it into nil
--- so `item.progress and item.progress.percent` style checks work.
local function denull(v)
    if v == json.null or type(v) == "function" or type(v) == "userdata" then return nil end
    if type(v) == "table" then
        local out = {}
        for k, x in pairs(v) do out[k] = denull(x) end
        return out
    end
    return v
end
Api.denull = denull

function Api.new(settings)
    return setmetatable({ settings = settings }, Api)
end

--- The server address, cleaned up: "192.168.1.10:11881" or "trove.example.com"
--- typed without http:// would otherwise fail with "invalid host 'nil'".
function Api.normalize(s)
    if type(s) ~= "string" then return nil end
    s = s:gsub("^%s+", ""):gsub("%s+$", ""):gsub("/+$", "")
    if s == "" then return nil end
    if not s:match("^%a[%w+.-]*://") then s = "http://" .. s end
    return s
end

function Api:server()
    return Api.normalize(self.settings:readSetting("server"))
end

function Api:isConnected()
    return self:server() ~= nil and self.settings:readSetting("api_key") ~= nil
end

--- KOReader's socket.http handles https:// itself (its LuaSocket is patched
--- for it, as the OPDS and sync plugins rely on). Calling LuaSec's ssl.https
--- directly with a request table fails on devices with "invalid host 'nil'".
local function client_for(url)
    return require("socket.http")
end

local function urlencode(s)
    return (tostring(s):gsub("[^%w%-_%.~]", function(c) return string.format("%%%02X", c:byte()) end))
end
Api.urlencode = urlencode

function Api:query(params)
    local out = {}
    for k, v in pairs(params or {}) do
        if v ~= nil then table.insert(out, k .. "=" .. urlencode(v)) end
    end
    table.sort(out)
    return #out > 0 and ("?" .. table.concat(out, "&")) or ""
end

--- method, path ("/api/v1/..."), optional body table. Returns decoded, err, code.
function Api:request(method, path, body, extra_headers)
    local server = self:server()
    if not server then return nil, "not connected" end
    local url = path:match("^https?://") and path or (server .. path)
    local sink = {}
    local payload = body and json.encode(body) or nil
    local headers = {
        ["Accept"] = "application/json",
        ["Accept-Encoding"] = "identity",
        ["User-Agent"] = "Trove-KOReader",
    }
    local key = self.settings:readSetting("api_key")
    if key then headers["X-Api-Key"] = key end
    for k, v in pairs(extra_headers or {}) do headers[k] = v end
    if payload then
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = tostring(#payload)
    end
    socketutil:set_timeout(socketutil.LARGE_BLOCK_TIMEOUT, socketutil.LARGE_TOTAL_TIMEOUT)
    local ok, code = client_for(url).request{
        url = url,
        method = method,
        headers = headers,
        source = payload and ltn12.source.string(payload) or nil,
        sink = ltn12.sink.table(sink),
    }
    socketutil:reset_timeout()
    if not ok then return nil, tostring(code) end
    local text = table.concat(sink)
    local decoded
    if text ~= "" then
        local parsed_ok, result = pcall(json.decode, text)
        if parsed_ok then decoded = denull(result) end
    end
    if type(code) ~= "number" or code < 200 or code >= 300 then
        local msg = type(decoded) == "table" and (decoded.detail or decoded.message) or nil
        if type(msg) ~= "string" then msg = "HTTP " .. tostring(code) end
        logger.warn("Trove:", method, path, msg)
        return nil, msg, code
    end
    return decoded or {}, nil, code
end

function Api:get(path, params) return self:request("GET", path .. self:query(params)) end

--- Like get, but remembers the last good answer on the device, so lists still
--- open without Wi-Fi. Returns data, err, stale (true when it's the saved copy).
function Api:getCached(path, params)
    local full = path .. self:query(params)
    local DataStorage = require("datastorage")
    local dir = DataStorage:getDataDir() .. "/cache/trove-api"
    local file = dir .. "/" .. require("ffi/sha2").md5((self:server() or "") .. full) .. ".json"
    local data, err = self:request("GET", full)
    if data then
        local lfs = require("libs/libkoreader-lfs")
        if lfs.attributes(dir, "mode") ~= "directory" then require("util").makePath(dir) end
        local fh = io.open(file, "w")
        if fh then
            local ok, text = pcall(json.encode, data)
            if ok then fh:write(text) end
            fh:close()
        end
        return data, nil, false
    end
    local fh = io.open(file, "r")
    if fh then
        local text = fh:read("*a")
        fh:close()
        local ok, saved = pcall(json.decode, text)
        if ok and type(saved) == "table" then return denull(saved), err, true end
    end
    return nil, err, false
end

--- Save a URL (or server path) to a file. Writes to <dest>.part, then renames.
function Api:download(path, dest)
    local server = self:server()
    local url = path:match("^https?://") and path or (server .. path)
    local tmp = dest .. ".part"
    local fh, open_err = io.open(tmp, "wb")
    if not fh then return false, open_err end
    local headers = { ["Accept-Encoding"] = "identity", ["User-Agent"] = "Trove-KOReader" }
    local key = self.settings:readSetting("api_key")
    if key then headers["X-Api-Key"] = key end
    socketutil:set_timeout(socketutil.FILE_BLOCK_TIMEOUT, socketutil.FILE_TOTAL_TIMEOUT)
    local ok, code = client_for(url).request{
        url = url, method = "GET", headers = headers, sink = ltn12.sink.file(fh),
    }
    socketutil:reset_timeout()
    if not ok or code ~= 200 then
        os.remove(tmp)
        return false, "HTTP " .. tostring(code)
    end
    os.remove(dest)
    local renamed, err = os.rename(tmp, dest)
    if not renamed then return false, err end
    return true
end

--- Sign in with a Trove username and password and make a key for this device.
function Api:signIn(server, username, password, device)
    self.settings:saveSetting("server", Api.normalize(server) or server)
    self.settings:delSetting("api_key")
    local login, err = self:request("POST", "/api/v1/auth/login", { username = username, password = password })
    if not login then return nil, err end
    local made
    made, err = self:request("POST", "/api/v1/me/api-keys", { name = "KOReader · " .. (device or "e-reader") },
        { ["Authorization"] = "Bearer " .. tostring(login.access_token) })
    if not made or not made.key then return nil, err or "no key" end
    self.settings:saveSetting("api_key", made.key)
    self.settings:saveSetting("username", username)
    return true
end

return Api
