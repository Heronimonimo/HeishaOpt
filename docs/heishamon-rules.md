# HeishaOpt's rules for HeishaMon

HeishaOpt's rules run on HeishaMon itself (its rules engine), so that the safety does not depend on Home Assistant:

- the **dead-man fallback**, recommended for **every install in mode `on`**: when HeishaOpt (or Home Assistant, or the
  network) stops sending a new water target for 3 hours, HeishaMon puts the alternative sensor back, switches the heat
  pump on, restores your pump duty and follows HeishaOpt's
  heating curve by itself. Without it, a heat pump in direct mode keeps
  the last water target for as long as HeishaOpt is gone. Install the rules right after you switch to `on` ([First
  days](first-days.md#ready-for-on)); in `shadow` no water targets come, so the fallback would take over;
- the **defrost guard**, only in the rules when you use the expert alternative-sensor boost and its sensor reads with an offset (one that doesn't is a normal outdoor sensor, and the fallback leaves it on): it forces a defrost at the real outdoor
  temperature behind the lowered reading;
- the **frost valve guard**, only in the rules when you switch it on (Settings → Advanced → *HeishaMon*): short pump rounds
  when the water in the unit gets cold and stands still ([how it works](using-it.md#frost-valve-guard)).

<figure class="hd">
--8<-- "images/diagrams/safety-net.svg"
</figure>

HeishaOpt fills them in with your own values; this page explains what you paste and how HeishaOpt delivers and checks
them.

## Getting your rules

Your rules are generated from your Model (its defrost condition from the service manual, in the catalogue from
`tools/modelbuild/hw/hardware/series/`), your alternative-sensor offset and slope (the panel's Settings → Advanced) and your pump duty. Get them, filled in, from:

- the panel → Settings → Advanced → *HeishaMon rules to paste* (to copy; installing: below);
- the service `wp_optimizer.heishamon_rules` (Developer tools → Actions, *Return response*): `rules`, `marker`, and
  the last read-only `check`;
- the repair issue *Alternative-sensor boost: no matching defrost guard on HeishaMon*.

**With or without the defrost guard:** without the boost the rules hold only the fallback, so every heat pump HeishaOpt
steers can have them, also a K Series, whose defrost condition is not known. To use the boost, switch *Use the alternative
outdoor sensor* on: HeishaOpt says that the guard is missing, and from then on the rules in the panel (and *Install on
HeishaMon*) hold it. Install them and switch the boost on again. Rules that already hold the guard stay good without the
boost; there is no need to install them again.

## What they look like (template)

```
on heishaopt_r<version>_<hash> then        // the version block: <hash> covers the defrost guard and your values
   #hoRules = 1;
end

on System#Boot then
   #altA = <offset>;                       // your alternative-sensor offset (K)
   #altB = <slope>;                        // your slope (K/K)
   #userDuty = <pump duty>;                // when HeishaOpt knows it
   #quietLimit = 180;                      // min without a new water target → the fallback
   ...
   setTimer(91, 60);
end

on calcReal then ... end                   // the real outdoor temperature behind the lowered reading
on @Z1_Heat_Request_Temp then ... end      // a new water target from HeishaOpt resets the fallback
on @Defrosting_State then ... end
on timer=91 then ... end                   // every minute: the defrost guard, the dead-man timer
on deice then ... end                      // only with the boost: your Model's deice line, @SetForceDefrost
on timer=92 .. timer=95 then ... end       // the fallback: alternative sensor back, heat pump on, pump duty, curve
on curveTarget then ... end                // HeishaOpt's heating curve for your house, as numbers
on timer=96 then ... end                   // with a hot-water tank: the Normal tank target back (@SetDHWTemp)
on timer=97 then ... end                   // with *DHW only* between runs: your operating mode back (@SetOperationMode)
on timer=98 then ... end                   // with the frost valve guard: every minute, start or end a pump round (@SetPump)
on frostStart, frostRound, ... then ... end
```

HeishaOpt uses timers **91–95**, **96** with a hot-water tank **97** with *Stop the water pump between runs (DHW only)* and **98** with the frost valve guard (91–99 are reserved for it). The tank step sets the
*Normal tank target* back when HeishaOpt falls silent, since *Plan hot water* keeps the Tank target at the *Tank floor*
between runs; it does not change the guard's version or hash. With *Plan hot water* on, rules of your own that write
`SetDHWTemp` or `SetForceDHW` are a conflict too. Rules of your own can stay next to them, as long as they
have no other `on System#Boot`, `on deice`, `on calcReal` or `on @Defrosting_State` block and do not write what
HeishaOpt steers (below). A complete example for a J Series 5 kW is `tests/data/heishamon_rules_v1.txt` (timers 1–5
there are 91–95).

**The heating curve is in the rules (since 2026.12.0b33).** The fallback's water target comes from the House model:
the water your house needs from −20 °C up to where it falls to the floor (room + Heat_Delta + 0.5 K), at your own pump
duty, never above *Max flow temperature*. Before, the rules read the heat pump's four curve values; but in direct mode
one of them (*Target_High*) is the water target itself, so the fallback changed its own curve and after some hours the
water was too warm, or too cold in frost (#52). Install the rules again if you have them from before.

## Install on HeishaMon (opt-in)

The panel → Settings → Advanced → *HeishaMon* → *Install HeishaOpt's rules on HeishaMon*, then confirm what it says
installing does. Only in mode *on* (the fallback steers the heat pump when
no new water target comes from HeishaOpt). Never automatic. HeishaOpt:

1. reads HeishaMon's rules (`GET /rules`);
2. none, or only HeishaOpt's own (older) rules: replaces them after your confirmation;
   rules of your own: says so; *Back up and overwrite* or *Cancel* (no merging);
3. backs up what was there to `heishamon_rules_backup_<YYYYmmdd-HHMMSS>.txt` in your Home Assistant configuration
   folder;
4. sends the rules (`POST /saverules`, as HeishaMon's editor does) and reads them back; HeishaMon keeps its old rules
   when new ones do not parse, which the read-back shows. With MQTT in Home Assistant it also reads HeishaMon's
   retained `<topic base>/rules/state` (1: rules running).

## Read-only checks and repairs

- When you switch the boost on, after every start and daily at 04:17 while it is on: the defrost guard must match
  (`heatpump/defrost_guard.py`), else the boost stays or goes off.
- After every start, 15 minutes after HeishaOpt starts steering and daily at 04:23: HeishaMon's rules are read (never
  written). Repairs:
  - *HeishaOpt runs without a safety net*: HeishaOpt steers, but none of its rules are on HeishaMon. You can run it that
    way, **at your own risk**: if Home Assistant or HeishaOpt stops, nothing takes over, and your house can get cold. Confirm
    it once; it comes back only if the rules were installed and are gone later;
  - *HeishaOpt's rules on HeishaMon are out of date*: the fallback was edited or is from an older version, or the fallback's heating curve differs: the rules are from before 2026.12.0b33, or their
    water is 2 K or more from HeishaOpt's curve now (a different room target, or a House model that learned more);
  - *HeishaMon rules write what HeishaOpt steers*: blocks of your own that write the water target
    (`@SetZ1HeatRequestTemperature`), heat pump on/off (`@SetHeatpump`), pump duty (`@SetMaxPumpDuty`), the
    alternative sensor (`@SetAltExternalSensor`), the backup heater (`@SetRoomHeaterState`, `@SetHeaterOnOutdoorTemp`),
    a forced defrost (`@SetForceDefrost`), the heating curve (`@SetCurves`) or, with the frost valve guard, the water
    pump (`@SetPump`);
  - *The frost valve guard does not work yet*: it is switched on, but the installed rules don't hold it as it is now.
