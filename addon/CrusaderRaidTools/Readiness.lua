-- Food, flask/elixir and raid buff check for the whole group.
local _, ns = ...

local ROW, ICON = 20, 16
local COLUMNS = { { key = "food" }, { key = "flask" }, { key = "oil" } }
for _, buff in ipairs(ns.RAID_BUFFS) do COLUMNS[#COLUMNS + 1] = buff end
local BLESS_ICON, BLESS_W = 13, #ns.BLESSINGS * 14 + 28

local sets, blessingOf, blessingIcon
local function buildSets()
    local function make(ids)
        local t = {}
        for _, id in ipairs(ids) do
            t[id] = true
            local name = GetSpellInfo(id)
            if name then t[name] = true end -- covers other ranks and versions
        end
        return t
    end
    sets = { food = make(ns.FOOD), flask = make(ns.FLASKS), battle = make(ns.BATTLE), guardian = make(ns.GUARDIAN) }
    sets.food["Well Fed"] = true
    for _, buff in ipairs(ns.RAID_BUFFS) do sets[buff.key] = make(buff.ids) end
    blessingOf, blessingIcon = {}, {}
    for slot, ids in ipairs(ns.BLESSINGS) do
        for key in pairs(make(ids)) do blessingOf[key] = slot end
        blessingIcon[slot] = select(3, GetSpellInfo(ids[1]))
    end
end

-- Own weapon is read directly. For others: "ok" when we saw it applied, otherwise unknown.
local function checkOil(m, r)
    if not ns.set.trackOils then return end
    if m.isPlayer then
        local has, ms = GetWeaponEnchantInfo()
        r.oil, r.left.oil = has and "ok" or "missing", has and ms and ms / 1000 or nil
        return
    end
    local oil = ns.db.oils[m.guid]
    local left = oil and oil.t + ns.OIL_SECONDS - ns.Now() or 0
    if left > 0 then
        r.oil, r.left.oil, r.icon.oil = "ok", left, oil.id and select(3, GetSpellInfo(oil.id)) or nil
    else
        r.oil = "unknown"
    end
end

-- result[column] = "ok" | "partial" | "missing" | nil (not expected), plus icons and minutes left.
local function checkMember(m, expected)
    local r = { m = m, icon = {}, left = {}, blessings = {}, blessCount = 0 }
    if not m.online then r.skip = "Offline" return r end
    if m.dead then r.skip = "Dead" return r end
    if not m.isPlayer and not UnitIsVisible(m.unit) then r.skip = "Too far away" return r end
    local found = {}
    for i = 1, 40 do
        local name, icon, _, _, _, expires, source, _, _, id = UnitBuff(m.unit, i)
        if not name then break end
        local slot = blessingOf[id] or blessingOf[name]
        if slot and not r.blessings[slot] then r.blessings[slot], r.blessCount = true, r.blessCount + 1 end
        if slot and source and UnitIsUnit(source, "player") then
            r.myBless, r.myBlessLeft = slot, expires and expires > 0 and expires - GetTime() or nil
        end
        for key, set in pairs(sets) do
            if set[id] or set[name] then
                found[key] = true
                local col = (key == "battle" or key == "guardian") and "flask" or key
                r.icon[col] = r.icon[col] or icon
                if expires and expires > 0 then
                    local left = expires - GetTime()
                    r.left[col] = math.min(r.left[col] or left, left)
                end
            end
        end
    end
    r.food = found.food and "ok" or "missing"
    if found.flask or (found.battle and found.guardian) then
        r.flask = "ok"
    else
        r.flask = (found.battle or found.guardian) and "partial" or "missing"
    end
    for _, buff in ipairs(ns.RAID_BUFFS) do
        if found[buff.key] then
            r[buff.key] = "ok"
        elseif expected[buff.key] and not (buff.mana and ns.NO_MANA[m.class]) then
            r[buff.key] = "missing"
        end
    end
    -- One blessing per paladin is the most a player can have.
    r.blessMax = math.min(expected.paladins, #ns.BLESSINGS)
    if r.bless == "ok" and r.blessCount < r.blessMax then r.bless = "partial" end
    checkOil(m, r)
    return r
end

function ns.CheckReadiness()
    if not sets then buildSets() end
    local expected, results = { paladins = 0 }, {}
    for _, m in ipairs(ns.roster) do
        if m.class == "PALADIN" and m.online then expected.paladins = expected.paladins + 1 end
        for _, buff in ipairs(ns.RAID_BUFFS) do
            if m.class == buff.provider and m.online and (not buff.probe or ns.Has(m, ns.SPIRIT_PROBE)) then
                expected[buff.key] = true
            end
        end
    end
    for _, m in ipairs(ns.roster) do results[#results + 1] = checkMember(m, expected) end
    table.sort(results, function(a, b)
        if a.m.class ~= b.m.class then return a.m.class < b.m.class end
        return a.m.name < b.m.name
    end)
    return results
end

-- At a boss pull: long buffs on players who seem to lack food or a flask. These may be food, flasks or
-- elixirs whose IDs are missing from Data.lua. Saved silently, listed with /crt unknown.
function ns.RememberUnknownBuffs()
    for _, r in ipairs(ns.CheckReadiness()) do
        if not r.skip and (r.food == "missing" or r.flask ~= "ok") then
            for i = 1, 40 do
                local name, _, _, _, duration, _, source, _, _, id = UnitBuff(r.m.unit, i)
                if not name then break end
                local known = blessingOf[id] or blessingOf[name]
                for _, set in pairs(sets) do known = known or set[id] or set[name] end
                if id and not known and (duration or 0) >= 900 and (not source or UnitIsUnit(source, r.m.unit)) then
                    local b = ns.db.unknownBuffs[id] or { count = 0 }
                    b.name, b.minutes, b.who, b.count = name, math.floor(duration / 60 + 0.5), r.m.name, b.count + 1
                    ns.db.unknownBuffs[id] = b
                end
            end
        end
    end
end

-- Is this player missing something our own class can give?
local function missingMine(r)
    local _, class = UnitClass("player")
    for _, buff in ipairs(ns.RAID_BUFFS) do
        if buff.provider == class and (r[buff.key] == "missing" or r[buff.key] == "partial") then return true end
    end
    return false
end

-- One or more lines per problem, each short enough for chat.
function ns.ReadinessReport()
    local results, lines = ns.CheckReadiness(), {}
    local function add(label, names)
        local line = label .. " (" .. #names .. "): "
        for i, name in ipairs(names) do
            if #line + #name > 230 then
                lines[#lines + 1] = line
                line = label .. " cont.: "
            end
            line = line .. name .. (i < #names and ", " or "")
        end
        lines[#lines + 1] = line
    end
    local function collect(label, test)
        local names = {}
        for _, r in ipairs(results) do
            if test(r) then names[#names + 1] = r.m.name end
        end
        if #names > 0 then add(label, names) end
    end
    collect("No food", function(r) return r.food == "missing" end)
    collect("No flask or elixir", function(r) return r.flask == "missing" end)
    collect("Only one elixir", function(r) return r.flask == "partial" end)
    for _, buff in ipairs(ns.RAID_BUFFS) do
        collect("No " .. buff.label, function(r) return r[buff.key] == "missing" end)
    end
    collect("Not checked", function(r) return r.skip end)
    if #lines == 0 then lines[1] = "Everyone is ready." end
    return lines
end

function ns.PostReadiness()
    ns.UpdateRoster()
    local ch = IsInRaid() and "RAID" or IsInGroup() and "PARTY"
    for _, line in ipairs(ns.ReadinessReport()) do
        if ch then SendChatMessage(line, ch) else ns.Say(line) end
    end
end

local function whisperMissing()
    local count = 0
    for _, r in ipairs(ns.CheckReadiness()) do
        local need = {}
        if r.food == "missing" then need[#need + 1] = "food" end
        if r.flask == "missing" then need[#need + 1] = "a flask or elixirs" end
        if r.flask == "partial" then need[#need + 1] = "a second elixir" end
        if #need > 0 and not r.m.isPlayer then
            SendChatMessage("You are missing " .. table.concat(need, " and ") .. ".", "WHISPER", nil, r.m.name)
            count = count + 1
        end
    end
    ns.Say("Whispered " .. count .. " player(s).")
end

---------------------------------------------------------------- window

local win
local rows = {}
local NAME_W, COL_W = 110, 42
local function columnX(c) return NAME_W + (c - 1) * COL_W end -- blessings are last and wider
local TOTAL_W = columnX(#COLUMNS) + BLESS_W

local function newRow(i)
    local row = CreateFrame("Frame", nil, win)
    row:SetSize(TOTAL_W, ROW)
    row:SetPoint("TOPLEFT", 10, -52 - (i - 1) * ROW)
    row.bg = ns.Fill(row, "BACKGROUND", 1, 1, 1, i % 2 == 0 and 0.04 or 0)
    row.bg:SetAllPoints()
    row.name = ns.Text(row, 12)
    row.name:SetPoint("LEFT", 4, 0)
    row.name:SetWidth(NAME_W - 8)
    row.note = ns.Text(row, 11)
    row.note:SetPoint("LEFT", NAME_W, 0)
    row.note:SetTextColor(0.6, 0.6, 0.6)
    row.cells = {}
    for c in ipairs(COLUMNS) do
        local cell = {}
        cell.icon = row:CreateTexture(nil, "ARTWORK")
        cell.icon:SetSize(ICON, ICON)
        cell.icon:SetPoint("LEFT", columnX(c), 0)
        cell.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
        cell.text = ns.Text(row, 10)
        cell.text:SetPoint("LEFT", cell.icon, "RIGHT", 2, 0)
        row.cells[c] = cell
    end
    row.bless = {}
    for slot in ipairs(ns.BLESSINGS) do
        local icon = row:CreateTexture(nil, "ARTWORK")
        icon:SetSize(BLESS_ICON, BLESS_ICON)
        icon:SetPoint("LEFT", columnX(#COLUMNS) + (slot - 1) * (BLESS_ICON + 1), 0)
        icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
        row.bless[slot] = icon
    end
    row.blessText = ns.Text(row, 10)
    row.blessText:SetPoint("LEFT", columnX(#COLUMNS) + #ns.BLESSINGS * (BLESS_ICON + 1) + 3, 0)
    return row
end

-- All blessings side by side: bright = has it, faded = does not, then "has/possible".
local function drawBlessings(row, r)
    local show = r.bless ~= nil
    for slot, icon in ipairs(row.bless) do
        icon:SetShown(show)
        icon:SetTexture(blessingIcon[slot])
        icon:SetDesaturated(not r.blessings[slot])
        icon:SetAlpha(r.blessings[slot] and 1 or 0.25)
    end
    local color = r.bless == "missing" and "fff24d4d" or r.bless == "partial" and "ffffd133" or "ff19ff19"
    row.blessText:SetText(show and string.format("|c%s%d/%d|r", color, r.blessCount, math.max(r.blessMax, r.blessCount)) or "")
end

local function drawCell(cell, state, icon, left)
    if state == "unknown" then
        cell.icon:Hide()
        cell.text:SetText("|cff808080?|r")
        return
    end
    if state == "missing" then
        cell.icon:SetTexture("Interface\\RaidFrame\\ReadyCheck-NotReady")
    elseif state then
        cell.icon:SetTexture(icon or "Interface\\RaidFrame\\ReadyCheck-Ready")
    end
    cell.icon:SetShown(state ~= nil)
    local text = ""
    if state == "partial" then
        text = "|cffffd1331/2|r"
    elseif state == "ok" and left and left < 600 then
        text = string.format("|cffffd133%dm|r", math.max(0, left) / 60)
    end
    cell.text:SetText(text)
end

local function createWindow()
    win = ns.Window("CrusaderRaidToolsReadiness", "Raid check", TOTAL_W + 20, 200)
    ns.RestorePosition(win, "CrusaderRaidToolsReadiness", "CENTER", 0, 60)
    for c, col in ipairs(COLUMNS) do
        local fs = ns.Text(win, 10)
        fs:SetPoint("TOPLEFT", 10 + columnX(c), -34)
        fs:SetTextColor(0.6, 0.7, 0.8)
        fs:SetText(({ food = "Food", flask = "Flask", oil = "Oil", fort = "Fort", motw = "MotW", int = "Int", spirit = "Spirit", bless = "Blessings" })[col.key])
    end
    win.post = ns.TextButton(win, "Post to group", 100, ns.PostReadiness)
    win.post:SetPoint("BOTTOMLEFT", 10, 8)
    win.whisper = ns.TextButton(win, "Whisper missing", 110, whisperMissing)
    win.whisper:SetPoint("LEFT", win.post, "RIGHT", 6, 0)
    win.mine = ns.TextButton(win, "", 100, function()
        ns.set.onlyMine = not ns.set.onlyMine
        ns.RefreshReadiness()
    end)
    win.mine:SetPoint("LEFT", win.whisper, "RIGHT", 6, 0)
    win.summary = ns.Text(win, 11, "RIGHT")
    win.summary:SetPoint("BOTTOMRIGHT", -10, 12)
end

function ns.RefreshReadiness()
    if not win or not win:IsShown() then return end
    local all, ready, checked, results = ns.CheckReadiness(), 0, 0, {}
    for _, r in ipairs(all) do
        if not ns.set.onlyMine or missingMine(r) then results[#results + 1] = r end
    end
    win.mine.text:SetText(ns.set.onlyMine and "Show everyone" or "Only my buffs")
    for i, r in ipairs(results) do
        rows[i] = rows[i] or newRow(i)
        local row, ok = rows[i], not r.skip
        local color = RAID_CLASS_COLORS[r.m.class] or { r = 1, g = 1, b = 1 }
        row.name:SetText(r.m.name)
        row.name:SetTextColor(color.r, color.g, color.b)
        row.note:SetText(r.skip or "")
        for c, col in ipairs(COLUMNS) do
            local state = r[col.key]
            if state == "missing" or state == "partial" then ok = false end
            if col.key == "bless" then
                drawCell(row.cells[c], nil)
                drawBlessings(row, r)
            else
                drawCell(row.cells[c], state, r.icon[col.key], r.left[col.key])
            end
        end
        if not r.skip then checked = checked + 1 end
        if ok then ready = ready + 1 end
        row:Show()
    end
    for i = #results + 1, #rows do rows[i]:Hide() end
    win:SetHeight(52 + #results * ROW + 38)
    win.summary:SetText(ns.set.onlyMine and (#results .. " need your buff") or string.format("%d of %d ready", ready, checked))
end

function ns.ShowReadiness(keepOpen)
    if not win then createWindow() end
    if win:IsShown() and not keepOpen then win:Hide() return end
    win:Show()
    ns.UpdateRoster()
    ns.RefreshReadiness()
end
