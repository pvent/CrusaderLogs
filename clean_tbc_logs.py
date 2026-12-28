#!/usr/bin/env python3
"""Reconstruct Warcraft Logs encounter boundaries for custom TBC 2.5.3 logs.

By default (--purge), retains only encounter windows plus the log
header/zone/map metadata. Use --full to preserve the complete source log.

This is an experimental parser for the observed custom-server format. It does
not assume ENCOUNTER_START/ENCOUNTER_END exist in the source log.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import io
import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

TIMESTAMP_RE = re.compile(r"^(\d{1,2}/\d{1,2} \d{2}:\d{2}:\d{2}\.\d{3})\s{2,}(.*)$")
CREATURE_GUID_RE = re.compile(r"^Creature-[^-]+-[^-]+-[^-]+-[^-]+-(\d+)-")
PET_GUID_RE = re.compile(r"^Pet-[^-]+-[^-]+-[^-]+-[^-]+-(\d+)-[^-]+$")
HOSTILE_OR_NEUTRAL_PREFIXES = (
    "SPELL_DAMAGE",
    "SPELL_MISSED",
    "SPELL_PERIODIC_DAMAGE",
    "SPELL_PERIODIC_MISSED",
    "SWING_",
    "RANGE_",
)

DEFAULT_LOG_DIR = Path(
    r"D:\Crusader-Storm_WoW_Client_v2.5.3\Crusader-Storm_WoW_2.5.3\_classic_\Logs"
)
LOG_PATTERN = "WoWCombatLog-*.txt"
PROCESSED_LOG_RE = re.compile(r"_(?:(?:purged|full)_(?:norm|nonorm)(?:_pets)?|purged|processed)$")

# Events that can be used as the initial pull candidate. A candidate must be
# followed by hard combat evidence within --confirm-window-seconds.
CANDIDATE_EVENTS = {
    "SPELL_CAST_SUCCESS", "SPELL_DAMAGE", "SPELL_MISSED",
    "SPELL_PERIODIC_DAMAGE", "SPELL_PERIODIC_MISSED",
    "RANGE_DAMAGE", "RANGE_MISSED", "SWING_DAMAGE", "SWING_MISSED",
    "DAMAGE_SHIELD", "DAMAGE_SPLIT", "ENVIRONMENTAL_DAMAGE",
}
HARD_COMBAT_EVENTS = {
    "SPELL_DAMAGE", "SPELL_MISSED", "SPELL_PERIODIC_DAMAGE",
    "SPELL_PERIODIC_MISSED", "RANGE_DAMAGE", "RANGE_MISSED",
    "SWING_DAMAGE", "SWING_MISSED", "DAMAGE_SHIELD", "DAMAGE_SPLIT",
    "ENVIRONMENTAL_DAMAGE",
}
# After a kill the same boss only counts again as a new spawn, and not within this time.
RESPAWN_SECONDS = 300.0

DEFAULT_DEFINITIONS: dict[str, Any] = {
    "schema_version": 1,
    "description": "Initial test definitions for the supplied custom TBC 2.5.3 log.",
    "encounters": [
        {
            "name": "High King Maulgar",
            "encounter_id": 649,
            "instance_id": 565,
            "zone_names": ["Gruul's Lair"],
            "start_targets": [18831, 18832, 18834, 18835, 18836],
            "members": [
                {"npc_id": 18831, "name": "High King Maulgar"},
                {"npc_id": 18832, "name": "Krosh Firehand"},
                {"npc_id": 18834, "name": "Olm the Summoner"},
                {"npc_id": 18835, "name": "Kiggler the Crazed"},
                {"npc_id": 18836, "name": "Blindeye the Seer"},
            ],
            "completion": {"type": "all_members_dead"},
        },
        {
            "name": "Gruul the Dragonkiller",
            "encounter_id": 650,
            "instance_id": 565,
            "zone_names": ["Gruul's Lair"],
            "start_targets": [19044],
            "members": [{"npc_id": 19044, "name": "Gruul the Dragonkiller"}],
            "completion": {"type": "all_members_dead"},
        },
    ],
}


@dataclass
class Event:
    line_number: int
    raw_line: str
    timestamp_text: Optional[str] = None
    timestamp: Optional[datetime] = None
    fields: Optional[list[str]] = None
    event_type: Optional[str] = None
    source_guid: str = ""
    source_name: str = ""
    dest_guid: str = ""
    dest_name: str = ""
    normalized_line: Optional[str] = None
    malformed_reason: Optional[str] = None

    @property
    def output_line(self) -> str:
        return self.normalized_line if self.normalized_line is not None else self.raw_line


@dataclass
class EncounterResult:
    name: str
    encounter_id: int
    instance_id: int
    start_index: int
    start_timestamp: datetime
    start_line_number: int
    end_index: Optional[int]
    end_timestamp: Optional[datetime]
    end_line_number: Optional[int]
    status: str
    completion_rule: str
    required_members: list[str]
    confirmed_deaths: list[dict[str, Any]]
    seen_member_guids: dict[str, list[str]]
    warnings: list[str]

    @property
    def completed(self) -> bool:
        return self.status == "completed"

    @property
    def duration_ms(self) -> Optional[int]:
        if self.end_timestamp is None:
            return None
        return int((self.end_timestamp - self.start_timestamp).total_seconds() * 1000)


def load_client_config(config_path: Optional[Path] = None) -> dict[str, Any]:
    """Load optional local config.json beside clean_tbc_logs.py for client/log paths."""
    path = config_path or Path(__file__).with_name("config.json")
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(
            f"Cannot read {path}: {exc}. In JSON, Windows paths need double backslashes or forward slashes."
        ) from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def find_companion_data(log_dirs: list[Path]) -> Optional[Path]:
    """Find the newest CrusaderLogTracker.lua under the client that owns one of these Logs folders."""
    matches = [
        path
        for log_dir in log_dirs
        for path in (log_dir.parent / "WTF" / "Account").glob("*/SavedVariables/CrusaderLogTracker.lua")
        if path.is_file()
    ]
    return max(matches, key=lambda path: path.stat().st_mtime) if matches else None


def resolve_log_dir(
    cli_log_dir: Optional[Path] = None,
    cli_wow_dir: Optional[Path] = None,
    config: Optional[dict[str, Any]] = None,
) -> Path:
    """Resolve the combat log directory from CLI flags, env vars, config.json, or default."""
    cfg = config if config is not None else load_client_config()
    if cli_log_dir is not None:
        return cli_log_dir
    if cli_wow_dir is not None:
        return cli_wow_dir / "_classic_" / "Logs"
    env_log_dir = os.environ.get("CRUSADER_LOG_DIR", "").strip()
    if env_log_dir:
        return Path(env_log_dir)
    env_wow_dir = os.environ.get("CRUSADER_WOW_DIR", "").strip()
    if env_wow_dir:
        return Path(env_wow_dir) / "_classic_" / "Logs"
    cfg_log_dir = str(cfg.get("log_dir", "")).strip()
    if cfg_log_dir:
        return Path(cfg_log_dir)
    cfg_wow_dir = str(cfg.get("wow_dir", "")).strip()
    if cfg_wow_dir:
        return Path(cfg_wow_dir) / "_classic_" / "Logs"
    return DEFAULT_LOG_DIR


def get_latest_combat_log(
    log_dir: Path = DEFAULT_LOG_DIR,
    pattern: str = LOG_PATTERN,
) -> Path:
    """Return the most recent matching combat log file."""
    if not log_dir.is_dir():
        raise FileNotFoundError(f"Combat log directory not found: {log_dir}")

    # Our own output lands in the same folder and matches the same pattern.
    matches = [
        p for p in log_dir.glob(pattern)
        if p.is_file() and not PROCESSED_LOG_RE.search(p.stem)
    ]
    if not matches:
        raise FileNotFoundError(f"No files matching '{pattern}' in {log_dir}")

    def sort_key(file_path: Path) -> tuple[float, str]:
        return (file_path.stat().st_mtime, file_path.name)

    return max(matches, key=sort_key)


def raid_date(moment: datetime, log_path: Path) -> datetime:
    """The log has no year: take the latest one that does not put the raid after the file's last change."""
    changed = datetime.fromtimestamp(log_path.stat().st_mtime)
    day = moment.replace(year=changed.year)
    return day.replace(year=changed.year - 1) if day > changed + timedelta(days=1) else day


def raid_id(start: datetime) -> str:
    """Name of one raid's folder and page. The first pull is part of it, so raids on one day stay apart
    and parsing the same log again updates the same raid."""
    return f"{start:%Y-%m-%d-%H%M%S}"


def build_output_path(
    input_path: Path,
    explicit_output: Optional[Path],
    purge_enabled: bool,
    normalize_names: bool,
    pet_rewrites: int,
    raid_day: Optional[datetime] = None,
) -> Path:
    """One folder per raid, next to the input log or in the given folder. A given file name is used as is."""
    if explicit_output is not None:
        if explicit_output.is_dir() or not explicit_output.suffix:
            target_dir = explicit_output
        else:
            return explicit_output
    else:
        target_dir = input_path.parent
    if raid_day is not None:
        return target_dir / f"Raid {raid_id(raid_day)}" / f"{raid_id(raid_day)}{input_path.suffix}"

    return target_dir / f"{input_path.stem}_clean{input_path.suffix}"


def parse_timestamp(text: str, current_day: Optional[datetime]) -> tuple[datetime, datetime]:
    # The log omits year. A stable synthetic year is sufficient for durations.
    parsed = datetime.strptime("2026/" + text, "%Y/%m/%d %H:%M:%S.%f")
    if current_day is not None and parsed < current_day - timedelta(hours=12):
        parsed += timedelta(days=1)
    return parsed, parsed


def parse_csv_payload(payload: str) -> list[str]:
    return next(csv.reader([payload], skipinitialspace=False))


def csv_payload(fields: list[str]) -> str:
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(fields)
    return stream.getvalue()


def extract_npc_id(guid: str) -> Optional[int]:
    match = CREATURE_GUID_RE.match(guid)
    if match:
        return int(match.group(1))
    # Some client builds may serialize creature GUIDs in a hexadecimal form.
    # This fallback is intentionally not guessed; those GUIDs remain name-matchable.
    return None


def extract_pet_entry_id(guid: str) -> Optional[str]:
    match = PET_GUID_RE.match(guid)
    return match.group(1) if match else None


def normalize_player_names(fields: list[str]) -> tuple[list[str], list[dict[str, str]]]:
    """Remove the server's observed trailing '-' suffix from Player GUID names."""
    changed: list[dict[str, str]] = []
    result = list(fields)
    # Standard source and destination unit columns in this combat-log format.
    for guid_index, name_index, role in ((1, 2, "source"), (5, 6, "destination")):
        if len(result) <= name_index or len(result) <= guid_index:
            continue
        guid = result[guid_index]
        name = result[name_index]
        if guid.startswith("Player-") and name.endswith("-") and name != "-":
            updated = name[:-1]
            changed.append({"role": role, "guid": guid, "before": name, "after": updated})
            result[name_index] = updated
    return result, changed


def pass_one_build_pet_registry(
    events: list[Event],
    known_owners: Optional[dict[str, dict[str, str]]] = None,
) -> dict[str, dict[str, str]]:
    """Map pets using companion data, summons, owner-only effects, summon proximity, and pet templates."""
    pet_to_owner: dict[str, dict[str, str]] = {guid: dict(owner) for guid, owner in (known_owners or {}).items()}
    pet_names: dict[str, set[str]] = {}
    first_seen_idx: dict[str, int] = {}

    for idx, event in enumerate(events):
        for guid, name in ((event.source_guid, event.source_name), (event.dest_guid, event.dest_name)):
            if guid.startswith("Pet-"):
                first_seen_idx.setdefault(guid, idx)
                if name and name != "Unknown":
                    pet_names.setdefault(guid, set()).add(name)

        if event.event_type in {"SPELL_SUMMON", "GHOST_SUMMON", "SPELL_CREATE"}:
            if event.source_guid.startswith("Player-") and event.dest_guid.startswith("Pet-"):
                pet_to_owner.setdefault(event.dest_guid, {
                    "guid": event.source_guid,
                    "name": event.source_name,
                })

    owner_link_events = {
        ("SPELL_AURA_APPLIED", "19574", "Bestial Wrath"),
        ("SPELL_AURA_APPLIED", "19577", "Intimidation"),
        ("SPELL_AURA_APPLIED", "27046", "Mend Pet"),
        ("SPELL_PERIODIC_HEAL", "27046", "Mend Pet"),
        ("SPELL_AURA_APPLIED", "1539", "Feed Pet Effect"),
        ("SPELL_ENERGIZE", "1539", "Feed Pet Effect"),
        ("SPELL_PERIODIC_ENERGIZE", "1539", "Feed Pet Effect"),
        ("SPELL_ENERGIZE", "34953", "Go for the Throat"),
        ("SPELL_AURA_APPLIED", "19028", "Soul Link"),
        ("SPELL_AURA_APPLIED", "25228", "Soul Link"),
        ("SPELL_SUMMON", "31687", "Summon Water Elemental"),
        ("SPELL_SUMMON", "33831", "Force of Nature"),
    }
    pet_owner_events = {
        ("SPELL_ENERGIZE", "34650", "Mana Leech"),
        ("SPELL_INSTAKILL", "18788", "Demonic Sacrifice"),
        ("SPELL_PERIODIC_HEAL", "24529", "Spirit Bond"),
    }
    for event in events:
        if event.fields is None or len(event.fields) <= 10:
            continue
        spell_event = (event.event_type, event.fields[9], event.fields[10])
        if (event.source_guid.startswith("Player-")
                and event.dest_guid.startswith("Pet-")
                and spell_event in owner_link_events):
            pet_to_owner.setdefault(event.dest_guid, {
                "guid": event.source_guid,
                "name": event.source_name,
            })
        elif (event.source_guid.startswith("Pet-")
              and event.dest_guid.startswith("Player-")
              and spell_event in pet_owner_events):
            pet_to_owner.setdefault(event.source_guid, {
                "guid": event.dest_guid,
                "name": event.dest_name,
            })

    # Generic buffs and heals are not ownership evidence: paladins bless other players' pets.

    # Summon-like SPELL_CAST_SUCCESS / SPELL_SUMMON proximity before a Pet- GUID first appears.
    summon_casts: list[tuple[int, Optional[datetime], str, str, str]] = []
    for idx, event in enumerate(events):
        if event.source_guid.startswith("Player-") and event.event_type in {"SPELL_SUMMON", "SPELL_CREATE", "SPELL_CAST_SUCCESS"}:
            spell_name = event.fields[10].lower() if event.fields and len(event.fields) > 10 else ""
            if event.event_type in {"SPELL_SUMMON", "SPELL_CREATE"} or any(
                kw in spell_name for kw in ("summon", "elemental", "treant", "force of nature", "guardian", "totem", "pet")
            ):
                summon_casts.append((idx, event.timestamp, event.source_guid, event.source_name, spell_name))

    for pet_guid, seen_idx in first_seen_idx.items():
        if pet_guid in pet_to_owner:
            continue
        pet_event = events[seen_idx]
        known_pet_names = {n.lower() for n in pet_names.get(pet_guid, set())}
        best_owner: Optional[dict[str, str]] = None
        best_delta = 5.0

        for cast_idx, cast_ts, owner_guid, owner_name, spell_name in reversed(summon_casts):
            if cast_idx > seen_idx:
                continue
            if seen_idx - cast_idx > 250:
                break
            if pet_event.timestamp and cast_ts:
                delta = (pet_event.timestamp - cast_ts).total_seconds()
                if 0.0 <= delta <= best_delta:
                    name_bonus = any(n and n in spell_name for n in known_pet_names)
                    if name_bonus or best_owner is None:
                        best_owner = {"guid": owner_guid, "name": owner_name}
                        if name_bonus:
                            best_delta = delta
                            break

        if best_owner is not None:
            pet_to_owner[pet_guid] = best_owner

    # Propagate across matching Pet template IDs (<entry_id>) and pet names.
    owners_by_entry_id: dict[str, set[tuple[str, str]]] = {}
    owners_by_pet_name: dict[str, set[tuple[str, str]]] = {}
    for pet_guid, owner in pet_to_owner.items():
        pair = (owner["guid"], owner["name"])
        entry_id = extract_pet_entry_id(pet_guid)
        if entry_id:
            owners_by_entry_id.setdefault(entry_id, set()).add(pair)
        for pname in pet_names.get(pet_guid, set()):
            owners_by_pet_name.setdefault(pname, set()).add(pair)

    for pet_guid in first_seen_idx:
        if pet_guid in pet_to_owner:
            continue
        entry_id = extract_pet_entry_id(pet_guid)
        if entry_id and len(owners_by_entry_id.get(entry_id, ())) == 1:
            owner_guid, owner_name = next(iter(owners_by_entry_id[entry_id]))
            pet_to_owner[pet_guid] = {"guid": owner_guid, "name": owner_name}
            continue
        for pname in pet_names.get(pet_guid, set()):
            if len(owners_by_pet_name.get(pname, ())) == 1:
                owner_guid, owner_name = next(iter(owners_by_pet_name[pname]))
                pet_to_owner[pet_guid] = {"guid": owner_guid, "name": owner_name}
                break

    return pet_to_owner


def replace_csv_fields(
    payload: str,
    replacements: dict[int, str],
    quoted_fields: Optional[set[int]] = None,
) -> str:
    """Replace selected CSV fields while leaving all other source text intact."""
    spans: list[tuple[int, int]] = []
    field_start = 0
    in_quotes = False
    index = 0
    while index < len(payload):
        character = payload[index]
        if character == '"':
            if in_quotes and index + 1 < len(payload) and payload[index + 1] == '"':
                index += 1
            else:
                in_quotes = not in_quotes
        elif character == "," and not in_quotes:
            spans.append((field_start, index))
            field_start = index + 1
        index += 1
    spans.append((field_start, len(payload)))

    quoted = quoted_fields or set()
    updated = payload
    for field_index, value in sorted(replacements.items(), reverse=True):
        if field_index >= len(spans):
            continue
        start, end = spans[field_index]
        formatted = json.dumps(value, ensure_ascii=False) if field_index in quoted else csv_payload([value])
        updated = updated[:start] + formatted + updated[end:]
    return updated


def rewrite_event_fields(
    event: Event,
    replacements: dict[int, str],
    quoted_fields: Optional[set[int]] = None,
) -> bool:
    """Rewrite specific CSV field indices on an Event and keep normalized_line in sync."""
    if event.fields is None:
        return False
    line = event.output_line
    line_body = line.rstrip("\r\n")
    line_ending = line[len(line_body):]
    match = TIMESTAMP_RE.match(line_body)
    fields = parse_csv_payload(match.group(2)) if match is not None else list(event.fields)
    if any(idx >= len(fields) for idx in replacements):
        return False
    for idx, value in replacements.items():
        fields[idx] = value
    event.fields = fields
    if 1 in replacements:
        event.source_guid = replacements[1]
    if 2 in replacements:
        event.source_name = replacements[2]
    if 5 in replacements:
        event.dest_guid = replacements[5]
    if 6 in replacements:
        event.dest_name = replacements[6]
    if match is not None:
        payload = replace_csv_fields(match.group(2), replacements, quoted_fields=quoted_fields)
        event.normalized_line = line_body[:match.start(2)] + payload + line_ending
    return True


def as_player_flags(flags: str) -> str:
    """Turn a pet/guardian/totem unit-flag value into its owner's: type and control become player."""
    try:
        value = int(flags, 16)
    except ValueError:
        return flags
    return hex((value & ~0xFF00) | 0x0500)


def is_player_controlled(flags: str) -> bool:
    try:
        return bool(int(flags, 16) & 0x100)
    except ValueError:
        return False


def rewrite_pet_events(event: Event, pet_to_owner: dict[str, dict[str, str]]) -> bool:
    """Replace a pet/totem event's source identity with its registered owner's."""
    owner = pet_to_owner.get(event.source_guid)
    if owner is None or event.fields is None or len(event.fields) <= 3:
        return False
    # A creature is only its owner's while a player controls it (e.g. until mind control ends).
    if not event.source_guid.startswith("Pet-") and not is_player_controlled(event.fields[3]):
        return False
    return rewrite_event_fields(
        event,
        {1: owner["guid"], 2: owner["name"], 3: as_player_flags(event.fields[3])},
        quoted_fields={2},
    )


def reconstruct_totem_summons(events: list[Event]) -> dict[str, Any]:
    """Emit synthetic SPELL_SUMMON lines linking Player totem casts to Creature totem GUIDs.

    Without SPELL_SUMMON, totems that only appear as targets (such as Grounding Totem eating a
    boss spell) show up under Unknown on Warcraft Logs.
    """
    already_summoned = {
        e.dest_guid for e in events
        if e.event_type == "SPELL_SUMMON" and e.dest_guid.startswith("Creature-")
    }
    recent_casts: list[dict[str, Any]] = []
    lines: dict[int, list[str]] = {}
    paired_guids: set[str] = set(already_summoned)
    summoned = 0

    for idx, event in enumerate(events):
        if event.timestamp is None or event.fields is None:
            continue
        f = event.fields
        if (
            event.event_type == "SPELL_CAST_SUCCESS"
            and event.source_guid.startswith("Player-")
            and len(f) > 11
            and "Totem" in f[10]
        ):
            recent_casts.append({
                "idx": idx, "ts": event.timestamp, "ts_text": event.timestamp_text or event.timestamp.strftime("%m/%d %H:%M:%S.%f")[:-3],
                "spell_id": f[9], "spell_name": f[10], "spell_school": f[11],
                "p_guid": event.source_guid, "p_name": event.source_name, "p_flags": f[3], "p_rflags": f[4],
                "paired": False,
            })
            continue

        for guid, name, fi, rfi in (
            (event.source_guid, event.source_name, 3, 4),
            (event.dest_guid, event.dest_name, 7, 8),
        ):
            if not (guid.startswith("Creature-") and "Totem" in name and guid not in paired_guids and len(f) > rfi):
                continue
            totem_base = re.sub(r"\s+[IVX]+$", "", name).strip()
            window = 45.0 if name == "Grounding Totem" else 120.0
            for cast in reversed(recent_casts):
                if cast["paired"]:
                    continue
                delta = (event.timestamp - cast["ts"]).total_seconds()
                if delta > window:
                    break
                if delta >= 0 and (cast["spell_name"] == name or cast["spell_name"].startswith(totem_base)):
                    cast["paired"] = True
                    paired_guids.add(guid)
                    payload = (
                        f'SPELL_SUMMON,{cast["p_guid"]},"{cast["p_name"]}",{cast["p_flags"]},{cast["p_rflags"]},'
                        f'{guid},"{name}",{f[fi]},{f[rfi]},{cast["spell_id"]},"{cast["spell_name"]}",{cast["spell_school"]}'
                    )
                    lines.setdefault(cast["idx"], []).append(f'{cast["ts_text"]}  {payload}\n')
                    summoned += 1
                    break
    return {"lines": lines, "summoned": summoned}


def pass_one_build_totem_registry(
    events: list[Event],
    window_seconds: float = 2.0,
) -> dict[str, dict[str, str]]:
    """Map Shaman totems (Creature- GUIDs) to the Player- who cast the matching totem spell."""
    recent_casts: list[tuple[datetime, str, str, str]] = []
    totem_to_owner: dict[str, dict[str, str]] = {}
    for event in events:
        if event.timestamp is None or event.fields is None:
            continue
        if (
            event.event_type == "SPELL_CAST_SUCCESS"
            and event.source_guid.startswith("Player-")
            and len(event.fields) > 10
            and "Totem" in event.fields[10]
        ):
            recent_casts.append((event.timestamp, event.fields[10], event.source_guid, event.source_name))
        elif (
            event.source_guid.startswith("Creature-")
            and "Totem" in event.source_name
            and event.source_guid not in totem_to_owner
        ):
            # Match against the most recent cast of a totem with matching prefix within window_seconds.
            totem_base = re.sub(r"\s+[IVX]+$", "", event.source_name).strip()
            for cast_time, spell_name, player_guid, player_name in reversed(recent_casts):
                delta = (event.timestamp - cast_time).total_seconds()
                if delta > window_seconds:
                    break
                if delta >= 0 and (spell_name == event.source_name or spell_name.startswith(totem_base)):
                    totem_to_owner[event.source_guid] = {"guid": player_guid, "name": player_name}
                    break
    return totem_to_owner


# Signature spells used to infer each player's TBC class and spec from combat logs.
CLASS_SIGNATURE_SPELLS: dict[str, dict[str, set[str]]] = {
    "Druid": {
        "Restoration": {"Lifebloom", "Tree of Life", "Swiftmend", "Wild Growth", "Regrowth", "Rejuvenation"},
        "Feral": {"Mangle (Bear)", "Mangle (Cat)", "Lacerate", "Swipe", "Shred", "Maul", "Ferocious Bite"},
        "Balance": {"Moonkin Form", "Starfire", "Wrath", "Insect Swarm", "Force of Nature"},
    },
    "Priest": {
        "Shadow": {"Vampiric Embrace", "Vampiric Touch", "Mind Flay", "Shadowform", "Mind Blast"},
        "Holy": {"Circle of Healing", "Prayer of Healing", "Greater Heal", "Renew", "Holy Nova"},
        "Discipline": {"Power Infusion", "Pain Suppression", "Power Word: Shield"},
    },
    "Paladin": {
        "Protection": {"Holy Shield", "Avenger's Shield", "Redoubt"},
        "Holy": {"Holy Shock", "Divine Illumination", "Holy Light", "Flash of Light"},
        "Retribution": {"Crusader Strike", "Seal of Command", "Sanctity Aura"},
    },
    "Warrior": {
        "Arms": {"Mortal Strike", "Sweeping Strikes"},
        "Fury": {"Bloodthirst", "Rampage", "Whirlwind"},
        "Protection": {"Shield Slam", "Devastate", "Revenge", "Last Stand"},
    },
    "Rogue": {
        "Combat": {"Blade Flurry", "Adrenaline Rush", "Sinister Strike"},
        "Assassination": {"Mutilate", "Cold Blood"},
        "Subtlety": {"Hemorrhage", "Shadowstep", "Preparation"},
    },
    "Hunter": {
        "Beast Mastery": {"Bestial Wrath", "Intimidation", "Kill Command"},
        "Marksmanship": {"Aimed Shot", "Silencing Shot", "Trueshot Aura"},
        "Survival": {"Scatter Shot", "Wyvern Sting", "Readiness"},
    },
    "Warlock": {
        "Destruction": {"Conflagrate", "Shadowfury", "Incinerate", "Shadowburn"},
        "Affliction": {"Unstable Affliction", "Dark Pact", "Seed of Corruption", "Curse of Agony"},
        "Demonology": {"Felguard", "Soul Link", "Demonic Sacrifice"},
    },
    "Shaman": {
        "Elemental": {"Elemental Mastery", "Totem of Wrath", "Lightning Bolt", "Chain Lightning"},
        "Enhancement": {"Stormstrike", "Shamanistic Rage", "Windfury Attack"},
        "Restoration": {"Chain Heal", "Earth Shield", "Lesser Healing Wave", "Healing Wave"},
    },
    "Mage": {
        "Fire": {"Pyroblast", "Dragon's Breath", "Blast Wave", "Fireball", "Scorch"},
        "Frost": {"Water Elemental", "Ice Barrier", "Frostbolt", "Ice Lance"},
        "Arcane": {"Arcane Power", "Presence of Mind", "Arcane Blast", "Arcane Missiles"},
    },
}

FERAL_INDICATORS = {"Mangle (Bear)", "Mangle (Cat)", "Lacerate", "Swipe", "Shred", "Maul"}


# Area buffs that this server logs with the recipient as the caster:
# aura name -> (class that provides it, spec that provides it if talent-only).
AREA_AURA_PROVIDERS: dict[str, tuple[str, Optional[str]]] = {
    "Leader of the Pack": ("Druid", "Feral"),
    "Tree of Life": ("Druid", "Restoration"),
    "Moonkin Aura": ("Druid", "Balance"),
    "Devotion Aura": ("Paladin", None),
    "Retribution Aura": ("Paladin", None),
    "Concentration Aura": ("Paladin", None),
    "Crusader Aura": ("Paladin", None),
    "Fire Resistance Aura": ("Paladin", None),
    "Frost Resistance Aura": ("Paladin", None),
    "Shadow Resistance Aura": ("Paladin", None),
    "Sanctity Aura": ("Paladin", "Retribution"),
    "Trueshot Aura": ("Hunter", "Marksmanship"),
    "Ferocious Inspiration": ("Hunter", "Beast Mastery"),
    "Unleashed Rage": ("Shaman", "Enhancement"),
    "Totem of Wrath": ("Shaman", "Elemental"),
    "Windfury Totem": ("Shaman", None),
    "Grace of Air": ("Shaman", None),
    "Wrath of Air Totem": ("Shaman", None),
    "Strength of Earth": ("Shaman", None),
    "Stoneskin": ("Shaman", None),
    "Mana Spring": ("Shaman", None),
    "Healing Stream": ("Shaman", None),
    "Blood Pact": ("Warlock", None),
    "Battle Shout": ("Warrior", None),
    "Commanding Shout": ("Warrior", None),
}
NULL_GUID = "0000000000000000"


def fix_misattributed_procs(
    events: list[Event],
    player_classes: dict[str, dict[str, Any]],
) -> dict[str, int]:
    """Give procs and area auras back to the player who provides them.

    The server logs these with the recipient as the source, which makes players look
    like they cast other classes' spells. When the provider cannot be determined, an
    aura's source is blanked rather than guessed.
    """
    counts = {
        "lifebloom_bloom_rewrites": 0, "earth_shield_rewrites": 0, "ilop_rewrites": 0,
        "area_aura_rewrites": 0, "area_aura_sources_blanked": 0,
    }
    flags_by_player: dict[str, str] = {}
    for event in events:
        if event.source_guid.startswith("Player-") and event.fields and len(event.fields) > 3:
            flags_by_player.setdefault(event.source_guid, event.fields[3])

    def providers(class_name: str, spec: Optional[str]) -> list[str]:
        same_class = [g for g, info in player_classes.items() if info["class"] == class_name]
        if spec is not None and len(same_class) > 1:
            return [g for g in same_class if player_classes[g]["spec"] == spec]
        return same_class

    def assign(event: Event, guid: str) -> bool:
        assert event.fields is not None
        return rewrite_event_fields(
            event,
            {1: guid, 2: player_classes[guid]["name"], 3: flags_by_player.get(guid, event.fields[3])},
            quoted_fields={2},
        )

    ferals = providers("Druid", "Feral")
    resto_shamans = providers("Shaman", "Restoration")
    lifebloom_by_target: dict[str, str] = {}
    earth_shield_by_target: dict[str, str] = {}
    last_caster: dict[str, str] = {}
    active: dict[tuple[str, str], Optional[str]] = {}

    for event in events:
        if event.fields is None or len(event.fields) <= 10 or not event.source_guid.startswith("Player-"):
            continue
        spell_id, spell_name, event_type = event.fields[9], event.fields[10], event.event_type or ""

        if event_type == "SPELL_CAST_SUCCESS":
            last_caster[spell_name] = event.source_guid
            if spell_id in {"974", "32593", "32594"} and player_classes.get(event.source_guid, {}).get("class") == "Shaman":
                earth_shield_by_target[event.dest_guid] = event.source_guid
        elif spell_id == "33763" and event_type.startswith(("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_PERIODIC_HEAL")):
            lifebloom_by_target[event.dest_guid] = event.source_guid
        elif spell_id == "33778" and event_type == "SPELL_HEAL":
            caster = lifebloom_by_target.get(event.dest_guid)
            if caster in player_classes and caster != event.source_guid and assign(event, caster):
                counts["lifebloom_bloom_rewrites"] += 1
        elif spell_id in {"974", "32593", "32594"} and event_type.startswith(("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_REMOVED_DOSE")):
            if player_classes.get(event.source_guid, {}).get("class") == "Shaman":
                earth_shield_by_target[event.dest_guid] = event.source_guid
        elif spell_id == "379" and event_type == "SPELL_HEAL":
            caster = earth_shield_by_target.get(event.dest_guid)
            if caster is None and len(resto_shamans) == 1:
                caster = resto_shamans[0]
            if caster in player_classes and caster != event.source_guid and assign(event, caster):
                counts["earth_shield_rewrites"] += 1
        elif spell_id == "34299" and event_type in {"SPELL_HEAL", "SPELL_PERIODIC_HEAL"}:
            if len(ferals) == 1 and event.source_guid != ferals[0] and assign(event, ferals[0]):
                counts["ilop_rewrites"] += 1
        elif spell_name in AREA_AURA_PROVIDERS and event_type.startswith("SPELL_AURA_"):
            class_name, spec = AREA_AURA_PROVIDERS[spell_name]
            if player_classes.get(event.source_guid, {}).get("class") == class_name:
                continue
            key = (event.dest_guid, spell_id)
            if event_type != "SPELL_AURA_APPLIED" and key in active:
                provider = active[key]  # keep applied/removed pairs consistent
            else:
                candidates = providers(class_name, spec)
                provider = last_caster.get(spell_name) or last_caster.get(spell_name + " Totem")
                if player_classes.get(provider or "", {}).get("class") != class_name:
                    provider = candidates[0] if len(candidates) == 1 else None
                active[key] = provider
            if provider is not None:
                if assign(event, provider):
                    counts["area_aura_rewrites"] += 1
            elif rewrite_event_fields(event, {1: NULL_GUID, 2: "nil", 3: "0x80000000", 4: "0x80000000"}):
                counts["area_aura_sources_blanked"] += 1

    return counts


TALENT_TREES: dict[str, tuple[str, str, str]] = {
    "Druid": ("Balance", "Feral", "Restoration"),
    "Hunter": ("Beast Mastery", "Marksmanship", "Survival"),
    "Mage": ("Arcane", "Fire", "Frost"),
    "Paladin": ("Holy", "Protection", "Retribution"),
    "Priest": ("Discipline", "Holy", "Shadow"),
    "Rogue": ("Assassination", "Combat", "Subtlety"),
    "Shaman": ("Elemental", "Enhancement", "Restoration"),
    "Warlock": ("Affliction", "Demonology", "Destruction"),
    "Warrior": ("Arms", "Fury", "Protection"),
}


def infer_player_classes(
    events: list[Event],
    companion_players: Optional[dict[str, list[dict[str, Any]]]] = None,
) -> dict[str, dict[str, Any]]:
    """Determine each player's class and spec: companion data first, else the spells they cast.

    Actual casts are used when there are any, because procs from trinkets, totems and
    other players' buffs also appear with the player as source.
    """
    casts: dict[str, dict[str, int]] = {}
    effects: dict[str, dict[str, int]] = {}
    names: dict[str, str] = {}
    for event in events:
        if not event.source_guid.startswith("Player-") or event.fields is None or len(event.fields) <= 10:
            continue
        names[event.source_guid] = event.source_name
        if event.event_type in {"SPELL_CAST_SUCCESS", "SPELL_CAST_START"}:
            bucket = casts.setdefault(event.source_guid, {})
        elif event.event_type in {"SPELL_DAMAGE", "SPELL_HEAL", "SPELL_PERIODIC_HEAL"}:
            bucket = effects.setdefault(event.source_guid, {})
        else:
            continue
        bucket[event.fields[10]] = bucket.get(event.fields[10], 0) + 1

    results: dict[str, dict[str, Any]] = {}
    for guid, name in sorted(names.items()):
        spec_scores: dict[str, dict[str, int]] = {}
        for counts in (casts.get(guid, {}), effects.get(guid, {})):
            for class_name, specs in CLASS_SIGNATURE_SPELLS.items():
                scores = {spec: sum(counts.get(s, 0) for s in spells) for spec, spells in specs.items()}
                if any(scores.values()):
                    spec_scores[class_name] = scores
            if spec_scores:
                break
        totals = {class_name: sum(scores.values()) for class_name, scores in spec_scores.items()}
        best_class = max(totals, key=lambda c: totals[c]) if totals else "Unknown"
        source = "spells"

        records = (companion_players or {}).get(guid)
        if records:
            best_class, source = records[-1]["class"], "companion"
        scores = spec_scores.get(best_class, {})
        best_spec = max(scores, key=lambda s: scores[s]) if scores else "Unknown"
        if records and best_class in TALENT_TREES:
            talents = next((r["talents"] for r in reversed(records) if any(r["talents"])), None)
            if talents:
                best_spec = TALENT_TREES[best_class][talents.index(max(talents))]

        results[guid] = {
            "name": name, "class": best_class, "spec": best_spec, "source": source,
            "cross_class_anomalies": {c: n for c, n in totals.items() if c != best_class},
        }
    return results


DAMAGE_AMOUNT_FIELD_INDEX: dict[str, int] = {
    "SWING_DAMAGE": 25,
    "ENVIRONMENTAL_DAMAGE": 26,
    "SPELL_DAMAGE": 28,
    "SPELL_PERIODIC_DAMAGE": 28,
    "RANGE_DAMAGE": 28,
    "DAMAGE_SHIELD": 28,
    "DAMAGE_SPLIT": 28,
}


def reconstruct_overhealing(
    events: list[Event],
    encounters: list[EncounterResult],
    use_self_damage_heuristics: bool = True,
    out_of_combat_reset_seconds: float = 15.0,
    player_max_hp: Optional[dict[str, int]] = None,
) -> dict[str, Any]:
    """Track per-unit HP deficit (missing_hp) and populate overhealing (field 30) on heals.

    If player_max_hp is provided (mapping GUID or player name -> max HP), also writes
    ACL infoGUID, currentHP and maxHP on heal/damage events for those units.
    """
    encounter_start_indices = {enc.start_index for enc in encounters}
    # Pre-index unit deaths by timestamp window to detect Shadow Word: Death kills.
    death_times_by_guid: dict[str, list[datetime]] = {}
    for event in events:
        if event.event_type == "UNIT_DIED" and event.timestamp is not None and event.dest_guid:
            death_times_by_guid.setdefault(event.dest_guid, []).append(event.timestamp)

    deficit: dict[str, int] = {}
    last_damage_time: dict[str, datetime] = {}
    unit_stats: dict[str, dict[str, Any]] = {}
    healer_stats: dict[str, dict[str, int]] = {}
    rewritten_heals = 0
    preserved_heals = 0
    swing_landed_lines: dict[int, str] = {}
    max_hp_map = player_max_hp or {}

    def _get_unit(guid: str, name: str) -> dict[str, Any]:
        item = unit_stats.setdefault(guid, {
            "name": name,
            "damage_taken": 0,
            "raw_healing_received": 0,
            "effective_healing_received": 0,
            "overhealing_received": 0,
            "max_deficit_seen": 0,
            "death_deficit_estimates": [],
        })
        if name and not item["name"]:
            item["name"] = name
        return item

    def _acl_hp_fields(event: Event, guid: str, name: str) -> dict[int, str]:
        """ACL columns for the target's estimated HP, or nothing if unknown or already filled."""
        max_hp = _resolve_max_hp(guid, name)
        base, role = ACL_EVENT_BASE_INDEX[event.event_type or ""]
        if role != "dest":
            return {}
        if max_hp is None or event.fields is None or len(event.fields) <= base + 3 or event.fields[base + 3] != "0":
            return {}
        return {
            base: guid,
            base + 2: str(max(0, max_hp - deficit.get(guid, 0))),
            base + 3: str(max_hp),
        }

    def _resolve_max_hp(guid: str, name: str) -> Optional[int]:
        if guid in max_hp_map:
            return int(max_hp_map[guid])
        if name in max_hp_map:
            return int(max_hp_map[name])
        return None

    for idx, event in enumerate(events):
        if event.event_type in {"ZONE_CHANGE", "MAP_CHANGE"} or idx in encounter_start_indices:
            deficit.clear()
            last_damage_time.clear()

        if event.fields is None or event.timestamp is None:
            continue

        et = event.event_type
        dst = event.dest_guid
        src = event.source_guid

        if et in DAMAGE_AMOUNT_FIELD_INDEX:
            amt_idx = DAMAGE_AMOUNT_FIELD_INDEX[et]
            if len(event.fields) > amt_idx:
                try:
                    amt = int(event.fields[amt_idx])
                except ValueError:
                    amt = 0
                if amt > 0 and (dst.startswith("Player-") or dst.startswith("Pet-")):
                    prev_dmg = last_damage_time.get(dst)
                    if (
                        out_of_combat_reset_seconds > 0
                        and prev_dmg is not None
                        and (event.timestamp - prev_dmg).total_seconds() >= out_of_combat_reset_seconds
                    ):
                        deficit[dst] = 0
                    deficit[dst] = deficit.get(dst, 0) + amt
                    last_damage_time[dst] = event.timestamp
                    u = _get_unit(dst, event.dest_name)
                    u["damage_taken"] += amt
                    if deficit[dst] > u["max_deficit_seen"]:
                        u["max_deficit_seen"] = deficit[dst]

                    acl_fields = _acl_hp_fields(event, dst, event.dest_name)
                    if acl_fields:
                        rewrite_event_fields(event, acl_fields)
                    max_hp = _resolve_max_hp(dst, event.dest_name)
                    if et == "SWING_DAMAGE" and max_hp is not None:
                        # SWING_DAMAGE describes the attacker; the target's HP goes on the LANDED line.
                        landed = swing_landed_line(event, (max(0, max_hp - deficit[dst]), max_hp, -1, 0, 0))
                        if landed is not None:
                            swing_landed_lines[idx] = landed

                # Shadow Word: Death (32996) backlash heuristic when server omits self-damage.
                if (
                    use_self_damage_heuristics
                    and et == "SPELL_DAMAGE"
                    and len(event.fields) > 10
                    and event.fields[9] == "32996"
                    and src.startswith("Player-")
                    and amt > 0
                ):
                    target_died = any(
                        0.0 <= (dt - event.timestamp).total_seconds() <= 0.25
                        for dt in death_times_by_guid.get(dst, ())
                    )
                    if not target_died:
                        deficit[src] = deficit.get(src, 0) + amt
                        last_damage_time[src] = event.timestamp
                        u = _get_unit(src, event.source_name)
                        u["damage_taken"] += amt
                        if deficit[src] > u["max_deficit_seen"]:
                            u["max_deficit_seen"] = deficit[src]

        elif use_self_damage_heuristics and et == "SPELL_ENERGIZE" and len(event.fields) > 28 and dst.startswith("Player-"):
            spell_id = event.fields[9]
            if spell_id == "31818":  # Life Tap
                try:
                    hp_cost = int(round(float(event.fields[28]) / 1.2))
                except ValueError:
                    hp_cost = 0
                if hp_cost > 0:
                    deficit[dst] = deficit.get(dst, 0) + hp_cost
                    last_damage_time[dst] = event.timestamp
                    u = _get_unit(dst, event.dest_name)
                    u["damage_taken"] += hp_cost
                    if deficit[dst] > u["max_deficit_seen"]:
                        u["max_deficit_seen"] = deficit[dst]
            elif spell_id == "2687":  # Bloodrage
                hp_cost = 270
                deficit[dst] = deficit.get(dst, 0) + hp_cost
                last_damage_time[dst] = event.timestamp
                u = _get_unit(dst, event.dest_name)
                u["damage_taken"] += hp_cost
                if deficit[dst] > u["max_deficit_seen"]:
                    u["max_deficit_seen"] = deficit[dst]

        elif et == "UNIT_DIED":
            if dst in deficit:
                if deficit[dst] > 0:
                    _get_unit(dst, event.dest_name)["death_deficit_estimates"].append(deficit[dst])
                deficit[dst] = 0
                last_damage_time.pop(dst, None)

        elif et in {"SPELL_HEAL", "SPELL_PERIODIC_HEAL"} and len(event.fields) > 30:
            if not (dst.startswith("Player-") or dst.startswith("Pet-")):
                continue
            try:
                amt = int(event.fields[28])
                existing_oh = int(event.fields[30])
            except ValueError:
                continue

            prev_dmg = last_damage_time.get(dst)
            if (
                out_of_combat_reset_seconds > 0
                and prev_dmg is not None
                and (event.timestamp - prev_dmg).total_seconds() >= out_of_combat_reset_seconds
            ):
                deficit[dst] = 0

            if existing_oh > 0:
                overheal = existing_oh
                effective = max(0, amt - overheal)
                deficit[dst] = max(0, deficit.get(dst, 0) - effective)
                preserved_heals += 1
            else:
                cur_deficit = deficit.get(dst, 0)
                effective = min(amt, cur_deficit)
                overheal = amt - effective
                deficit[dst] = cur_deficit - effective
                replacements: dict[int, str] = {30: str(overheal), **_acl_hp_fields(event, dst, event.dest_name)}
                if rewrite_event_fields(event, replacements):
                    rewritten_heals += 1

            u = _get_unit(dst, event.dest_name)
            u["raw_healing_received"] += amt
            u["effective_healing_received"] += effective
            u["overhealing_received"] += overheal

            h = healer_stats.setdefault(event.source_name or src, {
                "raw_healing": 0, "effective_healing": 0, "overhealing": 0,
            })
            h["raw_healing"] += amt
            h["effective_healing"] += effective
            h["overhealing"] += overheal

    total_raw = sum(h["raw_healing"] for h in healer_stats.values())
    total_eff = sum(h["effective_healing"] for h in healer_stats.values())
    total_oh = sum(h["overhealing"] for h in healer_stats.values())
    for h in healer_stats.values():
        h["overheal_pct"] = round(100.0 * h["overhealing"] / h["raw_healing"], 2) if h["raw_healing"] else 0.0

    return {
        "swing_landed_lines": swing_landed_lines,
        "heals_rewritten": rewritten_heals,
        "heals_preserved": preserved_heals,
        "total_raw_healing": total_raw,
        "total_effective_healing": total_eff,
        "total_overhealing": total_oh,
        "overall_overheal_pct": round(100.0 * total_oh / total_raw, 2) if total_raw else 0.0,
        "healers": dict(sorted(healer_stats.items(), key=lambda kv: -kv[1]["raw_healing"])),
        "player_hp_tracking": {
            guid: data for guid, data in sorted(unit_stats.items(), key=lambda kv: kv[1]["name"])
            if guid.startswith("Player-")
        },
    }


# Shields that absorb damage: name or spell ID -> (seconds it can last, damage schools it covers).
ANY_SCHOOL = 0x7F
ABSORB_SHIELDS: dict[str, tuple[int, int]] = {
    "Fire Ward": (30, 0x04), "Frost Ward": (30, 0x10), "Shadow Ward": (30, 0x20),
    "28511": (3600, 0x04), "17543": (3600, 0x04), "28512": (3600, 0x10), "17544": (3600, 0x10),
    "28513": (3600, 0x08), "17546": (3600, 0x08), "28537": (3600, 0x20), "17548": (3600, 0x20),
    "28536": (3600, 0x40), "17549": (3600, 0x40), "28538": (3600, 0x02),
    "Blade Turning": (30, ANY_SCHOOL), "Power Word: Shield": (30, ANY_SCHOOL),
    "Sacrifice": (30, ANY_SCHOOL), "Arcane Barrier": (30, ANY_SCHOOL),
    "Ice Barrier": (60, ANY_SCHOOL), "Mana Shield": (60, ANY_SCHOOL),
}
SHIELD_ORDER = {key: order for order, key in enumerate(ABSORB_SHIELDS)}
SHIELD_CAP_PER_HIT = {"Blade Turning": 200}


def reconstruct_absorbs(events: list[Event]) -> dict[str, Any]:
    """Build the SPELL_ABSORBED lines this server never writes, so shields count for their caster.

    Damage and miss events hold the absorbed amount but not the shield. The shield is the one active
    on the target; with several, school wards go first. Absorbs without a visible shield stay uncredited.
    """
    active: dict[str, dict[str, tuple[datetime, list[str], list[str]]]] = {}
    lines: dict[int, list[str]] = {}
    casters: dict[str, int] = {}
    credited = uncredited = shared = 0

    def unit(guid: str, name: str, flags: str, raid_flags: str) -> str:
        return f"{guid},{'nil' if name == 'nil' else json.dumps(name, ensure_ascii=False)},{flags},{raid_flags}"

    def current_fields(event: Event) -> list[str]:
        match = TIMESTAMP_RE.match(event.output_line.rstrip("\r\n"))
        return parse_csv_payload(match.group(2)) if match else list(event.fields or [])

    for idx, event in enumerate(events):
        et, fields = event.event_type or "", event.fields
        if fields is None or event.timestamp is None:
            continue
        if et == "SPELL_ABSORBED":
            return {"lines": {}, "credited": 0, "uncredited": 0, "shared": 0, "casters": {}, "already_logged": True}
        if not event.dest_guid.startswith("Player-"):
            continue
        if et in {"SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_REMOVED"} and len(fields) > 11:
            key = fields[9] if fields[9] in ABSORB_SHIELDS else fields[10]
            if key not in ABSORB_SHIELDS:
                continue
            if et == "SPELL_AURA_REMOVED":
                active.get(event.dest_guid, {}).pop(key, None)
            else:
                now = current_fields(event)
                active.setdefault(event.dest_guid, {})[key] = (event.timestamp, now[1:5], now[9:12])
            continue

        swing = et.startswith("SWING_")
        amount = dealt = 0
        try:
            if et in DAMAGE_AMOUNT_FIELD_INDEX and et != "ENVIRONMENTAL_DAMAGE":
                base = DAMAGE_AMOUNT_FIELD_INDEX[et]
                if len(fields) > base + 6:
                    dealt, amount = max(0, int(fields[base])), int(fields[base + 6])
                    school = int(fields[base + 3])
            elif et.endswith("_MISSED"):
                base = 9 if swing else 12
                if len(fields) > base + 2 and fields[base] == "ABSORB":
                    amount = int(fields[base + 2])
                    school = 1 if swing else int(fields[11], 0)
        except ValueError:
            continue
        if amount <= 0:
            continue

        shields = sorted(
            (SHIELD_ORDER[key], key, data) for key, data in active.get(event.dest_guid, {}).items()
            if (event.timestamp - data[0]).total_seconds() <= ABSORB_SHIELDS[key][0] + 1 and ABSORB_SHIELDS[key][1] & school
        )
        if not shields:
            uncredited += amount
            continue
        shared += len(shields) > 1
        now, left, total = current_fields(event), amount, amount + dealt
        prefix = unit(*now[1:5]) + "," + unit(*now[5:9])
        if not swing:
            prefix += f",{now[9]},{json.dumps(now[10], ensure_ascii=False)},{now[11]}"
        for position, (_, key, (_, caster, spell)) in enumerate(shields):
            last = position == len(shields) - 1
            part = min(left, SHIELD_CAP_PER_HIT.get(key, left))
            if part <= 0:
                break
            lines.setdefault(idx, []).append(
                f"{event.timestamp_text}  SPELL_ABSORBED,{prefix},{unit(*caster)},"
                f"{spell[0]},{json.dumps(spell[1], ensure_ascii=False)},{spell[2]},{part},{total},nil\n")
            name = caster[1]
            casters[name] = casters.get(name, 0) + part
            credited += part
            left -= part
            if last:
                uncredited += left
    return {"lines": lines, "credited": credited, "uncredited": uncredited, "shared": shared,
            "casters": dict(sorted(casters.items(), key=lambda kv: -kv[1])), "already_logged": False}


# Version 1 stored one sample per string, version 2 joins many with ";".
COMPANION_SAMPLE_RE = re.compile(
    r'(?<=[";])(\d{1,2}/\d{1,2} \d{2}:\d{2}:\d{2}\.\d{3}),([^",;]+),(\d+),(\d+),(-?\d+),(\d+),(\d+)(?=[";])'
)
COMPANION_PLAYER_RE = re.compile(r'"P2~([^"]*)"')
# Mind-controlled and enslaved units keep their Creature- GUID while someone owns them.
COMPANION_PET_RE = re.compile(r'\["((?:Pet|Creature|Vehicle)-[^"]+)"\]\s*=\s*"([^"~]+)~([^"]*)"')


def load_companion_players(path: Path) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, str]]]:
    """Load class/talent/gear records per player and pet owners from CrusaderLogTracker.lua."""
    players: dict[str, list[dict[str, Any]]] = {}
    if path.suffix.lower() == ".json":
        return players, {}
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    current_day: Optional[datetime] = None
    for match in COMPANION_PLAYER_RE.finditer(text):
        parts = match.group(1).split("~")
        if len(parts) != 10:
            continue
        when, guid, name, class_token, race, level, faction, talents, stats, gear_text = parts
        timestamp, current_day = parse_timestamp(when, current_day)
        gear: dict[int, dict[str, Any]] = {}
        for item in filter(None, gear_text.split(";")):
            slot, item_id, item_level, enchant, gems = item.split(":")
            gear[int(slot)] = {
                "item_id": int(item_id), "item_level": int(item_level), "enchant": int(enchant),
                "gems": [tuple(int(x) for x in gem.split(".")) for gem in filter(None, gems.split(","))],
            }
        players.setdefault(guid, []).append({
            "timestamp": timestamp, "name": name.rstrip("-"), "class": class_token.capitalize(),
            "race": race, "level": int(level), "faction": faction,
            "talents": [int(x) for x in talents.split("/")],
            "stats": [int(x) for x in stats.split("/")], "gear": gear,
        })
    pets = {
        pet: {"guid": owner, "name": name.rstrip("-")}
        for pet, owner, name in COMPANION_PET_RE.findall(text)
    }
    return players, pets


COMPANION_INSTANCE_RE = re.compile(r'"I1~([^~"]*)~(\d+)~(\d+)~([^~"]*)~([^~"]*)~(\d+)"')


def load_companion_instances(path: Path) -> list[dict[str, Any]]:
    """Raids and dungeons with the difficulty ID the game itself reported."""
    if path.suffix.lower() == ".json":
        return []
    return [
        {"timestamp": when, "instance_id": int(instance), "difficulty_id": int(difficulty), "difficulty": label, "name": name, "max_players": int(size)}
        for when, instance, difficulty, label, name, size in COMPANION_INSTANCE_RE.findall(path.read_text(encoding="utf-8-sig", errors="replace"))
    ]


def format_combatant_info(guid: str, records: list[dict[str, Any]], at: datetime) -> Optional[str]:
    """Build a COMBATANT_INFO payload (Classic Era layout) from the gear known at a pull.

    Uses the last inspected record before the pull, or the first one after it.
    If that record is missing slots (e.g. an early partial inspect), fills gaps
    from the nearest more-complete record for the same player.
    """
    detailed = [r for r in records if r["gear"]]
    if not detailed:
        return None
    record = next((r for r in reversed(detailed) if r["timestamp"] <= at), detailed[0])
    merged_gear = dict(record["gear"])
    if len(merged_gear) < 19:
        others = sorted(
            (r for r in detailed if r is not record),
            key=lambda r: (abs((r["timestamp"] - at).total_seconds()), -len(r["gear"])),
        )
        for other in others:
            for slot, item in other["gear"].items():
                if slot not in merged_gear:
                    merged_gear[slot] = item
                elif merged_gear[slot]["item_id"] == item["item_id"] and merged_gear[slot]["item_level"] == 0 and item["item_level"] > 0:
                    merged_gear[slot] = item
            if len(merged_gear) >= 19:
                break
    items = []
    for slot in range(1, 20):
        item = merged_gear.get(slot)
        if item is None:
            items.append("(0,0,(),(),())")
            continue
        enchant = f"({item['enchant']},0,0)" if item["enchant"] else "()"
        gems = ",".join(str(value) for gem in item["gems"] for value in gem)
        items.append(f"({item['item_id']},{item['item_level']},{enchant},(),({gems}))")
    *attributes, armor = record["stats"]
    values = [
        "COMBATANT_INFO", guid, 1 if record["faction"] == "Alliance" else 0,
        *attributes, *([0] * 15), armor, 0,
        "(" + ",".join(str(t) for t in record["talents"]) + ")", "()",
        "[" + ",".join(items) + "]", "[]", 0, 0, "()",
    ]
    return ",".join(str(value) for value in values)


ACL_EVENT_BASE_INDEX: dict[str, tuple[int, str]] = {
    "SWING_DAMAGE": (9, "source"),
    "ENVIRONMENTAL_DAMAGE": (9, "dest"),
    "SPELL_DAMAGE": (12, "dest"),
    "SPELL_PERIODIC_DAMAGE": (12, "dest"),
    "RANGE_DAMAGE": (12, "dest"),
    "DAMAGE_SHIELD": (12, "dest"),
    "DAMAGE_SPLIT": (12, "dest"),
    "SPELL_HEAL": (12, "dest"),
    "SPELL_PERIODIC_HEAL": (12, "dest"),
    "SPELL_ENERGIZE": (12, "dest"),
    "SPELL_PERIODIC_ENERGIZE": (12, "dest"),
    "SPELL_CAST_SUCCESS": (12, "source"),
}


def load_companion_snapshots(path: Path) -> dict[str, tuple[list[float], list[tuple[int, int, int, int, int]]]]:
    """Load HP & Resource snapshots from CrusaderLogTracker.lua SavedVariables (or JSON).

    Returns {guid: (sorted_epoch_seconds, [(hp, max_hp, power_type, power, max_power), ...])}.
    """
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    raw_by_guid: dict[str, list[tuple[float, tuple[int, int, int, int, int]]]] = {}
    current_day: Optional[datetime] = None

    if path.suffix.lower() == ".json":
        records = json.loads(text)
        for rec in records:
            ts, current_day = parse_timestamp(rec["timestamp"], current_day)
            raw_by_guid.setdefault(rec["guid"], []).append((
                ts.timestamp(),
                (
                    int(rec["hp"]), int(rec["max_hp"]),
                    int(rec.get("power_type", -1)), int(rec.get("power", 0)), int(rec.get("max_power", 0)),
                ),
            ))
    else:
        last_ts_by_guid: dict[str, float] = {}
        for match in COMPANION_SAMPLE_RE.finditer(text):
            ts_text, guid, hp, max_hp, ptype, power, max_power = match.groups()
            ts, current_day = parse_timestamp(ts_text, current_day)
            epoch = ts.timestamp()
            prev = last_ts_by_guid.get(guid)
            # v1 addon timestamps could drift backwards by <1s; preserve write order
            if prev is not None and 0 < prev - epoch <= 1.5:
                epoch = prev + 0.001
            last_ts_by_guid[guid] = epoch
            raw_by_guid.setdefault(guid, []).append((
                epoch,
                (int(hp), int(max_hp), int(ptype), int(power), int(max_power)),
            ))

    indexed: dict[str, tuple[list[float], list[tuple[int, int, int, int, int]]]] = {}
    for guid, items in raw_by_guid.items():
        items.sort(key=lambda x: x[0])
        indexed[guid] = ([x[0] for x in items], [x[1] for x in items])
    return indexed


def swing_landed_line(event: Event, state: tuple[int, int, int, int, int]) -> Optional[str]:
    """SWING_DAMAGE_LANDED copy of a SWING_DAMAGE event, describing the target instead of the attacker."""
    base = ACL_EVENT_BASE_INDEX["SWING_DAMAGE"][0]
    line = event.output_line.rstrip("\r\n")
    match = TIMESTAMP_RE.match(line)
    if match is None or event.fields is None or len(event.fields) <= base + 9:
        return None
    hp, max_hp, power_type, power, max_power = state
    payload = replace_csv_fields(match.group(2), {
        0: "SWING_DAMAGE_LANDED", base: event.dest_guid,
        base + 2: str(hp), base + 3: str(max_hp),
        base + 7: str(power_type), base + 8: str(power), base + 9: str(max_power),
    })
    return line[:match.start(2)] + payload + "\n"


def merge_companion_acl_data(
    events: list[Event],
    snapshots: dict[str, tuple[list[float], list[tuple[int, int, int, int, int]]]],
    max_delta_seconds: float = 15.0,
) -> dict[str, Any]:
    """Populate ACL infoGUID, HP, and Resource fields from optional companion addon snapshots.

    The addon records changes, so a sample stays valid until the next one: use the latest
    sample before the event, up to max_delta_seconds old, else one at most a second after it.
    """
    events_enriched = 0
    matched_guids: set[str] = set()
    inferred_max_hp: dict[str, int] = {}
    swing_landed_lines: dict[int, str] = {}

    for guid, (_, values) in snapshots.items():
        if values:
            max_hps = sorted(v[1] for v in values)
            inferred_max_hp[guid] = max_hps[len(max_hps) // 2]

    def _lookup_snapshot(guid: str, ev_ts: float) -> Optional[tuple[int, int, int, int, int]]:
        if not guid or guid not in snapshots:
            return None
        times, values = snapshots[guid]
        pos = bisect.bisect_right(times, ev_ts)
        if pos > 0 and ev_ts - times[pos - 1] <= max_delta_seconds:
            return values[pos - 1]
        if pos < len(times) and times[pos] - ev_ts <= min(1.0, max_delta_seconds):
            return values[pos]
        return None

    for idx, event in enumerate(events):
        if event.timestamp is None or event.fields is None or event.event_type not in ACL_EVENT_BASE_INDEX:
            continue
        acl_base, role = ACL_EVENT_BASE_INDEX[event.event_type]
        if len(event.fields) <= acl_base + 9:
            continue
        ev_ts = event.timestamp.timestamp()
        target_guid = event.source_guid if role == "source" else event.dest_guid
        snap = _lookup_snapshot(target_guid, ev_ts)
        if snap is not None:
            hp, max_hp, ptype, power, max_power = snap
            replacements = {
                acl_base: target_guid,
                acl_base + 2: str(hp),
                acl_base + 3: str(max_hp),
                acl_base + 7: str(ptype),
                acl_base + 8: str(power),
                acl_base + 9: str(max_power),
            }
            if rewrite_event_fields(event, replacements):
                events_enriched += 1
                matched_guids.add(target_guid)

        # For SWING_DAMAGE, emit a matching SWING_DAMAGE_LANDED line carrying the destination's ACL block.
        if event.event_type == "SWING_DAMAGE" and event.dest_guid:
            dest_snap = _lookup_snapshot(event.dest_guid, ev_ts)
            if dest_snap is not None:
                landed = swing_landed_line(event, dest_snap)
                if landed is not None:
                    swing_landed_lines[idx] = landed
                    matched_guids.add(event.dest_guid)

    sample_times = [t for times, _ in snapshots.values() for t in (times[0], times[-1])]
    event_times = [e.timestamp for e in events if e.timestamp is not None]
    return {
        "log_range": [str(min(event_times)), str(max(event_times))] if event_times else None,
        "companion_range": (
            [str(datetime.fromtimestamp(min(sample_times))), str(datetime.fromtimestamp(max(sample_times)))]
            if sample_times else None
        ),
        "events_enriched": events_enriched,
        "swing_landed_emitted": len(swing_landed_lines),
        "swing_landed_lines": swing_landed_lines,
        "units_in_companion": len(snapshots),
        "units_matched": len(matched_guids),
        "inferred_max_hp": inferred_max_hp,
    }


def parse_log(
    path: Optional[Path] = None,
    normalize_names: bool = False,
    verbose_diagnostics: bool = False,
    companion_players: Optional[dict[str, list[dict[str, Any]]]] = None,
    companion_pets: Optional[dict[str, dict[str, str]]] = None,
) -> tuple[list[Event], dict[str, Any]]:
    log_path = path if path is not None else get_latest_combat_log()
    events: list[Event] = []
    diagnostics: dict[str, Any] = {
        "input": str(log_path),
        "lines_total": 0,
        "timestamped_events": 0,
        "malformed_lines": [],
        "unrecognized_event_types": {},
        "name_changes": [],
        "zone_changes": [],
        "headers": [],
    }
    current_day: Optional[datetime] = None
    known_types: set[str] = set()

    with log_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as handle:
        for line_number, raw in enumerate(handle, 1):
            diagnostics["lines_total"] += 1
            line = raw.rstrip("\r\n")
            match = TIMESTAMP_RE.match(line)
            if not match:
                events.append(Event(line_number=line_number, raw_line=raw))
                if any(token in line for token in ("COMBAT_LOG_VERSION", "ZONE_CHANGE", "MAP_CHANGE")):
                    diagnostics["headers"].append(line)
                continue

            timestamp_text, payload = match.groups()
            try:
                timestamp, current_day = parse_timestamp(timestamp_text, current_day)
                fields = parse_csv_payload(payload)
                if not fields:
                    raise ValueError("empty CSV record")
            except Exception as exc:
                event = Event(
                    line_number, raw, timestamp_text=timestamp_text,
                    malformed_reason=f"CSV/timestamp parse error: {exc}",
                )
                events.append(event)
                diagnostics["malformed_lines"].append({"line": line_number, "reason": event.malformed_reason})
                continue

            event_type = fields[0]
            known_types.add(event_type)
            source_guid = fields[1] if len(fields) > 1 else ""
            source_name = fields[2] if len(fields) > 2 else ""
            dest_guid = fields[5] if len(fields) > 5 else ""
            dest_name = fields[6] if len(fields) > 6 else ""

            normalized_line = None
            if normalize_names:
                normalized_fields, changes = normalize_player_names(fields)
                if changes:
                    # Replace only the two player-name columns in the original
                    # serialized line. This preserves the server's exact CSV
                    # quoting, spacing, field order and all unknown extra fields.
                    normalized_line = raw
                    for change in changes:
                        needle = f'{change["guid"]},{json.dumps(change["before"], ensure_ascii=False)},'
                        replacement = f'{change["guid"]},{json.dumps(change["after"], ensure_ascii=False)},'
                        if needle in normalized_line:
                            normalized_line = normalized_line.replace(needle, replacement, 1)
                        else:
                            # Defensive fallback for an unusual unquoted name.
                            plain_needle = f'{change["guid"]},{change["before"]},'
                            plain_replacement = f'{change["guid"]},{change["after"]},'
                            normalized_line = normalized_line.replace(plain_needle, plain_replacement, 1)
                        change["line"] = line_number
                        diagnostics["name_changes"].append(change)
                    source_name = normalized_fields[2] if len(normalized_fields) > 2 else source_name
                    dest_name = normalized_fields[6] if len(normalized_fields) > 6 else dest_name

            event = Event(
                line_number=line_number, raw_line=raw, timestamp_text=timestamp_text,
                timestamp=timestamp, fields=fields, event_type=event_type,
                source_guid=source_guid, source_name=source_name,
                dest_guid=dest_guid, dest_name=dest_name,
                normalized_line=normalized_line,
            )
            events.append(event)
            diagnostics["timestamped_events"] += 1
            if event_type == "ZONE_CHANGE" and len(fields) > 2:
                try:
                    diagnostics["zone_changes"].append({"line": line_number, "instance_id": int(fields[1]), "zone_name": fields[2]})
                except ValueError:
                    diagnostics["zone_changes"].append({"line": line_number, "instance_id": None, "zone_name": fields[2]})

    # Collapse repetitive per-line name edits into one mapping per player.
    grouped_changes: dict[tuple[str, str, str], dict[str, Any]] = {}
    for change in diagnostics["name_changes"]:
        key = (change["guid"], change["before"], change["after"])
        item = grouped_changes.setdefault(key, {
            "guid": change["guid"], "before": change["before"], "after": change["after"],
            "occurrence_count": 0, "first_line": change["line"], "last_line": change["line"],
            "line_numbers": [], "roles": set(),
        })
        item["occurrence_count"] += 1
        item["last_line"] = change["line"]
        if verbose_diagnostics:
            item["line_numbers"].append(change["line"])
        item["roles"].add(change["role"])
    diagnostics["name_changes"] = [
        (
            {**item, "roles": sorted(item["roles"])}
            if verbose_diagnostics
            else {k: v for k, v in {**item, "roles": sorted(item["roles"])}.items() if k != "line_numbers"}
        )
        for item in grouped_changes.values()
    ]
    diagnostics["name_change_occurrences"] = sum(x["occurrence_count"] for x in diagnostics["name_changes"])
    present = {guid for event in events for guid in (event.source_guid, event.dest_guid)}
    known_owners = {pet: owner for pet, owner in (companion_pets or {}).items() if pet in present}
    pet_to_owner = pass_one_build_pet_registry(events, known_owners)
    totem_to_owner = pass_one_build_totem_registry(events)
    combined_owner_map = {**totem_to_owner, **pet_to_owner}
    diagnostics["pet_owner_mappings"] = pet_to_owner
    diagnostics["totem_owner_mappings"] = totem_to_owner
    pet_names_by_guid: dict[str, set[str]] = {}
    for event in events:
        for guid, name in ((event.source_guid, event.source_name), (event.dest_guid, event.dest_name)):
            if guid.startswith("Pet-") and name and name != "Unknown":
                pet_names_by_guid.setdefault(guid, set()).add(name)
    all_pet_guids = {
        g for e in events for g in (e.source_guid, e.dest_guid) if g.startswith("Pet-")
    }
    diagnostics["unmapped_pet_guids"] = [
        {"guid": guid, "names": sorted(pet_names_by_guid.get(guid, set()))}
        for guid in sorted(all_pet_guids - pet_to_owner.keys())
    ]
    player_classes = infer_player_classes(events, companion_players)
    diagnostics["pet_event_rewrites"] = sum(rewrite_pet_events(event, combined_owner_map) for event in events)
    diagnostics["proc_attribution_rewrites"] = fix_misattributed_procs(events, player_classes)
    diagnostics["inferred_player_classes"] = player_classes
    diagnostics["event_types_seen"] = len(known_types)
    return events, diagnostics


def load_definitions(path: Optional[Path]) -> dict[str, Any]:
    if path is None:
        path = Path(__file__).with_name("tbc_encounters.json")
        if not path.exists():
            return DEFAULT_DEFINITIONS
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("encounters"), list):
        raise ValueError("Definitions JSON must contain an 'encounters' array")
    return data


def member_npc_id(member: Any) -> Optional[int]:
    if isinstance(member, dict) and member.get("npc_id") is not None:
        return int(member["npc_id"])
    return None


def member_name(member: Any) -> Optional[str]:
    if isinstance(member, str):
        return member
    if isinstance(member, dict) and member.get("name"):
        return str(member["name"])
    return None


def event_member_matches(event: Event, member: Any) -> bool:
    npc_id = member_npc_id(member)
    name = member_name(member)
    source_id = extract_npc_id(event.source_guid)
    dest_id = extract_npc_id(event.dest_guid)
    if npc_id is not None and (source_id == npc_id or dest_id == npc_id):
        return True
    return bool(name and (event.source_name == name or event.dest_name == name))


def event_is_hard_combat(event: Event, member_by_key: list[Any]) -> bool:
    return bool(event.event_type in HARD_COMBAT_EVENTS and any(event_member_matches(event, m) for m in member_by_key))


def find_start(
    events: list[Event],
    definition: dict[str, Any],
    confirm_window: float,
    start_from: int = 0,
    killed_guids: frozenset[str] | set[str] = frozenset(),
) -> Optional[int]:
    members = definition["members"]
    start_targets = definition.get("start_targets", [])
    start_ids = {int(x) for x in start_targets if isinstance(x, int)}
    start_names = {str(x) for x in start_targets if isinstance(x, str)}
    if not start_targets:
        start_names.update(name for member in members if (name := member_name(member)))
    for member in members:
        if member_npc_id(member) in start_ids:
            name = member_name(member)
            if name:
                start_names.add(name)

    candidates: list[int] = []
    hard_indices: list[int] = []
    for idx in range(start_from, len(events)):
        event = events[idx]
        if event.timestamp is None or event.event_type is None:
            continue
        source_id = extract_npc_id(event.source_guid)
        dest_id = extract_npc_id(event.dest_guid)
        involves_start = (source_id in start_ids or dest_id in start_ids or
                          event.source_name in start_names or event.dest_name in start_names)
        if not involves_start or event.source_guid in killed_guids or event.dest_guid in killed_guids:
            continue
        if event.event_type in CANDIDATE_EVENTS:
            candidates.append(idx)
        if event_is_hard_combat(event, members):
            hard_indices.append(idx)

    # A pre-pull mark/debuff can mention a boss long before combat. Require a
    # real damage/miss/swing event involving an encounter member soon afterwards.
    hard_pos = 0
    for candidate_idx in candidates:
        candidate_time = events[candidate_idx].timestamp
        assert candidate_time is not None
        while hard_pos < len(hard_indices):
            hard_time = events[hard_indices[hard_pos]].timestamp
            if hard_time is None or hard_time < candidate_time:
                hard_pos += 1
            else:
                break
        if hard_pos < len(hard_indices):
            hard_time = events[hard_indices[hard_pos]].timestamp
            assert hard_time is not None
            if (hard_time - candidate_time).total_seconds() <= confirm_window:
                return candidate_idx
    return None


def get_death_member(event: Event, members: list[Any]) -> Optional[Any]:
    if event.event_type != "UNIT_DIED":
        return None
    # UNIT_DIED uses null source fields followed by the dead unit in destination columns.
    dead_id = extract_npc_id(event.dest_guid)
    for member in members:
        member_id = member_npc_id(member)
        name = member_name(member)
        if dead_id is not None and member_id is not None and dead_id == member_id:
            return member
        if name and event.dest_name == name:
            return member
    return None


def detect_encounters(
    events: list[Event],
    definitions: dict[str, Any],
    confirm_window: float,
    wipe_idle_seconds: float = 30.0,
) -> list[EncounterResult]:
    results: list[EncounterResult] = []
    for definition in definitions["encounters"]:
        instance_id = int(definition["instance_id"])
        members = definition["members"]
        member_keys = [
            str(member_npc_id(member) or member_name(member) or index)
            for index, member in enumerate(members)
        ]
        required_keys = set(member_keys)
        # Adds that count as boss combat but are not required to die (Kael'thas' weapons).
        combat_members = members + definition.get("combat_targets", [])
        # Some fights have long scripted breaks. 0 still disables wipe detection.
        idle_limit = max(wipe_idle_seconds, float(definition.get("wipe_idle_seconds", 0))) if wipe_idle_seconds > 0 else 0.0
        completion = definition.get("completion", {})
        completion_type = completion.get("type", "all_members_dead")
        completion_groups = completion.get("any_member_groups", [])
        name_to_key = {
            member_name(member): member_keys[member_idx]
            for member_idx, member in enumerate(members)
            if member_name(member)
        }

        search_from = 0
        killed_guids: set[str] = set()
        while search_from < len(events):
            start_index = find_start(events, definition, confirm_window, start_from=search_from, killed_guids=killed_guids)
            if start_index is None:
                break

            start_event = events[start_index]
            assert start_event.timestamp is not None
            deaths_by_member: dict[str, dict[str, Any]] = {}
            seen_guids: dict[str, set[str]] = {key: set() for key in member_keys}
            last_combat_idx = start_index
            last_combat_time = start_event.timestamp
            attempt_closed = False

            for idx in range(start_index, len(events)):
                event = events[idx]
                dead_member = get_death_member(event, members)
                if (
                    dead_member is None
                    and idle_limit > 0
                    and event.timestamp is not None
                    and (event.timestamp - last_combat_time).total_seconds() >= idle_limit
                ):
                    end_event = events[last_combat_idx]
                    assert end_event.timestamp is not None
                    results.append(EncounterResult(
                        name=definition["name"], encounter_id=int(definition["encounter_id"]),
                        instance_id=instance_id, start_index=start_index,
                        start_timestamp=start_event.timestamp, start_line_number=start_event.line_number,
                        end_index=last_combat_idx, end_timestamp=end_event.timestamp, end_line_number=end_event.line_number,
                        status="wipe", completion_rule=completion_type,
                        required_members=[member_name(m) or str(member_npc_id(m)) for m in members],
                        confirmed_deaths=list(deaths_by_member.values()),
                        seen_member_guids={k: sorted(v) for k, v in seen_guids.items()},
                        warnings=[f"Boss combat went idle for >= {idle_limit:.0f}s; classified as wipe."],
                    ))
                    search_from = idx
                    attempt_closed = True
                    break

                if event_is_hard_combat(event, combat_members) and event.timestamp is not None:
                    last_combat_idx = idx
                    last_combat_time = event.timestamp

                for member_idx, member in enumerate(members):
                    key = member_keys[member_idx]
                    npc_id = member_npc_id(member)
                    expected_name = member_name(member)
                    for guid, name in ((event.source_guid, event.source_name), (event.dest_guid, event.dest_name)):
                        if ((npc_id is not None and extract_npc_id(guid) == npc_id) or
                                (expected_name and name == expected_name)):
                            if guid and guid != "0000000000000000":
                                seen_guids[key].add(guid)
                if dead_member and event.timestamp and event.timestamp >= start_event.timestamp:
                    dead_member_idx = next(i for i, member in enumerate(members) if member is dead_member)
                    key = member_keys[dead_member_idx]
                    if key not in deaths_by_member:
                        deaths_by_member[key] = {
                            "npc_id": member_npc_id(dead_member), "name": member_name(dead_member),
                            "guid": event.dest_guid, "timestamp": event.timestamp_text,
                            "line": event.line_number,
                        }

                group_completed = any(
                    set(name_to_key[name] for name in group if name in name_to_key).issubset(deaths_by_member)
                    and all(name in name_to_key for name in group)
                    for group in completion_groups
                )
                completed = (
                    completion_type == "all_members_dead" and required_keys.issubset(deaths_by_member)
                ) or (
                    completion_type == "any_member_dead" and bool(deaths_by_member)
                ) or (
                    completion_type == "any_member_group_dead" and group_completed
                )
                if completed:
                    # The final required death is the completion timestamp.
                    final_death = max(deaths_by_member.values(), key=lambda item: item["line"])
                    end_index = next(i for i in range(start_index, idx + 1)
                                     if events[i].line_number == final_death["line"])
                    end_event = events[end_index]
                    assert end_event.timestamp is not None
                    results.append(EncounterResult(
                        name=definition["name"], encounter_id=int(definition["encounter_id"]),
                        instance_id=instance_id, start_index=start_index,
                        start_timestamp=start_event.timestamp, start_line_number=start_event.line_number,
                        end_index=end_index, end_timestamp=end_event.timestamp, end_line_number=end_event.line_number,
                        status="completed", completion_rule=completion_type,
                        required_members=[member_name(m) or str(member_npc_id(m)) for m in members],
                        confirmed_deaths=list(deaths_by_member.values()),
                        seen_member_guids={k: sorted(v) for k, v in seen_guids.items()}, warnings=[]
                    ))
                    # One log can hold a second raid with the same boss.
                    killed_guids.update(*seen_guids.values())
                    respawn = end_event.timestamp + timedelta(seconds=RESPAWN_SECONDS)
                    search_from = next((i for i in range(idx + 1, len(events))
                                        if (at := events[i].timestamp) is not None and at >= respawn), len(events))
                    attempt_closed = True
                    break

            if not attempt_closed:
                results.append(EncounterResult(
                    name=definition["name"], encounter_id=int(definition["encounter_id"]),
                    instance_id=instance_id, start_index=start_index,
                    start_timestamp=start_event.timestamp, start_line_number=start_event.line_number,
                    end_index=None, end_timestamp=None, end_line_number=None,
                    status="incomplete_no_required_death_sequence", completion_rule=completion_type,
                    required_members=[member_name(m) or str(member_npc_id(m)) for m in members],
                    confirmed_deaths=list(deaths_by_member.values()),
                    seen_member_guids={k: sorted(v) for k, v in seen_guids.items()},
                    warnings=["No complete required-member death sequence was found; no successful ENCOUNTER_END was generated."]
                ))
                break
    return sorted(results, key=lambda result: result.start_index)


def get_zone_instances(events: list[Event]) -> list[Optional[int]]:
    instances: list[Optional[int]] = []
    current_instance: Optional[int] = None
    for event in events:
        if event.event_type == "ZONE_CHANGE" and event.fields and len(event.fields) > 1:
            try:
                current_instance = int(event.fields[1])
            except ValueError:
                current_instance = None
        instances.append(current_instance)
    return instances


def get_zone_instance(diagnostics: dict[str, Any]) -> Optional[int]:
    changes = diagnostics.get("zone_changes", [])
    return changes[-1].get("instance_id") if changes else None


def format_synthetic(timestamp_text: str, event_type: str, encounter: EncounterResult,
                     difficulty: int, group_size: int, success: Optional[int] = None) -> str:
    # Preserve the source timestamp spelling (e.g. 11/5 rather than 11/05).
    quoted_name = json.dumps(encounter.name, ensure_ascii=False)
    if event_type == "ENCOUNTER_START":
        payload = f'{event_type},{encounter.encounter_id},{quoted_name},{difficulty},{group_size},{encounter.instance_id}'
    else:
        payload = f'{event_type},{encounter.encounter_id},{quoted_name},{difficulty},{group_size},{success},{encounter.duration_ms}'
    return f"{timestamp_text}  {payload}\n"


def infer_encounter_group_size(events: list[Event], encounter: EncounterResult) -> int:
    end_idx = encounter.end_index if encounter.end_index is not None else len(events) - 1
    players: set[str] = set()
    for idx in range(encounter.start_index, min(end_idx + 1, len(events))):
        ev = events[idx]
        if ev.source_guid.startswith("Player-"):
            players.add(ev.source_guid)
        if ev.dest_guid.startswith("Player-"):
            players.add(ev.dest_guid)
    return 10 if len(players) <= 10 else 25


def infer_encounter_difficulty(group_size: int) -> int:
    """Return the raid DifficultyID: 3 for 10 players, 4 for 25.

    TBC Classic clients may use 175/176 instead; which one WCL wants is still untested,
    so compare with --difficulty.
    """
    return 3 if group_size <= 10 else 4


def build_output(events: list[Event], encounters: list[EncounterResult], purge: bool,
                 pre_pull: float, post_pull: float, difficulty: Optional[int],
                 group_size: Optional[int],
                 companion_players: Optional[dict[str, list[dict[str, Any]]]] = None,
                 swing_landed_lines: Optional[dict[int, str]] = None,
                 absorb_lines: Optional[dict[int, list[str]]] = None,
                 totem_summon_lines: Optional[dict[int, list[str]]] = None) -> tuple[list[str], dict[str, int]]:
    combatant_lines = 0
    insert_before: dict[int, list[str]] = {}
    insert_after: dict[int, list[str]] = {}
    for encounter in encounters:
        if encounter.status in {"completed", "wipe"}:
            assert encounter.end_index is not None and encounter.end_timestamp is not None
            enc_group_size = group_size if group_size is not None else infer_encounter_group_size(events, encounter)
            enc_difficulty = difficulty if difficulty is not None else infer_encounter_difficulty(enc_group_size)
            success = 1 if encounter.completed else 0
            insert_before.setdefault(encounter.start_index, []).append(
                format_synthetic(events[encounter.start_index].timestamp_text or encounter.start_timestamp.strftime("%m/%d %H:%M:%S.%f")[:-3], "ENCOUNTER_START", encounter, enc_difficulty, enc_group_size))
            if companion_players:
                present = {
                    guid for event in events[encounter.start_index:encounter.end_index + 1]
                    for guid in (event.source_guid, event.dest_guid)
                }
                for guid in sorted(present & companion_players.keys()):
                    payload = format_combatant_info(guid, companion_players[guid], encounter.start_timestamp)
                    if payload is not None:
                        insert_before[encounter.start_index].append(
                            f"{events[encounter.start_index].timestamp_text}  {payload}\n")
                        combatant_lines += 1
            insert_after.setdefault(encounter.end_index, []).append(
                format_synthetic(events[encounter.end_index].timestamp_text or encounter.end_timestamp.strftime("%m/%d %H:%M:%S.%f")[:-3], "ENCOUNTER_END", encounter, enc_difficulty, enc_group_size, success=success))

    keep_indices: set[int] = set(range(len(events)))
    if purge:
        keep_indices.clear()
        # Keep all non-timestamped file headers and zone/map declarations.
        for idx, event in enumerate(events):
            if event.timestamp is None:
                keep_indices.add(idx)
            elif event.event_type in {"COMBAT_LOG_VERSION", "ZONE_CHANGE", "MAP_CHANGE"}:
                keep_indices.add(idx)
        for encounter in encounters:
            start = encounter.start_timestamp - timedelta(seconds=pre_pull)
            end = (encounter.end_timestamp if encounter.end_timestamp is not None else
                   (events[-1].timestamp if events and events[-1].timestamp else encounter.start_timestamp))
            end = end + timedelta(seconds=post_pull)
            for idx, event in enumerate(events):
                if event.timestamp is not None and start <= event.timestamp <= end:
                    keep_indices.add(idx)

    output: list[str] = []
    retained = 0
    removed = 0
    swing_landed_written = absorbs_written = totem_summons_written = 0
    for idx, event in enumerate(events):
        if idx in insert_before:
            output.extend(insert_before[idx])
        if idx in keep_indices:
            if absorb_lines and idx in absorb_lines:
                output.extend(absorb_lines[idx])
                absorbs_written += len(absorb_lines[idx])
            output.append(event.output_line)
            retained += 1
            if totem_summon_lines and idx in totem_summon_lines:
                output.extend(totem_summon_lines[idx])
                totem_summons_written += len(totem_summon_lines[idx])
            if swing_landed_lines and idx in swing_landed_lines:
                output.append(swing_landed_lines[idx])
                swing_landed_written += 1
            if idx in insert_after:
                output.extend(insert_after[idx])
        else:
            removed += 1
    return output, {"original_events_retained": retained, "original_events_removed": removed,
                    "synthetic_encounter_starts": sum(len(v) for v in insert_before.values()) - combatant_lines,
                    "combatant_info_lines": combatant_lines,
                    "swing_landed_lines": swing_landed_written,
                    "absorb_lines": absorbs_written,
                    "totem_summon_lines": totem_summons_written,
                    "synthetic_encounter_ends": sum(len(v) for v in insert_after.values())}


def serialize_encounter(encounter: EncounterResult, events: list[Event]) -> dict[str, Any]:
    data = asdict(encounter)
    data["start_timestamp"] = encounter.start_timestamp.isoformat(timespec="milliseconds")
    data["end_timestamp"] = encounter.end_timestamp.isoformat(timespec="milliseconds") if encounter.end_timestamp else None
    data["duration_ms"] = encounter.duration_ms
    data["start_event"] = events[encounter.start_index].event_type
    data["start_event_line"] = events[encounter.start_index].output_line.strip()
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconstruct encounter boundaries in custom TBC 2.5.3 combat logs.")
    parser.add_argument("input", nargs="?", type=Path, default=None,
                        help="Optional source combat log (defaults to latest log in configured Logs dir)")
    parser.add_argument("--wow-dir", type=Path, default=None,
                        help="WoW client root directory (uses <wow-dir>/_classic_/Logs)")
    parser.add_argument("--log-dir", type=Path, default=None,
                        help="Direct path to the WoW Logs directory")
    parser.add_argument("-o", "--output", type=Path, help="Target directory (gets one folder per raid), or an exact output file")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--purge",
        action="store_true",
        default=True,
        help="Remove events outside detected encounter windows (default)",
    )
    mode_group.add_argument(
        "--full",
        action="store_true",
        help="Keep all events instead of purging outside encounter windows",
    )
    parser.add_argument("--definitions", type=Path, help="Optional JSON encounter definitions file")
    parser.add_argument("--difficulty", type=int, default=None, help="Difficulty value written to synthetic encounter events (default: auto 3 for 10-man, 4 for 25-man; TBC Classic may use 175/176)")
    parser.add_argument("--group-size", type=int, default=None,
                         help="Group size written to synthetic encounter events (default: auto-detect 10 vs 25)")
    parser.add_argument("--confirm-window-seconds", type=float, default=8.0,
                         help="Time allowed between an initial target interaction and confirming combat (default: 8)")
    parser.add_argument("--wipe-idle-seconds", type=float, default=30.0,
                         help="Seconds without boss combat before closing an attempt as a wipe (default: 30; 0 to disable)")
    parser.add_argument("--pre-pull-seconds", type=float, default=5.0, help="Context retained before encounters in purge mode")
    parser.add_argument("--post-pull-seconds", type=float, default=5.0, help="Context retained after encounters in purge mode")
    parser.add_argument("--no-name-normalization", action="store_true",
                         help="Do not remove the observed trailing '-' from Player GUID names")
    parser.add_argument("--no-overheal-reconstruction", action="store_true",
                         help="Do not reconstruct overhealing from per-unit HP deficits")
    parser.add_argument("--no-report", action="store_true",
                         help="Do not write the HTML raid report next to the output log")
    parser.add_argument("--awards", action=argparse.BooleanOptionalAction, default=True,
                         help="Write a fun one-page raid awards summary, with a PNG picture if Edge or Chrome is installed")
    parser.add_argument("--publish", action=argparse.BooleanOptionalAction, default=True,
                         help="Publish report and awards to the GitHub Pages branch (default: on; use --no-publish to skip)")
    parser.add_argument("--pages-branch", default="pages",
                         help="GitHub Pages branch name used by --publish (default: pages)")
    parser.add_argument("--wcl", metavar="URL",
                         help="Add this Warcraft Logs report link to a published raid (the newest one) and exit, without parsing a log")
    parser.add_argument("--raid-day", metavar="YYYY-MM-DD[-HHMMSS]",
                         help="With --wcl: the published raid that gets the link. The time is needed if that day has several raids")
    parser.add_argument("--no-absorb-reconstruction", action="store_true",
                         help="Do not add SPELL_ABSORBED lines that credit shields to their caster")
    parser.add_argument("--no-self-damage-heuristics", action="store_true",
                         help="Disable Life Tap / Shadow Word: Death / Bloodrage HP-cost heuristics")
    parser.add_argument("--out-of-combat-reset-seconds", type=float, default=15.0,
                         help="Reset a unit's HP deficit after this many seconds without damage (default: 15; 0 to disable)")
    parser.add_argument("--player-max-hp", type=Path,
                         help="Optional JSON mapping Player GUID or name to max HP for writing ACL currentHP/maxHP")
    parser.add_argument("--companion-data", type=Path, default=None,
                         help="Optional CrusaderLogTracker.lua SavedVariables (or JSON) to populate ACL HP & Resource graphs")
    parser.add_argument("--companion-max-delta-seconds", type=float, default=15.0,
                         help="How long a companion HP/Resource sample stays valid, in seconds (default: 15)")
    parser.add_argument("--no-companion", action="store_true",
                         help="Ignore companion addon data even if it is found")
    parser.add_argument("--no-combatant-info", action="store_true",
                         help="Do not write COMBATANT_INFO (gear/talents) lines from companion data")
    parser.add_argument("--verbose-diagnostics", action="store_true",
                         help="Include full per-line number arrays in diagnostics.json")
    parser.add_argument("--write-default-definitions", type=Path,
                         help="Write the default encounter definitions to this JSON file and exit")
    args = parser.parse_args()

    if args.write_default_definitions:
        args.write_default_definitions.write_text(json.dumps(load_definitions(None), indent=2), encoding="utf-8")
        print(f"Wrote definitions: {args.write_default_definitions}")
        return 0

    if args.raid_day and not args.wcl:
        parser.error("--raid-day only works together with --wcl")
    if args.wcl:
        from publish_pages import clean_wcl_url, publish_to_pages
        try:
            link = clean_wcl_url(args.wcl)
            page = publish_to_pages(Path(__file__).resolve().parent, args.raid_day, {}, branch=args.pages_branch, wcl=link)
        except ValueError as exc:
            parser.error(str(exc))
        except subprocess.CalledProcessError as exc:
            parser.error(f"Could not update '{args.pages_branch}': {(exc.stderr or str(exc)).strip()}")
        print(f"Added {link}\nPublished: {page}")
        return 0

    if args.group_size is not None and args.group_size < 1:
        parser.error("--group-size must be at least 1")

    if args.input is not None and not args.input.exists():
        parser.error(f"Input file does not exist: {args.input}")

    player_max_hp: Optional[dict[str, int]] = None
    if args.player_max_hp is not None:
        player_max_hp = json.loads(args.player_max_hp.read_text(encoding="utf-8"))

    try:
        client_config = load_client_config()
    except ValueError as exc:
        parser.error(str(exc))
    log_dir = resolve_log_dir(args.log_dir, args.wow_dir, client_config)
    resolved_input = args.input
    if resolved_input is None:
        pattern = str(client_config.get("log_pattern", LOG_PATTERN) or LOG_PATTERN)
        try:
            resolved_input = get_latest_combat_log(log_dir=log_dir, pattern=pattern)
        except FileNotFoundError as exc:
            parser.error(str(exc))

    companion_path: Optional[Path] = None
    if not args.no_companion:
        configured = str(client_config.get("companion_data", "")).strip()
        companion_path = args.companion_data or (Path(configured) if configured else None)
        if companion_path is not None and not companion_path.is_file():
            parser.error(f"Companion data file does not exist: {companion_path}")
        if companion_path is None:
            companion_path = find_companion_data([resolved_input.resolve().parent, log_dir])
    companion_players: dict[str, list[dict[str, Any]]] = {}
    companion_pets: dict[str, dict[str, str]] = {}
    if companion_path is not None:
        companion_players, companion_pets = load_companion_players(companion_path)

    purge_enabled = not args.full
    normalize_enabled = not args.no_name_normalization
    definitions = load_definitions(args.definitions)
    events, diagnostics = parse_log(
        path=resolved_input,
        normalize_names=normalize_enabled,
        verbose_diagnostics=args.verbose_diagnostics,
        companion_players=companion_players,
        companion_pets=companion_pets,
    )
    input_path = Path(diagnostics["input"])

    zone_instances = get_zone_instances(events)
    zone_instance = get_zone_instance(diagnostics)
    encounters = detect_encounters(
        events,
        definitions,
        args.confirm_window_seconds,
        wipe_idle_seconds=args.wipe_idle_seconds,
    )
    # The first boss decides the day and time, so a raid that runs past midnight stays together.
    raid_start = encounters[0].start_timestamp if encounters else next((e.timestamp for e in events if e.timestamp is not None), None)
    resolved_day = raid_date(raid_start, input_path) if raid_start else None
    output_path = build_output_path(
        input_path=input_path,
        explicit_output=args.output,
        purge_enabled=purge_enabled,
        normalize_names=normalize_enabled,
        pet_rewrites=diagnostics["pet_event_rewrites"],
        raid_day=resolved_day,
    )
    in_day_folder = output_path.parent.name.startswith("Raid ")
    report_path = output_path.parent / "diagnostics.json" if in_day_folder else output_path.with_suffix(".diagnostics.json")
    companion_summary: Optional[dict[str, Any]] = None
    if companion_path is not None:
        snapshots = load_companion_snapshots(companion_path)
        companion_summary = merge_companion_acl_data(
            events,
            snapshots,
            max_delta_seconds=args.companion_max_delta_seconds,
        )
        if player_max_hp is None:
            player_max_hp = companion_summary["inferred_max_hp"]

    overheal_summary: Optional[dict[str, Any]] = None
    if not args.no_overheal_reconstruction:
        overheal_summary = reconstruct_overhealing(
            events,
            encounters,
            use_self_damage_heuristics=not args.no_self_damage_heuristics,
            out_of_combat_reset_seconds=args.out_of_combat_reset_seconds,
            player_max_hp=player_max_hp,
        )
    absorb_summary = None if args.no_absorb_reconstruction else reconstruct_absorbs(events)
    totem_summon_summary = reconstruct_totem_summons(events)
    # Measured HP from the companion wins over the estimate.
    swing_landed_lines: dict[int, str] = {}
    for summary in (overheal_summary, companion_summary):
        if summary is not None:
            swing_landed_lines.update(summary.pop("swing_landed_lines", {}))
    output_lines, output_counts = build_output(
        events, encounters, purge_enabled, args.pre_pull_seconds, args.post_pull_seconds,
        args.difficulty, args.group_size,
        companion_players=None if args.no_combatant_info else companion_players,
        swing_landed_lines=swing_landed_lines,
        absorb_lines=absorb_summary.pop("lines") if absorb_summary else None,
        totem_summon_lines=totem_summon_summary["lines"])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("".join(output_lines), encoding="utf-8", newline="")
    raid_report_path = output_path.parent / "report.html" if in_day_folder else output_path.with_suffix(".report.html")
    awards_path = output_path.parent / "awards.html" if in_day_folder else output_path.with_suffix(".awards.html")
    awards_picture = None
    published_url = None
    player_classes = {info["name"]: info["class"] for info in diagnostics["inferred_player_classes"].values()}
    from publish_pages import publish_to_pages, raid_label, recent_award_titles
    day_label = raid_id(resolved_day) if resolved_day else output_path.stem
    raid_title = raid_label(encounters)
    date_label = f"{raid_start.day} {raid_start:%B}" if raid_start else resolved_input.name
    page_title = f"{raid_title} — {date_label}" if raid_title else date_label
    if not args.no_report or args.awards:
        from raid_report import analyse, build_page
        report_data = analyse(events, encounters, DAMAGE_AMOUNT_FIELD_INDEX, ACL_EVENT_BASE_INDEX)
        if not args.no_report:
            raid_report_path.write_text(build_page(report_data, page_title, player_classes), encoding="utf-8")
        if args.awards:
            from raid_awards import write_awards
            awards_picture = write_awards(
                awards_path, events, report_data, player_classes, page_title, DAMAGE_AMOUNT_FIELD_INDEX,
                recent=recent_award_titles(Path(__file__).resolve().parent, day_label, args.pages_branch),
            )
    publish_error = None
    if args.publish and (not args.no_report or args.awards):
        kills = sum(e.completed for e in encounters)
        wipes = sum(e.status == "wipe" for e in encounters)
        try:
            published_url = publish_to_pages(
                Path(__file__).resolve().parent,
                day_label,
                {
                    "report.html": raid_report_path if not args.no_report else None,
                    "awards.html": awards_path if args.awards else None,
                    "awards.png": awards_picture,
                },
                title=raid_title,
                summary=f"{kills} kills, {wipes} wipes",
                branch=args.pages_branch,
            )
        except Exception as exc:
            publish_error = str(exc)
    companion_instances = load_companion_instances(companion_path) if companion_path is not None else []
    diagnostics.update({
        "output": str(output_path), "diagnostics_report": str(report_path),
        "purge_enabled": purge_enabled, "name_normalization_enabled": normalize_enabled,
        "overheal_reconstruction_enabled": not args.no_overheal_reconstruction,
        "zone_instance_id_used": zone_instance,
        "difficulty_written": args.difficulty if args.difficulty is not None else "auto",
        "zone_instance_ids_seen": sorted({x for x in zone_instances if x is not None}),
        "group_size_written": args.group_size if args.group_size is not None else "auto",
        "output_counts": output_counts,
        "companion_acl": companion_summary,
        "companion_instances": companion_instances,
        "overhealing": overheal_summary,
        "absorbs": absorb_summary,
        "encounters": [serialize_encounter(encounter, events) for encounter in encounters],
        "encounter_counts": {
            "detected": len(encounters),
            "completed": sum(e.completed for e in encounters),
            "wipes": sum(e.status == "wipe" for e in encounters),
            "incomplete": sum(e.status not in {"completed", "wipe"} for e in encounters),
        },
        "notes": [
            "Completed encounters receive synthetic ENCOUNTER_START/ENCOUNTER_END (success=1) pairs; wipes receive success=0.",
            "An encounter without all required UNIT_DIED records or idle wipe reset is reported as incomplete.",
            "The default encounter definitions are loaded from tbc_encounters.json beside this script.",
            "Player-name normalization removes one trailing hyphen only for Player- GUID source/destination names.",
            "Overhealing is reconstructed via per-unit HP-deficit tracking and written to SPELL_HEAL/SPELL_PERIODIC_HEAL column 30.",
        ],
    })
    report_path.write_text(json.dumps(diagnostics, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    print(f"Input: {input_path}")
    print(f"Output: {output_path}")
    print(f"Mode: {'PURGE' if purge_enabled else 'FULL LOG'}")
    print(f"Name normalization: {'ENABLED' if normalize_enabled else 'DISABLED'}")
    print(f"Parsed timestamped events: {diagnostics['timestamped_events']}")
    print(f"Malformed lines: {len(diagnostics['malformed_lines'])}")
    print(f"Player-name mappings: {len(diagnostics['name_changes'])} ({diagnostics['name_change_occurrences']} occurrences)")
    print(f"Pet owner mappings: {len(diagnostics['pet_owner_mappings'])} ({diagnostics['pet_event_rewrites']} events rewritten) | Totem owner mappings: {len(diagnostics['totem_owner_mappings'])}")
    print(f"Proc attribution rewrites: {diagnostics['proc_attribution_rewrites']}")
    for info in diagnostics["inferred_player_classes"].values():
        print(f"  {info['name']}: {info['spec']} {info['class']} (from {info['source']})")
    if any(event.event_type == "ENCOUNTER_START" for event in events):
        print("WARNING: this input already contains ENCOUNTER_START lines; use the original log, not processed output.")
    if companion_summary is None:
        print("Companion data: none used (HP/resource graphs and gear need CrusaderLogTracker.lua)")
    else:
        geared = sum(any(r["gear"] for r in records) for records in companion_players.values())
        print(f"Companion data: {companion_path}")
        print(f"Companion players: {len(companion_players)} known, {geared} with gear | "
              f"COMBATANT_INFO lines: {output_counts['combatant_info_lines']}")
        if not companion_summary["events_enriched"]:
            print(f"WARNING: no companion sample matched the log. Log covers {companion_summary['log_range']}, "
                  f"companion covers {companion_summary['companion_range']}")
        print(
            f"Companion ACL enriched: {companion_summary['events_enriched']} events "
            f"({companion_summary['units_matched']}/{companion_summary['units_in_companion']} units matched, "
            f"{output_counts['swing_landed_lines']} SWING_DAMAGE_LANDED emitted)"
        )
        for enc in encounters:
            if enc.status not in {"completed", "wipe"} or enc.end_index is None:
                continue
            enc_hp_events = 0
            for ev in events[enc.start_index:enc.end_index + 1]:
                if ev.fields and ev.event_type in ACL_EVENT_BASE_INDEX:
                    acl_base = ACL_EVENT_BASE_INDEX[ev.event_type][0]
                    if len(ev.fields) > acl_base + 3 and ev.fields[acl_base].startswith("Player-") and ev.fields[acl_base + 3] not in ("0", ""):
                        enc_hp_events += 1
            if enc_hp_events == 0:
                print(f"  WARNING: {enc.name} ({enc.status}) has 0 player HP samples — did you /reload before running the parser?")
    if overheal_summary is not None:
        print(
            f"Overhealing reconstructed: {overheal_summary['heals_rewritten']} heals rewritten | "
            f"raw={overheal_summary['total_raw_healing']:,} eff={overheal_summary['total_effective_healing']:,} "
            f"oh={overheal_summary['total_overhealing']:,} ({overheal_summary['overall_overheal_pct']}%)"
        )
    if absorb_summary is not None and not absorb_summary["already_logged"]:
        print(
            f"Absorbs credited: {absorb_summary['credited']:,} | no visible shield: {absorb_summary['uncredited']:,} | "
            f"SPELL_ABSORBED lines: {output_counts['absorb_lines']}"
        )
        for name, amount in absorb_summary["casters"].items():
            print(f"  {name}: {amount:,} absorbed")
    for pet in diagnostics["unmapped_pet_guids"]:
        names = ", ".join(name for name in pet["names"] if name)
        print(f"  WARNING: no owner link for pet {pet['guid']} ({names or 'unknown name'})")
    print(f"Encounter candidates: {diagnostics['encounter_counts']['detected']}")
    for encounter in encounters:
        duration = f"{encounter.duration_ms} ms" if encounter.duration_ms is not None else "unknown"
        print(f"  - {encounter.name}: {encounter.status}; start line {encounter.start_line_number}; duration {duration}")
        if encounter.warnings:
            for warning in encounter.warnings:
                print(f"      WARNING: {warning}")
    print(f"Original events retained: {output_counts['original_events_retained']}")
    print(f"Original events removed: {output_counts['original_events_removed']}")
    print(f"Synthetic boundaries: {output_counts['synthetic_encounter_starts']} starts / {output_counts['synthetic_encounter_ends']} ends")
    seen_instances = {(e.instance_id) for e in encounters}
    for item in {(i["name"], i["difficulty_id"], i["difficulty"]): i for i in companion_instances if i["instance_id"] in seen_instances}.values():
        print(f"The game reported difficulty {item['difficulty_id']} ({item['difficulty']}) for {item['name']}")
    print(f"Results folder: {output_path.parent.resolve()}")
    print(f"Diagnostics: {report_path}")
    if not args.no_report:
        print(f"Raid report: {raid_report_path}")
    if args.awards:
        print(f"Raid awards: {awards_path}")
        print(f"Raid awards picture: {awards_picture or 'not made, needs Edge or Chrome'}")
    if published_url:
        print(f"Published: {published_url}")
        print(f"After uploading to Warcraft Logs, add the link with: python clean_tbc_logs.py --raid-day {day_label} --wcl <report link>")
    elif publish_error:
        print(f"WARNING: could not publish to '{args.pages_branch}': {publish_error}")
    if diagnostics["malformed_lines"]:
        print("WARNING: malformed lines were preserved as-is; inspect diagnostics.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
