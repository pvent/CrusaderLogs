# CrusaderRaidTools

Standalone Raid Leader helper addon for TBC Classic 2.5.3.

## Features

- **Crash & `/reload`-safe Raid Cooldowns:** tracks Innervate, Rebirth, Soulstone, Bloodlust/Heroism, Mana Tide, Shield Wall, Last Stand, Challenging Shout, Misdirection, Fear Ward, Pain Suppression, Divine Intervention, and BoP. Cast timestamps use wall-clock `time()` in `CrusaderRaidToolsDB`, so timers survive `/reload` and disconnects.
- **Clear status highlighting:** Ready (green), On CD (yellow countdown), Owner Dead (red), Offline (grey).
- **Officer / Raid sync:** broadcasts casts over addon channel `CRT1` so raiders/officers stay in sync.
- **Food, Flask & Raid Buffs audit:** `/crt check` (local chat) or `/crt check raid` (posts to raid chat).
- **Pull snapshots:** automatically records missing food/flasks at boss pull; review with `/crt history`.

## Install

Copy `addon/CrusaderRaidTools` into `<WoW>/_classic_/Interface/AddOns/CrusaderRaidTools`.
