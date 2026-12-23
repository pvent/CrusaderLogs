# CrusaderRaidTools

Raid cooldown tracker and food/flask/buff check for the TBC 2.5.3 client. It works on its own;
the log parser does not need it.

## What it does

- **Cooldown tracker** with spell icons for 19 raid cooldowns (Innervate, Rebirth, Soulstone,
  Bloodlust/Heroism, Ankh, Mana Tide, Pain Suppression, Power Infusion, Shield Wall and more).
  Ready is green, on cooldown is yellow with a timer, dead is red, offline is grey.
- **Only spells a player really has.** Talent spells appear after the player was inspected (close by,
  out of combat), used the spell, or runs this addon too.
- **Raid check** for food, flask or elixirs, weapon oils, raid buffs and every blessing separately, with
  "has/possible" per player. It opens on a ready check. **Only my buffs** lists who needs a buff you can cast.
  Other players' oils are known only if you were near when they applied them; otherwise it shows `?`.
- **Sync** between everyone who runs the addon, so late joiners get running cooldowns.
- **Boss pull history** of who was missing consumables or buffs.
- **Auto combat log:** automatically turns on `/combatlog` when you enter a raid or dungeon (toggleable in Options -> Behaviour).
- Options for size, font, texture, colours, order and visibility. Test mode shows made-up players.

## Commands

| Command | Does |
|---|---|
| `/crt` | Options |
| `/crt show`, `/crt lock`, `/crt test` | Show or hide, lock, test mode |
| `/crt check`, `/crt check raid` | Raid check window, or post it to the group |
| `/crt log`, `/crt history` | Recent tracked casts, saved boss pulls |
| `/crt sync` | Ask the group for cooldowns |
| `/crt clear`, `/crt reset` | Clear tracked data, reset settings |

## Saved data

Cooldowns survive `/reload` and logging out. WoW only writes saved data at those moments, so **a game
crash loses anything newer**. After a crash the addon asks other users in the group for running cooldowns.

## Install

Copy `addon/CrusaderRaidTools` to `Interface/AddOns/CrusaderRaidTools` in the folder of your client.
