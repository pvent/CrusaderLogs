-- Small click-to-cast list of players who miss a buff you can give.
-- Casting needs secure buttons, which the game locks in combat, so the list hides during fights.
local _, ns = ...

local ROW, WIDTH, MAX_ROWS, SOON = 20, 170, 15, 180

local list, nextButton
local rows = {}

-- A spell name only resolves when it is in your own spellbook.
local function mine(id)
    local name = GetSpellInfo(id)
    return name and GetSpellInfo(name) and name or nil
end

---------------------------------------------------------------- which blessing

-- Your choice for the class first, then sensible ones; never one the player already has.
local function pickBlessing(r)
    local order = { ns.db.blessFor[r.m.class] or 0 }
    for _, slot in ipairs(ns.BLESSING_ORDER[r.m.class] or ns.BLESSING_ORDER.DEFAULT) do order[#order + 1] = slot end
    for _, slot in ipairs(order) do
        local ids = ns.BLESSINGS[slot]
        if ids and not r.blessings[slot] and mine(ids[1]) then return slot end
    end
end

local function changeBlessing(class, delta)
    local slot = ns.db.blessFor[class] or (ns.BLESSING_ORDER[class] or ns.BLESSING_ORDER.DEFAULT)[1]
    for _ = 1, #ns.BLESSINGS do
        slot = (slot - 1 + delta) % #ns.BLESSINGS + 1
        if mine(ns.BLESSINGS[slot][1]) then break end
    end
    ns.db.blessFor[class] = slot
end

---------------------------------------------------------------- who needs what

-- { m, single, group, icon, left, near } for every buff of ours that is missing or about to run out.
function ns.MyMissingBuffs()
    local _, class = UnitClass("player")
    local out = {}
    local function add(r, ids, left)
        local single, group = mine(ids[1]), ids[2] and mine(ids[2])
        if not single then return end
        out[#out + 1] = { m = r.m, single = single, group = group or single, left = left,
            icon = select(3, GetSpellInfo(ids[1])), near = IsSpellInRange(single, r.m.unit) == 1 }
    end
    for _, r in ipairs(ns.CheckReadiness()) do
        if not r.skip then
            for _, buff in ipairs(ns.RAID_BUFFS) do
                local state = r[buff.key]
                if buff.provider == class and state then
                    if buff.key ~= "bless" then
                        local left = r.left[buff.key]
                        if state == "missing" or left and left < SOON then add(r, buff.ids, state ~= "missing" and left or nil) end
                    elseif r.myBless then
                        if r.myBlessLeft and r.myBlessLeft < SOON then add(r, ns.BLESSINGS[r.myBless], r.myBlessLeft) end
                    elseif r.blessCount < r.blessMax then
                        local slot = pickBlessing(r)
                        if slot then add(r, ns.BLESSINGS[slot]) end
                    end
                end
            end
        end
    end
    return out
end

---------------------------------------------------------------- list

local function setCast(b, e)
    b.entry = e
    b:SetAttribute("unit", e and e.m.unit or nil)
    b:SetAttribute("type1", e and "spell" or nil)
    b:SetAttribute("spell1", e and e.single or nil)
    b:SetAttribute("type2", e and "spell" or nil)
    b:SetAttribute("spell2", e and e.group or nil)
end

local function tooltip(b)
    local e = b.entry
    if not e then return end
    GameTooltip:SetOwner(b, "ANCHOR_RIGHT")
    GameTooltip:AddLine(e.m.name)
    GameTooltip:AddLine("Click: " .. e.single, 1, 1, 1)
    if e.group ~= e.single then GameTooltip:AddLine("Right-click: " .. e.group, 1, 1, 1) end
    local _, class = UnitClass("player")
    if class == "PALADIN" then GameTooltip:AddLine("Mouse wheel: other blessing for this class", 0.4, 0.75, 0.95) end
    if not e.near then GameTooltip:AddLine("Out of range", 1, 0.4, 0.4) end
    GameTooltip:Show()
end

local function secureButton(name, height)
    local b = CreateFrame("Button", name, list, "SecureActionButtonTemplate")
    b:RegisterForClicks("LeftButtonUp", "RightButtonUp")
    b:SetSize(WIDTH, height)
    b.bg = ns.Fill(b, "BACKGROUND", 0.09, 0.11, 0.15, 0.85)
    b.bg:SetAllPoints()
    b.icon = b:CreateTexture(nil, "ARTWORK")
    b.icon:SetSize(height, height)
    b.icon:SetPoint("LEFT")
    b.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    b.note = ns.Text(b, 10, "RIGHT")
    b.note:SetPoint("RIGHT", -4, 0)
    b.name = ns.Text(b, 12)
    b.name:SetPoint("LEFT", b.icon, "RIGHT", 5, 0)
    b.name:SetPoint("RIGHT", b.note, "LEFT", -4, 0)
    b:SetScript("OnEnter", tooltip)
    b:SetScript("OnLeave", function() GameTooltip:Hide() end)
    b:EnableMouseWheel(true)
    b:SetScript("OnMouseWheel", function(self, delta)
        local _, class = UnitClass("player")
        if class ~= "PALADIN" or not self.entry or InCombatLockdown() then return end
        changeBlessing(self.entry.m.class, -delta)
        ns.RefreshBuffs()
        tooltip(self)
    end)
    return b
end

local function create()
    list = CreateFrame("Frame", "CrusaderRaidToolsBuffs", UIParent)
    list:SetWidth(WIDTH + 4)
    list.bg = ns.Fill(list, "BACKGROUND", 0.04, 0.05, 0.07, 0.6)
    list.bg:SetAllPoints()
    local bar = CreateFrame("Frame", nil, list)
    bar:SetPoint("TOPLEFT")
    bar:SetPoint("TOPRIGHT")
    bar:SetHeight(18)
    list.title = ns.Text(bar, 11)
    list.title:SetPoint("LEFT", 6, 0)
    local close = ns.TextButton(bar, "X", 16, function()
        ns.set.buffList = false
        ns.RefreshBuffs()
        ns.Say("Buff list off. |cffffff00/crt buffs|r turns it on again.")
    end)
    close:SetHeight(14)
    close:SetPoint("RIGHT", -2, 0)
    ns.MakeMovable(list, bar, "buffs")
    ns.RestorePosition(list, "buffs", "TOPLEFT", 200, -180)
    -- Convert any older non-TOP saved anchor so the header stays put as rows come and go.
    local saved = ns.db.pos.buffs
    if saved and saved[1] and not saved[1]:find("^TOP") then
        local left, top = list:GetLeft(), list:GetTop()
        if left and top then
            list:ClearAllPoints()
            list:SetPoint("TOPLEFT", UIParent, "BOTTOMLEFT", left, top)
            ns.db.pos.buffs = { "TOPLEFT", "BOTTOMLEFT", left, top }
        end
    end
    nextButton = secureButton("CrusaderRaidToolsBuffNext", 26)
    nextButton:SetPoint("TOPLEFT", 2, -20)
    nextButton.bg:SetVertexColor(0.14, 0.3, 0.42, 0.95)
    list:Hide()
end

local function draw(b, e, label)
    setCast(b, e)
    local c = RAID_CLASS_COLORS[e.m.class] or { r = 1, g = 1, b = 1 }
    b.icon:SetTexture(e.icon)
    b.name:SetText(label .. e.m.name)
    b.name:SetTextColor(c.r, c.g, c.b)
    b.note:SetText(not e.near and "|cffff6666range|r" or e.left and string.format("|cffffd133%s|r", ns.FormatTime(e.left)) or "")
    b:SetAlpha(e.near and 1 or 0.45)
    b:Show()
end

function ns.RefreshBuffs()
    if InCombatLockdown() then return end
    if not ns.set.buffList or not (IsInRaid() or IsInGroup()) then
        if list then list:Hide() end
        return
    end
    local need = ns.MyMissingBuffs()
    if #need == 0 then
        if list then list:Hide() end
        return
    end
    if not list then create() end
    local first
    for _, e in ipairs(need) do
        if e.near then first = e break end
    end
    if first then
        draw(nextButton, first, "Next: ")
    else
        setCast(nextButton, nil)
        nextButton.name:SetText("Nobody in range")
        nextButton.name:SetTextColor(0.6, 0.6, 0.6)
        nextButton.note:SetText("")
        nextButton.icon:SetTexture(nil)
    end
    local shown = math.min(#need, MAX_ROWS)
    for i = 1, shown do
        if not rows[i] then
            rows[i] = secureButton(nil, ROW)
            rows[i]:SetPoint("TOPLEFT", 2, -48 - (i - 1) * (ROW + 1))
        end
        draw(rows[i], need[i], "")
    end
    for i = shown + 1, #rows do setCast(rows[i], nil) rows[i]:Hide() end
    list.title:SetText("|cff4fc3f7My buffs|r  " .. #need .. " missing")
    list:SetHeight(50 + shown * (ROW + 1))
    list:Show()
end

-- This event still runs before the game locks secure frames.
ns.On("PLAYER_REGEN_DISABLED", function() if list and not InCombatLockdown() then list:Hide() end end)
ns.On("PLAYER_REGEN_ENABLED", ns.RefreshBuffs)
ns.On("UNIT_SPELLCAST_SUCCEEDED", function(unit)
    if unit == "player" and list and list:IsShown() then C_Timer.After(0.3, ns.RefreshBuffs) end
end)
ns.Every(ns.RefreshBuffs)
