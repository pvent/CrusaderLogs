-- Who broke crowd control. The server never logs it, so it is worked out: damage on a controlled
-- mob is remembered, and when the control ends, the last hit just before that broke it.
local _, ns = ...

local WINDOW = 0.5      -- seconds between the hit and the end of the control (0.15 or less in real logs)
local TOGETHER = 0.05   -- hits this close to the last one could have broken it too
local MAX_BREAKS, SHOWN = 200, 14
local SESSION = 6 * 3600

local ccById, ccByName
local function buildCC()
    ccById, ccByName = {}, {}
    for _, id in ipairs(ns.CROWD_CONTROL) do
        ccById[id] = true
        local name = GetSpellInfo(id)
        if name then ccByName[name] = true end -- covers other ranks
    end
end

local active = {}   -- [mob guid] = { spell, by, t, hits = {} }
local pending = {}  -- [mob guid] = break waiting to see whether the mob simply died

local function ownerName(guid, name)
    if ns.byGuid[guid] then return ns.byGuid[guid].name end
    for _, m in ipairs(ns.roster) do
        local pet = m.unit == "player" and "pet" or m.unit:gsub("^(%a+)(%d+)$", "%1pet%2")
        if UnitExists(pet) and UnitGUID(pet) == guid then return m.name .. "'s pet" end
    end
    return ns.ShortName(name) or "Unknown"
end

local function report(guid)
    local b = pending[guid]
    pending[guid] = nil
    if not b then return end
    local list = ns.db.breaks
    list[#list + 1] = b
    while #list > MAX_BREAKS do table.remove(list, 1) end
    local text = ns.BreakText(b)
    if ns.set.ccBreaks == "group" and (IsInRaid() or IsInGroup()) then
        SendChatMessage(text, IsInRaid() and "RAID" or "PARTY")
    elseif ns.set.ccBreaks ~= "off" then
        ns.Say(text)
    end
    ns.RefreshBreaks()
end

function ns.BreakText(b)
    return string.format("%s broke %s on %s with %s (%ds in, cast by %s)", b.who, b.cc, b.mob, b.spell, b.after, b.by)
end

function ns.TrackBreaks(event, srcGuid, srcName, dstGuid, dstName, spellId, spellName)
    if not dstGuid then return end
    if event == "SPELL_AURA_APPLIED" or event == "SPELL_AURA_REFRESH" then
        if not ccById then buildCC() end
        if (ccById[spellId] or ccByName[spellName]) and dstGuid:find("^Creature") then
            active[dstGuid] = { spell = spellName, by = ownerName(srcGuid, srcName), t = GetTime(), hits = {} }
        end
        return
    end
    if event == "UNIT_DIED" or event == "UNIT_DESTROYED" then
        active[dstGuid], pending[dstGuid] = nil, nil
        return
    end
    local cc = active[dstGuid]
    if not cc then return end
    if event == "SPELL_AURA_REMOVED" then
        if spellName ~= cc.spell then return end
        active[dstGuid] = nil
        local now, last = GetTime(), cc.hits[#cc.hits]
        if not last or now - last.t > WINDOW then return end -- ran out, or was replaced
        local names, seen = {}, {}
        for i = #cc.hits, 1, -1 do
            local h = cc.hits[i]
            if last.t - h.t > TOGETHER then break end
            if not seen[h.who] then names[#names + 1], seen[h.who] = h.who, true end
        end
        pending[dstGuid] = { t = ns.Now(), who = table.concat(names, " or "), spell = last.spell, cc = cc.spell,
            mob = dstName or "?", by = cc.by, after = math.floor(now - cc.t + 0.5) }
        C_Timer.After(0.5, function() report(dstGuid) end)
    elseif event:find("_DAMAGE$") then
        local hits = cc.hits
        hits[#hits + 1] = { t = GetTime(), who = ownerName(srcGuid, srcName), spell = event == "SWING_DAMAGE" and "melee" or spellName or "?" }
        if #hits > 10 then table.remove(hits, 1) end
    end
end

---------------------------------------------------------------- window

local win

-- Breaks per player since the start of this raid night, most first.
local function totals()
    local count, order = {}, {}
    for _, b in ipairs(ns.db.breaks) do
        if ns.Now() - b.t < SESSION then
            if not count[b.who] then order[#order + 1] = b.who end
            count[b.who] = (count[b.who] or 0) + 1
        end
    end
    table.sort(order, function(a, b)
        if count[a] ~= count[b] then return count[a] > count[b] end
        return a < b
    end)
    local parts = {}
    for i = 1, math.min(8, #order) do parts[i] = order[i] .. " " .. count[order[i]] end
    return #parts > 0 and table.concat(parts, ", ") or nil
end

local function post()
    local text = totals()
    if not text then ns.Say("No crowd control breaks tonight.") return end
    text = "CC breaks: " .. text
    if IsInRaid() or IsInGroup() then SendChatMessage(text:sub(1, 250), IsInRaid() and "RAID" or "PARTY") else ns.Say(text) end
end

function ns.RefreshBreaks()
    if not win or not win:IsShown() then return end
    local list = ns.db.breaks
    for i = 1, SHOWN do
        local b = list[#list - i + 1]
        win.lines[i]:SetText(b and string.format("|cff808080%s|r  |cffffd133%s|r  %s on %s |cff99a3ad(%s, %ds in)|r",
            date("%H:%M", b.t), b.who, b.cc, b.mob, b.spell, b.after) or "")
    end
    if #list == 0 then win.lines[1]:SetText("Nothing broken yet.") end
    win.total:SetText(totals() or "")
end

function ns.ShowBreaks()
    if not win then
        win = ns.Window("CrusaderRaidToolsBreaks", "Crowd control breaks", 470, 74 + SHOWN * 17)
        ns.RestorePosition(win, "CrusaderRaidToolsBreaks", "CENTER", 0, 40)
        win.total = ns.Text(win, 12)
        win.total:SetPoint("TOPLEFT", 10, -34)
        win.total:SetWidth(450)
        win.lines = {}
        for i = 1, SHOWN do
            win.lines[i] = ns.Text(win, 11)
            win.lines[i]:SetPoint("TOPLEFT", 10, -36 - i * 17)
            win.lines[i]:SetWidth(450)
        end
        local button = ns.TextButton(win, "Post totals", 90, post)
        button:SetPoint("BOTTOMRIGHT", -10, 5)
    elseif win:IsShown() then
        win:Hide()
        return
    end
    win:Show()
    ns.RefreshBreaks()
end
