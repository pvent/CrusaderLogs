"""Raid awards: a one-page, screenshot-friendly summary of the silly side of a raid night.

Everything is counted from the same corrected events as the raid report; nothing is made up.
"""
from __future__ import annotations

import html
import os
import shutil
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

from raid_report import CLASS_COLORS, clock, number

DAMAGE = {"SWING_DAMAGE", "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD", "ENVIRONMENTAL_DAMAGE"}
HEALS = {"SPELL_HEAL", "SPELL_PERIODIC_HEAL"}
# Automatic attacks and pet abilities are not button presses.
NOT_PRESSED = {
    "Auto Shot", "Shoot", "Gore", "Lightning Breath", "Bite", "Claw", "Kill Command", "Growl", "Cower", "Dash", "Dive", "Screech",
    "Firebolt", "Lash of Pain", "Cleave", "Torment", "Anguish", "Shadow Bite", "Waterbolt", "Blessing of the Silver Crescent",
    "Seal of Command", "Judgement of Blood", "Judgement of Righteousness", "Judgement of Command", "Windfury Attack",
}
FORMS = {"Cat Form", "Bear Form", "Dire Bear Form", "Travel Form", "Moonkin Form", "Tree of Life", "Aquatic Form"}
MAX_CARDS, MAX_DEATHS = 18, 6
WIDTH, CARD_HEIGHT, DEATH_HEIGHT = 1200, 132, 58


def collect(events: list[Any], data: dict[str, Any], amount_index: dict[str, int]) -> dict[str, Any]:
    timed = [e for e in events if e.timestamp is not None and e.fields]
    c: dict[str, Counter] = defaultdict(Counter)
    spells: dict[str, Counter] = defaultdict(Counter)
    best: dict[str, tuple] = {}
    acted: dict[str, list[float]] = defaultdict(list)
    sacrifices: list[tuple[float, str, str]] = []
    slaps: list[tuple[int, float, str, str, str]] = []
    players: set[str] = set()
    pressed: dict[tuple[str, str], float] = {}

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
        if kind in DAMAGE and len(f) > amount_index[kind]:
            amount = number(f[amount_index[kind]])
            spell = "Melee" if kind == "SWING_DAMAGE" else f[amount_index[kind] - 1] if kind == "ENVIRONMENTAL_DAMAGE" else f[10]
            if by_player:
                c["swings"][source] += kind == "SWING_DAMAGE"
                if not on_player:
                    c["damage"][source] += amount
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
            top("heal", landed, source, f[10], target)
        elif kind == "SPELL_CAST_SUCCESS" and by_player and len(f) > 10:
            if f[9] == "19752":
                sacrifices.append((now, source, target))
            # Some spells are logged twice per press (Life Tap), or bring a second spell along (Devastate).
            repeated = now - pressed.get((source, f[10]), -9) < 0.4 or bool(acted[source] and now - acted[source][-1] < 0.05)
            acted[source].append(now)
            pressed[(source, f[10])] = now
            if repeated:
                continue
            c["snowballs"][source] += f[10] == "Snowball"
            c["fishing"][source] += f[10] == "Fishing"
            if f[10] not in NOT_PRESSED:
                c["casts"][source] += 1
                spells["casts " + source][f[10]] += 1
            c["forms"][source] += f[10] in FORMS
            c["taps"][source] += f[10] == "Life Tap"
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
    return {"c": c, "spells": spells, "best": best, "players": players, "sacrifices": sacrifices}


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


def awards(data: dict[str, Any], stats: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """(title, winner, number, explanation); an award without a real winner is left out."""
    c, spells, best = stats["c"], stats["spells"], stats["best"]
    out: list[tuple[str, str, str, str]] = []

    def leader(key: str, least: int = 1) -> Optional[tuple[str, int]]:
        ranked = c[key].most_common(1)
        return ranked[0] if ranked and ranked[0][1] >= least else None

    def ratio(part: str, whole: str, least: int) -> Optional[tuple[str, float]]:
        shares = [(c[part][n] / total, n) for n, total in c[whole].items() if total >= least]
        return (max(shares)[1], max(shares)[0]) if shares and max(shares)[0] > 0 else None

    def add(title: str, found: Optional[tuple[str, Any]], value: Any, text: Any) -> None:
        if found:
            out.append((title, found[0], value(found[1]), text(found[0], found[1])))

    plain = lambda n: f"{n:,}"
    if "hit" in best:
        amount, who, spell, target = best["hit"]
        out.append(("Biggest hit", who, plain(amount), f"{spell} on {target}"))
    if "heal" in best:
        amount, who, spell, target = best["heal"]
        out.append(("Biggest save", who, plain(amount), f"{spell} on {target}, no overhealing counted"))
    if "slap" in best:
        amount, who, spell, source = best["slap"]
        out.append(("Is that all you got?", who, plain(amount), f"{spell} from {source}, and lived"))
    add("Own worst enemy", leader("self", 5000), plain, lambda w, n: f"damage to themself, mostly {spells['self ' + w].most_common(1)[0][0]}")
    add("With friends like these", leader("friendly", 1000), plain, lambda w, n: f"damage to teammates, mostly {spells['friendly ' + w].most_common(1)[0][0]}")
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
        out.append(("One-trick pony", who, f"{share:.0%}", f"of all casts were {spells['casts ' + who].most_common(1)[0][0]}"))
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
        out.insert(3, ("Unkillable", who, "0 deaths", f"after taking {amount:,} damage"))
    return out[:MAX_CARDS]


STYLE = f"""
*{{box-sizing:border-box}}body{{margin:0;background:#15121c;color:#e4deec;font:15px/1.35 "Segoe UI",system-ui,sans-serif}}
main{{width:{WIDTH}px;margin:0 auto;padding:30px 36px 0}}h1{{font-size:34px;line-height:42px;margin:0;color:#ffd479}}.sub{{color:#a79fb5;height:24px;margin-bottom:20px}}
.pods{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;height:154px}}.pod,.card{{background:#201b2b;border:1px solid #332b44;border-radius:10px;padding:12px 16px;overflow:hidden}}
h2{{font-size:13px;line-height:18px;margin:0 0 6px;color:#ffd479;font-weight:600}}.row{{display:flex;justify-content:space-between;line-height:30px;font-size:17px}}.row b{{font-variant-numeric:tabular-nums;font-weight:600}}
.row:nth-of-type(1){{font-size:21px}}.cards{{display:grid;grid-template-columns:repeat(3,1fr);grid-auto-rows:{CARD_HEIGHT}px;gap:14px;margin-top:14px}}
.line{{display:flex;justify-content:space-between;align-items:baseline;gap:10px;font-size:20px;font-weight:600;white-space:nowrap}}.line b{{font-size:26px;color:#fff}}
.note{{color:#a79fb5;margin-top:4px}}.odd{{margin-top:22px}}.odd h1{{font-size:22px;line-height:32px}}.deaths{{display:grid;grid-template-columns:1fr 1fr;grid-auto-rows:{DEATH_HEIGHT}px;column-gap:28px}}
.deaths div{{border-top:1px solid #332b44;padding-top:9px;line-height:20px;overflow:hidden}}
"""


def build_page(data: dict[str, Any], stats: dict[str, Any], title: str, classes: dict[str, str]) -> tuple[str, int]:
    esc = lambda value: html.escape(str(value), quote=True)

    def who(name: str) -> str:
        return f'<span style="color:{CLASS_COLORS.get(classes.get(name, ""), "#e4deec")}">{esc(name)}</span>'

    fights = data["fights"]
    kills = sum(f["kill"] for f in fights)
    out = [f"<h1>Raid awards</h1><div class='sub'>{esc(title)}: {kills} kills, {len(fights) - kills} wipes, {len(data['deaths'])} deaths. Whole night, trash included.</div><div class='pods'>"]
    for label, key in (("Top damage, pets included", "damage"), ("Top healing, without overhealing", "healing"), ("Most damage taken", "taken")):
        rows = "".join(f"<div class='row'>{who(n)}<b>{v:,}</b></div>" for n, v in stats["c"][key].most_common(3))
        out.append(f"<section class='pod'><h2>{label}</h2><div>{rows}</div></section>")
    cards, odd = awards(data, stats), odd_deaths(data, stats)
    out.append("</div><div class='cards'>")
    for name, winner, value, text in cards:
        out.append(f"<section class='card'><h2>{esc(name)}</h2><div class='line'>{who(winner)}<b>{esc(value)}</b></div><div class='note'>{esc(text)}</div></section>")
    out.append("</div>")
    if odd:
        out.append("<div class='odd'><h1>Notable deaths</h1><div class='deaths'>"
                   + "".join(f"<div><b>{who(name)}</b> {esc(text)}</div>" for name, text in odd) + "</div></div>")
    height = 270 + (len(cards) + 2) // 3 * (CARD_HEIGHT + 14) + (54 + (len(odd) + 1) // 2 * DEATH_HEIGHT if odd else 0) + 26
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


def write_awards(path: Path, events: list[Any], data: dict[str, Any], classes: dict[str, str], title: str, amount_index: dict[str, int]) -> Optional[Path]:
    """Write the page, and a PNG next to it when a browser is available. Returns the picture's path."""
    page, height = build_page(data, collect(events, data, amount_index), title, classes)
    path.write_text(page, encoding="utf-8")
    picture = path.with_suffix(".png")
    return picture if save_picture(path, picture, height) else None
