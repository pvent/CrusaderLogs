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
- **Who it was used on:** Soulstone, Innervate, Divine Intervention, Blessing of Protection, Lay on Hands,
  Pain Suppression, Power Infusion, Fear Ward, Misdirection and Rebirth show `Caster > Target`.
- **My buffs list:** a small list of players who miss a buff you can cast, or have under 3 minutes left.
  Left-click casts the single buff, right-click the group version. The top button always casts the next one
  in range; for a key, make a macro with `/click CrusaderRaidToolsBuffNext`. Paladins change the blessing
  for a class with the mouse wheel. It hides in combat, because the game does not allow click-casting changes then.
- **Crowd control breaks:** who broke a Polymorph, Shackle, Trap, Sap and so on, and with what (`/crt cc`).
  The server does not log this, so it is the last hit before the control ended; simultaneous hits show both names.
- **Group tools (off by default):** invite on a keyword, invite the guild by rank, automatic assist by guild rank.
  You choose where keywords count: whispers, guild, officer, say and yell, or any channel by name.
- **Invite from Raid-Helper** signups, a comp, a CSV or a plain list of names (see below).
- **Sync** between everyone who runs the addon, so late joiners get running cooldowns.
- **Boss pull history** of who was missing consumables or buffs, with kill or wipe and the length.
- **Unrecognised buffs:** at a boss pull, long buffs on players who seem to lack food or a flask are saved, so missing IDs can be added (`/crt unknown`).
- **Auto combat log:** automatically turns on `/combatlog` when you enter a raid or dungeon (toggleable in Options -> Behaviour).
- Options for size, font, texture, colours, order and visibility. Test mode shows made-up players.

## Commands

| Command | Does |
|---|---|
| `/crt` | Options |
| `/crt show`, `/crt lock`, `/crt test` | Show or hide, lock, test mode |
| `/crt check`, `/crt check raid` | Raid check window, or post it to the group |
| `/crt log`, `/crt history` | Recent tracked casts, saved boss pulls |
| `/crt buffs` | My buffs list on or off |
| `/crt cc` | Crowd control breaks |
| `/crt unknown` | Buffs that may be unlisted food, flasks or elixirs |
| `/crt invite` | Invite online guild members of the chosen rank (asks once more) |
| `/crt import` | Invite from Raid-Helper or a list of names |
| `/crt words inv invite` | Change the invite keywords |
| `/crt sync` | Ask the group for cooldowns |
| `/crt clear`, `/crt reset` | Clear tracked data, reset settings |

## Invite from Raid-Helper

1. `/crt import`, paste the link of the event or raid plan and press **Read**. Addons cannot open web pages, so
   the link turns into the address of the event data.
2. Copy that address into your browser, copy everything on the page and paste it back. Press **Read** again.
3. Check the list. Bench, late, tentative and absent players start unticked. If a Discord name is not the character name,
   click the character and type the right one; it is remembered for the next raid.
4. Press **Invite**. You can press it again later for those who did not join.

A CSV with a `name` column, or names separated by commas or lines, works too.

## Saved data

Cooldowns survive `/reload` and logging out. WoW only writes saved data at those moments, so **a game
crash loses anything newer**. After a crash the addon asks other users in the group for running cooldowns.

## Install

Copy `addon/CrusaderRaidTools` to `Interface/AddOns/CrusaderRaidTools` in the folder of your client.
