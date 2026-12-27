"""Raid awards: a one-page, screenshot-friendly summary of the silly side of a raid night.

Everything is counted from the same corrected events as the raid report; nothing is made up.
"""
from __future__ import annotations

import bisect
import html
import os
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional, Sequence

from raid_report import CLASS_COLORS, TWO_HEALTH_BARS, clock, number

DAMAGE = {"SWING_DAMAGE", "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD", "ENVIRONMENTAL_DAMAGE"}
HEALS = {"SPELL_HEAL", "SPELL_PERIODIC_HEAL"}
# Automatic attacks and pet abilities are not button presses.
NOT_PRESSED = {
    "Auto Shot", "Shoot", "Gore", "Lightning Breath", "Bite", "Claw", "Kill Command", "Growl", "Cower", "Dash", "Dive", "Screech",
    "Firebolt", "Lash of Pain", "Cleave", "Torment", "Anguish", "Shadow Bite", "Waterbolt", "Blessing of the Silver Crescent",
    "Seal of Command", "Judgement of Blood", "Judgement of Righteousness", "Judgement of Command", "Windfury Attack",
}
FORMS = {"Cat Form", "Bear Form", "Dire Bear Form", "Travel Form", "Moonkin Form", "Tree of Life", "Aquatic Form"}
BOMBS = {"Super Sapper Charge", "Goblin Sapper Charge", "Fel Iron Bomb", "Adamantite Grenade", "The Bigger One", "Frost Grenade", "Dense Dynamite"}
WAND = "5019"
MAX_DEATHS = 6
# Cards come in full rows of three: the steady numbers, the goofy ones of the whole night, and moments from single bosses.
COLUMNS, STEADY_CARDS, GOOFY_CARDS, MOMENT_CARDS = 3, 6, 6, 3
# The first six of these that exist are always shown. The others take part in the goofy pick.
STEADY = ("Biggest hit", "Biggest save", "Is that all you got?", "Most interrupts", "Most dispels", "Potion sommelier",
          "Floor inspector", "Healing the healthy", "Can't touch this", "Button masher")
# The one rightful owner of every Innervate, and how many must go elsewhere in a night before it is worth an award.
INNERVATE, INNERVATE_OWNER, MIN_STRAY_INNERVATES = "29166", "Pfent", 10
# On a single boss: seconds the owner went without one, and how many others got theirs in that time.
MIN_DRY_SECONDS, MIN_DRY_OTHERS = 180, 2
STRAY_TITLE, DRY_TITLE = f"{INNERVATE_OWNER} was right there", "Dry spell"
# What a normal raid night gives. Cards are ranked by how far a result is above this, so odd nights show odd awards.
TYPICAL = {
    "Biggest hit": 10000, "Biggest save": 8000, "Is that all you got?": 12000, "Own worst enemy": 100000,
    "With friends like these": 40000, STRAY_TITLE: 12, "Gravity tester": 15000, "Snowball sniper": 15,
    "Gone fishing": 6, "Floor inspector": 240, "First one down": 3, "Sheep's worst nightmare": 10, "Button masher": 3000,
    "One-trick pony": 0.65, "Healing the healthy": 0.7, "Potion sommelier": 25, "Can't touch this": 700,
    "It said IMMUNE": 100, "Swing and a miss": 0.14, "Identity crisis": 50, "Blood donor": 100,
    "Most interrupts": 10, "Most dispels": 40, "Sticky fingers": 8, "Wand enthusiast": 60, "First aid badge": 5, "Bomb squad": 10,
    "Stay hydrated": 12, "Back for more": 3, "Favourite patient": 0.35, "Self-care": 0.25,
    # Moments from a single boss
    DRY_TITLE: 240, "Domino effect": 4, "Murder weapon": 3, "One-man army": 2.5, "Panic drinking": 4, "Coffee break": 60, "Pyrrhic victory": 6,
}
UNKILLABLE_SCORE, MAX_SCORE = 1.3, 3.0
# title, winner, number, explanation, how remarkable it is
Card = tuple[str, str, str, str, float]
# Cards shown in the last raid and the one before it count for less, so others get a turn.
REPEAT_FACTORS = (0.6, 0.8)
WIDTH, POD_HEIGHT, CARD_HEIGHT, GAP, DEATH_HEIGHT = 1200, 136, 114, 10, 58


def collect(events: list[Any], data: dict[str, Any], amount_index: dict[str, int]) -> dict[str, Any]:
    timed = [e for e in events if e.timestamp is not None and e.fields]
    c: dict[str, Counter] = defaultdict(Counter)
    spells: dict[str, Counter] = defaultdict(Counter)
    best: dict[str, tuple] = {}
    acted: dict[str, list[float]] = defaultdict(list)
    sacrifices: list[tuple[float, str, str]] = []
    innervates: list[tuple[float, str, str]] = []
    slaps: list[tuple[int, float, str, str, str]] = []
    players: set[str] = set()
    pressed: dict[tuple[str, str], float] = {}
    busy: dict[str, list[float]] = defaultdict(list)
    patients: dict[str, Counter] = defaultdict(Counter)
    fight_damage: dict[int, Counter] = defaultdict(Counter)
    starts = [f["start"] for f in data["fights"]]

    def top(key: str, amount: int, *rest: Any) -> None:
        if amount > best.get(key, (0,))[0]:
            best[key] = (amount, *rest)

    # Bystanders in town are in the log too. The low three flag bits mean self, party or raid.
    raiders: set[str] = set()
    for event in timed:
        for guid, column in ((event.source_guid, 3), (event.dest_guid, 7)):
            if guid.startswith("Player-") and guid not in raiders and len(event.fields) > column and int(event.fields[column], 16) & 7:
                raiders.add(guid)

    for event in timed:
        kind, f = event.event_type, event.fields
        by_player, on_player = event.source_guid in raiders, event.dest_guid in raiders
        source, target = event.source_name, event.dest_name
        now = (event.timestamp - timed[0].timestamp).total_seconds()
        if by_player:
            players.add(source)
            if kind in {"SPELL_CAST_SUCCESS", "SWING_DAMAGE", "SWING_MISSED", "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_HEAL"}:
                busy[source].append(now)
        if kind in DAMAGE and len(f) > amount_index[kind]:
            amount = number(f[amount_index[kind]])
            spell = "Melee" if kind == "SWING_DAMAGE" else f[amount_index[kind] - 1] if kind == "ENVIRONMENTAL_DAMAGE" else f[10]
            if by_player:
                c["swings"][source] += kind == "SWING_DAMAGE"
                if not on_player:
                    c["damage"][source] += amount
                    index = bisect.bisect_right(starts, now) - 1
                    if index >= 0 and now <= data["fights"][index]["end"]:
                        fight_damage[index][source] += amount
                    c["wand"][source] += kind != "SWING_DAMAGE" and f[9] == WAND
                    top("hit", amount, source, spell, target)
                elif source == target:
                    c["self"][source] += amount
                    spells["self " + source][spell] += amount
                else:
                    c["friendly"][source] += amount
                    spells["friendly " + source][spell] += amount
            if on_player:
                if kind == "ENVIRONMENTAL_DAMAGE" and spell.lower() == "falling":
                    c["fall"][target] += amount
                    c["falls"][target] += 1
                if not by_player:
                    c["taken"][target] += amount
                    slaps.append((amount, now, target, spell, source or "the environment"))
        elif kind in HEALS and by_player and len(f) > 30:
            over = number(f[30])
            landed = max(0, number(f[28]) - over)
            c["healing"][source] += landed
            c["overhealing"][source] += over
            if on_player:
                patients[source][target] += landed
            top("heal", landed, source, f[10], target)
        elif kind == "SPELL_CAST_SUCCESS" and by_player and len(f) > 10:
            if f[9] == "19752":
                sacrifices.append((now, source, target))
            # Without a target it lands on the druid. The cooldown is minutes long, so a quick second line is a duplicate.
            if f[9] == INNERVATE and now - pressed.get((source, f[10]), -99) > 5:
                innervates.append((now, source, target if on_player else source))
            # Some spells are logged twice per press (Life Tap), or bring a second spell along (Devastate).
            repeated = now - pressed.get((source, f[10]), -9) < 0.4 or bool(acted[source] and now - acted[source][-1] < 0.05)
            acted[source].append(now)
            pressed[(source, f[10])] = now
            if repeated:
                continue
            c["snowballs"][source] += f[10] == "Snowball"
            c["fishing"][source] += f[10] == "Fishing"
            c["bandages"][source] += f[10] == "First Aid" or f[10].endswith("Bandage")
            c["bombs"][source] += f[10] in BOMBS
            if f[10] not in NOT_PRESSED:
                c["casts"][source] += 1
                spells["casts " + source][f[10]] += 1
            c["forms"][source] += f[10] in FORMS
            c["taps"][source] += f[10] == "Life Tap"
        elif kind == "SPELL_INTERRUPT" and by_player and not on_player:
            c["interrupts"][source] += 1
        elif kind == "SPELL_STOLEN" and by_player:
            c["steals"][source] += 1
        elif kind == "SPELL_DISPEL" and by_player:
            c["dispels"][source] += 1
        elif kind == "SPELL_RESURRECT" and on_player:
            c["raised"][target] += 1
        elif kind == "SPELL_AURA_APPLIED" and on_player and len(f) > 10:
            c["drinks"][target] += f[10] == "Drink"
        elif kind.endswith("_MISSED"):
            reason = f[9] if kind == "SWING_MISSED" else f[12] if len(f) > 12 else ""
            if by_player and not on_player:
                c["immune"][source] += reason == "IMMUNE"
                if kind == "SWING_MISSED":
                    c["swings"][source] += 1
                    c["whiffs"][source] += reason in {"MISS", "DODGE", "PARRY"}
            elif on_player and not by_player:
                c["avoided"][target] += reason in {"DODGE", "PARRY"}

    fights, deaths = data["fights"], data["deaths"]
    for death in deaths:
        c["deaths"][death["who"]] += 1
        if death["fight"] is not None:
            end = fights[death["fight"]]["end"]
            back = next((t for t in acted[death["who"]] if t > death["t"] + 1), end)
            c["floor"][death["who"]] += max(0, int(min(back, end) - death["t"]))
    for index in range(len(fights)):
        first = next((d["who"] for d in deaths if d["fight"] == index), None)
        if first:
            c["first"][first] += 1
    for item in data["breaks"]:
        if len(item["who"]) == 1:
            c["breaks"][item["who"][0]] += 1
    for name, used in data["consumables"].items():
        c["potions"][name] = sum(v for k, v in used.items() if k != "in boss fights")
    for amount, now, target, spell, source in sorted(slaps, reverse=True):
        if not any(d["who"] == target and -1 <= d["t"] - now <= 3 for d in deaths):
            best["slap"] = (amount, target, spell, source)
            break
    return {"c": c, "spells": spells, "best": best, "players": players, "sacrifices": sacrifices,
            "innervates": innervates, "acted": acted, "busy": busy, "patients": patients, "fight_damage": fight_damage}


def dry_spells(data: dict[str, Any], stats: dict[str, Any]) -> list[tuple[float, float, dict[str, Any], int]]:
    """(from, until, fight, Innervates given to others) for the owner's longest stretch without one, per boss fight."""
    found = []
    for fight in data["fights"]:
        start, end = fight["start"], fight["end"]
        playing = [t for t in stats["acted"].get(INNERVATE_OWNER, []) if start <= t <= end]
        if not playing:
            continue
        given = [(t, target) for t, _, target in stats["innervates"] if start <= t <= end]
        died = {d["t"] for d in data["deaths"] if d["who"] == INNERVATE_OWNER and start <= d["t"] <= end}
        since, best = start, None
        for until in sorted({t for t, target in given if target == INNERVATE_OWNER} | died | {end}):
            others = sum(target != INNERVATE_OWNER and since <= t <= until for t, target in given)
            if until - since >= MIN_DRY_SECONDS and others >= MIN_DRY_OTHERS and (best is None or until - since > best[1] - best[0]):
                best = (since, until, fight, others)
            # Being dead is not being dry: the clock starts again with the first cast after a resurrection.
            since = next((t for t in playing if t > until + 1), end) if until in died else until
        if best:
            found.append(best)
    return found


def moments(data: dict[str, Any], stats: dict[str, Any]) -> list[tuple[Card, str]]:
    """Cards about one boss fight, each with the boss it is about. Wipes only count where dying is not the point."""
    found: list[tuple[Card, str]] = []

    def add(title: str, boss: str, winner: str, value: str, text: str, size: float) -> None:
        found.append(((title, winner, value, text, min(size, MAX_SCORE)), boss))

    for since, until, fight, others in dry_spells(data, stats):
        drunk = sum(u["who"] == INNERVATE_OWNER and u["kind"] in {"Mana potion", "Rune"} and since <= u["t"] <= until for u in data.get("used", []))
        living = f", living on {drunk} mana potion{'s' if drunk != 1 else ''} or runes" if drunk else ""
        add(DRY_TITLE, fight["name"], INNERVATE_OWNER, clock(until - since),
            f"without an Innervate on {fight['name']}{living}. Others got {others}", (until - since) / TYPICAL[DRY_TITLE] + 0.2 * drunk)

    for index, fight in enumerate(data["fights"]):
        boss, start, end = fight["name"], fight["start"], fight["end"]
        if not fight["kill"]:
            left = fight.get("boss_hp")
            if left is not None and left <= 15 and not (boss in TWO_HEALTH_BARS and fight["phase"] == 1):
                add("So close", boss, boss, f"{left:.0f}%", f"health left when the raid wiped after {clock(end - start)}", 10 / max(left, 4))
            continue
        dead = sorted((d for d in data["deaths"] if d["fight"] == index), key=lambda d: d["t"])
        if not dead:
            add("Flawless", boss, boss, "0 deaths", f"in a fight of {clock(end - start)}", 0.5)
        if len(dead) >= 5:
            add("Pyrrhic victory", boss, boss, f"{len(dead)} deaths", f"and still a kill, after {clock(end - start)}", len(dead) / TYPICAL["Pyrrhic victory"])
        chain = max(([d for d in dead if 0 <= d["t"] - first["t"] <= 10] for first in dead), key=len, default=[])
        if len(chain) >= 4:
            add("Domino effect", boss, boss, f"{len(chain)} down", f"within {max(1, round(chain[-1]['t'] - chain[0]['t']))} s, {clock(chain[0]['t'] - start)} into the fight",
                len(chain) / TYPICAL["Domino effect"])
        weapons = Counter(d["killer"]["spell"] for d in dead if d["killer"] and d["killer"]["spell"] != "Melee").most_common(1)
        if weapons and weapons[0][1] >= 3:
            add("Murder weapon", boss, weapons[0][0], f"{weapons[0][1]} kills", f"the deadliest thing on {boss}", weapons[0][1] / TYPICAL["Murder weapon"])
        damage = stats["fight_damage"].get(index, Counter())
        if len(damage) >= 5:
            (name, amount), total = damage.most_common(1)[0], sum(damage.values())
            # Compared with an equal share, so 10 and 25 player raids are judged alike.
            if amount / total * len(damage) >= 2:
                add("One-man army", boss, name, f"{amount / total:.0%}", f"of the raid's damage on {boss}", amount / total * len(damage) / TYPICAL["One-man army"])
        used: dict[str, Counter] = defaultdict(Counter)
        for use in data.get("used", []):
            if use["fight"] == index:
                used[use["who"]][use["item"]] += 1
        if used:
            name, items = max(used.items(), key=lambda x: sum(x[1].values()))
            count = sum(items.values())
            if count >= 3:
                add("Panic drinking", boss, name, f"{count}", f"consumables on {boss}, mostly {items.most_common(1)[0][0]}", count / TYPICAL["Panic drinking"])
        idle = [(b - a, name) for name, times in stats["busy"].items()
                for inside in [[t for t in times if start <= t <= end]] for a, b in zip(inside, inside[1:])
                if b - a >= 45 and not any(d["who"] == name and a - 1 <= d["t"] <= b for d in dead)]
        if idle:
            gap, name = max(idle)
            add("Coffee break", boss, name, clock(gap), f"alive on {boss} without a cast or a swing", gap / TYPICAL["Coffee break"])
    return found


def odd_deaths(data: dict[str, Any], stats: dict[str, Any]) -> list[tuple[str, str]]:
    """The strangest deaths first, at most one per player and one per kind of story where possible."""
    found: list[tuple[int, str, str]] = []
    previous: dict[str, float] = {}
    for death in data["deaths"]:
        who, now, killer = death["who"], death["t"], death["killer"]
        fight = data["fights"][death["fight"]] if death["fight"] is not None else None
        where = f" on {fight['name']}" if fight else " on trash"
        saved = next((t for at, s, t in stats["sacrifices"] if s == who and abs(now - at) < 2), None)
        since = now - previous.get(who, -1e9)
        previous[who] = now
        if saved:
            found.append((2, who, f"died on purpose{where}: Divine Intervention on {saved}"))
        elif killer and killer["source"] == "Environment":
            what = {"Falling": "lost a fight against the ground", "Drowning": "forgot to breathe", "Lava": "went for a swim in lava"}
            found.append((0, who, f"{what.get(killer['spell'], 'was killed by ' + killer['spell'].lower())}{where} ({killer['amount']:,})"))
        elif killer and killer["source"] == who:
            found.append((1, who, f"was finished off by their own {killer['spell']}{where} ({killer['amount']:,})"))
        elif killer and killer["source"] in stats["players"]:
            found.append((0, who, f"was killed by {killer['source']}'s {killer['spell']}{where} ({killer['amount']:,})"))
        elif fight and fight["kill"] and -10 <= now - fight["end"] <= 5:
            gap = fight["end"] - now
            found.append((1, who, f"died {gap:.0f} s before {fight['name']} did" if gap >= 1 else f"died together with {fight['name']}"))
        elif since < 90:
            found.append((2, who, f"died again after {since:.0f} s{where}"))
        elif killer and killer["amount"] >= 15000:
            found.append((3, who, f"took a {killer['amount']:,} {killer['spell']} from {killer['source']}"))
        elif fight and now - fight["start"] <= 25:
            found.append((3, who, f"lasted {now - fight['start']:.0f} s on {fight['name']}"))
    found.sort(key=lambda x: x[0])
    chosen, later, names = [], [], set()
    for _, who, text in found:
        (later if who in names else chosen).append((who, text))
        names.add(who)
    return (chosen + later)[:MAX_DEATHS]


def awards(data: dict[str, Any], stats: dict[str, Any]) -> list[Card]:
    """Every whole-night award with a real winner. pick_cards() decides which ones are shown."""
    c, spells, best = stats["c"], stats["spells"], stats["best"]
    out: list[Card] = []

    def leader(key: str, least: int = 1) -> Optional[tuple[str, int]]:
        ranked = c[key].most_common(1)
        return ranked[0] if ranked and ranked[0][1] >= least else None

    def ratio(part: str, whole: str, least: int) -> Optional[tuple[str, float]]:
        shares = [(c[part][n] / total, n) for n, total in c[whole].items() if total >= least]
        return (max(shares)[1], max(shares)[0]) if shares and max(shares)[0] > 0 else None

    def add(title: str, found: Optional[tuple[str, Any]], value: Any, text: Any) -> None:
        if found:
            out.append((title, found[0], value(found[1]), text(found[0], found[1]), min(found[1] / TYPICAL[title], MAX_SCORE)))

    plain = lambda n: f"{n:,}"
    if "hit" in best:
        amount, who, spell, target = best["hit"]
        add("Biggest hit", (who, amount), plain, lambda w, n: f"{spell} on {target}")
    if "heal" in best:
        amount, who, spell, target = best["heal"]
        add("Biggest save", (who, amount), plain, lambda w, n: f"{spell} on {target}, no overhealing counted")
    if "slap" in best:
        amount, who, spell, source = best["slap"]
        add("Is that all you got?", (who, amount), plain, lambda w, n: f"{spell} from {source}, and lived")
    add("Own worst enemy", leader("self", 5000), plain, lambda w, n: f"damage to themself, mostly {spells['self ' + w].most_common(1)[0][0]}")
    add("With friends like these", leader("friendly", 1000), plain, lambda w, n: f"damage to teammates, mostly {spells['friendly ' + w].most_common(1)[0][0]}")
    stray = Counter(source for _, source, target in stats["innervates"] if target != INNERVATE_OWNER)
    wasted = sum(stray.values())
    if wasted >= MIN_STRAY_INNERVATES and INNERVATE_OWNER in stats["players"]:
        culprit, times = stray.most_common(1)[0]
        add(STRAY_TITLE, (INNERVATE_OWNER, wasted), plain, lambda w, n:
            f"Innervates went to others, {len(stats['innervates']) - n} to {w}. Main culprit: {culprit} ({times})")
    add("Gravity tester", leader("fall", 1000), plain, lambda w, n: f"falling damage in {c['falls'][w]} landing{'s' if c['falls'][w] != 1 else ''}")
    add("Snowball sniper", leader("snowballs", 3), plain, lambda w, n: "snowballs thrown that evening")
    add("Gone fishing", leader("fishing", 2), plain, lambda w, n: "fishing lines cast on raid night")
    add("Floor inspector", leader("floor", 10), clock, lambda w, n: "spent dead during boss fights")
    add("First one down", leader("first", 2), lambda n: f"{n}x", lambda w, n: "first to die on a boss")
    add("Sheep's worst nightmare", leader("breaks", 3), plain, lambda w, n: "crowd controls broken")
    add("Button masher", leader("casts", 50), plain, lambda w, n: "casts, without auto shots and pets")
    ponies = [(spells["casts " + n].most_common(1)[0][1] / total, n) for n, total in c["casts"].items() if total >= 300]
    if ponies:
        share, who = max(ponies)
        add("One-trick pony", (who, share), lambda n: f"{n:.0%}", lambda w, n: f"of all casts were {spells['casts ' + w].most_common(1)[0][0]}")
    sums = Counter({n: c["healing"][n] + c["overhealing"][n] for n in c["healing"]})
    floor = max(sums.values(), default=0) * 0.2
    c["all healing"] = sums
    add("Healing the healthy", ratio("overhealing", "all healing", int(floor) or 1), lambda n: f"{n:.0%}", lambda w, n: f"overhealing ({c['overhealing'][w]:,})")
    add("Potion sommelier", leader("potions", 3), plain, lambda w, n: "potions, runes, drums and healthstones")
    add("Can't touch this", leader("avoided", 20), plain, lambda w, n: "attacks dodged or parried")
    add("It said IMMUNE", leader("immune", 10), plain, lambda w, n: "attacks on something immune")
    add("Swing and a miss", ratio("whiffs", "swings", 300), lambda n: f"{n:.0%}", lambda w, n: "of melee swings missed, dodged or parried")
    add("Identity crisis", leader("forms", 20), plain, lambda w, n: "shapeshifts")
    add("Blood donor", leader("taps", 20), plain, lambda w, n: "Life Taps")
    lucky = [(c["taken"][n], n) for n in c["taken"] if not c["deaths"][n] and c["casts"][n] >= 100]
    if lucky and data["deaths"]:
        amount, who = max(lucky)
        out.append(("Unkillable", who, "0 deaths", f"after taking {amount:,} damage", UNKILLABLE_SCORE))
    add("Most interrupts", leader("interrupts"), plain, lambda w, n: "enemy casts stopped")
    add("Most dispels", leader("dispels"), plain, lambda w, n: "effects removed from friends and enemies")
    add("Sticky fingers", leader("steals", 3), plain, lambda w, n: "buffs stolen with Spellsteal")
    add("Wand enthusiast", leader("wand", 20), plain, lambda w, n: "wand shots, because mana is overrated")
    add("First aid badge", leader("bandages", 2), plain, lambda w, n: "bandages used. Who needs healers?")
    add("Bomb squad", leader("bombs", 3), plain, lambda w, n: "bombs, grenades and sappers")
    add("Stay hydrated", leader("drinks", 5), plain, lambda w, n: "times sat down for a drink")
    add("Back for more", leader("raised", 2), lambda n: f"{n}x", lambda w, n: "picked up from the floor by someone else")
    healers = {n: stats["patients"][n] for n, total in sums.items() if total >= max(floor, 1) and stats["patients"].get(n)}
    pairs = [(amount / sum(p.values()), target, n) for n, p in healers.items() for target, amount in p.items() if target != n and sum(p.values())]
    if pairs and max(pairs)[0] >= 0.25:
        share, target, healer = max(pairs)
        add("Favourite patient", (target, share), lambda n: f"{n:.0%}", lambda w, n: f"of all healing by {healer} went here")
    selfish = [(p[n] / sum(p.values()), n) for n, p in healers.items() if sum(p.values())]
    if selfish and max(selfish)[0] >= 0.15:
        share, healer = max(selfish)
        add("Self-care", (healer, share), lambda n: f"{n:.0%}", lambda w, n: "of their healing went to themself")
    return out


def pick_cards(night: list[Card], bosses: list[tuple[Card, str]], recent: Sequence[set[str]] = ()) -> list[Card]:
    """Steady numbers, goofy awards, then boss moments, always in full rows. `recent` holds the titles of earlier raids, newest first."""
    def full_rows(cards: list[Card], most: int) -> list[Card]:
        return cards[:min(len(cards), most) // COLUMNS * COLUMNS]

    def worth(card: Card) -> float:
        value = card[4]
        for shown, factor in zip(recent, REPEAT_FACTORS):
            value *= factor if card[0] in shown else 1
        return value

    steady = full_rows([card for title in STEADY for card in night if card[0] == title], STEADY_CARDS)
    goofy = full_rows(sorted((card for card in night if card not in steady), key=worth, reverse=True), GOOFY_CARDS)
    # First a different kind of card from a different boss each time, then whatever is needed to fill the row.
    ranked = sorted(bosses, key=lambda x: worth(x[0]), reverse=True)
    chosen: list[tuple[Card, str]] = []
    for strict in (True, False):
        for card, boss in ranked:
            clash = any(card[0] == other[0] or (strict and boss == where) for other, where in chosen)
            if len(chosen) < MOMENT_CARDS and not clash:
                chosen.append((card, boss))
    return steady + goofy + full_rows([card for card, _ in chosen], MOMENT_CARDS)


STYLE = f"""
*{{box-sizing:border-box}}body{{margin:0;background:#15121c;color:#e4deec;font:15px/1.35 "Segoe UI",system-ui,sans-serif}}
main{{width:{WIDTH}px;margin:0 auto;padding:30px 36px 0}}h1{{font-size:34px;line-height:42px;margin:0;color:#ffd479}}.sub{{color:#a79fb5;height:24px;margin-bottom:20px}}
.pods{{display:grid;grid-template-columns:repeat(3,1fr);gap:{GAP}px;height:{POD_HEIGHT}px}}.pod,.card{{background:#201b2b;border:1px solid #332b44;border-radius:10px;padding:9px 16px;overflow:hidden}}
h2{{font-size:13px;line-height:18px;margin:0 0 2px;color:#ffd479;font-weight:600}}.row{{display:flex;justify-content:space-between;line-height:30px;font-size:17px}}.row b{{font-variant-numeric:tabular-nums;font-weight:600}}
.row:nth-of-type(1){{font-size:21px}}.cards{{display:grid;grid-template-columns:repeat(3,1fr);grid-auto-rows:{CARD_HEIGHT}px;gap:{GAP}px;margin-top:{GAP}px}}
.line{{display:flex;justify-content:space-between;align-items:baseline;gap:10px;font-size:20px;line-height:32px;font-weight:600;white-space:nowrap}}.line b{{font-size:26px;color:#fff}}
.note{{color:#a79fb5;margin-top:1px}}.odd{{margin-top:22px}}.odd h1{{font-size:22px;line-height:32px}}.deaths{{display:grid;grid-template-columns:1fr 1fr;grid-auto-rows:{DEATH_HEIGHT}px;column-gap:28px}}
.deaths div{{border-top:1px solid #332b44;padding-top:9px;line-height:20px;overflow:hidden}}
"""


def build_page(data: dict[str, Any], stats: dict[str, Any], title: str, classes: dict[str, str],
               recent: Sequence[set[str]] = ()) -> tuple[str, int]:
    esc = lambda value: html.escape(str(value), quote=True)

    def who(name: str) -> str:
        return f'<span style="color:{CLASS_COLORS.get(classes.get(name, ""), "#e4deec")}">{esc(name)}</span>'

    fights = data["fights"]
    kills = sum(f["kill"] for f in fights)
    out = [f"<h1>Raid awards</h1><div class='sub'>{esc(title)}: {kills} kills, {len(fights) - kills} wipes, {len(data['deaths'])} deaths. Whole night, trash included.</div><div class='pods'>"]
    for label, key in (("Top damage, pets included", "damage"), ("Top healing, without overhealing", "healing"), ("Most damage taken", "taken")):
        rows = "".join(f"<div class='row'>{who(n)}<b>{v:,}</b></div>" for n, v in stats["c"][key].most_common(3))
        out.append(f"<section class='pod'><h2>{label}</h2><div>{rows}</div></section>")
    cards, odd = pick_cards(awards(data, stats), moments(data, stats), recent), odd_deaths(data, stats)
    out.append("</div>")
    out.append("<div class='cards'>")
    for name, winner, value, text, _ in cards:
        out.append(f"<section class='card'><h2>{esc(name)}</h2><div class='line'>{who(winner)}<b>{esc(value)}</b></div><div class='note'>{esc(text)}</div></section>")
    out.append("</div>")
    if odd:
        out.append("<div class='odd'><h1>Notable deaths</h1><div class='deaths'>"
                   + "".join(f"<div><b>{who(name)}</b> {esc(text)}</div>" for name, text in odd) + "</div></div>")
    height = 116 + POD_HEIGHT + len(cards) // COLUMNS * (CARD_HEIGHT + GAP) + (54 + (len(odd) + 1) // 2 * DEATH_HEIGHT if odd else 0) + 26
    page = (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Raid awards</title><style>{STYLE}</style></head>"
            f"<body><main style='height:{height}px'>{''.join(out)}</main></body></html>")
    return page, height


def find_browser() -> Optional[str]:
    for name in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name)
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
        for tail in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
            path = Path(os.environ.get(base, "")) / tail
            if os.environ.get(base) and path.is_file():
                return str(path)
    return None


def save_picture(page: Path, picture: Path, height: int) -> bool:
    """Let an installed Edge or Chrome draw the page. Without one the HTML page is still there."""
    browser = find_browser()
    if browser is None:
        return False
    picture.unlink(missing_ok=True)
    try:
        subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
             f"--window-size={WIDTH},{height}", f"--screenshot={picture.resolve()}", page.resolve().as_uri()],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    return picture.is_file()


def write_awards(path: Path, events: list[Any], data: dict[str, Any], classes: dict[str, str], title: str,
                 amount_index: dict[str, int], recent: Sequence[set[str]] = ()) -> Optional[Path]:
    """Write the page, and a PNG next to it when a browser is available. Returns the picture's path."""
    page, height = build_page(data, collect(events, data, amount_index), title, classes, recent)
    path.write_text(page, encoding="utf-8")
    picture = path.with_suffix(".png")
    return picture if save_picture(path, picture, height) else None
