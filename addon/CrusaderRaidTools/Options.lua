-- Options window. Every change is applied to the tracker straight away.
local _, ns = ...

local win, pages, tabs = nil, {}, {}
local refreshers = {}

local function changed()
    ns.RefreshTracker()
    if ns.minimapButton then ns.minimapButton:SetShown(ns.set.minimap) end
end

local function onRefresh(fn)
    refreshers[#refreshers + 1] = fn
    fn()
end

local function checkbox(parent, x, y, label, get, set)
    local b = CreateFrame("Button", nil, parent)
    b:SetSize(210, 20)
    b:SetPoint("TOPLEFT", x, y)
    local box = ns.Fill(b, "ARTWORK", 0.16, 0.18, 0.22, 1)
    box:SetSize(14, 14)
    box:SetPoint("LEFT")
    local tick = ns.Fill(b, "OVERLAY", 0.31, 0.76, 0.97, 1)
    tick:SetSize(8, 8)
    tick:SetPoint("CENTER", box)
    local text = ns.Text(b, 12)
    text:SetPoint("LEFT", box, "RIGHT", 7, 0)
    text:SetText(label)
    b:SetScript("OnClick", function()
        set(not get())
        tick:SetShown(get())
        changed()
    end)
    onRefresh(function() tick:SetShown(get() and true or false) end)
    return b
end

local function toggle(parent, x, y, label, key)
    return checkbox(parent, x, y, label, function() return ns.set[key] end, function(v) ns.set[key] = v end)
end

local function slider(parent, x, y, label, key, low, high, step, percent)
    local text = ns.Text(parent, 11)
    text:SetPoint("TOPLEFT", x, y)
    local s = CreateFrame("Slider", nil, parent)
    s:SetOrientation("HORIZONTAL")
    s:SetSize(200, 14)
    s:SetPoint("TOPLEFT", x, y - 15)
    s:EnableMouse(true)
    local track = ns.Fill(s, "BACKGROUND", 0.16, 0.18, 0.22, 1)
    track:SetPoint("LEFT")
    track:SetPoint("RIGHT")
    track:SetHeight(4)
    s:SetThumbTexture("Interface\\Buttons\\WHITE8X8")
    local thumb = s:GetThumbTexture()
    thumb:SetSize(8, 14)
    thumb:SetVertexColor(0.31, 0.76, 0.97, 1)
    s:SetMinMaxValues(low, high)
    s:SetValueStep(step)
    s:SetObeyStepOnDrag(true)
    local function show(v)
        text:SetText(label .. ": |cffffffff" .. (percent and string.format("%d%%", v * 100 + 0.5) or tostring(v)) .. "|r")
    end
    text:SetTextColor(0.7, 0.76, 0.82)
    s:SetScript("OnValueChanged", function(_, value)
        value = math.floor(value / step + 0.5) * step
        if ns.set[key] ~= value then
            ns.set[key] = value
            changed()
        end
        show(value)
    end)
    onRefresh(function() s:SetValue(ns.set[key]) show(ns.set[key]) end)
end

-- "< value >" picker. choices is a function returning { { value, label }, ... }.
local function picker(parent, x, y, label, key, choices)
    local text = ns.Text(parent, 11)
    text:SetPoint("TOPLEFT", x, y)
    text:SetTextColor(0.7, 0.76, 0.82)
    text:SetText(label)
    local value = ns.Text(parent, 12, "CENTER")
    local function step(delta)
        local list, at = choices(), 1
        for i, c in ipairs(list) do if c[1] == ns.set[key] then at = i end end
        local c = list[(at - 1 + delta) % #list + 1]
        ns.set[key] = c[1]
        value:SetText(c[2])
        if delta ~= 0 then changed() end
    end
    local left = ns.TextButton(parent, "<", 20, function() step(-1) end)
    left:SetPoint("TOPLEFT", x, y - 14)
    local right = ns.TextButton(parent, ">", 20, function() step(1) end)
    right:SetPoint("TOPLEFT", x + 180, y - 14)
    value:SetPoint("LEFT", left, "RIGHT", 4, 0)
    value:SetPoint("RIGHT", right, "LEFT", -4, 0)
    onRefresh(function() step(0) end)
end

local function mediaChoices(list, kind)
    return function()
        local out = {}
        for _, name in ipairs(ns.MediaNames(list, kind)) do out[#out + 1] = { name, name } end
        return out
    end
end

---------------------------------------------------------------- pages

local function spellsPage(p)
    local note = ns.Text(p, 11)
    note:SetPoint("TOPLEFT", 0, 0)
    note:SetTextColor(0.6, 0.66, 0.72)
    note:SetText("Choose what to track. The arrows change the order.")
    for i in ipairs(ns.SPELLS) do
        local y = -20 - (i - 1) * 22
        local icon = p:CreateTexture(nil, "ARTWORK")
        icon:SetSize(18, 18)
        icon:SetPoint("TOPLEFT", 0, y - 1)
        icon:SetTexCoord(0.07, 0.93, 0.07, 0.93)
        local function key() return ns.db.order[i] end
        local box = checkbox(p, 26, y, "", function() return ns.db.enabled[key()] end,
            function(v) ns.db.enabled[key()] = v end)
        local name = ns.Text(box, 12)
        name:SetPoint("LEFT", 21, 0)
        local function move(delta)
            local o, j = ns.db.order, i + delta
            if o[j] then
                o[i], o[j] = o[j], o[i]
                ns.RefreshOptions()
                changed()
            end
        end
        local up = ns.TextButton(p, "Up", 36, function() move(-1) end)
        up:SetPoint("TOPLEFT", 250, y)
        local down = ns.TextButton(p, "Down", 42, function() move(1) end)
        down:SetPoint("LEFT", up, "RIGHT", 4, 0)
        onRefresh(function()
            local sp = ns.byKey[key()]
            local c = RAID_CLASS_COLORS[sp.class]
            icon:SetTexture(sp.icon)
            name:SetText(sp.label)
            if c then name:SetTextColor(c.r, c.g, c.b) end
            up:SetShown(i > 1)
            down:SetShown(i < #ns.db.order)
        end)
    end
end

local function looksPage(p)
    picker(p, 0, 0, "Font", "font", mediaChoices(ns.FONTS, "font"))
    picker(p, 225, 0, "Bar texture", "texture", mediaChoices(ns.TEXTURES, "statusbar"))
    slider(p, 0, -48, "Font size", "fontSize", 8, 20, 1)
    slider(p, 225, -48, "Overall scale", "scale", 0.5, 2, 0.05, true)
    slider(p, 0, -90, "Row width", "width", 120, 400, 5)
    slider(p, 225, -90, "Row height", "rowHeight", 12, 36, 1)
    slider(p, 0, -132, "Space between rows", "spacing", 0, 10, 1)
    slider(p, 225, -132, "Space between spells", "groupGap", 0, 20, 1)
    slider(p, 0, -174, "Window background", "bgAlpha", 0, 1, 0.05, true)
    slider(p, 225, -174, "Row background", "rowAlpha", 0, 1, 0.05, true)
    slider(p, 0, -216, "Cooldown bar strength", "barAlpha", 0, 1, 0.05, true)
    slider(p, 225, -216, "Rows per column", "maxRows", 5, 40, 1)
    toggle(p, 0, -262, "Class-coloured names", "classNames")
    toggle(p, 225, -262, "Cooldown bars", "showBars")
    toggle(p, 0, -286, "Spell name above each group", "groupHeaders")
    toggle(p, 225, -286, "Title bar", "showTitle")
    toggle(p, 0, -310, "Text outline", "outline")
    toggle(p, 225, -310, "Grow upwards", "growUp")
end

local function behaviourPage(p)
    picker(p, 0, 0, "Show the tracker", "visibility", function()
        return { { "always", "Always" }, { "group", "In a group" }, { "raid", "In a raid" } }
    end)
    picker(p, 225, 0, "Announce tracked casts", "announceCasts", function()
        return { { "off", "Off" }, { "self", "Only to me" }, { "group", "To the group" } }
    end)
    toggle(p, 0, -52, "Show tracker", "shown")
    toggle(p, 225, -52, "Lock position", "locked")
    toggle(p, 0, -76, "Click through rows", "clickThrough")
    toggle(p, 225, -76, "Minimap button", "minimap")
    toggle(p, 0, -100, "Ready ones first", "readyFirst")
    toggle(p, 225, -100, "Only show used or unavailable", "hideReady")
    toggle(p, 0, -124, "Hide offline players", "hideOffline")
    toggle(p, 225, -124, "Show unconfirmed spells as ?", "showUnknown")
    toggle(p, 0, -148, "Open raid check on ready check", "readyCheck")
    toggle(p, 225, -148, "Auto-start combat log in instances", "autoCombatLog")
    toggle(p, 0, -172, "Show who a spell was used on", "showTargets")
    toggle(p, 225, -172, "Weapon oils in raid check", "trackOils")

    toggle(p, 0, -196, "List of players needing my buffs", "buffList")
    picker(p, 0, -230, "Crowd control breaks in chat", "ccBreaks", function()
        return { { "off", "Off" }, { "self", "Only to me" }, { "group", "To the group" } }
    end)
    local breaks = ns.TextButton(p, "Show breaks", 100, function() ns.ShowBreaks() end)
    breaks:SetPoint("TOPLEFT", 225, -244)

    local info = ns.Text(p, 11)
    info:SetPoint("TOPLEFT", 0, -286)
    info:SetWidth(430)
    info:SetWordWrap(true)
    info:SetTextColor(0.6, 0.66, 0.72)
    onRefresh(function()
        local done, total = ns.TalentProgress()
        info:SetText(string.format("Talents confirmed: %d of %d.\n\nTalent spells such as Pain Suppression, Mana Tide or Last Stand "
            .. "appear once a player has been inspected (close by, out of combat), uses the spell, or runs this addon too.", done, total))
    end)
end

-- Text field that saves when you press Enter or click elsewhere. set returns nothing.
local function field(parent, x, y, label, get, set)
    local text = ns.Text(parent, 11)
    text:SetPoint("TOPLEFT", x, y)
    text:SetTextColor(0.7, 0.76, 0.82)
    text:SetText(label)
    local e = ns.EditBox(parent, 200)
    e:SetPoint("TOPLEFT", x, y - 14)
    e:SetScript("OnEnterPressed", function() e:ClearFocus() end)
    e:SetScript("OnEscapePressed", function() e:SetText(get()) e:ClearFocus() end)
    e:SetScript("OnEditFocusLost", function()
        local value = e:GetText():match("^%s*(.-)%s*$")
        if value ~= get() then set(value) end
        e:SetText(get())
    end)
    onRefresh(function() e:SetText(get()) end)
end

local function groupPage(p)
    toggle(p, 0, 0, "Auto-invite on keyword", "autoInvite")
    toggle(p, 225, 0, "Only guild members", "inviteGuildOnly")
    local heading = ns.Text(p, 11)
    heading:SetPoint("TOPLEFT", 0, -30)
    heading:SetTextColor(0.7, 0.76, 0.82)
    heading:SetText("Look for keywords in")
    toggle(p, 0, -46, "Whispers", "inviteWhisper")
    toggle(p, 225, -46, "Guild chat", "inviteGuild")
    toggle(p, 0, -68, "Officer chat", "inviteOfficer")
    toggle(p, 225, -68, "Say and yell", "inviteSay")
    field(p, 0, -96, "Other channels, separated by commas", function() return ns.set.inviteChannels end,
        function(v) ns.set.inviteChannels = v end)
    field(p, 225, -96, "Keywords, separated by spaces", function() return ns.set.inviteWords end,
        function(v) if v ~= "" then ns.set.inviteWords = v:lower() end end)

    picker(p, 0, -146, "Guild invite for", "inviteRank", ns.GuildRanks)
    ns.TextButton(p, "Invite guild now", 130, function() ns.InviteGuild() end):SetPoint("TOPLEFT", 225, -160)
    toggle(p, 0, -204, "Auto-assist by guild rank", "autoAssist")
    picker(p, 225, -194, "Assist for", "assistRank", ns.GuildRanks)
    ns.TextButton(p, "Invite from Raid-Helper or a list", 200, function() ns.ShowImport() end):SetPoint("TOPLEFT", 0, -242)

    local info = ns.Text(p, 11)
    info:SetPoint("TOPLEFT", 0, -278)
    info:SetWidth(430)
    info:SetWordWrap(true)
    info:SetTextColor(0.6, 0.66, 0.72)
    info:SetText("The message has to be exactly one of the keywords. For a zone channel the first word is enough, such as trade.\n\n"
        .. "Inviting needs leader or assistant. The party becomes a raid when it gets too big. "
        .. "Assist needs you as leader and is given once per raid, so you can take it away again.")
end

---------------------------------------------------------------- window

local function selectTab(index)
    for i, page in ipairs(pages) do
        page:SetShown(i == index)
        tabs[i].text:SetTextColor(i == index and 0.31 or 0.8, i == index and 0.76 or 0.8, i == index and 0.97 or 0.8)
    end
end

local function create()
    win = ns.Window("CrusaderRaidToolsOptions", "CrusaderRaidTools options", 480, 530)
    ns.RestorePosition(win, "CrusaderRaidToolsOptions", "CENTER", 0, 0)
    for i, def in ipairs({ { "Spells", spellsPage }, { "Look", looksPage }, { "Behaviour", behaviourPage }, { "Group", groupPage } }) do
        local page = CreateFrame("Frame", nil, win)
        page:SetPoint("TOPLEFT", 20, -66)
        page:SetPoint("BOTTOMRIGHT", -20, 10)
        pages[i] = page
        tabs[i] = ns.TextButton(win, def[1], 78, function() selectTab(i) end)
        tabs[i]:SetPoint("TOPLEFT", 20 + (i - 1) * 82, -34)
        def[2](page)
    end
    local test = ns.TextButton(win, "Test mode", 80, function() SlashCmdList["CRUSADERRAIDTOOLS"]("test") end)
    test:SetPoint("TOPRIGHT", -20, -34)
    selectTab(1)
end

function ns.RefreshOptions()
    for _, fn in ipairs(refreshers) do fn() end
end

function ns.ToggleOptions()
    if not win then create() win:Show() return end
    if win:IsShown() then win:Hide() return end
    ns.RefreshOptions()
    win:Show()
end
