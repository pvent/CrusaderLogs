-- The cooldown tracker window and shared drawing helpers.
local _, ns = ...

local WHITE = "Interface\\Buttons\\WHITE8X8"
local HEADER = 22

---------------------------------------------------------------- shared helpers

local function sharedMedia(kind, name)
    local lsm = LibStub and LibStub("LibSharedMedia-3.0", true)
    return lsm and lsm:Fetch(kind, name, true)
end

local function lookup(list, kind, name)
    for _, item in ipairs(list) do
        if item[1] == name then return item[2] end
    end
    return sharedMedia(kind, name) or list[1][2]
end

-- Built-in choices plus anything LibSharedMedia offers when another addon loads it.
function ns.MediaNames(list, kind)
    local names, seen = {}, {}
    for _, item in ipairs(list) do names[#names + 1], seen[item[1]] = item[1], true end
    local lsm = LibStub and LibStub("LibSharedMedia-3.0", true)
    if lsm then
        for _, name in ipairs(lsm:List(kind)) do
            if not seen[name] then names[#names + 1] = name end
        end
    end
    return names
end

function ns.Fill(parent, layer, r, g, b, a)
    local t = parent:CreateTexture(nil, layer)
    t:SetTexture(WHITE)
    t:SetVertexColor(r, g, b, a)
    return t
end

function ns.Text(parent, size, justify)
    local fs = parent:CreateFontString(nil, "OVERLAY")
    fs:SetFont(STANDARD_TEXT_FONT or "Fonts\\FRIZQT__.TTF", size or 12, "")
    fs:SetShadowOffset(1, -1)
    fs:SetShadowColor(0, 0, 0, 0.9)
    fs:SetJustifyH(justify or "LEFT")
    fs:SetWordWrap(false)
    return fs
end

function ns.TextButton(parent, label, width, onClick)
    local b = CreateFrame("Button", nil, parent)
    b:SetSize(width, 20)
    b.bg = ns.Fill(b, "BACKGROUND", 0.16, 0.18, 0.22, 1)
    b.bg:SetAllPoints()
    b.text = ns.Text(b, 11, "CENTER")
    b.text:SetPoint("CENTER")
    b.text:SetText(label)
    b:SetScript("OnEnter", function() b.bg:SetVertexColor(0.24, 0.42, 0.55, 1) end)
    b:SetScript("OnLeave", function() b.bg:SetVertexColor(0.16, 0.18, 0.22, 1) end)
    b:SetScript("OnClick", onClick)
    return b
end

function ns.EditBox(parent, width, height)
    local e = CreateFrame("EditBox", nil, parent)
    e:SetSize(width, height or 20)
    e:SetFont(STANDARD_TEXT_FONT or "Fonts\\FRIZQT__.TTF", 12, "")
    e:SetAutoFocus(false)
    e:SetTextInsets(5, 5, 0, 0)
    e.bg = ns.Fill(e, "BACKGROUND", 0.02, 0.03, 0.04, 1)
    e.bg:SetAllPoints()
    e:SetScript("OnEscapePressed", function() e:ClearFocus() end)
    return e
end

-- Keeps one corner in place, so a window that changes height grows away from its header.
function ns.PinCorner(frame, key, bottom)
    local left, y = frame:GetLeft(), bottom and frame:GetBottom() or not bottom and frame:GetTop()
    if not left or not y then return false end
    local point = bottom and "BOTTOMLEFT" or "TOPLEFT"
    frame:ClearAllPoints()
    frame:SetPoint(point, UIParent, "BOTTOMLEFT", left, y)
    ns.db.pos[key] = { point, "BOTTOMLEFT", left, y }
    return true
end

function ns.MakeMovable(frame, handle, key, locked, growsUp)
    frame:SetMovable(true)
    frame:SetClampedToScreen(true)
    handle:EnableMouse(true)
    handle:RegisterForDrag("LeftButton")
    handle:SetScript("OnDragStart", function()
        if not (locked and locked()) then frame:StartMoving() end
    end)
    handle:SetScript("OnDragStop", function()
        frame:StopMovingOrSizing()
        if not ns.PinCorner(frame, key, growsUp and growsUp()) then
            local point, _, rel, x, y = frame:GetPoint(1)
            ns.db.pos[key] = { point, rel, x, y }
        end
    end)
end

function ns.RestorePosition(frame, key, point, x, y)
    local p = ns.db.pos[key]
    frame:ClearAllPoints()
    if p then frame:SetPoint(p[1], UIParent, p[2], p[3], p[4]) else frame:SetPoint(point, UIParent, point, x, y) end
end

-- Windows in order of use, the last one on top. Each gets its own range of frame levels, so the
-- text and buttons of two overlapping windows never mix.
local stack = {}
local function restack()
    for i, f in ipairs(stack) do f:SetFrameLevel(i * 20) end
end

local function focus(window)
    if stack[#stack] == window then return end
    for i, f in ipairs(stack) do
        if f == window then table.remove(stack, i) break end
    end
    stack[#stack + 1] = window
    restack()
end

-- Clicks on a button do not reach its window, so look for the topmost window under the mouse.
local watcher = CreateFrame("Frame")
pcall(watcher.RegisterEvent, watcher, "GLOBAL_MOUSE_DOWN")
watcher:SetScript("OnEvent", function()
    for i = #stack, 1, -1 do
        if stack[i]:IsShown() and stack[i]:IsMouseOver() then focus(stack[i]) return end
    end
end)

function ns.Window(name, title, width, height)
    local f = CreateFrame("Frame", name, UIParent)
    f:SetSize(width, height)
    f:SetFrameStrata("HIGH")
    f:EnableMouse(true)
    f.bg = ns.Fill(f, "BACKGROUND", 0.06, 0.07, 0.09, 1)
    f:SetScript("OnShow", focus)
    f:SetScript("OnMouseDown", focus)
    f.bg:SetAllPoints()
    local bar = CreateFrame("Frame", nil, f)
    bar:SetPoint("TOPLEFT")
    bar:SetPoint("TOPRIGHT")
    bar:SetHeight(26)
    local fill = ns.Fill(bar, "BACKGROUND", 0.11, 0.13, 0.17, 1)
    fill:SetAllPoints()
    local accent = ns.Fill(bar, "ARTWORK", 0.31, 0.76, 0.97, 1)
    accent:SetPoint("BOTTOMLEFT")
    accent:SetPoint("BOTTOMRIGHT")
    accent:SetHeight(1)
    f.title = ns.Text(bar, 13)
    f.title:SetPoint("LEFT", 10, 0)
    f.title:SetText(title)
    local close = ns.TextButton(bar, "X", 20, function() f:Hide() end)
    close:SetPoint("RIGHT", -3, 0)
    ns.MakeMovable(f, bar, name)
    bar:SetScript("OnMouseDown", function() focus(f) end)
    f:Hide()
    if UISpecialFrames then UISpecialFrames[#UISpecialFrames + 1] = name end
    return f
end

---------------------------------------------------------------- what to show

-- Made-up players so the look can be set up while solo.
local TEST = {
    { "Pfent", "PRIEST", { PS = 0, FW = 74 } }, { "Baubau", "WARLOCK", { SS = 0 } },
    { "Leafy", "DRUID", { INN = 0, REB = 812 } }, { "Mossback", "DRUID", { INN = 141, REB = 0 } },
    { "Totemia", "SHAMAN", { HERO = 0, BL = 0, MT = 205 } }, { "Panko", "PALADIN", { BOP = 0, DI = 0, LOH = 1900 }, "dead" },
    { "Bulwark", "WARRIOR", { SW = 640, LS = 0 } }, { "Quickshot", "HUNTER", { MD = 33 }, "offline" },
}

local function testEntries(sp, out)
    for _, t in ipairs(TEST) do
        local left = t[3][sp.key]
        if left and t[2] == sp.class then
            out[#out + 1] = { sp = sp, left = left, duration = sp.cd, has = true, src = "test",
                m = { name = t[1], class = t[2], guid = "test", online = t[4] ~= "offline", dead = t[4] == "dead" } }
        end
    end
end

local function rank(e)
    if not e.m.online then return 4 elseif e.m.dead and not e.sp.whenDead then return 3 elseif e.left > 0 then return 2 end
    return 1
end

local function sortEntries(a, b)
    if ns.set.readyFirst then
        local ra, rb = rank(a), rank(b)
        if ra ~= rb then return ra < rb end
        if a.left ~= b.left then return a.left < b.left end
    end
    return a.m.name < b.m.name
end

-- Returns a list of groups: { sp = spell, ready = n, entries = {...} }
function ns.CollectCooldowns()
    local groups, s = {}, ns.set
    for _, key in ipairs(ns.db.order) do
        local sp = ns.byKey[key]
        if ns.db.enabled[key] then
            local all, shown, ready = {}, {}, 0
            if ns.testMode then
                testEntries(sp, all)
            else
                for _, m in ipairs(ns.roster) do
                    local has, src = ns.Has(m, sp)
                    if has or (has == nil and s.showUnknown) then
                        local left, duration, target = ns.Remaining(m.guid, key)
                        all[#all + 1] = { sp = sp, m = m, left = left, duration = duration, target = target, has = has, src = src }
                    end
                end
            end
            for _, e in ipairs(all) do
                local usable = e.has and rank(e) == 1
                if usable then ready = ready + 1 end
                if not (s.hideReady and usable) and not (s.hideOffline and not e.m.online) then shown[#shown + 1] = e end
            end
            if #shown > 0 then
                table.sort(shown, sortEntries)
                groups[#groups + 1] = { sp = sp, ready = ready, total = #all, entries = shown }
            end
        end
    end
    return groups
end

function ns.StatusText(e)
    local time = e.left > 0 and ns.FormatTime(e.left)
    if not e.m.online then return "Offline", 0.55, 0.55, 0.55 end
    if e.m.dead and e.sp.whenDead and not time and e.has then return "Dead, ready", 1, 0.6, 0.1 end
    if e.m.dead then return time and ("Dead " .. time) or "Dead", 0.95, 0.3, 0.3 end
    if time then return time, 1, 0.82, 0.2 end
    if e.has == nil then return "?", 0.7, 0.7, 0.7 end
    return ns.set.readyText, 0.1, 1, 0.1
end

---------------------------------------------------------------- rows

local rows, headers = {}, {}
local tracker

local function groupChannel()
    return IsInRaid() and "RAID" or IsInGroup() and "PARTY" or nil
end

local SOURCES = {
    inspect = "talents inspected", addon = "reported by their addon", cast = "seen casting it",
    level = "class and level", self = "your spellbook", test = "test data",
}

local function rowTooltip(row)
    local e = row.entry
    if not e then return end
    GameTooltip:SetOwner(row, "ANCHOR_RIGHT")
    GameTooltip:AddLine(e.sp.label)
    GameTooltip:AddLine(e.m.name .. " - " .. ns.StatusText(e), 1, 1, 1)
    if e.left > 0 and e.target then GameTooltip:AddLine("Last used on " .. e.target, 0.8, 0.8, 0.8) end
    GameTooltip:AddLine("Confirmed by: " .. (SOURCES[e.src] or "not confirmed yet"), 0.6, 0.6, 0.6)
    GameTooltip:AddLine("Shift-click: tell the group", 0.4, 0.75, 0.95)
    GameTooltip:AddLine("Shift-right-click: whisper a request", 0.4, 0.75, 0.95)
    GameTooltip:AddLine("Ctrl-right-click: mark as ready", 0.4, 0.75, 0.95)
    GameTooltip:Show()
end

local function rowClick(row, button)
    local e = row.entry
    if not e or e.src == "test" then return end
    if button == "LeftButton" and IsShiftKeyDown() then
        local text = string.format("%s - %s: %s", e.sp.label, e.m.name, (ns.StatusText(e)))
        if groupChannel() then SendChatMessage(text, groupChannel()) else ns.Say(text) end
    elseif button == "RightButton" and IsShiftKeyDown() then
        SendChatMessage("Please use " .. e.sp.label .. " now.", "WHISPER", nil, e.m.name)
    elseif button == "RightButton" and IsControlKeyDown() then
        ns.ClearCD(e.m.guid, e.sp.key)
        ns.RefreshTracker()
    end
end

local function newRow()
    local row = CreateFrame("Button", nil, tracker)
    row:RegisterForClicks("LeftButtonUp", "RightButtonUp")
    row:RegisterForDrag("LeftButton")
    row:SetScript("OnDragStart", function() if not ns.set.locked then tracker:StartMoving() end end)
    row:SetScript("OnDragStop", function() tracker.header:GetScript("OnDragStop")() end)
    row.bg = ns.Fill(row, "BACKGROUND", 0, 0, 0, 0.45)
    row.icon = row:CreateTexture(nil, "ARTWORK")
    row.icon:SetPoint("LEFT")
    row.icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    row.bar = CreateFrame("StatusBar", nil, row)
    row.bar:SetPoint("TOPLEFT", row.icon, "TOPRIGHT", 1, 0)
    row.bar:SetPoint("BOTTOMRIGHT")
    row.bg:SetAllPoints(row.bar)
    row.status = ns.Text(row.bar, 12, "RIGHT")
    row.status:SetPoint("RIGHT", -4, 0)
    row.name = ns.Text(row.bar, 12)
    row.name:SetPoint("LEFT", 3, 0)
    row.name:SetPoint("RIGHT", row.status, "LEFT", -4, 0)
    row:SetScript("OnEnter", rowTooltip)
    row:SetScript("OnLeave", function() GameTooltip:Hide() end)
    row:SetScript("OnClick", rowClick)
    return row
end

local function styleText(fs, size)
    fs:SetFont(lookup(ns.FONTS, "font", ns.set.font), size, ns.set.outline and "OUTLINE" or "")
end

local function drawRow(row, e, width)
    local s = ns.set
    row.entry = e
    row:SetSize(width, s.rowHeight)
    row:EnableMouse(not s.clickThrough)
    row.icon:SetSize(s.rowHeight, s.rowHeight)
    row.icon:SetTexture(e.sp.icon)
    row.icon:SetDesaturated(e.m.dead or not e.m.online or e.left > 0)
    row.bg:SetVertexColor(0, 0, 0, s.rowAlpha)

    local color = RAID_CLASS_COLORS[e.m.class] or { r = 1, g = 1, b = 1 }
    row.bar:SetStatusBarTexture(lookup(ns.TEXTURES, "statusbar", s.texture))
    row.bar:SetStatusBarColor(color.r, color.g, color.b, s.barAlpha)
    row.bar:SetMinMaxValues(0, math.max(1, e.duration or 1))
    row.bar:SetValue(s.showBars and e.left or 0)

    styleText(row.name, s.fontSize)
    styleText(row.status, s.fontSize)
    local target = s.showTargets and e.sp.showTarget and e.left > 0 and e.target
    if target == e.m.name then target = "self" end
    row.name:SetText(target and (e.m.name .. " |cffb0b8c0> " .. target .. "|r") or e.m.name)
    if s.classNames then row.name:SetTextColor(color.r, color.g, color.b) else row.name:SetTextColor(1, 1, 1) end
    local text, r, g, b = ns.StatusText(e)
    row.status:SetText(text)
    row.status:SetTextColor(r, g, b)
    row:SetAlpha(e.m.online and 1 or 0.6)
    row:Show()
end

local function drawHeader(fs, group, width)
    styleText(fs, math.max(8, ns.set.fontSize - 1))
    fs:SetWidth(width)
    fs:SetText(string.format("%s  |cff%s%d/%d|r", group.sp.label, group.ready > 0 and "19ff19" or "f24d4d", group.ready, group.total))
    fs:SetTextColor(0.75, 0.8, 0.86)
    fs:Show()
end

---------------------------------------------------------------- layout

local function visible()
    local s = ns.set
    if ns.testMode then return true end
    if not s.shown then return false end
    if s.visibility == "group" then return groupChannel() ~= nil end
    if s.visibility == "raid" then return IsInRaid() and true or false end
    return true
end

function ns.RefreshTracker()
    if not tracker then return end
    if not visible() then tracker:Hide() return end
    tracker:Show()

    local s, groups = ns.set, ns.CollectCooldowns()
    tracker:SetScale(s.scale)
    tracker.bg:SetVertexColor(0.04, 0.05, 0.07, s.bgAlpha)
    tracker.header:SetShown(s.showTitle)
    local done, total = ns.TalentProgress()
    tracker.info:SetText(ns.testMode and "TEST" or done < total and string.format("Talents |cffffffff%d/%d|r", done, total) or "")

    local top = s.showTitle and HEADER or 0
    local col, y, count, tallest = 0, 0, 0, 0
    local nRow, nHead = 0, 0
    local function place(widget, height)
        widget:ClearAllPoints()
        local x = 2 + col * (s.width + 6)
        if s.growUp then
            widget:SetPoint("BOTTOMLEFT", tracker, "BOTTOMLEFT", x, top + 2 + y)
        else
            widget:SetPoint("TOPLEFT", tracker, "TOPLEFT", x, -(top + 2 + y))
        end
        y = y + height
        tallest = math.max(tallest, y)
    end
    for gi, group in ipairs(groups) do
        if gi > 1 and count > 0 then y = y + s.groupGap end
        for ei, e in ipairs(group.entries) do
            if count >= s.maxRows then col, y, count = col + 1, 0, 0 end
            if s.groupHeaders and (ei == 1 or count == 0) then
                nHead = nHead + 1
                headers[nHead] = headers[nHead] or ns.Text(tracker, 11)
                drawHeader(headers[nHead], group, s.width)
                place(headers[nHead], s.fontSize + 4)
            end
            nRow = nRow + 1
            rows[nRow] = rows[nRow] or newRow()
            drawRow(rows[nRow], e, s.width)
            place(rows[nRow], s.rowHeight + s.spacing)
            count = count + 1
        end
    end
    for i = nRow + 1, #rows do rows[i].entry = nil rows[i]:Hide() end
    for i = nHead + 1, #headers do headers[i]:Hide() end

    tracker:SetSize(4 + (col + 1) * s.width + col * 6, math.max(HEADER, top + 4 + tallest))
    tracker.header:ClearAllPoints()
    local edge = s.growUp and "BOTTOM" or "TOP"
    tracker.header:SetPoint(edge .. "LEFT")
    tracker.header:SetPoint(edge .. "RIGHT")
    -- The header side stays in place. Before login the screen size is not final yet.
    local pos = ns.db.pos.tracker
    if IsLoggedIn() and (not pos or pos[1] ~= edge .. "LEFT") then ns.PinCorner(tracker, "tracker", s.growUp) end
end

function ns.CreateTracker()
    tracker = CreateFrame("Frame", "CrusaderRaidToolsTracker", UIParent)
    tracker.bg = ns.Fill(tracker, "BACKGROUND", 0.04, 0.05, 0.07, 0.35)
    tracker.bg:SetAllPoints()
    local h = CreateFrame("Frame", nil, tracker)
    h:SetHeight(HEADER)
    tracker.header = h
    local fill = ns.Fill(h, "BACKGROUND", 0.06, 0.07, 0.09, 1)
    fill:SetAllPoints()
    -- Buttons keep their size; the text only gets the room that is left, so nothing overlaps.
    local gear = ns.TextButton(h, "Options", 54, function() ns.ToggleOptions() end)
    gear:SetPoint("RIGHT", -2, 0)
    gear:SetHeight(18)
    local ready = ns.TextButton(h, "Check", 46, function() ns.ShowReadiness() end)
    ready:SetPoint("RIGHT", gear, "LEFT", -3, 0)
    ready:SetHeight(18)
    tracker.info = ns.Text(h, 11)
    tracker.info:SetPoint("LEFT", 6, 0)
    tracker.info:SetPoint("RIGHT", ready, "LEFT", -4, 0)
    tracker.info:SetTextColor(0.7, 0.76, 0.82)
    ns.MakeMovable(tracker, h, "tracker", function() return ns.set.locked end, function() return ns.set.growUp end)
    ns.RestorePosition(tracker, "tracker", "CENTER", 320, 0)
end

---------------------------------------------------------------- minimap button

function ns.CreateMinimapButton()
    local b = CreateFrame("Button", "CrusaderRaidToolsMinimapButton", Minimap)
    ns.minimapButton = b
    b:SetSize(31, 31)
    b:SetFrameStrata("MEDIUM")
    b:SetFrameLevel(8)
    local icon = b:CreateTexture(nil, "BACKGROUND")
    icon:SetSize(20, 20)
    icon:SetPoint("CENTER", 0, 1)
    icon:SetTexture(ns.byKey.INN.icon)
    icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
    local border = b:CreateTexture(nil, "OVERLAY")
    border:SetSize(53, 53)
    border:SetPoint("TOPLEFT")
    border:SetTexture("Interface\\Minimap\\MiniMap-TrackingBorder")

    local function place()
        local a = math.rad(ns.set.minimapAngle)
        b:ClearAllPoints()
        b:SetPoint("CENTER", Minimap, "CENTER", 80 * math.cos(a), 80 * math.sin(a))
    end
    b:RegisterForClicks("LeftButtonUp", "RightButtonUp")
    b:RegisterForDrag("LeftButton")
    b:SetScript("OnDragStart", function()
        b:SetScript("OnUpdate", function()
            local mx, my = Minimap:GetCenter()
            local x, y = GetCursorPosition()
            local scale = Minimap:GetEffectiveScale()
            ns.set.minimapAngle = math.deg(math.atan2(y / scale - my, x / scale - mx))
            place()
        end)
    end)
    b:SetScript("OnDragStop", function() b:SetScript("OnUpdate", nil) end)
    b:SetScript("OnClick", function(_, button)
        if button == "RightButton" then
            ns.ToggleOptions()
        else
            ns.set.shown = not ns.set.shown
            ns.RefreshTracker()
        end
    end)
    b:SetScript("OnEnter", function()
        GameTooltip:SetOwner(b, "ANCHOR_LEFT")
        GameTooltip:AddLine("CrusaderRaidTools")
        GameTooltip:AddLine("Click: show or hide the tracker", 1, 1, 1)
        GameTooltip:AddLine("Right-click: options", 1, 1, 1)
        GameTooltip:Show()
    end)
    b:SetScript("OnLeave", function() GameTooltip:Hide() end)
    place()
    b:SetShown(ns.set.minimap)
end
