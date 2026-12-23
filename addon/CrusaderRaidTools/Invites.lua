-- Raid invites by keyword or guild rank, and automatic assist by guild rank.
local _, ns = ...

local INVITE_LEVEL, GIVE_UP, CONFIRM = 70, 120, 10

local guild = {}        -- [short name] = { rank, level, online }
local queue = {}        -- { name, t }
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
    if not IsInGuild() then return end
    for i = 1, (GetNumGuildMembers()) or 0 do
        local name, _, rank, level, _, _, _, _, online = GetGuildRosterInfo(i)
        name = ns.ShortName(name)
        if name then guild[name] = { rank = rank, level = level, online = online } end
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

local function enqueue(name)
    if inGroup(name) then return end
    for _, q in ipairs(queue) do if q.name == name then return end end
    queue[#queue + 1] = { name = name, t = GetTime() }
end

-- One invite per second. A party holds five, so invites wait until it became a raid.
local function pump()
    while queue[1] and (GetTime() - queue[1].t > GIVE_UP or inGroup(queue[1].name)) do table.remove(queue, 1) end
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
    invited[q.name] = GetTime()
    invite(q.name)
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

ns.On("CHAT_MSG_WHISPER", onKeyword)
ns.On("CHAT_MSG_GUILD", onKeyword)
ns.On("GUILD_ROSTER_UPDATE", readRoster)
ns.On("PLAYER_ENTERING_WORLD", requestRoster)
ns.Every(function()
    if ns.set.autoInvite or ns.set.autoAssist then requestRoster() end
    pump()
    promote()
end)
