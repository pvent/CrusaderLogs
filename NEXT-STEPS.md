# Next steps

Status after the raid of 23 December 2026. Do the parts in order.

## 1. Which data is missing

| Data | Status | What to do |
|---|---|---|
| `CrusaderLogTracker.lua` | Received, good | Nothing |
| `CrusaderRaidTools.lua` | Received, good | Nothing |
| `WoWCombatLog*.txt` from that raid | **Missing** | Upload it, see part 2. No new raid needed |
| `CrusaderPositionProbe.lua` | **Received, but empty** | Look for a fuller copy, see part 2. If there is none, record again, see parts 4 and 5 |

## 2. Look for the missing files first

Do this **before starting the game**, because the game can overwrite the backup file.

1. In the client folder open `WTF/Account/` and search for `CrusaderPositionProbe.lua`. Check every account folder.
2. Also look for `CrusaderPositionProbe.lua.bak`, the copy from the save before.
3. Keep every one that is **larger than 1 KB**. If all are tiny, that recording is gone.
4. In the `Logs` folder find the `WoWCombatLog*.txt` from 23 December.
5. Put the files in a **zip** and upload that. Git ignores `WoWCombatLog*.txt` in this repo, so an unzipped log
   is silently left out. GitHub refuses files over 100 MB, or over 25 MB when uploaded in the browser.

The files contain character names, and the log contains everything the combat log saw. Upload them only if that is
fine for everyone who can see the repo.

## 3. Update the addons

Close the game. Copy all three folders from `addon/` to `Interface/AddOns/` and replace the old ones.
Your settings stay, they are stored in `WTF`.

| Addon | Version | Needed? | What changed |
|---|---|---|---|
| `CrusaderRaidTools` | 2.2.0 | Yes | Rebuff list, crowd control breaks, invites, spell targets, less inspect spam |
| `CrusaderLogTracker` | 2.2.1 | Yes | Less inspect spam |
| `CrusaderPositionProbe` | 1.3.0 | Yes, until the position question is answered | Starts by itself, warns when not recording |

Turn off your other combat log addon: `CrusaderRaidTools` starts the log in raids and dungeons.
Also update the parser (`clean_tbc_logs.py` and `tbc_encounters.json`), which now treats Kael'thas as one fight.

## 4. Short test, no raid needed

One other player and any dungeon are enough. This can already show whether the client gives positions of other players
inside an instance.

1. Log in. The chat should say `[PosProbe] Recording`. If it says `Not recording`, type `/posprobe start`.
2. Group up, enter the dungeon, stand near each other and type `/posprobe all party`.
3. Walk a few seconds, type `/posprobe all party2`, then fight something.
4. Type `/posprobe status`. `runs` must be above 0.
5. Check the rebuff list: outside combat, with someone missing your buff, click the name. Does it cast?
6. Type `/reload` and upload `CrusaderPositionProbe.lua`. It should be larger than 1 KB.

## 5. Next raid

The raid does not need the same people, and nobody else needs an addon. A raid is needed for boss events, the difficulty
ID, buffs at the pull and healing on many players.

**Before**
- The 23 December data is already in the repo, so `/clt clear` is safe now. Do **not** clear the probe.
- `/posprobe status` must say `Automatic: on` and `combat log: on` once you are inside the raid.

**During**
- After the first boss, `/posprobe status` must show `boss pulls` above 0.
- `/reload` after every second boss. The game saves addon data only on `/reload` or logout.
- Turn on enemy nameplates (`V`).
- Open the world map once inside: do you see dots for other raid members? Write down yes or no.
- Write down any error or message spam, best with a screenshot.

**After**
1. `/posprobe status`, then `/reload`. Do not type `clear`.
2. Zip and upload, all from the same evening:
   - `Logs/WoWCombatLog*.txt`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderPositionProbe.lua`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderLogTracker.lua`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderRaidTools.lua`

## 6. What each file answers

| Question | Raw log | Probe |
|---|---|---|
| Is Kael'thas one fight on the real log? | Needed | |
| Which difficulty ID makes Warcraft Logs count kills? | Needed | Helps |
| Do positions of other players work in instances? | | Needed |
| Is the calculated overhealing right? | Needed | Needed |
| Which food, flask and elixir IDs does the server use? | | Needed |
| Who owns guardians such as Water Elementals? | Helps | Needed |

For the Warcraft Logs test see [`position-probe-test.md`](position-probe-test.md#warcraft-logs-kill-tag).

Still open with the Chronicle owner: which client (2.4.3 or 2.5.3) his replay came from, and whether he can share the
2.5.3 companion test version.
