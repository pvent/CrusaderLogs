# Position API test

Checks whether the custom 2.5.3 client lets addons read player and unit positions inside a raid. The result decides whether the CrusaderLogTracker companion can record positions for the parser.

## When to run

- Inside a raid instance (Hyjal, SSC, Karazhan, etc.).
- In a raid group, with at least one other raid member nearby.
- With a boss or a mob targeted.

## Commands

Paste each line into the chat box and press Enter.

**1. Players and target**

```
/run for _,u in ipairs({"player","raid1","raid2","target"}) do print(u, pcall(UnitPosition,u)) end
```

**2. Map position and facing**

```
/run local m=C_Map.GetBestMapForUnit("player") local p=m and C_Map.GetPlayerMapPosition(m,"player") print("map",m,p and p:GetXY()) print("facing",GetPlayerFacing())
```

**3. Extra position or distance functions added by the client**

```
/run for k,v in pairs(_G) do if type(v)=="function" and (k:find("Position") or k:find("Distance")) then print(k) end end
```

## What to report

Send the chat output or a screenshot, along with:

- The instance and the boss or mob you targeted.
- Whether you were in a raid group (not just a party).

## How to read the results

| Result | Meaning |
|---|---|
| `player` and `raid` lines show numbers | Positions of all raid members are readable. |
| `target` shows numbers too | Bosses and adds are readable whenever they are targeted. |
| Only the map line returns coordinates | Player positions are readable, converted using the map bounds from the log. |
| `true` with nothing after it, or `nil` everywhere | Blocked through the standard functions. |
| Line 3 lists a name not seen before | Possible custom API; report the name. |
