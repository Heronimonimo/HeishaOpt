# PanaProxy (experimental)

[PanaProxy](https://github.com/IoTLabs-pl/PanaProxy) by IoTLabs is an ESPHome device on the same plug of the heat pump
as HeishaMon. HeishaOpt can read it instead of HeishaMon. Support is **experimental and in shadow mode only**: HeishaOpt learns your
house, makes plans and shows what it would do, but it **sends nothing to the heat pump**, whatever the *Mode* says.
Follow and discuss it in [issue #95](https://github.com/Heronimonimo/HeishaOpt/issues/95).

## Install it

It is in HeishaOpt from 2026.12.0b44, a beta: [install HeishaOpt](getting-started.md) through HACS with beta versions
enabled, and skip what is said about HeishaMon there.

HeishaOpt finds the PanaProxy by itself when there is no HeishaMon. With both, pick the PanaProxy as the device on the
first setup screen. If it says the Model is unknown, choose yours under *Heat pump Model*.

## What works, and what doesn't yet

- **Works:** the readings, the House model, the plan with hot water, the suggested heating curve and the panel.
- **No steering:** when Home Assistant stops, HeishaOpt's rules on HeishaMon let the heat pump follow its heating curve
  again. PanaProxy has no such rules yet, so the last water target would stay.
- **Not read:** the refrigerant pressure, the backup heater's capacity and its release (their values differ from
  HeishaMon's).
- **Entities:** HeishaOpt knows them by their names in PanaProxy's firmware. Your own names and entity ids in Home
  Assistant don't matter. In firmware you built yourself with other names, choose the entities by hand in the setup.
- **History:** HeishaOpt learns from Home Assistant's statistics, so the longer your PanaProxy has been in Home
  Assistant, the better the first plans are.
