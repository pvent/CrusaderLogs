-- Food, flask/elixir and raid buff check for the whole group.
local _, ns = ...

local ROW, ICON = 20, 16
local COLUMNS = { { key = "food", label = "Food" }, { key = "flask", label = "Flask or elixirs" } }
for _, buff in ipairs(ns.RAID_BUFFS) do COLUMNS[#COLUMNS + 1] = buff end

local sets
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
end

-- result[column] = "ok" | "partial" | "missing" | nil (not expected), plus icons and minutes left.
local function checkMember(m, expected)
    local r = { m = m, icon = {}, left = {} }
    if not m.online then r.skip = "Offline" return r end
    if m.dead then r.skip = "Dead" return r end
    if not m.isPlayer and not UnitIsVisible(m.unit) then r.skip = "Too far away" return r end
    local found = {}
    for i = 1, 40 do
        local name, icon, _, _, _, expires, _, _, _, id = UnitBuff(m.unit, i)
        if not name then break end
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
    return r
end

function ns.CheckReadiness()
    if not sets then buildSets() end
    local expected, results = {}, {}
    for _, m in ipairs(ns.roster) do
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
local NAME_W, COL_W = 120, 46

local function newRow(i)
    local row = CreateFrame("Frame", nil, win)
    row:SetSize(NAME_W + #COLUMNS * COL_W, ROW)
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
        cell.icon:SetPoint("LEFT", NAME_W + (c - 1) * COL_W, 0)
        cell.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
        cell.text = ns.Text(row, 10)
        cell.text:SetPoint("LEFT", cell.icon, "RIGHT", 2, 0)
        row.cells[c] = cell
    end
    return row
end

local function drawCell(cell, state, icon, left)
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
    win = ns.Window("CrusaderRaidToolsReadiness", "Raid check", NAME_W + #COLUMNS * COL_W + 20, 200)
    ns.RestorePosition(win, "CrusaderRaidToolsReadiness", "CENTER", 0, 60)
    for c, col in ipairs(COLUMNS) do
        local fs = ns.Text(win, 10)
        fs:SetPoint("TOPLEFT", 10 + NAME_W + (c - 1) * COL_W, -34)
        fs:SetTextColor(0.6, 0.7, 0.8)
        fs:SetText(({ food = "Food", flask = "Flask", fort = "Fort", motw = "MotW", int = "Int", spirit = "Spirit", bless = "Bless" })[col.key])
    end
    win.post = ns.TextButton(win, "Post to group", 100, ns.PostReadiness)
    win.post:SetPoint("BOTTOMLEFT", 10, 8)
    win.whisper = ns.TextButton(win, "Whisper missing", 110, whisperMissing)
    win.whisper:SetPoint("LEFT", win.post, "RIGHT", 6, 0)
    win.summary = ns.Text(win, 11, "RIGHT")
    win.summary:SetPoint("BOTTOMRIGHT", -10, 12)
end

function ns.RefreshReadiness()
    if not win or not win:IsShown() then return end
    local results, ready, checked = ns.CheckReadiness(), 0, 0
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
            drawCell(row.cells[c], state, r.icon[col.key], r.left[col.key])
        end
        if not r.skip then checked = checked + 1 end
        if ok then ready = ready + 1 end
        row:Show()
    end
    for i = #results + 1, #rows do rows[i]:Hide() end
    win:SetHeight(52 + #results * ROW + 38)
    win.summary:SetText(string.format("%d of %d ready", ready, checked))
end

function ns.ShowReadiness(keepOpen)
    if not win then createWindow() end
    if win:IsShown() and not keepOpen then win:Hide() return end
    win:Show()
    ns.UpdateRoster()
    ns.RefreshReadiness()
end
