-- CrusaderLogTracker: HP/resource snapshots, plus class, talents and gear per player,
-- for TBC Classic 2.5.3 custom-server combat logs.
--
-- SavedVariables layout (CrusaderLogTrackerDB, version 2):
--   samples = { "<sample>;<sample>;...", ... }
--       sample: MM/DD HH:MM:SS.mmm,guid,hp,maxHp,powerType,power,maxPower
--   players = { "P2~time~guid~name~CLASS~race~level~faction~t1/t2/t3~str/agi/sta/int/spi/armor~gear", ... }
--       gear: slot:itemId:itemLevel:enchantId:gemId.gemLevel,gemId.gemLevel;...
--   pets = { ["Pet-guid"] = "ownerGuid~ownerName" }  (also guardians, read from their tooltip)
--   instances = { "I1~time~instanceId~difficultyId~difficultyName~name~maxPlayers", ... }

local ADDON_NAME = "CrusaderLogTracker"
local DB_VERSION = 2
local DEFAULT_INTERVAL = 0.5
local HEARTBEAT = 5          -- rewrite unchanged values this often, so gaps are detectable
local CHUNK_SIZE = 100       -- samples per saved string (Lua limits constants per file)
local MAX_SAMPLES = 1000000
local MAX_PLAYER_RECORDS = 5000
local INSPECT_DELAY = 2      -- seconds between inspect requests
local INSPECT_TIMEOUT = 5
local INSPECT_REFRESH = 1800 -- re-inspect a player after this many seconds
local INSPECT_MIN_SLOTS = 14 -- retry if fewer slots loaded (unless max retries hit)
local INSPECT_MAX_RETRIES = 4

local frame = CreateFrame("Frame")
local sinceSample, sinceScan = 0, 0
local tracking = false
local lastState, lastWrite = {}, {}
local buffer = {}
local lastPlayerRecord = {}
local inspectedAt, attemptedAt, inspectRetries = {}, {}, {}
local pendingGuid, pendingUnit, pendingSince
local wallSecond, wallTick = nil, 0

local function say(text)
    DEFAULT_CHAT_FRAME:AddMessage("|cff00ff00[" .. ADDON_NAME .. "]|r " .. text)
end

local function ensureDB()
    if type(CrusaderLogTrackerDB) ~= "table" then CrusaderLogTrackerDB = {} end
    local db = CrusaderLogTrackerDB
    if type(db.samples) ~= "table" then db.samples = {} end
    if type(db.players) ~= "table" then db.players = {} end
    if type(db.pets) ~= "table" then db.pets = {} end
    if type(db.instances) ~= "table" then db.instances = {} end
    if type(db.lastInspect) ~= "table" then db.lastInspect = {} end
    if type(db.sampleCount) ~= "number" then db.sampleCount = #db.samples end
    if type(db.interval) ~= "number" or db.interval < 0.1 then db.interval = DEFAULT_INTERVAL end
    db.version = DB_VERSION
end

-- GetTime() is not aligned to wall-clock seconds, so note when time() ticks over
-- and measure milliseconds from there.
local function updateClock()
    local now = time()
    if now ~= wallSecond then
        wallSecond, wallTick = now, GetTime()
    end
end

local function timestamp()
    updateClock()
    local ms = math.floor((GetTime() - wallTick) * 1000)
    if ms > 999 then ms = 999 end
    if ms < 0 then ms = 0 end
    return string.format("%s.%03d", date("%m/%d %H:%M:%S", wallSecond), ms)
end

local function flush()
    if #buffer > 0 then
        local samples = CrusaderLogTrackerDB.samples
        samples[#samples + 1] = table.concat(buffer, ";")
        buffer = {}
    end
end

-- Calls fn(unit, petUnit) for the player and every group member.
local function forEachMember(fn)
    if IsInRaid() then
        for i = 1, GetNumGroupMembers() do fn("raid" .. i, "raidpet" .. i) end
    else
        fn("player", "pet")
        if IsInGroup() then
            for i = 1, GetNumSubgroupMembers() do fn("party" .. i, "partypet" .. i) end
        end
    end
end

local function recordUnit(unit, ts, seen)
    if not UnitExists(unit) then return end
    local guid = UnitGUID(unit)
    if not guid or seen[guid] then return end
    seen[guid] = true

    local maxHp = UnitHealthMax(unit) or 0
    if maxHp <= 0 then return end
    local powerType = UnitPowerType(unit) or -1
    local state = string.format("%d,%d,%d,%d,%d", UnitHealth(unit) or 0, maxHp, powerType,
        UnitPower(unit, powerType) or 0, UnitPowerMax(unit, powerType) or 0)
    local now = GetTime()
    if lastState[guid] == state and now - (lastWrite[guid] or 0) < HEARTBEAT then return end

    local db = CrusaderLogTrackerDB
    if db.sampleCount >= MAX_SAMPLES then
        if not db.full then
            db.full = true
            say("|cffff5555Sample storage is full.|r Process your logs, then run /clt clear.")
        end
        return
    end
    lastState[guid], lastWrite[guid] = state, now
    db.sampleCount = db.sampleCount + 1
    buffer[#buffer + 1] = ts .. "," .. guid .. "," .. state
    if #buffer >= CHUNK_SIZE then flush() end
end

local function sampleAllUnits()
    local ts, seen = timestamp(), {}
    forEachMember(function(unit, pet)
        recordUnit(unit, ts, seen)
        recordUnit(pet, ts, seen)
    end)
    recordUnit("target", ts, seen)
    recordUnit("focus", ts, seen)
    -- Whatever the group is targeting: this is how bosses are covered.
    forEachMember(function(unit) recordUnit(unit .. "target", ts, seen) end)
end

local function groupInCombat()
    local found = false
    forEachMember(function(unit)
        if not found and UnitExists(unit) and UnitAffectingCombat(unit) then found = true end
    end)
    return found
end

local function readTalents(isInspect)
    local points = { 0, 0, 0 }
    local ok = pcall(function()
        for tab = 1, 3 do
            for i = 1, (GetNumTalents(tab, isInspect) or 0) do
                local _, _, _, _, rank = GetTalentInfo(tab, i, isInspect)
                points[tab] = points[tab] + (tonumber(rank) or 0)
            end
        end
    end)
    if not ok then return "0/0/0" end
    return table.concat(points, "/")
end

local function itemLevel(item)
    local _, _, _, level = GetItemInfo(item)
    return level or 0
end

local function readGear(unit)
    local gear, slots, incomplete = {}, 0, false
    for slot = 1, 19 do
        local link = GetInventoryItemLink(unit, slot)
        local itemId = GetInventoryItemID and GetInventoryItemID(unit, slot)
        local body = link and link:match("item:([%-%d:]+)")
        if body then
            slots = slots + 1
            local parts = {}
            for value in (body .. ":"):gmatch("([^:]*):") do parts[#parts + 1] = tonumber(value) or 0 end
            local ilvl = itemLevel(link)
            if ilvl == 0 then incomplete = true end
            local gems = {}
            for i = 3, 6 do
                local gem = parts[i] or 0
                if gem > 0 then
                    local glvl = itemLevel(gem)
                    if glvl == 0 then incomplete = true end
                    gems[#gems + 1] = gem .. "." .. glvl
                end
            end
            gear[#gear + 1] = string.format("%d:%d:%d:%d:%s", slot, parts[1] or 0, ilvl,
                parts[2] or 0, table.concat(gems, ","))
        elseif itemId then
            -- Item is equipped but its link/data is not cached yet; warm the cache and retry.
            GetItemInfo(itemId)
            incomplete = true
        end
    end
    return table.concat(gear, ";"), slots, incomplete
end

local function recordPlayer(unit, isInspect, hasDetails)
    if not UnitExists(unit) or not UnitIsPlayer(unit) then return false, false end
    local guid, name = UnitGUID(unit), UnitName(unit)
    local _, class = UnitClass(unit)
    if not guid or not class then return false, false end
    local _, race = UnitRace(unit)

    local stats = { 0, 0, 0, 0, 0, 0 }
    if UnitIsUnit(unit, "player") then
        for i = 1, 5 do
            local _, value = UnitStat("player", i)
            stats[i] = value or 0
        end
        local _, armor = UnitArmor("player")
        stats[6] = armor or 0
    end

    local gear, slots, incomplete = "", 0, false
    if hasDetails then
        gear, slots, incomplete = readGear(unit)
    end
    local talents = hasDetails and readTalents(isInspect) or "0/0/0"
    local record = table.concat({
        guid, name or "", class, race or "", UnitLevel(unit) or 0, UnitFactionGroup(unit) or "",
        talents, table.concat(stats, "/"), gear,
    }, "~")
    local players = CrusaderLogTrackerDB.players
    if lastPlayerRecord[guid] ~= record and #players < MAX_PLAYER_RECORDS then
        lastPlayerRecord[guid] = record
        players[#players + 1] = "P2~" .. timestamp() .. "~" .. record
    end
    local complete = gear ~= "" and not incomplete and slots >= INSPECT_MIN_SLOTS
    return gear ~= "", complete
end

local function recordRoster()
    recordPlayer("player", false, true)
    forEachMember(function(unit, pet)
        local guid = UnitExists(unit) and UnitGUID(unit)
        if not guid then return end
        -- Class is always readable. Gear and talents need an inspect.
        if not lastPlayerRecord[guid] and not UnitIsUnit(unit, "player") then
            recordPlayer(unit, false, false)
        end
        local petGuid = UnitExists(pet) and UnitGUID(pet)
        if petGuid then
            CrusaderLogTrackerDB.pets[petGuid] = guid .. "~" .. (UnitName(unit) or "")
        end
    end)
end

-- The difficulty ID the game reports, once per visit.
local lastInstance
local function recordInstance()
    local inside, kind = IsInInstance()
    if not inside or (kind ~= "raid" and kind ~= "party") then lastInstance = nil return end
    local name, _, difficulty, label, size, _, _, id = GetInstanceInfo()
    if not id or not difficulty or difficulty == 0 then return end
    local key = id .. "~" .. difficulty
    if key == lastInstance then return end
    lastInstance = key
    local list = CrusaderLogTrackerDB.instances
    list[#list + 1] = table.concat({ "I1", timestamp(), id, difficulty, label or "", name or "", size or 0 }, "~")
    while #list > 50 do table.remove(list, 1) end
end

-- Guardians (Water Elemental, treants ...) never name their owner in the log, but their tooltip
-- says "Name's Guardian". Only group members count, and only units with a visible nameplate can be read.
local tooltip
local guardianTries = {}
local function recordGuardian(unit, owners)
    local guid = UnitExists(unit) and UnitGUID(unit)
    if not guid or CrusaderLogTrackerDB.pets[guid] or (guardianTries[guid] or 0) >= 3 then return end
    if UnitIsPlayer(unit) or not UnitPlayerControlled(unit) then return end
    guardianTries[guid] = (guardianTries[guid] or 0) + 1
    tooltip = tooltip or CreateFrame("GameTooltip", "CrusaderLogTrackerTooltip", nil, "GameTooltipTemplate")
    tooltip:SetOwner(UIParent, "ANCHOR_NONE")
    tooltip:SetUnit(unit)
    for i = 2, 3 do
        local line = _G["CrusaderLogTrackerTooltipTextLeft" .. i]
        local text = line and line:GetText()
        local owner = text and text:match("^([^%s'%-]+)%-?'s? ")
        if owner and owners[owner] then
            CrusaderLogTrackerDB.pets[guid] = owners[owner] .. "~" .. owner
            break
        end
    end
    tooltip:Hide()
end

local function recordGuardians()
    local owners = {}
    forEachMember(function(unit)
        local name = UnitExists(unit) and UnitName(unit)
        if name then owners[name:match("^[^%-]+")] = UnitGUID(unit) end
    end)
    for i = 1, 40 do recordGuardian("nameplate" .. i, owners) end
    recordGuardian("target", owners)
end

local function inspectWindowOpen()
    return InspectFrame and InspectFrame:IsShown()
end

-- The client shows red errors ("too far away", "unknown unit") when an inspect is refused.
-- Hide them for the moment our own request is running; nothing else is touched.
local function muteErrors()
    local f = UIErrorsFrame
    if not f or not f:IsEventRegistered("UI_ERROR_MESSAGE") then return end
    f:UnregisterEvent("UI_ERROR_MESSAGE")
    C_Timer.After(1, function() f:RegisterEvent("UI_ERROR_MESSAGE") end)
end

-- After a refused or unanswered inspect wait 1, 2, 4 ... 16 minutes before trying that player again.
local failures, retryAt = {}, {}
local function inspectFailed(guid)
    failures[guid] = math.min((failures[guid] or 0) + 1, 5)
    retryAt[guid] = GetTime() + 60 * 2 ^ (failures[guid] - 1)
end

local function inspectNext()
    local now, wallNow = GetTime(), time()
    if pendingGuid then
        if now - pendingSince < INSPECT_TIMEOUT then return end
        inspectFailed(pendingGuid)
        pendingGuid = nil
    end
    if inspectWindowOpen() or InCombatLockdown() then return end

    local savedInspect = CrusaderLogTrackerDB and CrusaderLogTrackerDB.lastInspect or {}
    local best, bestGuid, bestAttempt
    forEachMember(function(unit)
        if not UnitExists(unit) or UnitIsUnit(unit, "player") or not UnitIsConnected(unit) then return end
        local guid = UnitGUID(unit)
        if inspectedAt[guid] and now - inspectedAt[guid] < INSPECT_REFRESH then return end
        if savedInspect[guid] and wallNow - savedInspect[guid] < INSPECT_REFRESH then return end
        if retryAt[guid] and now < retryAt[guid] then return end
        if not UnitIsVisible(unit) or not CheckInteractDistance(unit, 3) or not CanInspect(unit) then return end
        local attempt = attemptedAt[guid] or 0
        if not best or attempt < bestAttempt then best, bestGuid, bestAttempt = unit, guid, attempt end
    end)
    if best then
        pendingGuid, pendingUnit, pendingSince = bestGuid, best, now
        attemptedAt[bestGuid] = now
        muteErrors()
        NotifyInspect(best)
    end
end

local function onInspectReady(guid)
    if not pendingGuid or (guid and guid ~= pendingGuid) then return end
    if UnitGUID(pendingUnit) == pendingGuid then
        failures[pendingGuid], retryAt[pendingGuid] = nil, nil
        local hasGear, complete = recordPlayer(pendingUnit, true, true)
        local retries = (inspectRetries[pendingGuid] or 0) + 1
        if complete or (hasGear and retries >= INSPECT_MAX_RETRIES) then
            inspectedAt[pendingGuid] = GetTime()
            inspectRetries[pendingGuid] = 0
            if CrusaderLogTrackerDB and CrusaderLogTrackerDB.lastInspect then
                CrusaderLogTrackerDB.lastInspect[pendingGuid] = time()
            end
        else
            inspectRetries[pendingGuid] = retries
            retryAt[pendingGuid] = GetTime() + 10 -- item data still loading
        end
    end
    pendingGuid = nil
    -- Give other addons a moment to read the same inspect.
    C_Timer.After(0.5, function()
        if ClearInspectPlayer and not pendingGuid and not inspectWindowOpen() then ClearInspectPlayer() end
    end)
end

local function setTracking(active)
    if active == tracking then return end
    tracking = active
    if active then
        lastState, lastWrite = {}, {}
        sinceSample = 0
        recordRoster()
        sampleAllUnits()
    else
        sampleAllUnits()
        flush()
    end
end

for _, event in ipairs({ "ADDON_LOADED", "PLAYER_REGEN_DISABLED", "PLAYER_LOGOUT",
    "INSPECT_READY", "INSPECT_TALENT_READY", "UI_ERROR_MESSAGE", "COMBAT_LOG_EVENT_UNFILTERED" }) do
    pcall(frame.RegisterEvent, frame, event) -- event names differ between client builds
end

frame:SetScript("OnEvent", function(_, event, arg1)
    if event == "ADDON_LOADED" then
        if arg1 == ADDON_NAME then
            ensureDB()
            say(string.format("Loaded (%d samples saved). Commands: /clt status | clear | interval <sec>",
                CrusaderLogTrackerDB.sampleCount))
        end
    elseif event == "PLAYER_REGEN_DISABLED" then
        setTracking(true)
    elseif event == "PLAYER_LOGOUT" then
        flush()
    elseif event == "INSPECT_READY" then
        onInspectReady(arg1)
    elseif event == "UI_ERROR_MESSAGE" then
        if pendingGuid and GetTime() - pendingSince < 1 then
            inspectFailed(pendingGuid)
            pendingGuid = nil
        end
    elseif event == "INSPECT_TALENT_READY" then
        onInspectReady(nil)
    elseif event == "COMBAT_LOG_EVENT_UNFILTERED" and CombatLogGetCurrentEventInfo then
        local _, subevent, _, srcGuid, srcName, _, _, dstGuid = CombatLogGetCurrentEventInfo()
        if subevent == "SPELL_SUMMON" and srcGuid and dstGuid and srcGuid:sub(1, 7) == "Player-" and dstGuid ~= "" then
            if CrusaderLogTrackerDB and CrusaderLogTrackerDB.pets then
                CrusaderLogTrackerDB.pets[dstGuid] = srcGuid .. "~" .. (srcName or "")
            end
        end
    end
end)

frame:SetScript("OnUpdate", function(_, elapsed)
    if not CrusaderLogTrackerDB or not CrusaderLogTrackerDB.sampleCount then return end
    updateClock()
    sinceScan = sinceScan + elapsed
    if sinceScan >= INSPECT_DELAY then
        sinceScan = 0
        -- Follow the group's combat state, not ours, so dying does not stop the recording.
        setTracking(groupInCombat())
        recordRoster()
        recordInstance()
        if tracking then recordGuardians() else inspectNext() end
    end
    if tracking then
        sinceSample = sinceSample + elapsed
        if sinceSample >= CrusaderLogTrackerDB.interval then
            sinceSample = 0
            sampleAllUnits()
        end
    end
end)

SLASH_CRUSADERLOGTRACKER1 = "/clt"
SlashCmdList["CRUSADERLOGTRACKER"] = function(msg)
    ensureDB()
    local db = CrusaderLogTrackerDB
    local cmd, arg = (msg or ""):match("^(%S+)%s*(.*)$")
    cmd = (cmd or "status"):lower()
    if cmd == "clear" then
        db.samples, db.players, db.pets, db.lastInspect, db.sampleCount, db.full = {}, {}, {}, {}, 0, nil
        db.instances, lastInstance, guardianTries = {}, nil, {}
        buffer, lastState, lastWrite = {}, {}, {}
        lastPlayerRecord, inspectedAt, attemptedAt, inspectRetries = {}, {}, {}, {}
        say("Cleared all saved data.")
    elseif cmd == "interval" then
        local value = tonumber(arg)
        if value and value >= 0.1 and value <= 5 then
            db.interval = value
            say(string.format("Sample interval set to %.2fs.", value))
        else
            say("Usage: /clt interval <0.1 - 5.0>")
        end
    else
        local total, ready, missing = 0, 0, {}
        forEachMember(function(unit)
            if UnitExists(unit) then
                total = total + 1
                if UnitIsUnit(unit, "player") or inspectedAt[UnitGUID(unit)] or (db.lastInspect and db.lastInspect[UnitGUID(unit)]) then
                    ready = ready + 1
                else
                    missing[#missing + 1] = UnitName(unit) or unit
                end
            end
        end)
        say(string.format("Samples: %d | Interval: %.2fs | Recording: %s | Gear captured: %d/%d",
            db.sampleCount, db.interval, tostring(tracking), ready, total))
        if #missing > 0 then
            say("Still need gear from (stand close, out of combat): " .. table.concat(missing, ", "))
        end
    end
end
