# Next steps

Status on 24 December 2026, after the raid log and the Sethekk Halls test.

## 1. What is answered and what is open

| Question | Answer |
|---|---|
| Positions inside instances | **Blocked by the 2.5.3 client.** In Sethekk Halls every position function returned nothing for all units, even yourself, and so did facing. The raid log has only zeros too. No more position tests are needed |
| Kael'thas as one fight | Confirmed on the real log: one kill, 11:30 |
| Lurker as one fight | Fixed, confirmed on the real log: one kill, 3:53 |
| Absorbs | Parser now credits them. **Open:** check that Warcraft Logs shows them |
| Difficulty ID for kills on Warcraft Logs | **Open:** needs two uploads, see part 3 |
| Overhealing check, food and flask IDs, guardian owners, boss events | **Open:** needs a filled probe file from a raid, see part 4 |

The uploaded `CrusaderPositionProbe.lua` files are not the ones the game is using: version 1.3.0 always writes a
`history` list, and they have none. Search the whole client folder for `CrusaderPositionProbe.lua` and take the one with
**today's date and more than 1 KB**. It is useful for its list of client functions, but not urgent.

## 2. Update the addons

Close the game. Copy all three folders from `addon/` to `Interface/AddOns/` and replace the old ones.
Your settings stay, they are stored in `WTF`.

| Addon | Version | Needed? | What changed |
|---|---|---|---|
| `CrusaderRaidTools` | 2.2.1 | Yes | Readable header, windows no longer mix, rebuff list, crowd control breaks, invites, spell targets, less inspect spam |
| `CrusaderLogTracker` | 2.2.1 | Yes | Less inspect spam |
| `CrusaderPositionProbe` | 1.3.1 | For the next raid | Says clearly whether it is recording |

Turn off your other combat log addon: `CrusaderRaidTools` starts the log in raids and dungeons.
Also update the parser (`clean_tbc_logs.py` and `tbc_encounters.json`), which now treats Kael'thas and Lurker as one fight and credits
shields to their caster.

## 3. Warcraft Logs test, no raid needed

Use the original, unsplit log of 23 December:

```
python clean_tbc_logs.py "<raw log>" -o normal.txt
python clean_tbc_logs.py "<raw log>" -o tbc-ids.txt --difficulty 176
```

Upload both and compare:
1. Do kills count as kills in one of them?
2. Healing tab: does Power Word: Shield show for the priests? The parser prints the expected totals under `Absorbs credited`
   (for all of the raid, trash included).
3. Is Lurker one fight, and Kael'thas too?

If the healing looks wrong, add `--no-absorb-reconstruction` and upload again to compare.

## 4. Next raid

The raid does not need the same people, and nobody else needs an addon. A raid is needed for boss events, the difficulty
ID, buffs at the pull and healing on many players.

**Before**
- The 23 December data is already in the repo, so `/clt clear` is safe now. Do **not** clear the probe.
- `/posprobe status` must say `RECORDING` and `combat log: on` once you are inside the raid.

**During**
- After the first boss, `/posprobe status` must show `boss pulls` above 0.
- `/reload` after every second boss. The game saves addon data only on `/reload` or logout.
- Turn on enemy nameplates (`V`).
- Write down any error or message spam, best with a screenshot.

**After**
1. `/posprobe status`, then `/reload`. Do not type `clear`.
2. Zip and upload, all from the same evening:
   - `Logs/WoWCombatLog*.txt`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderPositionProbe.lua`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderLogTracker.lua`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderRaidTools.lua`

## 5. For the Chronicle owner

- Which client did the replay come from? The 2.5.3 client blocks positions in instances for every addon.
- If it came from 2.4.3: did it record real positions inside a TBC raid?
- Can he share the 2.5.3 companion test version?
