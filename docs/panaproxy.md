# PanaProxy (experimental)

[PanaProxy](https://github.com/IoTLabs-pl/PanaProxy) by IoTLabs is an ESPHome device on the same plug of the heat pump
as HeishaMon. HeishaOpt can use it instead of HeishaMon: it learns your house, makes plans and, if you want, steers the
heat pump. Support is **experimental**: steering through a PanaProxy has not been tried on a real heat pump yet.
Follow and discuss it in [issue #95](https://github.com/Heronimonimo/HeishaOpt/issues/95).

## Install it

It is in HeishaOpt from 2026.12.0b44, a beta: [install HeishaOpt](getting-started.md) through HACS with beta versions
enabled, and skip what is said about HeishaMon there.

HeishaOpt finds the PanaProxy by itself when there is no HeishaMon. With both, pick the PanaProxy as the device on the
first setup screen. If it says the Model is unknown, choose yours under *Heat pump Model*.

## Let it steer

HeishaOpt starts in `shadow`: it plans and shows what it would do, but sends nothing. Look at that for a few days first
and go through [the checklist](first-days.md#ready-for-on). Then:

1. **Zone 1 must be in direct mode** with *water temperature* as its sensor, set on the heat pump's own control panel.
2. **Restart the PanaProxy after that**, for example by taking its power off for a moment. It takes on the direct mode's
   range (20 to 65 °C) only when it restarts. Until then a repair issue asks for it.
3. **Turn off other automations** that write to the heat pump, also ESPHome ones.
4. **Set the Mode to `on`** and confirm the notice under Settings → System → Repairs. HeishaOpt starts steering only
   after that. As with HeishaMon, `on` is there for [the Models it can steer](supported-models.md).

!!! danger "There is no safety net"
    When Home Assistant, HeishaOpt or your network stops, nothing takes over. The heat pump keeps its last water target,
    whatever the weather does, and if it was off, it stays off. Your house can get cold, for example while you're away.
    On HeishaMon, HeishaOpt's rules catch this; a PanaProxy can't run them. **You run it this way at your own risk. The
    makers of HeishaOpt accept no liability for any damage or costs.**

## What works, and what doesn't yet

- **Works:** the readings, the House model, the plan with hot water, the suggested heating curve and the panel. In mode
  `on` also the water target, the heat pump on and off, the pump duty, the hot-water tank (*Plan hot water*) and the
  heating curve.
- **Doesn't work, because it needs rules on HeishaMon:** the [frost valve guard](using-it.md#frost-valve-guard), the
  alternative-sensor boost and *Stop the water pump between runs (DHW only)*. With a hot-water tank the water pump
  therefore runs on between runs.
- **Not read:** the refrigerant pressure, the backup heater's capacity and its release (their values differ from
  HeishaMon's).
- **Entities:** HeishaOpt knows them by their names in PanaProxy's firmware. Your own names and entity ids in Home
  Assistant don't matter. In firmware you built yourself with other names, choose the entities by hand in the setup.
- **History:** HeishaOpt learns from Home Assistant's statistics, so the longer your PanaProxy has been in Home
  Assistant, the better the first plans are.
