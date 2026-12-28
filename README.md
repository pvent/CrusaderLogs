# CrusaderLogs

Combat log post-processor for custom **TBC Classic 2.5.3** server logs (`WoWCombatLog-*.txt`), preparing them for clean upload and analysis on **Warcraft Logs**.

## What It Does

1. **Encounter & Wipe Reconstruction**
   - Reconstructs synthetic `ENCOUNTER_START` and `ENCOUNTER_END` boundaries from boss combat events and `UNIT_DIED` records (no native `ENCOUNTER_*` events required).
   - Splits multi-pull bosses on combat idle gaps (`--wipe-idle-seconds`, default `30s`) into separate wipe (`success=0`) and kill (`success=1`) attempts.
   - Auto-detects `group_size` (`10` vs `25`) from unique participating players unless `--group-size` is specified.
   - Defaults to `--purge` mode (retains encounter windows + headers/zone/map metadata); use `--full` to keep the entire log.

2. **Overhealing & Player HP Deficit Tracking**
   - Custom TBC 2.5.3 logs emit `overhealing = 0` on every `SPELL_HEAL` / `SPELL_PERIODIC_HEAL`.
   - Tracks per-unit (`Player-` and `Pet-`) HP deficit (`missing_hp`) across all damage and heal events and writes the calculated overhealing into **column 30** so Warcraft Logs natively displays Effective Healing and Overheal %.
   - Accounts for unlogged self-HP costs (**Life Tap**, **Shadow Word: Death** backlash, **Bloodrage**), deaths, zone changes, and out-of-combat resets.
   - **Absorbs:** the server logs how much was absorbed but never by whom. The parser adds the missing `SPELL_ABSORBED` lines from the shield active on the target (Power Word: Shield, wards, Ice Barrier and so on). Absorbs without a visible shield stay uncredited.
   - Outputs per-healer overhealing and per-player HP-deficit summaries in `*.diagnostics.json`.

3. **Pet, Totem & Cross-Class Proc Attribution**
   - Normalizes player names by stripping the server's trailing `-` (`"Name-"` → `"Name"`) while preserving double quotes.
   - Maps `Pet-` GUIDs (via summons, buffs, heals, energizes, and template IDs) and Shaman `Creature-` totems back to their owning `Player-`.
   - Re-attributes server-misattributed cross-class procs (`Lifebloom` bloom `33778` → Resto Druid; `Improved Leader of the Pack` `34299` → Feral Druid) so Warcraft Logs does not misclassify player classes/specs.
   - Gives area auras that the server logs as cast by whoever received them (Leader of the Pack, Moonkin Aura, Ferocious Inspiration, paladin auras, totems, Blood Pact and others) back to the real provider. If several players could be the provider, the source is blanked instead of guessed.
   - Infers each player's TBC class/spec (from companion data when available), prints it in the console, and flags any remaining cross-class anomalies in `*.diagnostics.json`.

4. **Raid Report**
   - Writes `*.report.html`: open it in any browser. It needs no addon. Turn it off with `--no-report`.
   - Contains what Warcraft Logs does not show in one place: length, first death and time lost between bosses; a recap of the last 8 seconds before every death; big cooldowns per fight with their target, and which were ready but unused on a wipe; who broke crowd control; potions, healthstones, runes and drums per player; click a player to see the exact items and when they were used.
   - With companion data the recaps also show health, and wipes show how much health the boss had left.
   - Also writes a fun one-page summary for sharing: `*.awards.html`, and `*.awards.png` if Edge or Chrome is installed. Top damage and healing, odd deaths, falling damage, sheep breakers and similar. Turn it off with `--no-awards`.

5. **Optional Companion Addon (HP/Resource Graphs, Classes, Gear)**
   - https://github.com/pvent/CrusaderLogTracker
   - `addon/CrusaderLogTracker/` records raid and target HP/resources, each player's class, talents and gear, and pet owners.
   - The parser finds its data automatically and fills in the HP/resource fields, uses the recorded classes, and writes one `COMBATANT_INFO` line per player at each pull.
   - **Completely optional**: without the addon, or with `--no-companion`, the parser runs standalone.

---

## Configuring Your WoW Client Location

You can configure your client/log paths in any of three ways (highest priority first):

### 1. CLI flags
```powershell
# Explicit log file
python clean_tbc_logs.py "D:\WoW\_classic_\Logs\WoWCombatLog-112026_192400.txt"

# Auto-pick latest log from a custom WoW client or Logs folder
python clean_tbc_logs.py --wow-dir "D:\MyWoWClient"
python clean_tbc_logs.py --log-dir "D:\MyWoWClient\_classic_\Logs"
```

### 2. Local `config.json` (recommended, git-ignored)
Copy `config.example.json` to `config.json` and edit your paths:
```json
{
  "wow_dir": "D:\\Crusader-Storm_WoW_Client_v2.5.3\\Crusader-Storm_WoW_2.5.3",
  "log_dir": "",
  "log_pattern": "WoWCombatLog-*.txt",
  "companion_data": ""
}
```
- If `log_dir` is empty, it defaults to `<wow_dir>\_classic_\Logs`.
- If `companion_data` is empty, the parser looks for `WTF\Account\*\SavedVariables\CrusaderLogTracker.lua` next to the `Logs` folder and runs standalone if there is none.
- **Important:** WoW only writes `CrusaderLogTracker.lua` to disk on `/reload` or logout. Run `/reload` in-game before running the parser (and do not run `/clt clear` until after processing).

### 3. Environment variables
- `CRUSADER_WOW_DIR` — WoW client root (uses `<CRUSADER_WOW_DIR>\_classic_\Logs`)
- `CRUSADER_LOG_DIR` — direct path to the `Logs` folder

---

## Usage Examples

```powershell
# Auto-pick latest combat log, purge to encounters, normalize names, reconstruct overhealing
python clean_tbc_logs.py

# Preserve the full log (no purging)
python clean_tbc_logs.py --full

# Companion data is picked up automatically; ignore it with
python clean_tbc_logs.py --no-companion

# Or point at a specific companion file
python clean_tbc_logs.py --companion-data "D:\...\WTF\Account\<ACCOUNT>\SavedVariables\CrusaderLogTracker.lua"

# Put the raid folders somewhere else (a file name such as out.txt is used exactly as given)
python clean_tbc_logs.py -o "D:\ProcessedLogs"
```

### Where the Results Go

Every raid gets its own folder, named after the day and time of the first pull, next to the combat log or inside the `-o` folder:

```
Logs\Raid 2026-12-23-200114\
  2026-12-23-200114.txt  upload this one to Warcraft Logs
  report.html            raid report
  awards.html / .png     raid awards
  diagnostics.json       technical details
```

The published page uses the same name, so several raids on one day never replace each other. Parsing the same log again
updates its own raid. A raid past midnight stays in one folder. One log makes one raid page, even if it covers several instances.
Without a file name only the newest log is parsed; give the path to parse an earlier one.

### Adding the Warcraft Logs Link

The link only exists after the upload, so add it afterwards. This does not parse the log again:

```powershell
# Newest published raid
python clean_tbc_logs.py --wcl "https://classic.warcraftlogs.com/reports/<code>"

# An older one (the exact command is printed after publishing)
python clean_tbc_logs.py --raid-day 2026-12-23-200114 --wcl "https://classic.warcraftlogs.com/reports/<code>"
```

The date alone is enough if only one raid was published that day.

The raid page gets a **Warcraft Logs** button. Publishing the same raid again keeps it.

### How Awards Are Picked

The page is one grid with full rows of three, in this order:

- **Top three** in damage, healing and damage taken, then two rows of steady numbers that stay the same every raid.
- **Goofy awards**: two rows picked from the whole night.
- **Boss moments**: one row about single fights, such as a chain of deaths or a long stretch without an Innervate.

Goofy awards and boss moments are ranked by how far each result is above a normal night (`TYPICAL` in `raid_awards.py`).
Those shown in the previous two published raids count for less, so they rotate. A row that cannot be filled is left out.

### Key CLI Flags
| Flag | Default | Description |
|---|---|---|
| `input` | *(latest in log dir)* | Optional path to a specific combat log file |
| `--wow-dir` | *(from config/env)* | WoW client root directory |
| `--log-dir` | *(from config/env)* | Direct path to the `Logs` directory |
| `--purge` / `--full` | `--purge` | Purge outside encounter windows vs. keep full log |
| `--wipe-idle-seconds` | `30.0` | Seconds of boss combat idle before closing as a wipe (`0` disables) |
| `--group-size` | *(auto 10/25)* | Override synthetic `ENCOUNTER_*` group size |
| `--no-report` | `False` | Do not write the HTML raid report |
| `-o`, `--output` | *(next to the log)* | Folder for the raid folders, or an exact output file |
| `--no-awards` | `False` | Do not write the raid awards page and picture |
| `--no-publish` | `False` | Do not publish report and awards to the GitHub Pages branch (`pages`) |
| `--pages-branch` | `pages` | Branch used by `--publish` |
| `--wcl <url>` | `None` | Add a Warcraft Logs link to a published raid and exit |
| `--raid-day <date>` | *(newest)* | With `--wcl`: which published raid gets the link |
| `--no-absorb-reconstruction` | `False` | Do not credit shields to their caster |
| `--no-overheal-reconstruction` | `False` | Disable HP-deficit overhealing calculation |
| `--no-self-damage-heuristics` | `False` | Disable Life Tap / SW:D / Bloodrage HP-cost heuristics |
| `--out-of-combat-reset-seconds` | `15.0` | Reset unit HP deficit after N seconds without damage |
| `--player-max-hp <json>` | `None` | Optional `{guid_or_name: max_hp}` JSON for ACL HP fields |
| `--companion-data <path>` | *(auto-detected)* | Specific `CrusaderLogTracker.lua` (or JSON) to use |
| `--companion-max-delta-seconds` | `15.0` | How long a companion HP/resource sample stays valid |
| `--no-companion` | `False` | Ignore companion data even if it is found |
| `--no-combatant-info` | `False` | Do not write gear/talent (`COMBATANT_INFO`) lines |
| `--verbose-diagnostics` | `False` | Include full per-line number arrays in `diagnostics.json` |

---

## Optional Companion Addon Setup

See [`addon/CrusaderLogTracker/README.md`](addon/CrusaderLogTracker/README.md) for install instructions and in-game `/clt` commands.

---

## Raid Addon

[`addon/CrusaderRaidTools`](addon/CrusaderRaidTools/README.md) is a separate addon for raid leading: cooldowns, buff check and
click-to-cast rebuffing, crowd control breaks and invites. The parser does not need it.
https://github.com/pvent/CrusaderLogTracker

## Known Limits

- **No positions:** the 2.5.3 client gives addons no positions or facing inside instances, and the combat log only holds zeros. Replays are not possible from this data.
- **Difficulty ID:** `3`/`4` is written by default. Whether Warcraft Logs needs `175`/`176` to count kills is not confirmed; compare with `--difficulty 176`.
- **Absorbs:** the added `SPELL_ABSORBED` lines are not confirmed on Warcraft Logs yet. Turn them off with `--no-absorb-reconstruction`.

## Running Tests

```powershell
python -m unittest discover -v
```
