--[[ Giving memory back after a screen is rebuilt.

A cover image's pixels live outside Lua (C memory behind a tiny handle), so
LuaJIT's collector doesn't know how much an old screen is really holding.
Pages of covers can pile up until a Kobo runs out of memory. After each
rebuild we do a little collecting work right away, and every few rebuilds a
full pass, cut into short slices that wait for the screen to be quiet, so it
never stalls a swipe. ]]
local UIManager = require("ui/uimanager")

local M = { rebuilds = 0, running = false, last_input = 0 }

local FULL_EVERY = 4      -- rebuilds between full passes
local SLICE_S = 0.03      -- longest collecting slice
local QUIET_S = 0.6       -- wait this long after the last rebuild

local function now()
    local ok, time = pcall(require, "ui/time")
    if ok and time and time.now and time.to_s then return time.to_s(time.now()) end
    return os.clock()
end

local function slice()
    if now() - M.last_input < QUIET_S then
        return UIManager:scheduleIn(QUIET_S, slice)
    end
    local t0 = now()
    local done = false
    repeat
        done = collectgarbage("step", 64)
    until done or now() - t0 >= SLICE_S
    if done then
        M.running = false
    else
        UIManager:scheduleIn(0.05, slice)
    end
end

--- Call right after a screen's old widgets were freed and new ones built.
function M.afterRebuild()
    M.last_input = now()
    collectgarbage("step", 200)
    M.rebuilds = M.rebuilds + 1
    if M.rebuilds >= FULL_EVERY and not M.running then
        M.rebuilds = 0
        M.running = true
        UIManager:scheduleIn(QUIET_S, slice)
    end
end

return M
