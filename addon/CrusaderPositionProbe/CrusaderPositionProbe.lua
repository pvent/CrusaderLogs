-- CrusaderPositionProbe
-- Standalone diagnostic addon to test every plausible position, facing, distance,
-- map, range, and live-CLEU API on the custom 2.5.3 client.
-- Results are saved to CrusaderPositionProbeDB (SavedVariables) on /reload or logout.

local ADDON_NAME = "CrusaderPositionProbe"
local PREFIX = "|cff33ccff[PosProbe]|r "

local frame = CreateFrame("Frame")
local cleuActive = false
local cleuSamples = {}
local cleuMaxSamples = 25

local function msg(text)
    if DEFAULT_CHAT_FRAME and DEFAULT_CHAT_FRAME.AddMessage then
        DEFAULT_CHAT_FRAME:AddMessage(PREFIX .. tostring(text))
    else
        print(PREFIX .. tostring(text))
    end
end

local function safeCall(fn, ...)
    if type(fn) ~= "function" then
        return false, "missing"
    end
    return pcall(fn, ...)
end

local function packValues(...)
    local n = select("#", ...)
    if n == 0 then return "empty" end
    local parts = {}
    for i = 1, n do
        local v = select(i, ...)
        if type(v) == "table" then
            if type(v.GetXY) == "function" then
                local ok, x, y = pcall(v.GetXY, v)
                if ok then
                    parts[i] = string.format("Vec2(%s,%s)", tostring(x), tostring(y))
                else
                    parts[i] = "table(GetXY err)"
                end
            else
                parts[i] = "table"
            end
        elseif type(v) == "number" then
            parts[i] = string.format("%.4f", v)
        else
            parts[i] = tostring(v)
        end
    end
    return table.concat(parts, ", ")
end

local function callSummary(fn, ...)
    if type(fn) ~= "function" then
        return "MISSING"
    end
    local results = { pcall(fn, ...) }
    if not results[1] then
        return "ERR: " .. tostring(results[2])
    end
    -- Count actual return values via a helper to preserve trailing nils
    local function fmt(ok, ...)
        if not ok then return "ERR: " .. tostring((...)) end
        return packValues(...)
    end
    return fmt(pcall(fn, ...))
end

local function ensureDB()
    if type(CrusaderPositionProbeDB) ~= "table" then
        CrusaderPositionProbeDB = {}
    end
    if type(CrusaderPositionProbeDB.runs) ~= "table" then
        CrusaderPositionProbeDB.runs = {}
    end
    return CrusaderPositionProbeDB
end

local function getTimestamp()
    if type(date) == "function" then
        return date("%Y-%m-%d %H:%M:%S")
    end
    return tostring(time and time() or 0)
end

-- Extract creatureID from Creature-0-1-0-0-19622-0000... GUIDs
local function extractCreatureID(guid)
    if type(guid) ~= "string" then return nil end
    local unitType, _, _, _, _, npcId = strsplit("-", guid)
    if (unitType == "Creature" or unitType == "Vehicle") and npcId then
        return tonumber(npcId)
    end
    return nil
end

-- =========================================================================
-- 1. Environment & Map Context
-- =========================================================================
local function probeEnv()
    local env = {}
    env.timestamp = getTimestamp()
    env.build = callSummary(GetBuildInfo)
    env.realm = callSummary(GetRealmName)
    env.zone = callSummary(GetZoneText)
    env.realZone = callSummary(GetRealZoneText)
    env.subZone = callSummary(GetSubZoneText)
    env.isInInstance = callSummary(IsInInstance)
    env.instanceInfo = callSummary(GetInstanceInfo)
    env.inCombat = callSummary(UnitAffectingCombat, "player")
    env.loggingCombat = callSummary(LoggingCombat)
    env.advancedCombatLogging = callSummary(GetCVar, "advancedCombatLogging")
    env.inRaid = callSummary(IsInRaid)
    env.inGroup = callSummary(IsInGroup)
    env.groupMembers = callSummary(GetNumGroupMembers)

    if type(C_Map) == "table" then
        local ok, bestMap = safeCall(C_Map.GetBestMapForUnit, "player")
        env.bestMapForPlayer = ok and bestMap or ("ERR: " .. tostring(bestMap))
        if ok and type(bestMap) == "number" then
            if type(C_Map.GetMapInfo) == "function" then
                local ok2, info = safeCall(C_Map.GetMapInfo, bestMap)
                if ok2 and type(info) == "table" then
                    env.bestMapInfo = string.format("id=%s name=%s mapType=%s parent=%s",
                        tostring(info.mapID), tostring(info.name), tostring(info.mapType), tostring(info.parentMapID))
                    env.parentMapID = info.parentMapID
                else
                    env.bestMapInfo = tostring(info)
                end
            end
            if type(C_Map.GetMapWorldSize) == "function" then
                env.bestMapWorldSize = callSummary(C_Map.GetMapWorldSize, bestMap)
            end
            if type(C_Map.GetMapGroupID) == "function" then
                env.bestMapGroupID = callSummary(C_Map.GetMapGroupID, bestMap)
            end
        end
    else
        env.bestMapForPlayer = "C_Map MISSING"
    end

    return env
end

-- =========================================================================
-- 2. Position, Facing, Speed, and Distance APIs
-- =========================================================================
local function collectUnits()
    local units = { "player", "target", "focus", "mouseover", "targettarget", "pet" }
    for i = 1, 4 do units[#units + 1] = "party" .. i end
    for i = 1, 10 do units[#units + 1] = "raid" .. i end
    for i = 1, 4 do units[#units + 1] = "boss" .. i end
    for i = 1, 5 do units[#units + 1] = "nameplate" .. i end

    local active = {}
    for _, u in ipairs(units) do
        local exists = false
        if type(UnitExists) == "function" then
            local ok, res = pcall(UnitExists, u)
            exists = ok and res and true or false
        end
        if exists or u == "player" or u == "target" then
            active[#active + 1] = { unit = u, exists = exists }
        end
    end
    return active
end

local function probePositions(env)
    local out = {}
    local bestMap = type(env.bestMapForPlayer) == "number" and env.bestMapForPlayer or nil
    local parentMap = type(env.parentMapID) == "number" and env.parentMapID or nil

    out.GetPlayerFacing = callSummary(GetPlayerFacing)
    out.ClosestGameObjectPosition = type(ClosestGameObjectPosition) == "function" and "EXISTS" or "MISSING"
    out.GetPlayerMapPosition_global = type(GetPlayerMapPosition) == "function" and "EXISTS" or "MISSING"
    out.units = {}

    for _, entry in ipairs(collectUnits()) do
        local u = entry.unit
        local rec = {
            unit = u,
            exists = entry.exists,
        }
        if entry.exists then
            rec.name = callSummary(UnitName, u)
            rec.guid = callSummary(UnitGUID, u)
            rec.isPlayer = callSummary(UnitIsPlayer, u)
            rec.canAttack = callSummary(UnitCanAttack, "player", u)
            rec.UnitPosition = callSummary(UnitPosition, u)
            rec.UnitDistanceSquared = callSummary(UnitDistanceSquared, u)
            rec.GetUnitSpeed = callSummary(GetUnitSpeed, u)

            if type(GetPlayerMapPosition) == "function" then
                rec.GetPlayerMapPosition = callSummary(GetPlayerMapPosition, u)
            end

            if type(C_Map) == "table" and type(C_Map.GetPlayerMapPosition) == "function" then
                if bestMap then
                    rec.C_Map_bestMap = callSummary(C_Map.GetPlayerMapPosition, bestMap, u)
                end
                if parentMap and parentMap > 0 and parentMap ~= bestMap then
                    rec.C_Map_parentMap = callSummary(C_Map.GetPlayerMapPosition, parentMap, u)
                end
                local okU, uMap = safeCall(C_Map.GetBestMapForUnit, u)
                if okU and type(uMap) == "number" and uMap ~= bestMap then
                    rec.unitBestMap = uMap
                    rec.C_Map_unitMap = callSummary(C_Map.GetPlayerMapPosition, uMap, u)
                end
            end

            local npcId = extractCreatureID(rec.guid)
            if npcId and type(ClosestUnitPosition) == "function" then
                rec.npcId = npcId
                rec.ClosestUnitPosition = callSummary(ClosestUnitPosition, npcId)
            end
        end
        out.units[#out.units + 1] = rec
    end

    return out
end

-- =========================================================================
-- 3. Range / Proximity APIs (non-coordinate distance buckets)
-- =========================================================================
local RANGE_ITEMS = {
    { id = 37727, yd = 5,  name = "Ruby Acorn" },
    { id = 8149,  yd = 5,  name = "Voodoo Charm" },
    { id = 34368, yd = 8,  name = "Attuned Crystal Cores" },
    { id = 32321, yd = 10, name = "Sparrowhawk Net" },
    { id = 1251,  yd = 15, name = "Linen Bandage" },
    { id = 21519, yd = 20, name = "Mistletoe" },
    { id = 1180,  yd = 30, name = "Scroll of Stamina" },
    { id = 34471, yd = 40, name = "Vial of the Sunwell" },
}

local function probeRanges()
    local out = {
        UnitInRange_exists = type(UnitInRange) == "function",
        CheckInteractDistance_exists = type(CheckInteractDistance) == "function",
        IsItemInRange_exists = type(IsItemInRange) == "function",
        IsSpellInRange_exists = type(IsSpellInRange) == "function",
        units = {},
    }

    for _, entry in ipairs(collectUnits()) do
        local u = entry.unit
        if entry.exists and u ~= "player" then
            local rec = {
                unit = u,
                name = callSummary(UnitName, u),
                UnitInRange = callSummary(UnitInRange, u),
                interact1_28yd = callSummary(CheckInteractDistance, u, 1),
                interact2_11yd = callSummary(CheckInteractDistance, u, 2),
                interact3_10yd = callSummary(CheckInteractDistance, u, 3),
                interact4_28yd = callSummary(CheckInteractDistance, u, 4),
            }
            if type(IsItemInRange) == "function" then
                local items = {}
                for _, item in ipairs(RANGE_ITEMS) do
                    local ok, res = pcall(IsItemInRange, item.id, u)
                    if ok and res ~= nil then
                        items[item.yd .. "yd_" .. item.id] = tostring(res)
                    end
                end
                rec.items = items
            end
            out.units[#out.units + 1] = rec
        end
    end

    return out
end

-- =========================================================================
-- 4. Wide API Surface Scan (_G and C_*)
-- =========================================================================
local GLOBAL_PATTERNS = {
    "pos", "coord", "dist", "range", "facing", "closest",
    "mappos", "worldpos", "unitxy", "vector", "telemetry",
    "chronicle", "crusader", "hermes", "super", "custom",
}

local CMAP_PATTERNS = {
    "pos", "coord", "dist", "range", "facing", "world", "map", "unit", "loc",
}

local function matchesAny(lowerName, patterns)
    for _, pat in ipairs(patterns) do
        if string.find(lowerName, pat, 1, true) then
            return true
        end
    end
    return false
end

local function probeAPIScan()
    local globals = {}
    local cTables = {}

    for k, v in pairs(_G) do
        if type(k) == "string" then
            local lk = string.lower(k)
            if type(v) == "function" and matchesAny(lk, GLOBAL_PATTERNS) then
                globals[#globals + 1] = k
            elseif type(v) == "table" and string.sub(k, 1, 2) == "C_" then
                local found = {}
                for fnName, fnVal in pairs(v) do
                    if type(fnName) == "string" and type(fnVal) == "function" then
                        if matchesAny(string.lower(fnName), CMAP_PATTERNS) then
                            found[#found + 1] = fnName
                        end
                    end
                end
                if #found > 0 then
                    table.sort(found)
                    cTables[k] = found
                end
            end
        end
    end

    table.sort(globals)
    return {
        timestamp = getTimestamp(),
        globalCount = #globals,
        globals = globals,
        cTables = cTables,
    }
end

-- =========================================================================
-- 5. Movement Delta Test (snapshot now vs 3 seconds later)
-- =========================================================================
local function takeQuickSnapshot()
    local snap = {
        time = getTimestamp(),
        facing = callSummary(GetPlayerFacing),
        playerPos = callSummary(UnitPosition, "player"),
        playerSpeed = callSummary(GetUnitSpeed, "player"),
    }
    if type(C_Map) == "table" and type(C_Map.GetBestMapForUnit) == "function" then
        local ok, m = safeCall(C_Map.GetBestMapForUnit, "player")
        if ok and type(m) == "number" then
            snap.bestMap = m
            snap.playerMapPos = callSummary(C_Map.GetPlayerMapPosition, m, "player")
        end
    end
    if type(UnitExists) == "function" and UnitExists("target") then
        snap.targetName = callSummary(UnitName, "target")
        snap.targetPos = callSummary(UnitPosition, "target")
        snap.targetDistSq = callSummary(UnitDistanceSquared, "target")
        snap.targetInRange = callSummary(UnitInRange, "target")
        snap.targetInteract3 = callSummary(CheckInteractDistance, "target", 3)
        local okG, guid = safeCall(UnitGUID, "target")
        local npcId = okG and extractCreatureID(guid) or nil
        if npcId and type(ClosestUnitPosition) == "function" then
            snap.targetClosest = callSummary(ClosestUnitPosition, npcId)
        end
    end
    return snap
end

local function runAfter(seconds, callback)
    if type(C_Timer) == "table" and type(C_Timer.After) == "function" then
        C_Timer.After(seconds, callback)
        return
    end
    local f = CreateFrame("Frame")
    local elapsed = 0
    f:SetScript("OnUpdate", function(self, dt)
        elapsed = elapsed + dt
        if elapsed >= seconds then
            self:SetScript("OnUpdate", nil)
            callback()
        end
    end)
end

local function probeMove(label)
    local db = ensureDB()
    local before = takeQuickSnapshot()
    msg("Movement test started (" .. (label or "unlabeled") .. "). Move and turn for 3 seconds...")
    runAfter(3, function()
        local after = takeQuickSnapshot()
        local diffs = {}
        for k, v in pairs(after) do
            if k ~= "time" and tostring(before[k]) ~= tostring(v) then
                diffs[k] = tostring(before[k]) .. " -> " .. tostring(v)
            end
        end
        db.moveTests = db.moveTests or {}
        db.moveTests[#db.moveTests + 1] = {
            label = label or "unlabeled",
            before = before,
            after = after,
            changed = diffs,
        }
        local count = 0
        for k, v in pairs(diffs) do
            count = count + 1
            msg("  CHANGED " .. k .. ": " .. v)
        end
        if count == 0 then
            msg("Movement test done: NO tracked fields changed.")
        else
            msg("Movement test done: " .. count .. " field(s) changed. Saved to DB.")
        end
    end)
end

-- =========================================================================
-- 6. Live CLEU Sniffer
-- =========================================================================
local function stopCleu()
    if not cleuActive then return end
    cleuActive = false
    frame:UnregisterEvent("COMBAT_LOG_EVENT_UNFILTERED")
    local db = ensureDB()
    db.cleuSamples = cleuSamples
    msg("CLEU sniff stopped. Captured " .. #cleuSamples .. " event(s) to DB.")
end

local function startCleu()
    if cleuActive then
        msg("CLEU sniff already running.")
        return
    end
    cleuSamples = {}
    cleuActive = true
    frame:RegisterEvent("COMBAT_LOG_EVENT_UNFILTERED")
    msg("CLEU sniff started for 10s (up to " .. cleuMaxSamples .. " events). Cast/attack/heal something...")
    runAfter(10, stopCleu)
end

frame:SetScript("OnEvent", function(_, event)
    if event == "COMBAT_LOG_EVENT_UNFILTERED" and cleuActive then
        if type(CombatLogGetCurrentEventInfo) ~= "function" then
            stopCleu()
            return
        end
        local info = { CombatLogGetCurrentEventInfo() }
        local n = #info
        if n > 0 then
            local parts = {}
            for i = 1, n do
                parts[i] = tostring(info[i])
            end
            cleuSamples[#cleuSamples + 1] = {
                count = n,
                subevent = tostring(info[2]),
                raw = table.concat(parts, " | "),
            }
            if #cleuSamples >= cleuMaxSamples then
                stopCleu()
            end
        end
    end
end)

-- =========================================================================
-- Full Run & Slash Commands
-- =========================================================================
local function runAll(label)
    local db = ensureDB()
    local env = probeEnv()
    local pos = probePositions(env)
    local rng = probeRanges()
    local run = {
        label = label or "unlabeled",
        env = env,
        positions = pos,
        ranges = rng,
    }
    db.runs[#db.runs + 1] = run

    msg("Saved run #" .. #db.runs .. " [" .. run.label .. "] in " .. tostring(env.realZone) .. " (inInstance=" .. tostring(env.isInInstance) .. ", combat=" .. tostring(env.inCombat) .. ")")
    msg("  Facing=" .. tostring(pos.GetPlayerFacing) .. " | PlayerPos=" .. tostring(pos.units[1] and pos.units[1].UnitPosition))
    if pos.units[1] and pos.units[1].C_Map_bestMap then
        msg("  C_Map(player)=" .. tostring(pos.units[1].C_Map_bestMap))
    end
    msg("  Run /reload when finished to flush CrusaderPositionProbe.lua to disk.")
end

local function printHelp()
    msg("Commands:")
    msg("  /posprobe all [label]  - Run env + position + range probes (e.g. /posprobe all raid_ooc)")
    msg("  /posprobe move [label] - 3s movement delta test (walk & turn after running)")
    msg("  /posprobe scan         - Scan _G and C_* for position/map/custom APIs")
    msg("  /posprobe cleu         - Sniff 10s of live CombatLogGetCurrentEventInfo()")
    msg("  /posprobe clear        - Clear saved probe data")
    msg("  Remember to /reload after testing so SavedVariables are written to disk.")
end

SLASH_CRUSADERPOSITIONPROBE1 = "/posprobe"
SlashCmdList["CRUSADERPOSITIONPROBE"] = function(input)
    local cmd, rest = string.match(input or "", "^%s*(%S*)%s*(.-)%s*$")
    cmd = string.lower(cmd or "")
    if rest == "" then rest = nil end

    if cmd == "all" then
        runAll(rest)
    elseif cmd == "move" then
        probeMove(rest)
    elseif cmd == "scan" then
        local db = ensureDB()
        db.apiScan = probeAPIScan()
        local cCount = 0
        for _ in pairs(db.apiScan.cTables) do cCount = cCount + 1 end
        msg("API scan complete: " .. db.apiScan.globalCount .. " global funcs, " .. cCount .. " C_* tables saved to DB.")
    elseif cmd == "cleu" then
        startCleu()
    elseif cmd == "cleustop" then
        stopCleu()
    elseif cmd == "clear" then
        CrusaderPositionProbeDB = { runs = {} }
        msg("Cleared CrusaderPositionProbeDB.")
    else
        printHelp()
    end
end
