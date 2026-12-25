-- Raid invites by keyword, guild rank or name list, and automatic assist by guild rank.
local _, ns = ...

local INVITE_LEVEL, GIVE_UP, LIST_WAIT, CONFIRM = 70, 120, 600, 10

local guild = {}        -- [short name] = { name, rank, level, online }
local guildLower = {}   -- the same by lower-case name
local queue = {}        -- { name, t, wait }
local answers = {}      -- [name] = why an invite did not work
local invited = {}      -- [name] = time of the last invite
local promoted = {}     -- once per raid, so taking assist away by hand stays that way
local askedRoster = -100

local function invite(name)
    local fn = C_PartyInfo and C_PartyInfo.InviteUnit or InviteUnit
    if fn then fn(name) end
end

local function toRaid()
    local fn = C_PartyInfo and C_PartyInfo.ConvertToRaid or ConvertToRaid
    if fn then fn() end
end

local function requestRoster()
    if not IsInGuild() or GetTime() - askedRoster < 20 then return end
    askedRoster = GetTime()
    local fn = C_GuildInfo and C_GuildInfo.GuildRoster or GuildRoster
    if fn then fn() end
end

local function readRoster()
    wipe(guild)
    wipe(guildLower)
    if not IsInGuild() then return end
    for i = 1, (GetNumGuildMembers()) or 0 do
        local name, _, rank, level, _, _, _, _, online = GetGuildRosterInfo(i)
        name = ns.ShortName(name)
        if name then
            guild[name] = { name = name, rank = rank, level = level, online = online }
            guildLower[name:lower()] = guild[name]
        end
    end
end

-- { { rank index, "Name and above" }, ... } for the options.
function ns.GuildRanks()
    local out = {}
    for i = 1, IsInGuild() and GuildControlGetNumRanks() or 0 do
        out[i] = { i - 1, i == 1 and GuildControlGetRankName(i) or (GuildControlGetRankName(i) .. " and up") }
    end
    return #out > 0 and out or { { ns.set.assistRank, "no guild" } }
end

local function grouped() return IsInRaid() or IsInGroup() end

local function canInvite()
    if not grouped() then return true end
    return UnitIsGroupLeader("player") or (IsInRaid() and UnitIsGroupAssistant("player")) or false
end

local function inGroup(name)
    for _, m in ipairs(ns.roster) do if m.name == name then return true end end
    return false
end

local function enqueue(name, wait)
    if inGroup(name) then return end
    for _, q in ipairs(queue) do if q.name == name then return end end
    queue[#queue + 1] = { name = name, t = GetTime(), wait = wait or GIVE_UP }
end

-- One invite per second. A party holds five, so invites wait until it became a raid.
local function pump()
    while queue[1] and (GetTime() - queue[1].t > queue[1].wait or inGroup(queue[1].name)) do table.remove(queue, 1) end
    if not queue[1] or not canInvite() then return end
    local size = grouped() and GetNumGroupMembers() or 1
    if IsInRaid() then
        if size >= 40 then wipe(queue) ns.Say("The raid is full.") return end
    else
        local open = 0
        for name, t in pairs(invited) do
            if GetTime() - t < 60 and not inGroup(name) then open = open + 1 end
        end
        if size + open + #queue > 5 and grouped() then toRaid() return end
        if size + open >= 5 then return end
    end
    local q = table.remove(queue, 1)
    invited[q.name], answers[q.name] = GetTime(), nil
    invite(q.name)
end

-- "%s is already in a group." and similar, in the language of the client.
local REPLIES = {}
for global, text in pairs({ ERR_BAD_PLAYER_NAME_S = "not found", ERR_ALREADY_IN_GROUP_S = "in another group", ERR_DECLINE_GROUP_S = "declined" }) do
    if _G[global] then
        local pattern = _G[global]:gsub("[%^%$%(%)%.%[%]%*%+%-%?]", "%%%0"):gsub("%%s", "(.+)")
        REPLIES["^" .. pattern .. "$"] = text
    end
end

local function onSystem(text)
    for pattern, answer in pairs(REPLIES) do
        local name = ns.ShortName(text:match(pattern))
        if name and invited[name] then invited[name], answers[name] = nil, answer return end
    end
end

---------------------------------------------------------------- used by the signup import

ns.CanInvite, ns.InGroup, ns.RequestRoster, ns.ReadRoster = canInvite, inGroup, requestRoster, readRoster

function ns.GuildMember(name) return guildLower[name:lower()] end

function ns.InviteState(name)
    for _, q in ipairs(queue) do if q.name == name then return "waiting" end end
    return answers[name] or invited[name] and GetTime() - invited[name] < 60 and "invited" or nil
end

function ns.QueueInvites(names)
    for _, name in ipairs(names) do
        answers[name] = nil
        enqueue(name, LIST_WAIT)
    end
end

---------------------------------------------------------------- keyword

local function onKeyword(text, author)
    if not ns.set.autoInvite then return end
    text = text:lower():match("^%s*(.-)%s*$")
    local match = false
    for word in ns.set.inviteWords:gmatch("%S+") do match = match or word == text end
    local name = match and ns.ShortName(author)
    if not name or name == ns.ShortName(UnitName("player")) or not canInvite() then return end
    if ns.set.inviteGuildOnly and not guild[name] then return end
    enqueue(name)
end

function ns.SetInviteWords(words)
    if words == "" then
        ns.Say("Invite words: " .. ns.set.inviteWords .. ". Change with /crt words inv invite")
        return
    end
    ns.set.inviteWords = words:lower()
    ns.RefreshOptions()
    ns.Say("Invite words are now: " .. ns.set.inviteWords)
end

---------------------------------------------------------------- whole guild

local confirmUntil = 0
function ns.InviteGuild()
    if not IsInGuild() then ns.Say("You are not in a guild.") return end
    if not canInvite() then ns.Say("You need to be leader or assistant to invite.") return end
    readRoster()
    local names = {}
    for name, g in pairs(guild) do
        if g.online and g.level >= INVITE_LEVEL and g.rank <= ns.set.inviteRank and name ~= ns.ShortName(UnitName("player")) and not inGroup(name) then
            names[#names + 1] = name
        end
    end
    if #names == 0 then ns.Say("Nobody online to invite with that rank.") return end
    if GetTime() > confirmUntil then
        confirmUntil = GetTime() + CONFIRM
        ns.Say(string.format("This invites %d guild members. Do it again within %d seconds to confirm.", #names, CONFIRM))
        return
    end
    confirmUntil = 0
    table.sort(names)
    for _, name in ipairs(names) do enqueue(name) end
    ns.Say("Inviting " .. #names .. " guild members.")
end

---------------------------------------------------------------- assist

local function promote()
    if not IsInRaid() then wipe(promoted) return end
    if not ns.set.autoAssist or not UnitIsGroupLeader("player") then return end
    for i = 1, GetNumGroupMembers() do
        local name, rank = GetRaidRosterInfo(i)
        local short = ns.ShortName(name)
        local g = short and guild[short]
        if g and rank == 0 and g.rank <= ns.set.assistRank and not promoted[short] then
            promoted[short] = true
            PromoteToAssistant("raid" .. i)
        end
    end
end

for event, key in pairs({ CHAT_MSG_WHISPER = "inviteWhisper", CHAT_MSG_GUILD = "inviteGuild", CHAT_MSG_OFFICER = "inviteOfficer",
    CHAT_MSG_SAY = "inviteSay", CHAT_MSG_YELL = "inviteSay" }) do
    ns.On(event, function(text, author)
        if ns.set[key] then onKeyword(text, author) end
    end)
end
-- Zone channels are called "Trade - Shattrath City"; "trade" is enough to pick them.
ns.On("CHAT_MSG_CHANNEL", function(text, author, _, channel, _, _, _, _, base)
    if ns.set.inviteChannels == "" then return end
    base = (base and base ~= "" and base or channel or ""):gsub("^%d+%.%s*", ""):lower()
    for wanted in ns.set.inviteChannels:lower():gmatch("[^,]+") do
        wanted = wanted:match("^%s*(.-)%s*$")
        if wanted == base or wanted == base:match("^(.-) %- ") then onKeyword(text, author) return end
    end
end)
ns.On("CHAT_MSG_SYSTEM", onSystem)
ns.On("GUILD_ROSTER_UPDATE", readRoster)
ns.On("PLAYER_ENTERING_WORLD", requestRoster)
ns.Every(function()
    if ns.set.autoInvite or ns.set.autoAssist then requestRoster() end
    pump()
    promote()
end)
