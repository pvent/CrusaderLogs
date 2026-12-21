# CrusaderLogTracker (Optional Companion Addon)

Lightweight TBC Classic 2.5.3 addon that records raid/party/target HP and primary Resource (Mana/Rage/Energy) snapshots into `SavedVariables` so `clean_tbc_logs.py` can populate Warcraft Logs ACL HP and Resource graphs.

## Install
1. Copy the `CrusaderLogTracker` folder into:
   `<WoW>\_classic_\Interface\AddOns\CrusaderLogTracker`
2. Enable **CrusaderLogTracker** in the character-select AddOns menu.
3. After a raid, `/reload` or log out so WoW flushes:
   `<WoW>\_classic_\WTF\Account\<ACCOUNT>\SavedVariables\CrusaderLogTracker.lua`

## Usage with `clean_tbc_logs.py`
```powershell
python clean_tbc_logs.py --companion-data "D:\...\WTF\Account\<ACCOUNT>\SavedVariables\CrusaderLogTracker.lua"
```
Running `clean_tbc_logs.py` **without** `--companion-data` works normally with zero dependency on this addon.

## In-Game Commands
- `/clt status` — show saved sample count and interval
- `/clt clear` — clear saved samples before a new raid
- `/clt interval 0.5` — adjust sampling interval in seconds (`0.1`–`5.0`, default `0.5`)
