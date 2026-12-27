"""Raid night report: one HTML page with things Warcraft Logs does not show in one place.

Built from the already corrected events of clean_tbc_logs.py. No addon is needed; with companion data
it also shows health in the death recaps and how much health a boss had left on a wipe.
"""
from __future__ import annotations

import bisect
import html
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

RECAP_SECONDS = 8.0
RECAP_ROWS = 12
BREAK_WINDOW = 0.5  # a break is the last hit this shortly before the control ended

CLASS_COLORS = {
    "Druid": "#ff7d0a", "Hunter": "#abd473", "Mage": "#69ccf0", "Paladin": "#f58cba", "Priest": "#ffffff",
    "Rogue": "#fff569", "Shaman": "#2f8bff", "Warlock": "#a79bea", "Warrior": "#c79c6e",
}

CROWD_CONTROL = {
    "Polymorph", "Shackle Undead", "Freezing Trap Effect", "Hibernate", "Sap", "Repentance",
    "Wyvern Sting", "Seduction", "Blind",
}

# spell ID -> (label, cooldown in seconds)
COOLDOWNS: dict[str, tuple[str, int]] = {
    "2825": ("Bloodlust", 600), "32182": ("Heroism", 600), "29166": ("Innervate", 360), "26994": ("Rebirth", 1200),
    "27239": ("Soulstone", 1800), "21169": ("Ankh", 3600), "16190": ("Mana Tide Totem", 300), "33206": ("Pain Suppression", 120),
    "10060": ("Power Infusion", 180), "6346": ("Fear Ward", 180), "871": ("Shield Wall", 1800), "12975": ("Last Stand", 480),
    "10278": ("Blessing of Protection", 300), "27154": ("Lay on Hands", 3600), "19752": ("Divine Intervention", 3600),
    "34477": ("Misdirection", 120), "26983": ("Tranquility", 600), "1020": ("Divine Shield", 300), "45438": ("Ice Block", 300),
}
# Worth pointing out when nobody used them before a wipe.
WIPE_COOLDOWNS = {
    "Bloodlust", "Heroism", "Innervate", "Rebirth", "Mana Tide Totem", "Pain Suppression", "Shield Wall",
    "Last Stand", "Lay on Hands", "Tranquility",
}

CONSUMABLES: dict[str, str] = {
    **dict.fromkeys(("28499", "17531", "41617", "41618"), "Mana potion"),
    **dict.fromkeys(("28495", "17534", "41619", "41620"), "Healing potion"),
    **dict.fromkeys(("28517", "45051"), "Other potion"),
    **dict.fromkeys(("28507", "28508", "28515", "28494", "28506"), "Combat potion"),
    **dict.fromkeys(("27235", "27236", "27237"), "Healthstone"),
    **dict.fromkeys(("27869", "16666"), "Rune"),
    **dict.fromkeys(("35475", "35476", "35477", "35478"), "Drums"),
    **dict.fromkeys(("30486", "39965", "28726"), "Bomb or seed"),
}
# spell ID -> item. The log names the effect ("Restore Mana"), not the item.
CONSUMABLE_ITEMS: dict[str, str] = {
    "28499": "Super Mana Potion", "17531": "Major Mana Potion", "41617": "Cenarion Mana Salve", "41618": "Bottled Nethergon Energy",
    "28495": "Super Healing Potion", "17534": "Major Healing Potion", "41619": "Cenarion Healing Salve", "41620": "Bottled Nethergon Vapor",
    "28517": "Super Rejuvenation Potion", "45051": "Mad Alchemist's Potion",
    "28507": "Haste Potion", "28508": "Destruction Potion", "28515": "Ironshield Potion", "28494": "Insane Strength Potion", "28506": "Heroic Potion",
    "27235": "Master Healthstone", "27236": "Master Healthstone", "27237": "Master Healthstone",
    "27869": "Dark Rune", "16666": "Demonic Rune",
    "35475": "Drums of War", "35476": "Drums of Battle", "35477": "Drums of Speed", "35478": "Drums of Restoration",
    "30486": "Super Sapper Charge", "39965": "Frost Grenade", "28726": "Nightmare Seed",
}
CONSUMABLE_COLUMNS = ["Mana potion", "Healing potion", "Combat potion", "Other potion", "Healthstone", "Rune", "Drums", "Bomb or seed"]
SELF_FEIGN = "5384"
AIR_TOTEMS = {
    "Grounding Totem", "Windfury Totem", "Wrath of Air Totem", "Grace of Air Totem",
    "Tranquil Air Totem", "Nature Resistance Totem", "Sentry Totem",
}



SPELL_ICONS: dict[str, str] = {
    "Bloodlust": "spell_nature_bloodlust", "Heroism": "ability_shaman_heroism", "Innervate": "spell_nature_lightning",
    "Rebirth": "spell_nature_reincarnation", "Soulstone": "spell_shadow_soulgem", "Ankh": "spell_nature_reincarnation",
    "Mana Tide Totem": "spell_frost_summonwaterelemental", "Pain Suppression": "spell_holy_painsupression",
    "Power Infusion": "spell_holy_powerinfusion", "Fear Ward": "spell_holy_excorcism", "Shield Wall": "ability_warrior_shieldwall",
    "Last Stand": "spell_holy_ashestoashes", "Blessing of Protection": "spell_holy_sealofprotection",
    "Lay on Hands": "spell_holy_layonhands", "Divine Intervention": "spell_nature_timestop",
    "Misdirection": "ability_hunter_misdirection", "Tranquility": "spell_nature_tranquility",
    "Divine Shield": "spell_holy_divineintervention", "Ice Block": "spell_frost_frost",
    "Polymorph": "spell_nature_polymorph", "Shackle Undead": "spell_nature_slow",
    "Freezing Trap Effect": "spell_frost_chainsofice", "Hibernate": "spell_nature_sleep",
    "Sap": "ability_sap", "Repentance": "spell_holy_prayerofhealing", "Blind": "spell_shadow_mindsteal",
    "Grounding Totem": "spell_nature_groundingtotem",
    "Melee": "inv_sword_04", "Falling": "ability_rogue_quickrecovery",
    "Circle of Healing": "spell_holy_circleofrenewal", "Greater Heal": "spell_holy_greaterheal",
    "Flash Heal": "spell_holy_flashheal", "Renew": "spell_holy_renew", "Prayer of Mending": "spell_holy_prayerofmendingtga",
    "Prayer of Healing": "spell_holy_prayerofhealing02", "Power Word: Shield": "spell_holy_powerwordshield",
    "Holy Light": "spell_holy_holybolt", "Flash of Light": "spell_holy_flashheal",
    "Lifebloom": "inv_misc_herb_felblossom", "Rejuvenation": "spell_nature_rejuvenation",
    "Regrowth": "spell_nature_resistnature", "Swiftmend": "inv_relics_idolofrejuvenation",
    "Chain Heal": "spell_nature_healingwavegreater", "Healing Wave": "spell_nature_magicimmunity",
    "Lesser Healing Wave": "spell_nature_healingwavelesser", "Earth Shield": "spell_nature_skinofearth",
    "Vampiric Embrace": "spell_shadow_unsummonbuilding", "Improved Leader of the Pack": "spell_nature_unyeildingstamina",
    "Water Bolt": "spell_frost_frostbolt", "Spout": "spell_frost_summonwaterelemental",
    "Arcing Smash": "ability_warrior_cleave", "Shock Blast": "spell_nature_lightningoverload",
    "Static Charge": "spell_nature_chainlightning", "Toxic Spores": "spell_nature_corrosivebreath",
    "Flame Buffet": "spell_fire_fireball", "Flame Quills": "spell_fire_flare",
    "Fireball": "spell_fire_flamebolt", "Pyroblast": "spell_fire_fireball02",
    "Conflagration": "spell_fire_incinerate", "Water Tomb": "spell_frost_chillingblast",
    "Watery Grave": "spell_frost_chillingblast", "Whirlwind": "ability_whirlwind",
    "Cleave": "ability_warrior_cleave", "Tidal Wave": "spell_frost_summonwaterelemental",
    "Earthquake": "spell_nature_earthquake", "Arcane Missiles": "spell_nature_starfall",
    "Shadow Bolt": "spell_shadow_shadowbolt", "Drain Life": "spell_shadow_lifedrain02",
    "Seal of Blood": "spell_holy_sealofblood", "Judgement of Blood": "spell_holy_sealofblood",
    "Life Tap": "spell_shadow_burningspirit", "Shadow Word: Death": "spell_shadow_demonicfortitude",
}


def icon_html(name: str) -> str:
    slug = SPELL_ICONS.get(name)
    if not slug:
        return ""
    return f"""<img class="ico" src="https://wow.zamimg.com/images/wow/icons/small/{slug}.jpg" alt="" onerror="this.style.display='none'">"""


def clock(seconds: float) -> str:
    seconds = max(0, int(seconds + 0.5))
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


def number(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        return 0


# These bosses come back with full health, so "1%" in the first phase is only halfway.
TWO_HEALTH_BARS = {"Al'ar"}


def analyse(events: list[Any], encounters: list[Any], amount_index: dict[str, int], acl_index: dict[str, tuple[int, str]]) -> dict[str, Any]:
    """Collect everything the report shows. All times are seconds since the first event."""
    timed = [e for e in events if e.timestamp is not None and e.fields]
    if not timed:
        return {"fights": [], "breaks": [], "deaths": [], "consumables": {}, "used": [], "uses": [], "groundings": [], "span": 0.0}
    origin = timed[0].timestamp

    def at(moment: Any) -> float:
        return (moment - origin).total_seconds()

    fights = [
        {
            "name": e.name, "start": at(e.start_timestamp), "end": at(e.end_timestamp), "kill": e.completed,
            "clock": e.start_timestamp.strftime("%H:%M"), "bosses": set(e.required_members), "boss_hp": None, "phase": 1,
        }
        for e in encounters if e.end_timestamp is not None
    ]
    fight_starts = [f["start"] for f in fights]

    def fight_at(moment: float, grace: float = 0.0) -> Optional[int]:
        pos = bisect.bisect_right(fight_starts, moment) - 1
        return pos if pos >= 0 and moment <= fights[pos]["end"] + grace else None

    recent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    feigned: dict[str, float] = {}
    controlled: dict[str, dict[str, Any]] = {}
    deaths, breaks, uses, groundings = [], [], [], []
    open_grounding: dict[str, dict[str, Any]] = {}
    grounding_by_guid: dict[str, dict[str, Any]] = {}
    consumables: dict[str, Counter] = defaultdict(Counter)
    used: list[dict[str, Any]] = []
    boss_hp: dict[tuple[int, str], float] = {}

    for event in timed:
        kind, fields, now = event.event_type, event.fields, at(event.timestamp)
        source, target = event.source_name, event.dest_name
        is_damage = kind in amount_index and "HEAL" not in kind
        is_heal = kind in {"SPELL_HEAL", "SPELL_PERIODIC_HEAL"} and len(fields) > 30

        health = None
        if kind in acl_index and acl_index[kind][1] == "dest":
            base = acl_index[kind][0]
            if len(fields) > base + 3 and fields[base] == event.dest_guid and number(fields[base + 3]) > 0:
                health = 100.0 * number(fields[base + 2]) / number(fields[base + 3])

        # Track hostile spells hitting a Grounding Totem (ignore friendly/self-Judgement IMMUNE quirks).
        if (
            event.dest_guid.startswith("Creature-")
            and target == "Grounding Totem"
            and event.source_guid != event.dest_guid
            and not event.source_guid.startswith("Player-")
            and kind in {"SPELL_CAST_SUCCESS", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "SPELL_AURA_APPLIED", "SPELL_MISSED"}
            and len(fields) > 10
        ):
            g = grounding_by_guid.get(event.dest_guid)
            if g is None:
                candidates = [item for item in open_grounding.values() if 0 <= now - item["t"] <= 45.0]
                if candidates:
                    g = max(candidates, key=lambda item: item["t"])
                    open_grounding.pop(g["who"], None)
                    g["guid"] = event.dest_guid
                    grounding_by_guid[event.dest_guid] = g
            if g is not None:
                g["outcome"] = "consumed"
                g["active"] = now - g["t"]
                g["by"] = g["by"] or source
                g["spell"] = g["spell"] or fields[10]
                if is_damage and len(fields) > amount_index[kind]:
                    g["amount"] = number(fields[amount_index[kind]])

        if is_damage or is_heal:
            amount = number(fields[28]) if is_heal else number(fields[amount_index[kind]]) if len(fields) > amount_index[kind] else 0
            if kind == "SWING_DAMAGE":
                spell = "Melee"
            elif kind == "ENVIRONMENTAL_DAMAGE":
                spell, source = fields[amount_index[kind] - 1].capitalize(), "Environment"
            else:
                spell = fields[10]
            if event.dest_guid.startswith("Player-"):
                entry = {"t": now, "heal": is_heal, "source": source, "spell": spell, "amount": amount, "health": health}
                if is_heal:
                    entry["amount"] = max(0, amount - number(fields[30]))
                    entry["over"] = number(fields[30])
                log = recent[event.dest_guid]
                log.append(entry)
                if len(log) > 60:
                    del log[:30]
            elif is_damage:
                cc = controlled.get(event.dest_guid)
                if cc is not None:
                    cc["hits"].append((now, source or "Unknown", spell))
                    del cc["hits"][:-10]
                if health is not None:
                    fight = fight_at(now)
                    if fight is not None and target in fights[fight]["bosses"]:
                        if health > 50 and boss_hp.get((fight, target), 100.0) < 5:
                            fights[fight]["phase"] = 2
                        boss_hp[(fight, target)] = health

        elif kind in {"SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"} and len(fields) > 10:
            if fields[10] in CROWD_CONTROL and event.dest_guid.startswith("Creature-"):
                controlled[event.dest_guid] = {"spell": fields[10], "by": source, "t": now, "hits": []}

        elif kind == "SPELL_AURA_REMOVED" and len(fields) > 10:
            cc = controlled.get(event.dest_guid)
            if cc is not None and cc["spell"] == fields[10]:
                del controlled[event.dest_guid]
                if cc["hits"] and now - cc["hits"][-1][0] <= BREAK_WINDOW:
                    last = cc["hits"][-1]
                    names = list(dict.fromkeys(h[1] for h in reversed(cc["hits"]) if last[0] - h[0] <= 0.05))
                    breaks.append({
                        "t": now, "clock": event.timestamp.strftime("%H:%M:%S"), "who": names, "with": last[2], "spell": cc["spell"],
                        "mob": target, "guid": event.dest_guid, "by": cc["by"], "after": now - cc["t"], "fight": fight_at(now),
                    })

        elif kind == "SPELL_CAST_SUCCESS" and len(fields) > 10 and event.source_guid.startswith("Player-"):
            spell_id = fields[9]
            if spell_id == SELF_FEIGN:
                feigned[event.source_guid] = now
            if fields[10] in AIR_TOTEMS:
                prev = open_grounding.pop(source, None)
                if prev is not None and now - prev["t"] < 45.0:
                    prev["outcome"] = "replaced"
                    prev["active"] = now - prev["t"]
                    prev["replaced_by"] = fields[10]
                if fields[10] == "Grounding Totem":
                    g = {
                        "t": now, "clock": event.timestamp.strftime("%H:%M:%S"), "who": source,
                        "fight": fight_at(now), "outcome": "expired", "active": 45.0,
                        "by": None, "spell": None, "amount": None, "replaced_by": None, "guid": None,
                    }
                    groundings.append(g)
                    open_grounding[source] = g
            if spell_id in COOLDOWNS:
                shown = target if target not in {"", "nil", source} else None
                uses.append({"t": now, "who": source, "spell": COOLDOWNS[spell_id][0], "ready": now + COOLDOWNS[spell_id][1],
                             "target": shown, "fight": fight_at(now)})
            if spell_id in CONSUMABLES:
                fight = fight_at(now)
                consumables[source][CONSUMABLES[spell_id]] += 1
                used.append({"t": now, "clock": event.timestamp.strftime("%H:%M:%S"), "who": source, "kind": CONSUMABLES[spell_id],
                             "item": CONSUMABLE_ITEMS.get(spell_id, fields[10]), "fight": fight})
                if fight is not None:
                    consumables[source]["in boss fights"] += 1

        elif kind in {"UNIT_DIED", "UNIT_DESTROYED"}:
            if event.dest_guid.startswith("Player-"):
                if now - feigned.get(event.dest_guid, -99) > 1.5:
                    log = [x for x in recent[event.dest_guid] if now - x["t"] <= RECAP_SECONDS]
                    hits = [x for x in log if not x["heal"]]
                    deaths.append({
                        "t": now, "clock": event.timestamp.strftime("%H:%M:%S"), "who": target, "fight": fight_at(now, 5.0),
                        "killer": hits[-1] if hits else None, "log": log[-RECAP_ROWS:],
                        "taken": sum(x["amount"] for x in hits), "healed": sum(x["amount"] for x in log if x["heal"]),
                    })
                recent[event.dest_guid].clear()
            else:
                controlled.pop(event.dest_guid, None)
                # The mob simply died: whatever ended the control was the killing blow, not a break.
                breaks[:] = [b for b in breaks if b["guid"] != event.dest_guid or now - b["t"] > BREAK_WINDOW]

    for index, fight in enumerate(fights):
        left = [hp for (i, _), hp in boss_hp.items() if i == index]
        if left and not fight["kill"]:
            fight["boss_hp"] = max(left)

    # Big cooldowns that were ready but unused when an attempt ended. Only for players seen using them that night.
    owners = {(u["who"], u["spell"]) for u in uses if u["spell"] in WIPE_COOLDOWNS}
    for index, fight in enumerate(fights):
        fight["unused"] = defaultdict(list)
        if fight["kill"]:
            continue
        for who, spell in sorted(owners):
            before = [u for u in uses if u["who"] == who and u["spell"] == spell and u["t"] <= fight["end"]]
            if not before or before[-1]["ready"] <= fight["start"]:
                fight["unused"][spell].append(who)
    return {"fights": fights, "breaks": breaks, "deaths": deaths, "consumables": consumables, "used": used, "uses": uses, "groundings": groundings, "span": at(timed[-1].timestamp)}


# --------------------------------------------------------------------------- page

STYLE = """
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#111318;color:#d5dae1;font:14px/1.5 "Segoe UI",system-ui,sans-serif}
main{max-width:1080px;margin:0 auto;padding:28px 20px 80px}h1{font-size:24px;margin:0 0 4px;color:#fff}h2{font-size:18px;margin:38px 0 10px;color:#fff}
h3{font-size:15px;margin:0;color:#fff;display:inline}.muted{color:#8b95a3}
nav{position:sticky;top:0;z-index:10;background:rgba(17,19,24,.94);backdrop-filter:blur(6px);margin:14px -20px 0;padding:10px 20px;border-bottom:1px solid #232833;display:flex;gap:16px;flex-wrap:wrap}
a{color:#6cb8f0;text-decoration:none}a:hover{text-decoration:underline}
table{border-collapse:collapse;width:100%;margin:8px 0}th{text-align:left;font-weight:600;color:#8b95a3;font-size:12px;padding:6px 10px;border-bottom:1px solid #2a2f38}
td{padding:6px 10px;border-bottom:1px solid #1d2129;vertical-align:top}.n{text-align:right;font-variant-numeric:tabular-nums}.kill{color:#5fd38a}.wipe{color:#f07b7b}
.ico{width:15px;height:15px;border-radius:3px;vertical-align:-2px;margin-right:5px}
.section-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:38px 0 10px}.section-head h2{margin:0}
.toggle-btn{background:#232833;color:#d5dae1;border:1px solid #303746;border-radius:6px;padding:4px 10px;font:inherit;font-size:12px;cursor:pointer}.toggle-btn:hover{border-color:#6cb8f0;color:#fff}
details.fight{background:#171a21;border:1px solid #232833;border-radius:8px;padding:0;margin:12px 0;scroll-margin-top:54px}
details.fight>summary{cursor:pointer;list-style-position:inside;padding:13px 18px;display:flex;gap:12px;align-items:baseline;flex-wrap:wrap}
details.fight>summary::marker{color:#8b95a3}.fight-body{padding:0 18px 14px;border-top:1px solid #232833}
.fight-body p{margin:10px 0 0}
details.death{border-top:1px solid #232833;padding:7px 10px 7px 26px}details.death:first-of-type{margin-top:10px}
details.death>summary{cursor:pointer;list-style-position:outside;padding-left:4px}
details.death table{margin:8px 0 6px;font-size:13px}details.death td{padding:3px 10px}.heal{color:#5fd38a}.dmg{color:#f0a07b}.wrap{overflow-x:auto}
h2{scroll-margin-top:54px}
.drill{background:none;border:0;padding:0;font:inherit;color:inherit;cursor:pointer}.drill::before{content:"\\25b8";display:inline-block;width:16px;color:#8b95a3}
.drill[aria-expanded=true]::before{content:"\\25be"}.drill:hover{text-decoration:underline}
.items{background:#171a21}.items table{margin:6px 0;font-size:13px}.items td{padding:3px 10px}
"""


def build_page(data: dict[str, Any], title: str, classes: dict[str, str]) -> str:
    esc = lambda value: html.escape(str(value), quote=True)

    def who(name: Optional[str]) -> str:
        color = CLASS_COLORS.get(classes.get(name or "", ""))
        return f'<span style="color:{color}">{esc(name)}</span>' if color else esc(name)

    fights, deaths, breaks, uses, groundings = data["fights"], data["deaths"], data["breaks"], data["uses"], data.get("groundings", [])
    out = []
    kills = sum(f["kill"] for f in fights)
    in_fights = sum(f["end"] - f["start"] for f in fights)
    night = fights[-1]["end"] - fights[0]["start"] if fights else 0

    out.append(f"<h1>Raid report</h1><div class='muted'>{esc(title)}</div>")
    if fights:
        out.append(f"<p>{kills} kills and {len(fights) - kills} wipes in {clock(night)}. "
                   f"{clock(in_fights)} of that was spent on bosses, {clock(night - in_fights)} on trash and breaks.</p>")
    grounding_nav = "<a href='#grounding'>Grounding Totem</a>" if groundings else ""
    out.append("<nav><a href='#overview'>Overview</a><a href='#fights'>Deaths and cooldowns</a><a href='#breaks'>Crowd control breaks</a>"
               f"{grounding_nav}<a href='#potions'>Potions and healthstones</a><a href='#deaths'>Deaths per player</a></nav>")

    out.append("<h2 id='overview'>Overview</h2><div class='wrap'><table><tr><th>Start</th><th>Boss</th><th>Result</th><th class='n'>Length</th>"
               "<th class='n'>Deaths</th><th>First death</th><th class='n'>Time since last boss</th></tr>")
    for index, fight in enumerate(fights):
        dead = [d for d in deaths if d["fight"] == index]
        result = "<span class='kill'>Kill</span>" if fight["kill"] else "<span class='wipe'>Wipe</span>"
        if fight["boss_hp"] is not None:
            phase = f" in phase {fight['phase']} of 2" if fight["name"] in TWO_HEALTH_BARS else ""
            result += f" <span class='muted'>boss at {fight['boss_hp']:.0f}%{phase}</span>"
        first = f"{who(dead[0]['who'])} <span class='muted'>{clock(dead[0]['t'] - fight['start'])}</span>" if dead else "-"
        gap = clock(fight["start"] - fights[index - 1]["end"]) if index else "-"
        out.append(f"<tr><td>{fight['clock']}</td><td><a href='#f{index}'>{esc(fight['name'])}</a></td><td>{result}</td>"
                   f"<td class='n'>{clock(fight['end'] - fight['start'])}</td><td class='n'>{len(dead)}</td><td>{first}</td><td class='n'>{gap}</td></tr>")
    out.append("</table></div>")

    out.append(f"<div class='section-head'><h2 id='fights'>Deaths and cooldowns</h2>"
               "<button class='toggle-btn' onclick='toggleFights(this)'>Expand all</button></div>"
               f"<div class='muted'>Click a boss to expand cooldowns and deaths; click a death to see the last {RECAP_SECONDS:.0f} seconds. "
               "Healing is what really landed, without overhealing.</div>")
    for index, fight in enumerate(fights):
        dead = [d for d in deaths if d["fight"] == index]
        result = "<span class='kill'>Kill</span>" if fight["kill"] else "<span class='wipe'>Wipe</span>"
        used: dict[str, list[str]] = defaultdict(list)
        cd_count = 0
        for use in uses:
            if use["fight"] == index:
                cd_count += 1
                goal = f" &rarr; {who(use['target'])}" if use["target"] else ""
                used[use["spell"]].append(f"{who(use['who'])}{goal} <span class='muted'>{clock(use['t'] - fight['start'])}</span>")
        death_label = f"{len(dead)} death{'s' if len(dead) != 1 else ''}" if dead else "0 deaths"
        out.append(f"<details class='fight' id='f{index}'><summary><h3>{esc(fight['name'])}</h3>{result}"
                   f"<span class='muted'>{clock(fight['end'] - fight['start'])} &middot; {death_label} &middot; {cd_count} cooldowns</span></summary><div class='fight-body'>")
        for spell in sorted(used):
            out.append(f"<p><b>{icon_html(spell)}{esc(spell)}:</b> {', '.join(used[spell])}</p>")
        if fight["unused"]:
            parts = [f"{icon_html(spell)}{esc(spell)} ({', '.join(who(n) for n in names)})" for spell, names in fight["unused"].items()]
            out.append(f"<p><b class='wipe'>Ready at the pull but not used:</b> {'; '.join(parts)}</p>")
        if not dead:
            out.append("<p class='muted'>Nobody died.</p>")
        for death in dead:
            killer = death["killer"]
            cause = (f"{icon_html(killer['spell'])}{esc(killer['spell'])} from {esc(killer['source'])} <span class='dmg'>{killer['amount']:,}</span>"
                     if killer else "<span class='muted'>no damage in the log just before</span>")
            out.append(f"<details class='death'><summary>{clock(death['t'] - fight['start'])} {who(death['who'])}: {cause} "
                       f"<span class='muted'>took {death['taken']:,}, healed {death['healed']:,}</span></summary>")
            if death["log"]:
                out.append("<table>")
                for row in death["log"]:
                    over = f" <span class='muted'>({row['over']:,} too much)</span>" if row.get("over") else ""
                    amount = f"<span class='heal'>+{row['amount']:,}</span>{over}" if row["heal"] else f"<span class='dmg'>-{row['amount']:,}</span>"
                    hp = f"{row['health']:.0f}% health" if row["health"] is not None else ""
                    out.append(f"<tr><td class='n'>-{death['t'] - row['t']:.1f} s</td><td class='n'>{amount}</td><td>{icon_html(row['spell'])}{esc(row['spell'])}</td>"
                               f"<td>{who(row['source'])}</td><td class='muted'>{hp}</td></tr>")
                out.append("</table>")
            out.append("</details>")
        out.append("</div></details>")

    out.append("<h2 id='breaks'>Crowd control breaks</h2>")
    if breaks:
        count = Counter(name for b in breaks for name in b["who"])
        out.append(f"<p>{', '.join(f'{who(name)} {amount}' for name, amount in count.most_common())}</p>"
                   "<div class='muted'>The log does not say who broke it. This is the last hit before it ended; two names mean both hit at the same moment.</div>")
        out.append("<div class='wrap'><table><tr><th>Time</th><th>Broken by</th><th>With</th><th>Control</th><th>On</th><th>Cast by</th><th class='n'>Held for</th></tr>")
        for b in breaks:
            out.append(f"<tr><td>{b['clock']}</td><td>{' or '.join(who(n) for n in b['who'])}</td><td>{esc(b['with'])}</td><td>{icon_html(b['spell'])}{esc(b['spell'])}</td>"
                       f"<td>{esc(b['mob'])}</td><td>{who(b['by']) if b['by'] != b['mob'] else '-'}</td><td class='n'>{b['after']:.0f} s</td></tr>")
        out.append("</table></div>")
    else:
        out.append("<p class='muted'>None found.</p>")

    if groundings:
        out.append("<h2 id='grounding'>Grounding Totem</h2>")
        by_shaman: dict[str, Counter] = defaultdict(Counter)
        for g in groundings:
            by_shaman[g["who"]][g["outcome"]] += 1
        summary_parts = [
            f"{who(n)}: {c['consumed']} consumed, {c['replaced'] + c['expired']} unused ({sum(c.values())} cast)"
            for n, c in sorted(by_shaman.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
        ]
        out.append(f"<p>{'; '.join(summary_parts)}</p>")
        out.append("<div class='wrap'><table><tr><th>Time</th><th>Fight</th><th>Shaman</th><th>Outcome</th><th>Details</th><th class='n'>Active</th></tr>")
        for g in groundings:
            where = esc(fights[g["fight"]]["name"]) if g["fight"] is not None else "<span class='muted'>Trash</span>"
            if g["outcome"] == "consumed":
                status = "<span class='kill'>Consumed</span>"
                dmg = f" <span class='dmg'>{g['amount']:,}</span>" if g["amount"] else ""
                detail = f"{esc(g['spell'])} from {esc(g['by'])}{dmg}"
            elif g["outcome"] == "replaced":
                status = "<span class='muted'>Replaced</span>"
                detail = f"<span class='muted'>by {esc(g['replaced_by'])}</span>"
            else:
                status = "<span class='muted'>Expired</span>"
                detail = "<span class='muted'>unused (45 s)</span>"
            out.append(f"<tr><td>{g['clock']}</td><td>{where}</td><td>{who(g['who'])}</td><td>{status}</td><td>{detail}</td><td class='n'>{g['active']:.1f} s</td></tr>")
        out.append("</table></div>")

    out.append("<h2 id='potions'>Potions and healthstones</h2><div class='muted'>Uses over the whole log, and how many of them were during bosses. Click a player to see exactly what was used, and when.</div>")
    columns = [c for c in CONSUMABLE_COLUMNS if any(v[c] for v in data["consumables"].values())]
    raiders = {d["who"] for d in deaths} | {u["who"] for u in uses} | set(data["consumables"])
    if columns:
        out.append("<div class='wrap'><table><tr><th>Player</th>" + "".join(f"<th class='n'>{c}</th>" for c in columns) + "<th class='n'>Total</th><th class='n'>During bosses</th></tr>")
        table = data["consumables"]
        for name in sorted(raiders, key=lambda n: (-sum(table[n][c] for c in columns) if n in table else 0, n)):
            row = table.get(name, Counter())
            cells = "".join(f"<td class='n'>{row[c] or '<span class=muted>-</span>'}</td>" for c in columns)
            own = [u for u in data["used"] if u["who"] == name]
            label = f"<button class='drill' aria-expanded='false' onclick='drill(this)'>{who(name)}</button>" if own else who(name)
            out.append(f"<tr><td>{label}</td>{cells}<td class='n'>{sum(row[c] for c in columns)}</td><td class='n'>{row['in boss fights']}</td></tr>")
            if own:
                totals = ", ".join(f"<b>{count}x</b> {esc(item)}" for item, count in Counter(u["item"] for u in own).most_common())
                places: dict[Optional[int], dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
                for u in own:
                    fight = fights[u["fight"]] if u["fight"] is not None else None
                    places[u["fight"]][u["item"]].append(clock(u["t"] - fight["start"]) if fight else u["clock"])
                lines = []
                for index in sorted(places, key=lambda i: (i is None, i or 0)):
                    where = "<span class='muted'>Trash</span>" if index is None else esc(fights[index]["name"]) + ("" if fights[index]["kill"] else " <span class='wipe'>Wipe</span>")
                    what = "; ".join(f"{esc(item)} <span class='muted'>{', '.join(times)}</span>" for item, times in places[index].items())
                    lines.append(f"<tr><td>{where}</td><td>{what}</td></tr>")
                out.append(f"<tr class='items' hidden><td colspan='{len(columns) + 3}'>{totals}<table>{''.join(lines)}</table></td></tr>")
        out.append("</table></div>")

    out.append("<h2 id='deaths'>Deaths per player</h2>")
    if deaths:
        out.append("<div class='wrap'><table><tr><th>Player</th><th class='n'>On bosses</th><th class='n'>On trash</th><th class='n'>First to die</th><th>Killed most by</th></tr>")
        firsts = Counter(next((d["who"] for d in deaths if d["fight"] == i), None) for i in range(len(fights)))
        for name, _ in Counter(d["who"] for d in deaths).most_common():
            own = [d for d in deaths if d["who"] == name]
            bosses = sum(d["fight"] is not None for d in own)
            top = Counter(f"{d['killer']['spell']} ({d['killer']['source']})" for d in own if d["killer"]).most_common(1)
            out.append(f"<tr><td>{who(name)}</td><td class='n'>{bosses}</td><td class='n'>{len(own) - bosses}</td><td class='n'>{firsts[name] or '-'}</td>"
                       f"<td>{esc(top[0][0]) if top else '-'}</td></tr>")
        out.append("</table></div>")
    else:
        out.append("<p class='muted'>Nobody died.</p>")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>Raid report</title>"
            f"<style>{STYLE}</style></head><body><main>{''.join(out)}</main><script>"
 "function drill(btn){var row=btn.closest('tr').nextElementSibling;row.hidden=!row.hidden;btn.setAttribute('aria-expanded',String(!row.hidden));}"
 "function toggleFights(btn){var all=document.querySelectorAll('details.fight');var open=btn.textContent==='Expand all';"
 "all.forEach(function(d){d.open=open;});btn.textContent=open?'Collapse all':'Expand all';}"
 """document.querySelectorAll('a[href^="#f"]').forEach("""
 "function(a){a.addEventListener('click',function(){"
 "var el=document.querySelector(a.getAttribute('href'));if(el&&el.tagName==='DETAILS')el.open=true;});});"
 "</script></body></html>")


def write_report(path: Path, events: list[Any], encounters: list[Any], classes: dict[str, str], title: str,
                 amount_index: dict[str, int], acl_index: dict[str, tuple[int, str]]) -> dict[str, Any]:
    data = analyse(events, encounters, amount_index, acl_index)
    path.write_text(build_page(data, title, classes), encoding="utf-8")
    return data
