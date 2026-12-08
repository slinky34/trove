--[[ Clearing out what an older version, a broken update or a crash left
behind, so the plugin works after an update even when the Kobo still holds
leftovers. Runs once after each new version (a minute after start) and from
Trove settings → Repair the plugin.

Each step is safe on its own and never touches books or reading progress:
  * a second copy of the plugin in KOReader's plugins folder (an old zip
    unzipped next to the new one, "trove.koplugin (1)" and the like) is
    switched off by renaming it, since two copies fight over every event;
  * files an older version shipped and the new one doesn't (known from the
    .files list every install leaves) are removed;
  * a half-finished update (.update, .backup) is cleared;
  * unfinished downloads (*.part), empty or broken covers and saved answers
    that no longer read are deleted, so they're fetched again;
  * settings with the wrong shape (from older versions) go back to defaults.
]]
local DataStorage = require("datastorage")
local json = require("json")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")

local M = {}

local function is_dir(p) return lfs.attributes(p, "mode") == "directory" end
local function is_file(p) return lfs.attributes(p, "mode") == "file" end

local function entries(dir)
    local out = {}
    if not is_dir(dir) then return out end
    local ok = pcall(function()
        for name in lfs.dir(dir) do
            if name ~= "." and name ~= ".." then table.insert(out, name) end
        end
    end)
    if not ok then return {} end
    return out
end

local function rmtree(path)
    if is_dir(path) then
        for _, name in ipairs(entries(path)) do rmtree(path .. "/" .. name) end
        lfs.rmdir(path)
    else
        os.remove(path)
    end
end
M.rmtree = rmtree

local function read_all(path)
    local fh = io.open(path, "rb")
    if not fh then return nil end
    local data = fh:read("*a")
    fh:close()
    return data
end

local function absolute(dir)
    if dir and dir:sub(1, 1) ~= "/" then
        dir = (lfs.currentdir() or ".") .. "/" .. dir:gsub("^%./", "")
    end
    return dir
end

--- Is the folder at `path` a copy of this plugin?
local function is_trove_copy(path)
    local meta = read_all(path .. "/_meta.lua") or ""
    if meta:find('fullname%s*=%s*_%("Trove"%)') then return true end
    local main = read_all(path .. "/main.lua") or ""
    return main:find('name%s*=%s*"trove"') ~= nil and main:find("trove_api") ~= nil
end

local function version_of(path)
    local meta = read_all(path .. "/_meta.lua") or ""
    local t = {}
    for n in (meta:match('version%s*=%s*"([^"]+)"') or "0"):gmatch("%d+") do table.insert(t, tonumber(n)) end
    return t
end

--- Which of two copies to keep: the newer version, then the one named
--- trove.koplugin, then the first by name. True when a beats b.
local function better(a, b)
    local va, vb = version_of(a), version_of(b)
    for i = 1, math.max(#va, #vb) do
        local x, y = va[i] or 0, vb[i] or 0
        if x ~= y then return x > y end
    end
    local na, nb = a:match("[^/]+$"), b:match("[^/]+$")
    if (na == "trove.koplugin") ~= (nb == "trove.koplugin") then return na == "trove.koplugin" end
    return na < nb
end

local function switch_off(path, fixed)
    local target = path .. ".trove-duplicate"
    if is_dir(target) then rmtree(target) end
    if os.rename(path, target) then
        table.insert(fixed, "switched off a second copy of the plugin (" .. path:match("[^/]+$") .. ")")
        return true
    end
end

--- Other copies of the plugin in the plugins folder: two copies fight over
--- every event. The older one is renamed so KOReader (which loads only
--- folders ending in .koplugin) skips it. Returns true when the older copy
--- was this one, so KOReader has to restart onto the other.
function M.duplicates(plugin_dir, fixed)
    local parent, own = plugin_dir:match("^(.*)/([^/]+)/?$")
    if not parent then return end
    local self_off = false
    for _, name in ipairs(entries(parent)) do
        local path = parent .. "/" .. name
        if not self_off and name ~= own and name:match("%.koplugin$") and is_dir(path) and is_trove_copy(path) then
            if better(plugin_dir, path) then
                switch_off(path, fixed)
            elseif switch_off(plugin_dir, fixed) then
                self_off = true
            end
        end
    end
    if self_off then return true end
    -- A zip unzipped one level too deep: trove.koplugin/trove.koplugin.
    local nested = plugin_dir .. "/trove.koplugin"
    if is_dir(nested) then
        rmtree(nested)
        table.insert(fixed, "removed a copy of the plugin nested inside itself")
    end
    return false
end

--- Files an older version had that this one doesn't.
function M.staleFiles(plugin_dir, fixed)
    local list = read_all(plugin_dir .. "/.files")
    if not list or list == "" then return end
    local keep = {}
    for line in list:gmatch("[^\n]+") do keep[line] = true end
    if not keep["main.lua"] then return end  -- not a list we trust
    local function walk(rel)
        local dir = rel == "" and plugin_dir or (plugin_dir .. "/" .. rel)
        for _, name in ipairs(entries(dir)) do
            local r = rel == "" and name or (rel .. "/" .. name)
            if name:sub(1, 1) ~= "." then
                if is_dir(dir .. "/" .. name) then
                    walk(r)
                elseif name:match("%.lua$") and not keep[r] and name ~= "trove_config.lua" then
                    os.remove(dir .. "/" .. name)
                    table.insert(fixed, "removed an old file (" .. r .. ")")
                end
            end
        end
    end
    walk("")
end

function M.leftoverUpdate(plugin_dir, fixed)
    for _, name in ipairs({ ".update", ".backup" }) do
        if is_dir(plugin_dir .. "/" .. name) then
            rmtree(plugin_dir .. "/" .. name)
            table.insert(fixed, "cleared an unfinished update")
        end
    end
end

--- Unfinished downloads, empty or broken covers, unreadable saved answers.
function M.caches(fixed, thorough)
    local cache = DataStorage:getDataDir() .. "/cache"
    local covers, parts, answers = 0, 0, 0
    for _, sub in ipairs({ "trove-covers-small", "trove-api" }) do
        local dir = cache .. "/" .. sub
        for _, name in ipairs(entries(dir)) do
            local path = dir .. "/" .. name
            local size = lfs.attributes(path, "size") or 0
            if name:match("%.part$") then
                os.remove(path) parts = parts + 1
            elseif name:match("%.jpg$") then
                -- A JPEG starts FF D8; anything else (an error page, a cut-off file) won't draw.
                local bad = size < 100
                if not bad and thorough then
                    local fh = io.open(path, "rb")
                    local head = fh and fh:read(2)
                    if fh then fh:close() end
                    bad = head ~= "\255\216"
                end
                if bad then os.remove(path) covers = covers + 1 end
            elseif name:match("%.json$") and (size == 0 or thorough) then
                local ok = size > 0 and pcall(json.decode, read_all(path) or "")
                if not ok then os.remove(path) answers = answers + 1 end
            end
        end
    end
    local old = cache .. "/trove-covers"
    if is_dir(old) then rmtree(old) table.insert(fixed, "removed the old full-size covers") end
    if parts > 0 then table.insert(fixed, parts .. " unfinished download(s)") end
    if covers > 0 then table.insert(fixed, covers .. " broken cover(s), fetched again when shown") end
    if answers > 0 then table.insert(fixed, answers .. " unreadable saved list(s)") end
end

-- Settings that must be tables (lists or maps) wherever they're read.
local TABLES = {
    "comic_files", "custom_props", "doc_props", "downloads", "follow_series", "home_sections",
    "kosync", "library_dirs", "library_views", "opds_servers", "outbox", "series_modes",
    "series_views", "server_prefs", "shortcut_backup", "stats", "summary",
}

function M.settings(settings, fixed)
    local changed = false
    for _, key in ipairs(TABLES) do
        local v = settings:readSetting(key)
        if v ~= nil and type(v) ~= "table" then
            settings:delSetting(key)
            changed = true
            table.insert(fixed, "reset a damaged setting (" .. key .. ")")
        end
    end
    -- Waiting changes that can't be sent (no method or address) would block the rest.
    local box = settings:readSetting("outbox")
    if type(box) == "table" then
        local good = {}
        for _, job in ipairs(box) do
            if type(job) == "table" and type(job.method) == "string" and type(job.path) == "string" then
                table.insert(good, job)
            end
        end
        if #good ~= #box then
            settings:saveSetting("outbox", good)
            changed = true
            table.insert(fixed, (#box - #good) .. " broken waiting change(s)")
        end
    end
    for _, key in ipairs({ "server", "api_key", "username" }) do
        local v = settings:readSetting(key)
        if v ~= nil and type(v) ~= "string" then
            settings:delSetting(key)
            changed = true
            table.insert(fixed, "reset a damaged setting (" .. key .. ")")
        end
    end
    if changed then settings:flush() end
end

--- Everything above. thorough: also opens every cover and saved list.
--- Returns the list of what was fixed (empty when all was well), and true
--- when this copy was the older duplicate and KOReader must restart.
function M.run(plugin_dir, settings, thorough)
    plugin_dir = absolute(plugin_dir)
    local fixed = {}
    local ok_dup, moved = pcall(M.duplicates, plugin_dir, fixed)
    if not ok_dup then logger.warn("Trove cleanup step failed:", moved) end
    if ok_dup and moved then return fixed, true end
    for _, step in ipairs({
        function() M.leftoverUpdate(plugin_dir, fixed) end,
        function() M.staleFiles(plugin_dir, fixed) end,
        function() M.caches(fixed, thorough) end,
        function() M.settings(settings, fixed) end,
    }) do
        local ok, err = pcall(step)
        if not ok then logger.warn("Trove cleanup step failed:", err) end
    end
    if #fixed > 0 then logger.info("Trove cleanup:", table.concat(fixed, "; ")) end
    return fixed, false
end

return M
