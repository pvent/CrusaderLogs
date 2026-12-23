# Tests

All current in-game and Warcraft Logs tests are in [position-probe-test.md](position-probe-test.md).

Known so far:

- The raw logs checked contain no `SPELL_SUMMON` lines, so the companion may never see summons as events.
  The probe counts them and reads guardian tooltips instead.
- It is not known yet whether Warcraft Logs wants difficulty 3/4 or 175/176 for these raids.
