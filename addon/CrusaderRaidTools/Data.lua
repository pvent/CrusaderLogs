-- Spell, consumable and default-setting tables.
local _, ns = ...

-- talent = true : only shown once talents (or a cast) confirm the player has it.
-- mod           : talent that shortens the cooldown, with seconds removed per rank.
-- create        : spells that prove a Warlock can make the item.
-- cd            : fallback; the client's own base cooldown is preferred when it reports one.
ns.SPELLS = {
    { key = "INN", name = "Innervate", ids = { 29166 }, class = "DRUID", level = 40, cd = 360, on = true, showTarget = true },
    { key = "REB", name = "Rebirth", ids = { 26994, 20748, 20747, 20742, 20739, 20484 }, class = "DRUID", level = 20, cd = 1200, on = true, showTarget = true },
    { key = "SS", name = "Soulstone", ids = { 27239, 20765, 20764, 20763, 20762, 20707 }, class = "WARLOCK", level = 18, cd = 1800, on = true,
      showTarget = true, item = true, create = { 27238, 20757, 20756, 20755, 20752, 693 } },
    { key = "BL", name = "Bloodlust", ids = { 2825 }, class = "SHAMAN", level = 70, cd = 600, on = true, faction = "Horde" },
    { key = "HERO", name = "Heroism", ids = { 32182 }, class = "SHAMAN", level = 70, cd = 600, on = true, faction = "Alliance" },
    { key = "ANKH", name = "Reincarnation", ids = { 20608, 21169 }, class = "SHAMAN", level = 30, cd = 3600, on = true, whenDead = true,
      mod = { name = "Improved Reincarnation", 600, 1200 } },
    { key = "MT", name = "Mana Tide Totem", ids = { 16190 }, class = "SHAMAN", level = 40, cd = 300, on = true, talent = true },
    { key = "PS", name = "Pain Suppression", ids = { 33206 }, class = "PRIEST", level = 50, cd = 120, on = true, showTarget = true, talent = true },
    { key = "PI", name = "Power Infusion", ids = { 10060 }, class = "PRIEST", level = 40, cd = 180, on = true, showTarget = true, talent = true },
    { key = "FW", name = "Fear Ward", ids = { 6346 }, class = "PRIEST", level = 20, cd = 180, on = true, showTarget = true },
    { key = "SW", name = "Shield Wall", ids = { 871 }, class = "WARRIOR", level = 28, cd = 1800, on = true,
      mod = { name = "Improved Disciplines", 240, 420, 600 } },
    { key = "LS", name = "Last Stand", ids = { 12975 }, class = "WARRIOR", level = 20, cd = 480, on = true, talent = true },
    { key = "BOP", name = "Blessing of Protection", ids = { 10278, 5599, 1022 }, class = "PALADIN", level = 10, cd = 300, on = true, showTarget = true,
      mod = { name = "Guardian's Favor", id = 20174, 60, 120 } },
    { key = "LOH", name = "Lay on Hands", ids = { 27154, 10310, 2800, 633 }, class = "PALADIN", level = 10, cd = 3600, on = true, showTarget = true,
      mod = { name = "Improved Lay on Hands", id = 20234, 600, 1200 } },
    { key = "DI", name = "Divine Intervention", ids = { 19752 }, class = "PALADIN", level = 30, cd = 3600, on = true, showTarget = true },
    { key = "MD", name = "Misdirection", ids = { 34477 }, class = "HUNTER", level = 70, cd = 120, on = true, showTarget = true },
    { key = "TRQ", name = "Tranquility", ids = { 26983, 9863, 9862, 8918, 740 }, class = "DRUID", level = 30, cd = 600, on = false },
    { key = "CR", name = "Challenging Roar", ids = { 5209 }, class = "DRUID", level = 28, cd = 600, on = false },
    { key = "CS", name = "Challenging Shout", ids = { 1161 }, class = "WARRIOR", level = 26, cd = 600, on = false },
}

-- Not a cooldown: decides whether Divine Spirit can be expected in the readiness check.
ns.SPIRIT_PROBE = { key = "DS", name = "Divine Spirit", ids = { 14752 }, class = "PRIEST", talent = true }

ns.FLASKS = { 17626, 17627, 17628, 17629, 28518, 28519, 28520, 28521, 28540, 42735,
    40567, 40568, 40572, 40573, 40575, 40576, 41608, 41609, 41610, 41611, 46837, 46839 }
ns.BATTLE = { 11390, 11406, 11474, 17538, 17539, 26276, 28490, 28491, 28493, 28497, 28501, 28503,
    33720, 33721, 33726, 38954, 45373 }
ns.GUARDIAN = { 3593, 11348, 11371, 11396, 24363, 28502, 28509, 28514, 39625, 39626, 39627, 39628 }
ns.FOOD = { 19705 }

-- One slot per blessing: single and greater version share it.
ns.BLESSINGS = { { 20217, 25898 }, { 19740, 25782 }, { 19742, 25894 }, { 1038, 25895 }, { 19977, 25890 }, { 20911, 25899 } }

-- Blessing slots to offer per class, best first (1 Kings, 2 Might, 3 Wisdom, 4 Salvation, 5 Light, 6 Sanctuary).
ns.BLESSING_ORDER = {
    WARRIOR = { 1, 2, 5, 6 }, ROGUE = { 4, 2, 1, 5 }, HUNTER = { 4, 2, 1, 3, 5 },
    DEFAULT = { 4, 1, 3, 5 }, PALADIN = { 1, 3, 2, 5 }, DRUID = { 1, 3, 2, 5 },
}

-- Control that ends on damage: Polymorph (and variants), Shackle, Freezing Trap, Hibernate, Sap,
-- Repentance, Wyvern Sting, Seduction, Blind.
ns.CROWD_CONTROL = { 12826, 28271, 28272, 10955, 14309, 18658, 11297, 20066, 27068, 6358, 2094 }

-- Spells cast when a weapon oil is applied; they last an hour.
ns.OIL_SECONDS = 3600
ns.OILS = { [25117] = true, [25118] = true, [25119] = true, [25120] = true, [25121] = true, [25122] = true, [25123] = true,
    [28013] = true, [28017] = true, [28898] = true }

-- provider: the buff is only expected when that class is in the group.
ns.RAID_BUFFS = {
    { key = "fort", label = "Fortitude", provider = "PRIEST", ids = { 1243, 21562 } },
    { key = "motw", label = "Mark of the Wild", provider = "DRUID", ids = { 1126, 21849 } },
    { key = "int", label = "Arcane Intellect", provider = "MAGE", ids = { 1459, 23028 }, mana = true },
    { key = "spirit", label = "Divine Spirit", provider = "PRIEST", ids = { 14752, 27681 }, mana = true, probe = true },
    { key = "bless", label = "Paladin blessing", provider = "PALADIN",
      ids = { 20217, 25898, 19740, 25782, 19742, 25894, 1038, 25895, 20911, 25899, 19977, 25890 } },
}
ns.NO_MANA = { WARRIOR = true, ROGUE = true }

ns.DEFAULTS = {
    shown = true, locked = false, clickThrough = false, visibility = "always",
    width = 210, rowHeight = 20, spacing = 1, groupGap = 5, maxRows = 20, scale = 1,
    fontSize = 12, font = "Friz Quadrata", outline = false, texture = "Flat",
    bgAlpha = 0.35, rowAlpha = 0.45, barAlpha = 0.55,
    showTitle = true, groupHeaders = false, growUp = false, classNames = true, showBars = true,
    showUnknown = false, hideReady = false, hideOffline = false, readyFirst = true,
    readyText = "Ready", announceCasts = "off", readyCheck = true, autoCombatLog = true, showTargets = true, trackOils = true, onlyMine = false, minimap = true, minimapAngle = 210,
    buffList = true, ccBreaks = "self",
    autoInvite = false, inviteWords = "inv invite",
    inviteWhisper = true, inviteGuild = true, inviteOfficer = false, inviteSay = false, inviteChannels = "",
    inviteGuildOnly = true, inviteRank = 3, autoAssist = false, assistRank = 1,
}

ns.FONTS = {
    { "Friz Quadrata", "Fonts\\FRIZQT__.TTF" },
    { "Arial Narrow", "Fonts\\ARIALN.TTF" },
    { "Morpheus", "Fonts\\MORPHEUS.TTF" },
    { "Skurri", "Fonts\\SKURRI.TTF" },
}
ns.TEXTURES = {
    { "Flat", "Interface\\Buttons\\WHITE8X8" },
    { "Blizzard", "Interface\\TargetingFrame\\UI-StatusBar" },
    { "Raid", "Interface\\RaidFrame\\Raid-Bar-Hp-Fill" },
}
