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

local function online()
    local ok, NetworkMgr = pcall(require, "ui/network/manager")
    if not ok then return true end
    local ok2, on = pcall(NetworkMgr.isOnline, NetworkMgr)
    return not ok2 or on
end
Api.online = online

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
--- Socket errors in words. "wantread"/"wantwrite" are what the secure
--- (https) socket says when Trove doesn't answer in time.
local NET_WORDS = {
    wantread = "Trove didn't answer in time",
    wantwrite = "Trove didn't answer in time",
    timeout = "Trove didn't answer in time",
    closed = "the connection to Trove dropped",
    ["connection refused"] = "Trove isn't reachable",
}

function Api.netWords(err)
    local e = tostring(err or "")
    for k, v in pairs(NET_WORDS) do
        if e:find(k, 1, true) then return v end
    end
    return e
end

function Api:request(method, path, body, extra_headers)
    local started = os.time()
    local result, err, code = self:requestOnce(method, path, body, extra_headers)
    if result == nil and code == nil and method == "GET" and err ~= "not connected" and not self.quick
            and os.time() - started < 4 then
        -- A dropped connection (Wi-Fi waking up): one more try. Not after a
        -- timeout, though: waiting all over again only makes the freeze longer.
        logger.info("Trove: retrying", path, err)
        result, err, code = self:requestOnce(method, path, body, extra_headers)
    end
    if result == nil and code == nil and err then err = Api.netWords(err) end
    return result, err, code
end

function Api:requestOnce(method, path, body, extra_headers)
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
    if self.quick then
        -- Behind-the-scenes calls on KOReader's main thread (sync, hello):
        -- give up fast so a slow or busy server never freezes the Kobo.
        socketutil:set_timeout(4, 8)
    else
        socketutil:set_timeout(socketutil.LARGE_BLOCK_TIMEOUT, socketutil.LARGE_TOTAL_TIMEOUT)
    end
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
    if self.cache_only then
        -- Building a screen right away: only what's saved, never the network.
        local fh = io.open(file, "r")
        if fh then
            local text = fh:read("*a")
            fh:close()
            local ok, saved = pcall(json.decode, text)
            if ok and type(saved) == "table" then return denull(saved), nil, true end
        end
        self.cache_missed = true
        return nil, "not saved yet", false
    end
    if self.cache_first then
        local fh = io.open(file, "r")
        if fh then
            local text = fh:read("*a")
            fh:close()
            local ok, saved = pcall(json.decode, text)
            if ok and type(saved) == "table" then
                self.served_from_cache = true
                return denull(saved), nil, true
            end
        end
        self.cache_missed = true
    end
    local data, err
    if online() then
        data, err = self:request("GET", full)
    else
        err = "offline"
    end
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

-- Outbox: changes made while offline (status, ratings, highlights) wait on
-- the device and go to Trove the next time it's online, oldest first. A later
-- change with the same key replaces the waiting one (a book's newest status
-- wins), so the queue never grows with repeats.

function Api:queue(key, method, path, body, headers)
    local box = self.settings:readSetting("outbox") or {}
    for i = #box, 1, -1 do
        if key and box[i].key == key then table.remove(box, i) end
    end
    table.insert(box, { key = key, method = method, path = path, body = body, headers = headers, at = os.time() })
    while #box > 500 do table.remove(box, 1) end
    self.settings:saveSetting("outbox", box)
    self.settings:flush()
end

function Api:pending()
    return #(self.settings:readSetting("outbox") or {})
end

--- Send now when online, else keep it for later. Returns result, err, queued.
--- Run fn with short timeouts and no retries (see Api:requestOnce).
function Api:quickly(fn, ...)
    local was = self.quick
    self.quick = true
    local ok, a, b, c = pcall(fn, ...)
    self.quick = was
    if not ok then error(a, 0) end
    return a, b, c
end

function Api:send(key, method, path, body, headers)
    if online() then
        local result, err, code = self:quickly(self.request, self, method, path, body, headers)
        -- A refused change (4xx) won't succeed later either; a network failure might.
        if result or (type(code) == "number" and code >= 400 and code < 500) then return result, err, false end
    end
    self:queue(key, method, path, body, headers)
    return nil, nil, true
end

--- Send what's waiting. Returns sent, left.
function Api:flush()
    local box = self.settings:readSetting("outbox") or {}
    if #box == 0 or not online() then return 0, #box end
    local left, sent = {}, 0
    for i, job in ipairs(box) do
        local result, _, code = self:quickly(self.request, self, job.method, job.path, job.body, job.headers)
        if result or (type(code) == "number" and code >= 400 and code < 500) then
            sent = sent + 1
        else
            for j = i, #box do table.insert(left, box[j]) end
            break
        end
    end
    self.settings:saveSetting("outbox", left)
    self.settings:flush()
    return sent, #left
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
