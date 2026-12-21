-- CrusaderLogTracker: Lightweight HP & Resource (Mana/Rage/Energy) snapshot logger
-- for TBC Classic 2.5.3 custom-server combat logs.
--
-- Records compact snapshots to SavedVariables (CrusaderLogTrackerDB) only when a
-- unit's HP or primary resource changes, keeping file size minimal.

local ADDON_NAME = "CrusaderLogTracker"
local DEFAULT_INTERVAL = 0.5
local MAX_SAMPLES = 250000

local frame = CreateFrame("Frame")
local elapsedSinceSample = 0
local inCombat = false
local lastState = {}

local function ensureDB()
    if type(CrusaderLogTrackerDB) ~= "table" then
        CrusaderLogTrackerDB = {}
    end
    if type(CrusaderLogTrackerDB.samples) ~= "table" then
        CrusaderLogTrackerDB.samples = {}
    end
    if type(CrusaderLogTrackerDB.interval) ~= "number" or CrusaderLogTrackerDB.interval < 0.1 then
        CrusaderLogTrackerDB.interval = DEFAULT_INTERVAL
    end
end

local function formatLogTimestamp()
    -- Matches WoWCombatLog local timestamp format: "MM/DD HH:MM:SS.mmm"
    local now = GetTime()
    local ms = math.floor((now - math.floor(now)) * 1000)
    return string.format("%s.%03d", date("%m/%d %H:%M:%S"), ms)
end

local function recordUnit(unit, ts, seenGuids)
    if not UnitExists(unit) then
        return
    end
    local guid = UnitGUID(unit)
    if not guid or seenGuids[guid] then
        return
    end
    seenGuids[guid] = true

    local hp = UnitHealth(unit) or 0
    local maxHp = UnitHealthMax(unit) or 0
    if maxHp <= 0 then
        return
    end
    local powerType = UnitPowerType(unit) or -1
    local power = UnitPower(unit, powerType) or 0
    local maxPower = UnitPowerMax(unit, powerType) or 0

    local stateKey = string.format("%d,%d,%d,%d,%d", hp, maxHp, powerType, power, maxPower)
    if lastState[guid] == stateKey then
        return
    end
    lastState[guid] = stateKey

    local samples = CrusaderLogTrackerDB.samples
    if #samples < MAX_SAMPLES then
        samples[#samples + 1] = string.format("%s,%s,%s", ts, guid, stateKey)
    end
end

local function sampleAllUnits()
    local ts = formatLogTimestamp()
    local seenGuids = {}

    recordUnit("player", ts, seenGuids)
    recordUnit("target", ts, seenGuids)
    recordUnit("focus", ts, seenGuids)

    if IsInRaid() then
        local numMembers = GetNumGroupMembers()
        for i = 1, numMembers do
            recordUnit("raid" .. i, ts, seenGuids)
            recordUnit("raidpet" .. i, ts, seenGuids)
        end
    elseif IsInGroup() then
        local numMembers = GetNumSubgroupMembers()
        for i = 1, numMembers do
            recordUnit("party" .. i, ts, seenGuids)
            recordUnit("partypet" .. i, ts, seenGuids)
        end
    end
end

frame:RegisterEvent("ADDON_LOADED")
frame:RegisterEvent("PLAYER_REGEN_DISABLED")
frame:RegisterEvent("PLAYER_REGEN_ENABLED")

frame:SetScript("OnEvent", function(_, event, arg1)
    if event == "ADDON_LOADED" and arg1 == ADDON_NAME then
        ensureDB()
        DEFAULT_CHAT_FRAME:AddMessage(
            string.format("|cff00ff00[%s]|r Loaded (%d saved samples, interval %.2fs). Commands: /clt status | clear | interval <sec>",
                ADDON_NAME, #CrusaderLogTrackerDB.samples, CrusaderLogTrackerDB.interval)
        )
    elseif event == "PLAYER_REGEN_DISABLED" then
        inCombat = true
        elapsedSinceSample = 0
        lastState = {}
        sampleAllUnits()
    elseif event == "PLAYER_REGEN_ENABLED" then
        sampleAllUnits()
        inCombat = false
    end
end)

frame:SetScript("OnUpdate", function(_, elapsed)
    if not inCombat then
        return
    end
    elapsedSinceSample = elapsedSinceSample + elapsed
    local interval = (CrusaderLogTrackerDB and CrusaderLogTrackerDB.interval) or DEFAULT_INTERVAL
    if elapsedSinceSample >= interval then
        elapsedSinceSample = 0
        sampleAllUnits()
    end
end)

SLASH_CRUSADERLOGTRACKER1 = "/clt"
SlashCmdList["CRUSADERLOGTRACKER"] = function(msg)
    ensureDB()
    local cmd, arg = msg:match("^(%S+)%s*(.*)$")
    cmd = (cmd or "status"):lower()
    if cmd == "clear" then
        CrusaderLogTrackerDB.samples = {}
        lastState = {}
        DEFAULT_CHAT_FRAME:AddMessage("|cff00ff00[CrusaderLogTracker]|r Cleared all saved samples.")
    elseif cmd == "interval" then
        local val = tonumber(arg)
        if val and val >= 0.1 and val <= 5.0 then
            CrusaderLogTrackerDB.interval = val
            DEFAULT_CHAT_FRAME:AddMessage(string.format("|cff00ff00[CrusaderLogTracker]|r Sample interval set to %.2fs.", val))
        else
            DEFAULT_CHAT_FRAME:AddMessage("|cffff5555[CrusaderLogTracker]|r Usage: /clt interval <0.1 - 5.0>")
        end
    else
        DEFAULT_CHAT_FRAME:AddMessage(
            string.format("|cff00ff00[CrusaderLogTracker]|r Samples: %d | Interval: %.2fs | InCombat: %s",
                #CrusaderLogTrackerDB.samples, CrusaderLogTrackerDB.interval, tostring(inCombat))
        )
    end
end
