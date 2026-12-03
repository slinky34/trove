--[[ Self-update from the Trove server.

Trove serves a list of the plugin's files with checksums (/koreader/plugin/latest).
If its version is newer, every file is downloaded into a staging folder, checked,
and only then moved over the installed plugin, so a dropped connection can't
leave a half-updated plugin behind. Needs no unzip tool on the device.
]]
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local sha2 = require("ffi/sha2")

local Updater = {}
Updater.__index = Updater

local DAY = 24 * 3600

function Updater.new(api, settings, plugin_dir, current_version)
    return setmetatable({
        api = api, settings = settings, dir = plugin_dir, current = current_version,
    }, Updater)
end

--- "2.10.0" > "2.9.3"
function Updater.newer(a, b)
    local function parts(v)
        local t = {}
        for n in tostring(v or "0"):gmatch("%d+") do table.insert(t, tonumber(n)) end
        return t
    end
    local pa, pb = parts(a), parts(b)
    for i = 1, math.max(#pa, #pb) do
        local x, y = pa[i] or 0, pb[i] or 0
        if x ~= y then return x > y end
    end
    return false
end

--- Returns latest info table when an update is available, false when up to date, nil, err on failure.
function Updater:check()
    local latest, err = self.api:get("/api/v1/koreader/plugin/latest")
    if not latest then return nil, err end
    self.settings:saveSetting("update_checked_at", os.time())
    self.settings:flush()
    if Updater.newer(latest.version, self.current) then
        self.settings:saveSetting("update_available", latest.version)
        return latest
    end
    self.settings:delSetting("update_available")
    return false
end

function Updater:dueForCheck()
    if self.settings:isFalse("auto_update_check") then return false end
    local last = self.settings:readSetting("update_checked_at") or 0
    return os.time() - last > DAY
end

local function read_all(path)
    local fh = io.open(path, "rb")
    if not fh then return nil end
    local data = fh:read("*a")
    fh:close()
    return data
end

local function mkdirs(path)
    local acc = ""
    for part in path:gmatch("[^/]+") do
        acc = acc .. "/" .. part
        if lfs.attributes(acc, "mode") == nil then lfs.mkdir(acc) end
    end
end

local function dirname(path) return path:match("^(.*)/[^/]*$") or "." end

--- Download, verify and install `latest` (from check()). Returns true or nil, err.
function Updater:install(latest)
    local staging = self.dir .. ".update"
    mkdirs(staging)
    for _, f in ipairs(latest.files or {}) do
        if f.path:find("%.%.") or f.path:sub(1, 1) == "/" then return nil, "bad file name " .. f.path end
        local dest = staging .. "/" .. f.path
        mkdirs(dirname(dest))
        local ok, err = self.api:download("/api/v1/koreader/plugin/file?path=" .. self.api.urlencode(f.path), dest)
        if not ok then return nil, f.path .. ": " .. tostring(err) end
        local data = read_all(dest)
        if not data or sha2.sha256(data) ~= f.sha256 then
            return nil, f.path .. ": checksum mismatch"
        end
    end
    -- Everything arrived intact: move it into place.
    for _, f in ipairs(latest.files or {}) do
        local target = self.dir .. "/" .. f.path
        mkdirs(dirname(target))
        os.remove(target)
        local ok, err = os.rename(staging .. "/" .. f.path, target)
        if not ok then
            logger.warn("Trove updater: couldn't move", f.path, err)
            return nil, err
        end
    end
    self.settings:delSetting("update_available")
    self.settings:flush()
    return true
end

return Updater
