# CrusaderLogTracker (Optional Companion Addon)

TBC Classic 2.5.3 addon that records what the server's combat log leaves out, so `clean_tbc_logs.py` can add it back:

- HP and mana/rage/energy of the group, their pets and their targets (including bosses) while anyone in the group is in combat
- Each player's class, race, level, talents and gear (item level, enchants, gems)
- Which player owns each pet, and guardians such as Water Elementals while their nameplate is visible
- The difficulty ID the game reports for each raid or dungeon

Stats and armor can only be read for the player running the addon.

## Install or Update
1. Copy the `CrusaderLogTracker` folder into `<WoW>\_classic_\Interface\AddOns\`, replacing any older version.
2. Enable **CrusaderLogTracker** in the character-select AddOns menu.

## Each Raid
1. Run `/clt clear` before the raid.
2. Stand near the group out of combat. Gear and talents are read by inspecting, which needs close range.
3. Run `/clt status` to see who is still missing.
4. After the raid, `/reload` or log out **before** running the parser. WoW only writes addon data to disk then.

Then run `python clean_tbc_logs.py`. The data file is found automatically, and the console shows how many events and players matched. Combat log and addon data must come from the same PC and the same raid.

## Commands
- `/clt status`: samples saved, gear captured, and who is missing
- `/clt clear`: clear saved data
- `/clt interval 0.5`: sampling interval in seconds (`0.1` to `5.0`, default `0.5`)
