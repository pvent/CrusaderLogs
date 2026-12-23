# Quick test checklist — WCL kills, pets & CrusaderRaidTools

Short steps to verify each new fix in-game and on Warcraft Logs.

## 1. WCL kill / invalid tag (`partial: 1`)

The parser now defaults to TBC Classic raid difficulty IDs (`3` for 10-man, `4` for 25-man) instead of `1` (5-man party), and emits `SWING_DAMAGE_LANDED` alongside `SWING_DAMAGE`.

1. Re-process a raw raid log that had boss kills:
   ```
   python clean_tbc_logs.py "<raw log>" --companion-data "<WoW>\WTF\Account\<ACCOUNT>\SavedVariables\CrusaderLogTracker.lua"
   ```
2. Check the console output:
   - `SWING_DAMAGE_LANDED emitted` is > 0.
   - No `WARNING: <Boss> has 0 player HP samples` lines appear.
3. Upload the output to WCL and check if boss kills now show as **Kills** instead of wipes (`partial: 1`).
4. If kills are still marked invalid, try one upload with `--difficulty 1` to compare, and send the WCL report link.

## 2. Pet & summon attribution (`CrusaderLogTracker` v2.2.0)

1. Update `Interface\AddOns\CrusaderLogTracker` from `addon/CrusaderLogTracker`.
2. In-game, have a Priest/Druid/Shaman/Warlock summon a temporary guardian (Shadowfiend, Treants, Fire/Earth Elemental, etc.), then `/reload`.
3. Check `WTF\Account\<ACCOUNT>\SavedVariables\CrusaderLogTracker.lua` under `["pets"]` — the summon GUID should be mapped to `Player-...~<Name>`.

## 3. `CrusaderRaidTools` (cooldowns & buff audit)

1. Copy `addon/CrusaderRaidTools` into `Interface\AddOns\CrusaderRaidTools` and `/reload`.
2. **Persistence test:** cast any tracked CD (e.g. Innervate, Misdirection, Fear Ward, BoP, Last Stand) -> confirm it turns yellow with a countdown -> `/reload` -> confirm the countdown continues accurately.
3. **Dead/Offline test:** confirm a dead raid member with a tracked CD shows `DEAD` in red.
4. **Buff & consume audit:** run `/crt check` in a raid (local output only) or `/crt check raid` (posts to raid chat). After a boss pull, run `/crt history` to see the saved snapshot.
