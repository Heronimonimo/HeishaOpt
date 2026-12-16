![HeishaOpt](images/heishaopt-logo-light.svg#only-light)
![HeishaOpt](images/heishaopt-logo-dark.svg#only-dark)

*A heat pump optimiser for Panasonic Aquarea through HeishaMon.*

**[Live demo](https://heronimonimo.github.io/HeishaOpt/demo/)** ·
**[Getting started](getting-started.md)** ·
[Supported heat pumps](supported-models.md) ·
[How it works](how-it-works.md) ·
[Using it](using-it.md) ·
[Troubleshooting](troubleshooting.md) ·
[Report an issue](https://github.com/Heronimonimo/HeishaOpt/issues)

[![The HeishaOpt panel in Home Assistant: the plan for the next 48 hours (heat, electricity and price) and the room temperature within the comfort band. Synthetic data; click for the interactive demo.](images/panel-demo.png)](https://heronimonimo.github.io/HeishaOpt/demo/)

<sub>The HeishaOpt panel with simulated data. [Try the interactive demo](https://heronimonimo.github.io/HeishaOpt/demo/): zoom, hover, switch tabs and change settings (nothing is saved).</sub>

> **Built for my own home, shared for anyone.** I originally built HeishaOpt for my own house and my own Panasonic heat pump. It is now open for others to use, and feedback is very welcome: open an [issue](https://github.com/Heronimonimo/HeishaOpt/issues) with what works, what doesn't, and what your heat pump and house do differently. Much of this integration was developed and researched with AI tools, and I encourage you to do the same: use your own heat pump's data and an AI assistant to test ideas, measure what your system actually does, and find further improvements. Share what you find, as an issue or a pull request.

## What it does

A Home Assistant integration that heats your house when electricity is cheap and the heat pump runs efficiently, while keeping the rooms within your comfort band.

Every 15 minutes (30 seconds before the quarter hour) it plans up to 48 hours ahead, as far as the prices and the weather forecast reach. The plan uses a model of your **house**, learned every night from your own Home Assistant history, and a **unit map** of your heat pump Model, built from public data. It can just advise (`shadow`), or steer the heat pump itself (`on`) through the HeishaMon integration: the water target, the heating curve, on/off in planned off steps, and optionally the pump duty, the backup heater and (expert) the alternative outdoor sensor. Everything is shown in its own **[HeishaOpt panel](panel.md)** in the sidebar.

## Who it is for: any electricity tariff

- **Dynamic** (hourly or 15-minute prices, e.g. Nord Pool, ENTSO-e): the plan shifts heat to the cheap hours as well as to the efficient ones.
- **Fixed** (one price per kWh): the plan uses as little electricity as your comfort band allows: more heat in the mild hours (higher COP), the lowest water temperature that does the job, few starts, and the house's thermal mass to carry it through the cold hours. The Costs tab shows the measured saving in **kWh**. No price sensor needed.
- **Two-rate / time of use** (e.g. NL normaal/dal, BE dag/nacht, FR heures creuses, UK Economy 7): a peak and an off-peak price by the clock. No price sensor needed.

> **Disclaimer: use at your own risk.** This is a hobby project, not a Panasonic product. It sends commands to your heat pump. Wrong settings, sensor faults or bugs can leave your house cold, cost money, or make the heat pump run in ways it wasn't set up for. Check what it does in `shadow` mode first, keep an eye on it after switching to `on`, and keep a fallback (the heat pump's own settings) ready. The authors accept no liability for any damage or costs.

## What it does on a sunny winter day

![A sunny winter day as planned: price, outdoor temperature, sun, planned heat and room temperature](sunny-winter-day.svg)

A simulated day (about 0 °C at night, +6 °C in the afternoon) on a fitted 5 kW house. Solid lines are the sunny day; the dashed grey lines are the same day without sun.

- **Night:** it holds the room just above the comfort minimum, which is cheapest while it is cold.
- **Morning:** with the morning price peak and sun on the way, it heats less.
- **Midday:** while the sun shines and the price dips, it heats harder, storing heat in the building.
- **Evening:** through the price peak it coasts on that stored heat at minimum output, and the room drifts back towards the target.

On the cloudy day there is nothing to store, so it heats more evenly.

## Where to go next

- **[Getting started](getting-started.md):** what you need, install and set up; every setup question in [Setup, Reconfigure and Configure](setup.md).
- **[Using it](using-it.md)** and **[the panel](panel.md):** every setting and feature in detail; [where each setting lives](settings-placement.md).
- **[Supported Models](supported-models.md):** every Model HeishaMon supports, with a checkmark for HeishaOpt support, Panasonic data, KEYMARK data, frequency limits, OEM validation and user validation. [How to help](model-reports.md) with a Model report or a Frequency report.
- **[How it works](how-it-works.md):** the House and Water loop models and their fits, the unit map, the plan, the water-target rules, frequency limits, humidity and defrosts, and the measured saving.
- **[Troubleshooting the fits](troubleshooting.md)**.
- **[Hybrid](hybrid.md):** a second heat source: settings, outputs, an OpenTherm example, and how to test the test version.
- **[Pump duty](pump-duty.md):** what the max pump duty does, which duty is best, and how to calibrate and steer it.
- **[How the Panasonic decides its frequency](panasonic-direct-mode.md):** the heat pump's own controller in direct mode, measured.
- **[HeishaOpt's rules for HeishaMon](heishamon-rules.md):** the defrost guard and the fallback, how to get and install them.
- **[Development](development.md):** tests, the module map, architecture decisions and the model build.

HeishaOpt is MIT licensed ([LICENSE](https://github.com/Heronimonimo/HeishaOpt/blob/dev/LICENSE)), provided as is, without warranty; see the disclaimer above.
