-- CrusaderRaidTools: Raid Leader cooldown tracker & buff/consume auditor for TBC Classic 2.5.3.
-- Cooldowns are stored with wall-clock time() in SavedVariables so timers survive /reload and crashes.

local ADDON_NAME = "CrusaderRaidTools"
local COMM_PREFIX = "CRT1"
local MAX_SNAPSHOTS = 100

local TRACKED_CDS = {
    [29166] = { name = "Innervate",       class = "DRUID",   cd = 360  },
    [26994] = { name = "Rebirth",         class = "DRUID",   cd = 1200 },
    [20484] = { name = "Rebirth",         class = "DRUID",   cd = 1200, alias = 26994 },
    [20739] = { name = "Rebirth",         class = "DRUID",   cd = 1200, alias = 26994 },
    [20742] = { name = "Rebirth",         class = "DRUID",   cd = 1200, alias = 26994 },
    [20747] = { name = "Rebirth",         class = "DRUID",   cd = 1200, alias = 26994 },
    [20748] = { name = "Rebirth",         class = "DRUID",   cd = 1200, alias = 26994 },
    [27239] = { name = "Soulstone",       class = "WARLOCK", cd = 1800 },
    [20707] = { name = "Soulstone",       class = "WARLOCK", cd = 1800, alias = 27239 },
    [2825]  = { name = "Bloodlust",       class = "SHAMAN",  cd = 600  },
    [32182] = { name = "Heroism",         class = "SHAMAN",  cd = 600  },
    [16190] = { name = "Mana Tide",       class = "SHAMAN",  cd = 300  },
    [871]   = { name = "Shield Wall",     class = "WARRIOR", cd = 1800 },
    [12975] = { name = "Last Stand",      class = "WARRIOR", cd = 480  },
    [1161]  = { name = "Challenging Shout", class = "WARRIOR", cd = 600 },
    [34477] = { name = "Misdirection",    class = "HUNTER",  cd = 120  },
    [6346]  = { name = "Fear Ward",       class = "PRIEST",  cd = 180  },
    [33206] = { name = "Pain Suppression", class = "PRIEST", cd = 120  },
    [19752] = { name = "Divine Interv.",  class = "PALADIN", cd = 3600 },
    [10278] = { name = "BoP",             class = "PALADIN", cd = 300  },
}

local DISPLAY_ORDER = {
    29166, 26994, 27239, 2825, 32182, 16190, 871, 12975, 1161, 34477, 6346, 33206, 19752, 10278,
}

local RAID_BUFF_GROUPS = {
    { label = "Fort",   patterns = { "Power Word: Fortitude", "Prayer of Fortitude" } },
    { label = "MotW",   patterns = { "Mark of the Wild", "Gift of the Wild" } },
    { label = "Int",    patterns = { "Arcane Intellect", "Arcane Brilliance" } },
    { label = "Spirit", patterns = { "Divine Spirit", "Prayer of Spirit" } },
}

local function say(text)
    DEFAULT_CHAT_FRAME:AddMessage("|cff33ccff[" .. ADDON_NAME .. "]|r " .. text)
end

local function ensureDB()
    if type(CrusaderRaidToolsDB) ~= "table" then CrusaderRaidToolsDB = {} end
    local db = CrusaderRaidToolsDB
    if type(db.casts) ~= "table" then db.casts = {} end
    if type(db.pullSnapshots) ~= "table" then db.pullSnapshots = {} end
    if db.shown == nil then db.shown = true end
    return db
end

local function forEachRaidUnit(fn)
    if IsInRaid() then
        for i = 1, GetNumGroupMembers() do fn("raid" .. i) end
    else
        fn("player")
        if IsInGroup() then
            for i = 1, GetNumSubgroupMembers() do fn("party" .. i) end
        end
    end
end

local function formatTime(sec)
    if sec <= 0 then return "READY" end
    local m = math.floor(sec / 60)
    local s = math.floor(sec % 60)
    return string.format("%d:%02d", m, s)
end

local function recordCast(guid, name, class, spellId, castEpoch, broadcast)
    local info = TRACKED_CDS[spellId]
    if not info then return end
    local canonical = info.alias or spellId
    local db = ensureDB()
    db.casts[guid] = db.casts[guid] or {}
    local existing = db.casts[guid][canonical]
    if existing and existing.at >= castEpoch then return end
    db.casts[guid][canonical] = { at = castEpoch, name = name or "", class = class or info.class }
    if broadcast and IsInRaid() and C_ChatInfo and C_ChatInfo.SendAddonMessage then
        local msg = string.format("CD~%s~%s~%s~%d~%d", guid, name or "", class or info.class, canonical, castEpoch)
        pcall(C_ChatInfo.SendAddonMessage, COMM_PREFIX, msg, "RAID")
    end
end

local function pruneExpired()
    local db = ensureDB()
    local now = time()
    for guid, spells in pairs(db.casts) do
        local anyLeft = false
        for spellId, entry in pairs(spells) do
            local info = TRACKED_CDS[spellId]
            if not info or (entry.at + info.cd) <= now then
                spells[spellId] = nil
            else
                anyLeft = true
            end
        end
        if not anyLeft then db.casts[guid] = nil end
    end
end

local function unitBuffNames(unit)
    local buffs = {}
    for i = 1, 40 do
        local name = UnitBuff(unit, i)
        if not name then break end
        buffs[#buffs + 1] = name
    end
    return buffs
end

local function hasAnyPattern(buffs, patterns)
    for _, b in ipairs(buffs) do
        for _, p in ipairs(patterns) do
            if b:find(p, 1, true) then return true end
        end
    end
    return false
end

local function auditRaidBuffs()
    local missingFood, missingFlask, missingBuffs = {}, {}, {}
    local checked = 0
    forEachRaidUnit(function(unit)
        if not UnitExists(unit) or not UnitIsConnected(unit) or UnitIsDeadOrGhost(unit) then return end
        checked = checked + 1
        local name = UnitName(unit) or unit
        local buffs = unitBuffNames(unit)
        if not hasAnyPattern(buffs, { "Well Fed" }) then
            missingFood[#missingFood + 1] = name
        end
        if not hasAnyPattern(buffs, { "Flask of", "Elixir of", "Adept's Elixir", "Onslaught Elixir", "Draenic Wisdom" }) then
            missingFlask[#missingFlask + 1] = name
        end
        local miss = {}
        for _, grp in ipairs(RAID_BUFF_GROUPS) do
            if not hasAnyPattern(buffs, grp.patterns) then
                miss[#miss + 1] = grp.label
            end
        end
        if #miss > 0 then
            missingBuffs[#missingBuffs + 1] = name .. "(" .. table.concat(miss, ",") .. ")"
        end
    end)
    return checked, missingFood, missingFlask, missingBuffs
end

local function printAudit(postToRaid)
    local checked, missingFood, missingFlask, missingBuffs = auditRaidBuffs()
    local function emit(line)
        if postToRaid and IsInRaid() then
            SendChatMessage(line, "RAID")
        else
            say(line)
        end
    end
    emit(string.format("Audit (%d alive): Food missing=%d | Flask/Elixir missing=%d",
        checked, #missingFood, #missingFlask))
    if #missingFood > 0 then emit("No Well Fed: " .. table.concat(missingFood, ", ")) end
    if #missingFlask > 0 then emit("No Flask/Elixir: " .. table.concat(missingFlask, ", ")) end
    if #missingBuffs > 0 and not postToRaid then
        say("Missing buffs: " .. table.concat(missingBuffs, " | "))
    end
end

local function savePullSnapshot()
    if not IsInRaid() then return end
    local db = ensureDB()
    local checked, missingFood, missingFlask = auditRaidBuffs()
    local snap = string.format("%s | alive=%d | noFood=%d (%s) | noFlask=%d (%s)",
        date("%m/%d %H:%M:%S"), checked, #missingFood, table.concat(missingFood, ","),
        #missingFlask, table.concat(missingFlask, ","))
    db.pullSnapshots[#db.pullSnapshots + 1] = snap
    while #db.pullSnapshots > MAX_SNAPSHOTS do
        table.remove(db.pullSnapshots, 1)
    end
end

-- Simple movable UI frame for raid cooldowns
local ui = CreateFrame("Frame", "CrusaderRaidToolsFrame", UIParent)
ui:SetSize(230, 260)
ui:SetPoint("CENTER", UIParent, "CENTER", 320, 0)
ui:SetMovable(true)
ui:EnableMouse(true)
ui:RegisterForDrag("LeftButton")
ui:SetScript("OnDragStart", ui.StartMoving)
ui:SetScript("OnDragStop", ui.StopMovingOrSizing)

local bg = ui:CreateTexture(nil, "BACKGROUND")
bg:SetAllPoints(true)
bg:SetColorTexture(0.05, 0.05, 0.08, 0.78)

local title = ui:CreateFontString(nil, "OVERLAY", "GameFontNormal")
title:SetPoint("TOPLEFT", ui, "TOPLEFT", 8, -6)
title:SetText("CrusaderRaidTools - CDs")

local rows = {}
local function getRow(i)
    if not rows[i] then
        local fs = ui:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        fs:SetPoint("TOPLEFT", ui, "TOPLEFT", 8, -10 - (i * 14))
        fs:SetJustifyH("LEFT")
        rows[i] = fs
    end
    return rows[i]
end

local function refreshUI()
    if not ui:IsShown() then return end
    pruneExpired()
    local db = ensureDB()
    local now = time()
    local roster = {}
    forEachRaidUnit(function(unit)
        if not UnitExists(unit) then return end
        local guid = UnitGUID(unit)
        local _, class = UnitClass(unit)
        if guid and class then
            roster[#roster + 1] = {
                guid = guid,
                name = UnitName(unit) or unit,
                class = class,
                dead = UnitIsDeadOrGhost(unit) and true or false,
                online = UnitIsConnected(unit) and true or false,
            }
        end
    end)

    local lineIdx = 0
    for _, spellId in ipairs(DISPLAY_ORDER) do
        local info = TRACKED_CDS[spellId]
        for _, member in ipairs(roster) do
            if member.class == info.class then
                lineIdx = lineIdx + 1
                if lineIdx > 16 then break end
                local entry = db.casts[member.guid] and db.casts[member.guid][spellId]
                local rem = entry and (entry.at + info.cd - now) or 0
                local status, color
                if not member.online then
                    status, color = "OFFLINE", "|cff888888"
                elseif member.dead then
                    status, color = (rem > 0 and ("DEAD " .. formatTime(rem)) or "DEAD"), "|cffff4444"
                elseif rem > 0 then
                    status, color = formatTime(rem), "|cffffcc00"
                else
                    status, color = "READY", "|cff44ff44"
                end
                local row = getRow(lineIdx)
                row:SetText(string.format("%s%-12s %-11s %s|r", color, info.name:sub(1, 12), member.name:sub(1, 11), status))
                row:Show()
            end
        end
        if lineIdx > 16 then break end
    end
    for i = lineIdx + 1, #rows do rows[i]:Hide() end
    ui:SetHeight(math.max(60, 26 + lineIdx * 14))
end

local eventFrame = CreateFrame("Frame")
for _, ev in ipairs({ "ADDON_LOADED", "COMBAT_LOG_EVENT_UNFILTERED", "CHAT_MSG_ADDON", "PLAYER_REGEN_DISABLED" }) do
    pcall(eventFrame.RegisterEvent, eventFrame, ev)
end

eventFrame:SetScript("OnEvent", function(_, event, arg1, arg2, _, _)
    if event == "ADDON_LOADED" and arg1 == ADDON_NAME then
        local db = ensureDB()
        if C_ChatInfo and C_ChatInfo.RegisterAddonMessagePrefix then
            pcall(C_ChatInfo.RegisterAddonMessagePrefix, COMM_PREFIX)
        end
        if db.shown then ui:Show() else ui:Hide() end
        say("Loaded. Commands: /crt | /crt check [raid] | /crt history | /crt clear")
        refreshUI()
    elseif event == "COMBAT_LOG_EVENT_UNFILTERED" and CombatLogGetCurrentEventInfo then
        local _, subevent, _, srcGuid, srcName, _, _, _, _, _, _, spellId = CombatLogGetCurrentEventInfo()
        if subevent == "SPELL_CAST_SUCCESS" and srcGuid and TRACKED_CDS[spellId] then
            recordCast(srcGuid, srcName, TRACKED_CDS[spellId].class, spellId, time(), true)
            refreshUI()
        end
    elseif event == "CHAT_MSG_ADDON" and arg1 == COMM_PREFIX and type(arg2) == "string" then
        local kind, guid, name, class, spellId, epoch = arg2:match("^([^~]+)~([^~]+)~([^~]*)~([^~]*)~(%d+)~(%d+)$")
        if kind == "CD" and guid and spellId and epoch then
            recordCast(guid, name, class, tonumber(spellId), tonumber(epoch), false)
            refreshUI()
        end
    elseif event == "PLAYER_REGEN_DISABLED" then
        savePullSnapshot()
    end
end)

local elapsedAcc = 0
eventFrame:SetScript("OnUpdate", function(_, elapsed)
    elapsedAcc = elapsedAcc + elapsed
    if elapsedAcc >= 1.0 then
        elapsedAcc = 0
        refreshUI()
    end
end)

SLASH_CRUSADERRAIDTOOLS1 = "/crt"
SlashCmdList["CRUSADERRAIDTOOLS"] = function(msg)
    local db = ensureDB()
    local cmd, arg = (msg or ""):match("^(%S+)%s*(.*)$")
    cmd = (cmd or "toggle"):lower()
    if cmd == "check" then
        printAudit(arg == "raid")
    elseif cmd == "history" then
        local n = #db.pullSnapshots
        if n == 0 then
            say("No pull snapshots saved yet.")
        else
            for i = math.max(1, n - 9), n do
                say(string.format("[%d] %s", i, db.pullSnapshots[i]))
            end
        end
    elseif cmd == "clear" then
        db.casts, db.pullSnapshots = {}, {}
        refreshUI()
        say("Cleared saved cooldowns and pull snapshots.")
    else
        db.shown = not ui:IsShown()
        if db.shown then ui:Show(); refreshUI() else ui:Hide() end
    end
end
