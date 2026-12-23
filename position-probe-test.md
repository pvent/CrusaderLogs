# Raid night test

The probe starts recording by itself when you log in. You only play, and save at the end.

## Before the raid

1. Get the latest version of the branch, including the parser. The previous parser version crashed with companion data.
2. Copy these three folders from `addon/` into your client's `Interface/AddOns/`, replacing the old ones:
   `CrusaderPositionProbe`, `CrusaderLogTracker`, `CrusaderRaidTools`.
3. Start the game and type `/clt clear` if your old companion data is already processed.
4. Outside the raid, near another player, type:

   ```
   /posprobe status
   ```

   Then walk and turn for a few seconds. It should say `Automatic: on` and `runs` above 0.
   `CrusaderRaidTools` starts the combat log when you enter a raid.

## During the raid

- Just play. `/posprobe status` shows whether it is recording.
- Turn enemy nameplates on (`V`). Friendly ones too if you can: they help find who owns guardians.
- **Look once inside the raid:** open the world map. Do you see dots for other raid members?
  Also check the minimap. Write down yes or no.
- Type `/reload` in a break, for example after every second boss. The game saves addon data only on
  `/reload` or logout, so a crash loses everything since the last one.
- If you get errors or stutter, type `/posprobe stop`.

### CrusaderRaidTools, when there is time

- Do the right players show up for each spell? Talent spells need the player close by, out of combat.
- Does a used cooldown count down, and continue after `/reload`?
- Does a dead player show red?
- With a second person running the addon: do both see the same cooldowns?
- Is the food and flask check right for players you can verify? Note wrong names.

## After the raid

1. Type `/posprobe status` and check that `runs` and `boss pulls` are above 0. Then `/posprobe stop` and `/reload`.
   Copy the files before typing any `clear`. `CrusaderPositionProbe.lua` should be far bigger than 1 KB.
2. Collect these from the same raid:
   - `Logs/WoWCombatLog*.txt` (the raw log)
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderPositionProbe.lua`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderLogTracker.lua`
   - `WTF/Account/<ACCOUNT>/SavedVariables/CrusaderRaidTools.lua`
3. The files contain character names, and the raw log contains everything the combat log saw. Push them only
   if you are fine with that being in the repo.

## Warcraft Logs kill tag

Process the same raw log twice and upload both, then compare whether kills count as kills:

```
python clean_tbc_logs.py "<raw log>" -o normal.txt
python clean_tbc_logs.py "<raw log>" -o tbc-ids.txt --difficulty 176
```

`176` is for 25-player raids, `175` for 10-player.

## What the probe records

| Data | Used for |
|---|---|
| Position, map, facing and distance functions for the whole group | Replay positions |
| Positions every second in combat, only if one of those functions works | A first real replay |
| Range checks, with the range the client itself reports | Distance estimates if positions are blocked |
| Names of all functions the client offers | Finding custom ones |
| Boss events and difficulty from the game | The kill tag on Warcraft Logs |
| Everyone's buffs at each boss pull | Correct food, flask and elixir lists |
| Health before and after heals | Checking overhealing |
| Combat event examples, summon count, guardian tooltips | Linking guardians to owners |

Single tests: `/posprobe all`, `move`, `cleu`, `scan`. `/posprobe clear` deletes the results.

## Next steps after the raid

1. **Share the collected files** — raw combat log plus the three SavedVariables files (`CrusaderPositionProbe.lua`, `CrusaderLogTracker.lua`, `CrusaderRaidTools.lua`).
2. **Review position probe results** — check which position/facing/map functions returned real coordinates inside the raid, whether raid positions updated over time, and whether any custom functions appeared in the API scan. This decides whether client-side replay positioning is possible.
3. **Compare Warcraft Logs kill tags** — check the two uploads (default `3`/`4` vs `--difficulty 175`/`176`) and the boss events recorded by the probe to see what fixes `partial: 1`.
4. **Verify overhealing** — compare the probe's real HP before/after heals against the parser's reconstructed overhealing.
5. **Check guardian owners** — compare tooltip owner lines and summon counts against unmapped pets (like water elementals).
6. **Review `CrusaderRaidTools`** — note whether cooldowns showed for the right players, survived `/reload`, synced between two users, and whether food/flask/buff checks were accurate.
7. **Follow up with the Chronicle owner** — ask which client (2.4.3 vs 2.5.3) the replay came from and whether he can share the 2.5.3 companion test version.

