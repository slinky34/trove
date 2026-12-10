--[[ Covers kept in memory, already shrunk to their tile.

Turning a page of covers used to decode every JPEG from disk again. This keeps
the shrunk pictures of the last pages in memory (about 12 MB, oldest dropped
first, like Bookshelf), so paging back and forth and reopening a library is
instant. A dropped picture is only forgotten here, never freed: a screen
still showing it keeps it alive, and the collector frees it after. ]]
local ImageWidget = require("ui/widget/imagewidget")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")

local M = { map = {}, bytes = 0, budget = 12 * 1024 * 1024, gen = 0, hits = 0, misses = 0 }

local function size_of(bb)
    local ok, n = pcall(function() return tonumber(bb.stride) * bb:getHeight() end)
    if ok and n then return n end
    return bb:getWidth() * bb:getHeight() * 4
end

--- A new screen is being built: what it shows from now on is "in use".
function M.newScreen() M.gen = M.gen + 1 end

local function evict()
    if M.bytes <= M.budget then return end
    local list = {}
    for k, v in pairs(M.map) do
        if v.gen < M.gen then table.insert(list, { k = k, v = v }) end
    end
    table.sort(list, function(a, b) return a.v.used < b.v.used end)
    for _, it in ipairs(list) do
        if M.bytes <= M.budget * 0.8 then break end
        M.map[it.k] = nil
        M.bytes = M.bytes - it.v.bytes
    end
end

--- A cover widget for `file` fitted to w×h, from memory when it's there.
function M.image(file, w, h)
    local mtime = lfs.attributes(file, "modification") or 0
    local key = string.format("%s|%dx%d|%d", file, w, h, mtime)
    local hit = M.map[key]
    if not hit then
        M.misses = M.misses + 1
        local iw = ImageWidget:new{ file = file, width = w, height = h, scale_factor = 0 }
        local ok = pcall(iw._render, iw)
        if not ok or not iw._bb then
            logger.dbg("Trove covers: couldn't decode", file)
            return ImageWidget:new{ file = file, width = w, height = h, scale_factor = 0 }
        end
        local bb = iw._bb
        if not iw._bb_disposable then bb = bb:copy() end -- KOReader's own cache owns that one
        iw._bb, iw._bb_disposable = nil, false
        hit = { bb = bb, bytes = size_of(bb) }
        M.map[key] = hit
        M.bytes = M.bytes + hit.bytes
    else
        M.hits = M.hits + 1
    end
    hit.gen, hit.used = M.gen, os.clock()
    evict()
    -- Same size as before (the tile), picture centred in it; no scaling again.
    return ImageWidget:new{ image = hit.bb, image_disposable = false, width = w, height = h, scale_factor = 1 }
end

--- Let go of everything (low memory, or covers were refreshed).
function M.clear()
    M.map, M.bytes = {}, 0
end

return M
