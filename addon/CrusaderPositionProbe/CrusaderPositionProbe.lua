-- CrusaderPositionProbe: finds out which position, facing, map and range data the 2.5.3 client
-- gives to addons, plus raid facts the log parser and raid addon need (difficulty, buffs, heals,
-- guardian owners). It only reads and saves to CrusaderPositionProbeDB; it changes no settings.

local ADDON = ...
local DB_VERSION = 2
local MAX_RUNS, MAX_MOVES = 40, 30
local MAX_CLEU, MAX_HEALS, MAX_TRACK, MAX_GUARDIANS = 20, 400, 6000, 300
local CLEU_SECONDS = 30

local frame = CreateFrame("Frame")
local auto = false
local cleu -- running capture, or nil
local working -- a position function that returned data for another group member

local function say(text)
    DEFAULT_CHAT_FRAME:AddMessage("|cff33ccff[PosProbe]|r " .. text)
end

-- Automatic recordings stay silent.
local function report(label, text)
    if not (label and (label:match("^auto") or label:match("^boss"))) then say(text) end
end

local function database()
    local db = CrusaderPositionProbeDB
    if type(db) ~= "table" or db.version ~= DB_VERSION then
        db = { version = DB_VERSION }
        CrusaderPositionProbeDB = db
    end
    for _, key in ipairs({ "runs", "moves", "cleu", "blocked", "encounters", "pulls", "buffs", "heals", "guardians", "track", "history" }) do
        if type(db[key]) ~= "table" then db[key] = {} end
    end
    return db
end

-- What happened to this file, so an empty one explains itself.
local function note(what)
    local db = database()
    local list = db.history
    list[#list + 1] = string.format("%s %s | %s | runs %d, pulls %d", date("%Y-%m-%d %H:%M:%S"), what,
        tostring(UnitName("player")), #db.runs, #db.pulls)
    while #list > 100 do table.remove(list, 1) end
end

local function after(seconds, fn)
    if C_Timer and C_Timer.After then return C_Timer.After(seconds, fn) end
    local f, total = CreateFrame("Frame"), 0
    f:SetScript("OnUpdate", function(self, elapsed)
        total = total + elapsed
        if total >= seconds then self:SetScript("OnUpdate", nil) fn() end
    end)
end

---------------------------------------------------------------- calling functions safely

local function show(v)
    if type(v) == "number" then return v % 1 == 0 and string.format("%d", v) or string.format("%.4f", v) end
    if type(v) == "table" then return "table" end
    return tostring(v)
end

-- Returns readable text, then the first two raw results. Every function is called only once.
local function finish(ok, ...)
    if not ok then return "ERROR " .. tostring((...)) end
    local n = select("#", ...)
    if n == 0 then return "nothing" end
    local first, second = ...
    if type(first) == "table" and type(first.GetXY) == "function" then
        local good, x, y = pcall(first.GetXY, first)
        if good then return "xy " .. show(x) .. ", " .. show(y), x, y end
    end
    local parts = {}
    for i = 1, n do parts[i] = show((select(i, ...))) end
    return table.concat(parts, ", "), first, second
end

local function call(fn, ...)
    if type(fn) ~= "function" then return "MISSING" end
    return finish(pcall(fn, ...))
end

local function isPosition(x, y)
    return type(x) == "number" and type(y) == "number" and not (x == 0 and y == 0)
end

---------------------------------------------------------------- where are we

local function environment()
    local env = {
        time = date("%Y-%m-%d %H:%M:%S"),
        build = call(GetBuildInfo), realm = call(GetRealmName),
        zone = call(GetRealZoneText), subZone = call(GetSubZoneText),
        instance = call(IsInInstance),
        instanceInfo = call(GetInstanceInfo), -- third value is the difficulty ID Warcraft Logs may want
        combat = call(UnitAffectingCombat, "player"),
        combatLog = call(LoggingCombat), advancedLog = call(GetCVar, "advancedCombatLogging"),
        groupSize = call(GetNumGroupMembers), maps = {},
        raidDifficulty = call(GetRaidDifficultyID),
        difficultyName = call(GetDifficultyInfo, (select(3, GetInstanceInfo()))),
    }
    -- The current map, its floors and every parent map: a position may exist on only one of them.
    local ids, seen = {}, {}
    local function add(id)
        if type(id) == "number" and id > 0 and not seen[id] then ids[#ids + 1], seen[id] = id, true end
    end
    if C_Map then
        local _, id = call(C_Map.GetBestMapForUnit, "player")
        add(id)
        local _, group = call(C_Map.GetMapGroupID, id)
        if type(group) == "number" and C_Map.GetMapGroupMembersInfo then
            local ok, members = pcall(C_Map.GetMapGroupMembersInfo, group)
            for _, m in ipairs(ok and type(members) == "table" and members or {}) do add(m.mapID) end
        end
        for _ = 1, 6 do
            local ok, info = pcall(C_Map.GetMapInfo, id)
            if not ok or type(info) ~= "table" then break end
            env.maps[#env.maps + 1] = show(info.mapID) .. " " .. tostring(info.name) .. " type " .. show(info.mapType)
            id = info.parentMapID
            add(id)
        end
    end
    return env, ids
end

---------------------------------------------------------------- units

local function units()
    local list = { "player", "pet", "target", "targettarget", "focus", "mouseover" }
    for i = 1, 4 do list[#list + 1] = "party" .. i end
    for i = 1, 40 do list[#list + 1] = "raid" .. i end
    for i = 1, 5 do list[#list + 1] = "boss" .. i end
    for i = 1, 40 do list[#list + 1] = "nameplate" .. i end
    local found, seen = {}, {}
    for _, unit in ipairs(list) do
        local guid = UnitExists(unit) and UnitGUID(unit)
        if guid and not seen[guid] then
            seen[guid] = true
            found[#found + 1] = { unit = unit, guid = guid }
        end
    end
    return found
end

local tooltip
-- Guardians usually say "Name's Guardian" here, which may be the only owner link we can get.
local function ownerLine(unit)
    tooltip = tooltip or CreateFrame("GameTooltip", "CrusaderPositionProbeTooltip", nil, "GameTooltipTemplate")
    tooltip:SetOwner(UIParent, "ANCHOR_NONE")
    tooltip:SetUnit(unit)
    local line = _G.CrusaderPositionProbeTooltipTextLeft2
    return line and line:GetText() or "none"
end

local function probeUnits(mapIds, hits)
    local out = {}
    for _, entry in ipairs(units()) do
        local unit, rec = entry.unit, entry
        rec.name = call(UnitName, unit)
        local function test(label, fn, ...)
            local text, x, y = call(fn, ...)
            rec[label] = text
            hits[label] = hits[label] or { good = 0, tried = 0 }
            hits[label].tried = hits[label].tried + 1
            if isPosition(x, y) then
                hits[label].good = hits[label].good + 1
                -- Note a source that works for someone else, so it can be recorded during fights.
                local map = label:match("^Map(%d+)$")
                if (unit:match("^raid%d") or unit:match("^party%d")) and not UnitIsUnit(unit, "player")
                    and (map or label == "UnitPosition" or label == "OldMapPosition") then
                    working = { label = label, fn = fn, map = map }
                end
            end
        end
        test("UnitPosition", UnitPosition, unit)
        test("OldMapPosition", GetPlayerMapPosition, unit)
        for _, id in ipairs(mapIds) do
            test("Map" .. id, C_Map and C_Map.GetPlayerMapPosition, id, unit)
        end
        rec.speed = call(GetUnitSpeed, unit)
        rec.distance = call(UnitDistanceSquared, unit)
        rec.inRange = call(UnitInRange, unit)
        rec.threat = call(UnitDetailedThreatSituation, unit, "target")
        rec.incomingHeals = call(UnitGetIncomingHeals, unit)
        rec.absorbs = call(UnitGetTotalAbsorbs, unit)
        for i = 1, 4 do rec["interact" .. i] = call(CheckInteractDistance, unit, i) end

        local kind, _, _, _, _, npcId = strsplit("-", entry.guid)
        if (kind == "Creature" or kind == "Vehicle") and tonumber(npcId) then
            test("ClosestUnitPosition", ClosestUnitPosition, tonumber(npcId))
        end
        if kind ~= "Player" then rec.tooltip = call(ownerLine, unit) end
        if C_NamePlate and C_NamePlate.GetNamePlateForUnit then
            local ok, plate = pcall(C_NamePlate.GetNamePlateForUnit, unit)
            if ok and plate then test("NameplateOnScreen", plate.GetCenter, plate) end
        end
        out[#out + 1] = rec
    end
    return out
end

---------------------------------------------------------------- range checks

-- Items often used as range checks. Their range is read from the client, not assumed.
local ITEMS = { 8149, 34368, 32321, 1251, 21519, 1180, 34471, 10645, 34191, 33069, 835, 28767, 32825, 32698, 24268 }

local function rangeTools()
    local tools, seen = {}, {}
    local function add(kind, key, spell)
        local ok, name, _, _, _, minRange, maxRange = pcall(GetSpellInfo, spell)
        if not ok or not name or type(maxRange) ~= "number" or maxRange <= 0 then return end
        local label = kind .. " " .. show(minRange or 0) .. "-" .. show(maxRange)
        if seen[label] then return end
        seen[label] = true
        tools[#tools + 1] = { kind = kind, key = key, label = label .. " " .. name }
    end
    for _, id in ipairs(ITEMS) do
        if GetItemInfo then GetItemInfo(id) end -- asks the server for items not cached yet
        local ok, _, spell = pcall(GetItemSpell, id)
        if ok and spell then add("item", id, spell) end
    end
    if GetNumSpellTabs and GetSpellTabInfo and GetSpellBookItemName then
        for tab = 1, GetNumSpellTabs() do
            local _, _, offset, count = GetSpellTabInfo(tab)
            for slot = (offset or 0) + 1, (offset or 0) + (count or 0) do
                local ok, name = pcall(GetSpellBookItemName, slot, "spell")
                if ok and name then add("spell", name, name) end
            end
        end
    end
    return tools
end

local function probeRanges()
    local out, tools = {}, rangeTools()
    for _, entry in ipairs(units()) do
        if entry.unit ~= "player" then
            local parts = {}
            for _, tool in ipairs(tools) do
                local text = call(tool.kind == "item" and IsItemInRange or IsSpellInRange, tool.key, entry.unit)
                if text ~= "nil" and text ~= "nothing" then parts[#parts + 1] = tool.label .. "=" .. text end
            end
            out[#out + 1] = entry.unit .. ": " .. (parts[1] and table.concat(parts, "; ") or "no usable check")
        end
    end
    return out
end

---------------------------------------------------------------- full run

local function run(label)
    local db = database()
    if #db.runs >= MAX_RUNS then say("Storage full. /reload, copy the file, then /posprobe clear.") return end
    local hits = {}
    local env, mapIds = environment()
    local facing, angle = call(GetPlayerFacing)
    local record = { label = label or "manual", env = env, facing = facing, hits = hits }
    record.units = probeUnits(mapIds, hits)
    record.ranges = probeRanges()
    db.runs[#db.runs + 1] = record

    local lines = {}
    for name, h in pairs(hits) do lines[#lines + 1] = name .. " " .. h.good .. "/" .. h.tried end
    table.sort(lines)
    report(label, string.format("Run %d (%s) in %s, difficulty info: %s", #db.runs, record.label, env.zone, env.instanceInfo))
    report(label, "Units with a position: " .. table.concat(lines, ", "))
    report(label, "Facing: " .. (type(angle) == "number" and "works" or facing))
end

---------------------------------------------------------------- does anything change while moving

local function snapshot()
    local s, _, mapId = {}, call(C_Map and C_Map.GetBestMapForUnit, "player")
    s.facing = call(GetPlayerFacing)
    for _, unit in ipairs({ "player", "target", "raid1", "raid2", "party1" }) do
        if UnitExists(unit) then
            s[unit .. " UnitPosition"] = call(UnitPosition, unit)
            s[unit .. " distance"] = call(UnitDistanceSquared, unit)
            if mapId then s[unit .. " map"] = call(C_Map.GetPlayerMapPosition, mapId, unit) end
            local kind, _, _, _, _, npcId = strsplit("-", UnitGUID(unit) or "")
            if kind == "Creature" then s[unit .. " closest"] = call(ClosestUnitPosition, tonumber(npcId)) end
        end
    end
    return s
end

local function move(label)
    local db, before = database(), snapshot()
    if #db.moves >= MAX_MOVES then return end
    report(label, "Movement test: walk and turn for 3 seconds.")
    after(3, function()
        local now, changed = snapshot(), {}
        for key, value in pairs(now) do
            if before[key] ~= value then changed[#changed + 1] = key .. ": " .. tostring(before[key]) .. " -> " .. value end
        end
        table.sort(changed)
        db.moves[#db.moves + 1] = { label = label or "manual", zone = call(GetRealZoneText), changed = changed, last = now }
        report(label, "Movement test: " .. (#changed > 0 and table.concat(changed, "; ") or "nothing changed."))
    end)
end

---------------------------------------------------------------- live combat events

local function stopCleu(only)
    if not cleu or (only and only ~= cleu) then return end
    local capture = cleu
    cleu = nil
    frame:UnregisterEvent("COMBAT_LOG_EVENT_UNFILTERED")
    local list = database().cleu
    if #list < MAX_CLEU then list[#list + 1] = capture end
    report(capture.label, string.format("Combat events: %d seen, %d kinds, summons: %d.", capture.total, capture.kinds, capture.counts.SPELL_SUMMON or 0))
end

local function startCleu(label)
    if cleu or #database().cleu >= MAX_CLEU then return end
    cleu = { label = label or "manual", zone = call(GetRealZoneText), total = 0, kinds = 0, counts = {}, examples = {} }
    frame:RegisterEvent("COMBAT_LOG_EVENT_UNFILTERED")
    report(label, "Recording combat events for " .. CLEU_SECONDS .. " seconds.")
    local capture = cleu
    after(CLEU_SECONDS, function() stopCleu(capture) end)
end

local function groupUnit(guid)
    for i = 1, IsInRaid() and GetNumGroupMembers() or 0 do
        if UnitGUID("raid" .. i) == guid then return "raid" .. i end
    end
    for _, unit in ipairs({ "player", "party1", "party2", "party3", "party4" }) do
        if UnitGUID(unit) == guid then return unit end
    end
end

-- Health around a heal shows whether the reported overhealing can be trusted.
-- time,event,target,amount,overheal,health at the event,health 0.3 s later,max health
local function recordHeal(...)
    local kind, target, amount, over = select(2, ...), select(8, ...), select(15, ...), select(16, ...)
    local heals = database().heals
    local unit = #heals < MAX_HEALS and groupUnit(target)
    if not unit then return end
    local index, before = #heals + 1, UnitHealth(unit)
    local text = table.concat({ show(GetTime()), kind, target, show(amount), show(over), show(before) }, ",")
    heals[index] = text
    after(0.3, function()
        if heals[index] == text and UnitGUID(unit) == target then
            heals[index] = text .. "," .. show(UnitHealth(unit)) .. "," .. show(UnitHealthMax(unit))
        end
    end)
end

-- One example of every event kind. select("#") keeps empty values that a plain table would lose.
local function onCombatEvent(...)
    local kind = tostring((select(2, ...)))
    cleu.total = cleu.total + 1
    if not cleu.counts[kind] then
        local parts = {}
        for i = 1, select("#", ...) do parts[i] = show((select(i, ...))) end
        cleu.kinds = cleu.kinds + 1
        cleu.examples[kind] = select("#", ...) .. " values: " .. table.concat(parts, " | ")
    end
    cleu.counts[kind] = (cleu.counts[kind] or 0) + 1
    if kind == "SPELL_HEAL" or kind == "SPELL_PERIODIC_HEAL" then recordHeal(...) end
end

---------------------------------------------------------------- raid facts

local function members()
    local list = {}
    if IsInRaid() then
        for i = 1, GetNumGroupMembers() do list[i] = "raid" .. i end
    else
        list[1] = "player"
        for i = 1, 4 do if UnitExists("party" .. i) then list[#list + 1] = "party" .. i end end
    end
    return list
end

local function bossName()
    for _, unit in ipairs(members()) do
        local target = unit == "player" and "target" or unit .. "target"
        if UnitExists(target) and UnitCanAttack("player", target) and UnitAffectingCombat(target)
            and (UnitLevel(target) == -1 or UnitClassification(target) == "worldboss") then
            return UnitName(target)
        end
    end
end

-- Everyone's buffs at a boss pull, plus every buff ID with its name: real IDs for food, flasks and elixirs.
local function recordPull(boss)
    local db, pull = database(), { time = date("%Y-%m-%d %H:%M:%S"), boss = boss, players = {} }
    if #db.pulls >= 40 then return end
    for _, unit in ipairs(members()) do
        local ids = {}
        for i = 1, 40 do
            local name, _, _, _, duration, _, _, _, _, id = UnitBuff(unit, i)
            if not name then break end
            ids[#ids + 1] = show(id)
            if id and not db.buffs[id] then db.buffs[id] = name .. " (" .. show(duration or 0) .. " s)" end
        end
        local _, class = UnitClass(unit)
        pull.players[#pull.players + 1] = table.concat({ tostring(UnitName(unit)), tostring(class),
            UnitIsVisible(unit) and "near" or "far", table.concat(ids, " ") }, ",")
    end
    db.pulls[#db.pulls + 1] = pull
end

-- The game's own boss events carry the official encounter and difficulty IDs, if this server sends them.
local function recordEncounter(event, ...)
    local list, parts = database().encounters, { date("%Y-%m-%d %H:%M:%S"), event }
    for i = 1, select("#", ...) do parts[#parts + 1] = show((select(i, ...))) end
    if #list < 100 then list[#list + 1] = table.concat(parts, ", ") end
end

local guardianCount
-- Player-owned creatures nearby, with the tooltip line that may name their owner.
local function recordGuardians()
    local list = database().guardians
    if not guardianCount then
        guardianCount = 0
        for _ in pairs(list) do guardianCount = guardianCount + 1 end
    end
    for i = 1, 40 do
        local unit = "nameplate" .. i
        local guid = UnitExists(unit) and UnitGUID(unit)
        if guid and not list[guid] and guardianCount < MAX_GUARDIANS and not UnitIsPlayer(unit) and UnitPlayerControlled(unit) then
            list[guid] = tostring(UnitName(unit)) .. ", " .. call(ownerLine, unit)
            guardianCount = guardianCount + 1
        end
    end
end

-- Only runs when a position source turned out to work for other players.
local function recordTrack()
    local list = database().track
    if not working or #list >= MAX_TRACK then return end
    local parts = { show(GetTime()), working.label }
    for _, unit in ipairs(members()) do
        local _, x, y
        if working.map then _, x, y = call(working.fn, tonumber(working.map), unit) else _, x, y = call(working.fn, unit) end
        if isPosition(x, y) then parts[#parts + 1] = tostring(UnitName(unit)) .. ":" .. show(x) .. ":" .. show(y) end
    end
    if #parts > 2 then list[#list + 1] = table.concat(parts, ",") end
end

---------------------------------------------------------------- every function the client offers

local function scan()
    local names, spaces, count = {}, {}, 0
    for key, value in pairs(_G) do
        if type(key) == "string" then
            if type(value) == "function" then
                names[#names + 1] = key
            elseif type(value) == "table" and key:sub(1, 2) == "C_" then
                local list = {}
                for name, fn in pairs(value) do
                    if type(name) == "string" and type(fn) == "function" then list[#list + 1] = name end
                end
                table.sort(list)
                spaces[key] = table.concat(list, " ")
                count = count + 1
            end
        end
    end
    table.sort(names)
    local chunks = {}
    for i = 1, #names, 200 do
        chunks[#chunks + 1] = table.concat(names, " ", i, math.min(i + 199, #names))
    end
    database().scan = { time = date("%Y-%m-%d %H:%M:%S"), functions = chunks, namespaces = spaces }
    say("Saved the names of " .. #names .. " functions and " .. count .. " C_ groups.")
end

---------------------------------------------------------------- automatic mode

local done = {}
local function context()
    local _, inside = call(IsInInstance)
    return (inside and "instance" or "outdoor") .. (UnitAffectingCombat("player") and " combat" or " calm")
end

local runsPer = {}
local currentBoss, bossSeen
local function autoRun()
    if not auto then return end
    local fighting = UnitAffectingCombat("player")
    local label = currentBoss and ("boss " .. currentBoss) or ("auto " .. context())
    -- Twice per place and situation is enough, and keeps trash pulls free of extra work.
    local key = label .. " " .. tostring(GetRealZoneText())
    runsPer[key] = (runsPer[key] or 0) + 1
    if runsPer[key] > 2 then return end
    run(label)
    if currentBoss then stopCleu() end -- a boss is worth more than the trash before it
    if fighting then startCleu(label) end
end

-- Checked every second, because bosses are often pulled while still fighting trash.
local function watchBoss()
    local boss = bossName()
    if boss then
        bossSeen = GetTime()
        if not currentBoss then
            currentBoss = boss
            recordPull(boss)
            autoRun()
        end
    elseif currentBoss and GetTime() - bossSeen > 20 then
        currentBoss = nil
    end
end

local waited = 0
frame:SetScript("OnUpdate", function(_, elapsed)
    waited = waited + elapsed
    if not auto or waited < 1 then return end
    waited = 0
    watchBoss()
    if UnitAffectingCombat("player") then
        recordTrack()
        recordGuardians()
    end
    local _, speed = call(GetUnitSpeed, "player")
    local key = context() .. " " .. tostring(GetRealZoneText())
    if type(speed) == "number" and speed > 0 and not done[key] then
        done[key] = true
        move("auto " .. context())
    end
end)

frame:SetScript("OnEvent", function(_, event, ...)
    if event == "COMBAT_LOG_EVENT_UNFILTERED" then
        if cleu then onCombatEvent(CombatLogGetCurrentEventInfo()) end
    elseif event == "PLAYER_ENTERING_WORLD" then
        local db = database()
        -- Kept in a separate file per character: says whether an earlier save should have been here.
        local saved = CrusaderPositionProbeSaved
        if #db.history == 0 and type(saved) == "table" and (saved.runs or 0) > 0 then
            note("LOST earlier data, last saved " .. tostring(saved.time) .. " with " .. saved.runs .. " runs")
            say("|cffff5555The data saved earlier is missing.|r Please tell the addon author.")
        end
        note("loaded")
        if db.auto == nil then db.auto = true end
        auto = db.auto
        if auto and not db.scan then scan() end
        if auto then
            say(string.format("|cff19ff19RECORDING.|r Saved so far: %d runs, %d boss pulls.", #db.runs, #db.pulls))
        else
            say("|cffff5555Not recording.|r Type /posprobe start.")
        end
        after(5, autoRun)
    elseif event == "PLAYER_REGEN_DISABLED" then
        after(2, autoRun)
    elseif event == "ENCOUNTER_START" or event == "ENCOUNTER_END" or event == "BOSS_KILL" then
        if auto then recordEncounter(event, ...) end
    elseif event == "PLAYER_LOGOUT" then
        stopCleu()
        note("saved")
        CrusaderPositionProbeSaved = { time = date("%Y-%m-%d %H:%M:%S"), runs = #database().runs }
    elseif ... == ADDON then -- blocked or forbidden action caused by this addon
        local list = database().blocked
        if #list < 50 then list[#list + 1] = event .. " " .. tostring((select(2, ...))) end
    end
end)
for _, event in ipairs({ "PLAYER_ENTERING_WORLD", "PLAYER_REGEN_DISABLED", "PLAYER_LOGOUT",
    "ENCOUNTER_START", "ENCOUNTER_END", "BOSS_KILL", "ADDON_ACTION_BLOCKED", "ADDON_ACTION_FORBIDDEN" }) do
    pcall(frame.RegisterEvent, frame, event)
end

---------------------------------------------------------------- commands

local commands = {
    start = function()
        database().auto, auto = true, true
        note("start")
        scan()
        autoRun()
        say("Automatic mode is on. Just play; /posprobe stop when finished.")
        if not LoggingCombat() then say("|cffff5555Combat logging is off.|r Type /combatlog.") end
    end,
    status = function()
        local db, n = database(), 0
        for _ in pairs(db.guardians) do n = n + 1 end
        say(auto and "|cff19ff19RECORDING.|r Results reach the file on /reload or logout." or "|cffff5555NOT RECORDING.|r Type /posprobe start.")
        say(string.format("Automatic: %s | combat log: %s | runs %d | boss pulls %d | boss events %d | heals %d | guardians %d | position samples %d",
            auto and "on" or "off", LoggingCombat() and "on" or "OFF", #db.runs, #db.pulls, #db.encounters, #db.heals, n, #db.track))
    end,
    stop = function()
        database().auto, auto = false, false
        stopCleu()
        note("stop")
        say("Automatic mode is off. Type /reload to save the results.")
    end,
    all = run, move = move, cleu = startCleu, scan = scan,
    clear = function()
        note("clear")
        local old = database()
        cleu, done = nil, {}
        -- Recording goes on, and the last non-empty data is kept once in case this was a mistake.
        CrusaderPositionProbeDB = { version = DB_VERSION, auto = old.auto, history = old.history,
            previous = #old.runs > 0 and old or old.previous }
        old.previous, old.history = nil, nil
        runsPer, guardianCount, working, currentBoss = {}, nil, nil, nil
        frame:UnregisterEvent("COMBAT_LOG_EVENT_UNFILTERED")
        database()
        say(auto and "Cleared. Still recording." or "Cleared. Not recording; type /posprobe start.")
    end,
}

SLASH_CRUSADERPOSITIONPROBE1 = "/posprobe"
SlashCmdList["CRUSADERPOSITIONPROBE"] = function(input)
    local cmd, rest = (input or ""):match("^%s*(%S*)%s*(.-)%s*$")
    local fn = commands[cmd:lower()]
    if fn then return fn(rest ~= "" and rest or nil) end
    say("/posprobe start - record everything automatically | status | stop - finish")
    say("Single tests: all [label] | move [label] | cleu [label] | scan | clear")
end
