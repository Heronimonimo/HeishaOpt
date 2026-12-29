# First days, going live and going back

What HeishaOpt does in its first hours and days, what to check while it runs in `shadow`, when it is ready for `on`,
and how to go back (or remove it) without leaving the heat pump in a state you did not choose.

<figure class="hd">
--8<-- "images/diagrams/first-days.svg"
</figure>

## The first hours

- **Right after the setup** HeishaOpt starts in **`shadow`**: it plans and shows what it would send, and sends nothing
  to the heat pump. The panel (**HeishaOpt** in the sidebar) shows a *Learning your house* notice during the first days.
- **Within minutes:** one minute after the start it runs a first fit of your house on the history Home Assistant already has, then makes the first
  plan (*Plan status*: "start-up: fitting the models (1-3 min), then the first plan"). After that it plans every 15
  minutes.
- **The first fit is not applied.** The fit at a start (also after every restart) only shows its result (the panel's
  *What it learned*); the plan keeps the values in use, on a new install **default house values**, so the first plans
  are rough. If the first fit looks sensible (a small *model error*, a plausible heat loss), apply it at once: panel →
  Settings → Learned values → **Use the learned values**.
- Without a Supported Model there is no plan at all (see [Troubleshooting](troubleshooting.md#no-plan-in-the-panel)).

## The first days

- **The daily fit** runs **every night at 03:35**, so the first one comes the first night. When Home Assistant was off
  then, it runs at the next start, or once the last fit is 36 hours old.
- **It is applied** when *Apply a fit automatically* is on (the default; Settings → Advanced → Fitting) and
  the fit could learn your house. Then the plan uses it at once, and in mode `on` (with *Set the heating curve* on) the heat pump's own heating curve is set from it.
- **Learn now** (Settings → Learned values) runs the same fit at once and applies it under the same rule. **Use the
  learned values** applies the last successful fit by hand, for example after a restart.
- With little history (a new sensor, a few days of statistics) the fits may fail or be rough; they get better every
  day. The 5-minute statistics for the water loop are kept only `purge_keep_days` (default 10 days).
- The *Learning your house* notice goes away after the first applied fit and 3 days (or with *Hide*, in that browser).

## What to check in shadow

For a few days (a cold spell is the best test), look at:

- **Sensor health** (`sensor.wpo_health`, the chip at the top): `ok`. `degraded` or `no plan` gives the reasons.
- **The plan** (*Now & plan*): the planned room temperature stays in your comfort band, and the heat follows the cheap
  and the mild hours. The *Plan* chip is not red (a plan less than 30 minutes old).
- **What it would send** (`sensor.wpo_steering`, the Heat pump tab): the water targets are temperatures you would
  accept for your radiators or floor, and on/off steps come at sensible moments.
- **What it learned:** the fit's model error and the heat loss look plausible; the *Fit* chip is not red.
- **Sources** (`sensor.wpo_sources`): every source points at the entity you expect.

## Ready for on

Switch the Mode to `on` when all of these hold:

- [ ] **Your Model is Steerable**: `on` is in the Mode list. (For a Model not yet tried on a real install, today the L
  Series, HeishaOpt asks you to confirm first: in the panel, and as a repair issue.)
- [ ] **Zone 1 is in direct mode** on the heat pump, **and set to water temperature**, not to its internal thermostat or a
  room thermistor.
- [ ] **Radiator valves and room thermostats** are fully open in the main rooms, at least in the room with the room
  sensor. HeishaOpt warms the house a little extra when electricity is cheap, and valves that close then block that heat.
  A few rooms you want cooler, such as bedrooms, can keep their thermostats, as long as enough water can still flow
  through the system.
- [ ] **A few days of sensible shadow plans**, and at least one applied fit.
- [ ] **No other controller** writes the water target, the heat pump's on/off, the pump duty or the heating curve (an
  automation, Node-RED, HeishaMon rules of your own); if one does, HeishaOpt pauses that item for 1 hour by default, and the
  repair issue *HeishaMon rules write what HeishaOpt steers* names rules that do.
- [ ] **HeishaMon's Installer settings topics are on** (no repair issue about them), so commands are not resent.
- [ ] **You know your own heating curve**: note the four zone 1 curve values (the HeishaMon integration's
  `number.…_z1_heat_curve_target_high_temp`, `…_target_low_temp`, `…_outside_high_temp`, `…_outside_low_temp`), because
  in `on` HeishaOpt writes its own curve after each applied fit.
- [ ] **The fallback rules**: right after switching to `on`, install HeishaOpt's rules on HeishaMon (panel → Settings →
  Advanced → HeishaMon → *Install HeishaOpt's rules on HeishaMon*; [Rules for HeishaMon](heishamon-rules.md)):

<figure class="hd">
--8<-- "images/diagrams/safety-net.svg"
</figure>

You can go without them, for example when your HeishaMon board can't run rules, but **only at your own risk**: if Home
Assistant or HeishaOpt stops, nothing takes over and your house can get cold. A repair notice asks you to confirm that.

In `on`, watch the room and the steering log closely the first days.

## Going back to shadow or off

Switching the Mode to `shadow` or `off` stops all writes at once. **HeishaOpt does not put anything back**: the heat
pump keeps what it was last given:

| What | Stays at |
|---|---|
| Water target | the last one sent (in direct mode the heat pump keeps heating to it) |
| Heating curve | the curve HeishaOpt wrote in `on` |
| Heat pump on/off | off, if HeishaOpt had switched it off for a planned off step |
| Max pump duty | the last steered value |
| Backup heater | its blocked / free state and *Heater on outdoor temp* as last set |

So, the clean way back from `on`:

1. Still in `on`, turn off the steering items (panel → Settings → Steering): *Stop the heat pump and its pump in planned
   off steps* (HeishaOpt switches the heat pump on again if it switched it off), *Steer the pump duty* (back to your own
   duty), *Steer the backup heater* (back to your *Heater on outdoor temp*). Wait a minute and check them.
2. Switch the Mode to `shadow` or `off`.
3. **Your own heating curve:** set the four `z1_heat_curve_*` values you noted back (the HeishaMon integration's
   numbers, or the heat pump's remote control). `sensor.wpo_heat_curve` shows the curve HeishaOpt computed and what it
   wrote last. Turning off *Set the heating curve from the House model after each fit* stops it writing the curve while
   you stay in `on`.
4. **The water target:** in direct mode set a water target yourself, or switch zone 1 back to the *compensation curve*
   on the remote control so the heat pump follows its curve again.
5. **With the fallback rules on HeishaMon:** 3 hours after the last water target they take over by themselves (heat
   pump on, your pump duty, the heating curve) and keep doing so as long as the rules are on HeishaMon. To hand the heat
   pump back completely, remove them (below).

## Removing HeishaOpt

1. Go back as above (steering items off, Mode `off`, your heating curve and zone 1 mode back).
2. **Remove HeishaOpt's rules from HeishaMon** (HeishaMon's web page → Rules): delete them, or restore your own rules
   from the backup `heishamon_rules_backup_<date>.txt` that HeishaOpt wrote to your Home Assistant configuration folder
   when it installed over them.
3. Settings → Devices & services → HeishaOpt → ⋮ → **Delete**. When it unloads, HeishaOpt switches the alternative
   outdoor sensor off if it had switched it on.
4. Remove it: Settings → Marketplace → *HeishaOpt* → ⋮ → *Uninstall* (HACS on 2026.10 and older: HACS → *HeishaOpt* →
   ⋮ → *Remove*), or delete `custom_components/wp_optimizer`; then restart Home Assistant.
5. Left behind, harmless: HeishaOpt's files in `.storage` (`wp_optimizer.*`), which
   you may delete, and HeishaMon's *Installer settings* topics if HeishaOpt turned them on.
