# Position Probe Test Instructions (`CrusaderPositionProbe`)

This standalone addon tests every plausible client-side position, facing, speed, distance, range, map, and live-CLEU API on the custom 2.5.3 client and saves all results to `SavedVariables` so you don't have to copy chat output.

## 1. Install
Copy the folder:
```
addon/CrusaderPositionProbe
```
into your WoW client's:
```
Interface\AddOns\CrusaderPositionProbe
```
Restart WoW (or `/reload` if already copied before launch) and make sure **CrusaderPositionProbe** is enabled in the AddOns list.

## 2. Run the Tests

### A. One-time API surface scan (anywhere)
Scans `_G` and all `C_*` namespaces for any position, map, coordinate, distance, range, or custom server/client functions:
```
/posprobe scan
```

### B. Outdoor baseline (e.g. Shattrath or outside a raid)
Target a nearby player or NPC, then run:
```
/posprobe all outdoor
/posprobe move outdoor
```
(After `/posprobe move outdoor`, walk and turn your camera for 3 seconds.)

### C. Inside a Raid or Dungeon — Out of Combat
Enter any raid or dungeon (ideally with at least 1 party/raid member inside with you). Target a mob/boss or party member, then run:
```
/posprobe all instance_ooc
/posprobe move instance_ooc
```
(Walk and turn for 3 seconds after `move`.)

### D. Inside a Raid or Dungeon — In Combat
While in combat with a mob/boss (and with `/combatlog` enabled):
```
/posprobe all instance_combat
/posprobe cleu
```
Keep attacking/casting/healing for a few seconds so `/posprobe cleu` captures up to 25 live `CombatLogGetCurrentEventInfo()` events.

## 3. Save & Share Results
When done, flush SavedVariables to disk:
```
/reload
```
Then grab the file:
```
WTF\Account\<YOUR_ACCOUNT>\SavedVariables\CrusaderPositionProbe.lua
```
Push it to the repo (or paste it in chat) and we'll have a complete picture of:
- Which position/facing/map APIs work outdoors vs. inside instances vs. in combat
- Whether any custom or lesser-known functions exist in `_G` or `C_*`
- Whether `ClosestUnitPosition` works on raid bosses/mobs
- Whether range buckets (`UnitInRange`, `CheckInteractDistance`, `IsItemInRange`) work reliably in raids
- Whether live `CombatLogGetCurrentEventInfo()` carries any extra position data compared to `WoWCombatLog.txt`
