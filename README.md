<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/heishaopt-logo-dark.svg">
    <img alt="HeishaOpt" src="docs/images/heishaopt-logo-light.svg" width="360">
  </picture>
</h1>

*A heat pump optimiser for Panasonic Aquarea through HeishaMon.*

<p>
  <a href="https://heronimonimo.github.io/HeishaOpt/demo/"><b>Live demo</b></a> ·
  <a href="#install-and-set-up"><b>Getting started</b></a> ·
  <a href="docs/supported-models.md">Supported heat pumps</a> ·
  <a href="docs/how-it-works.md">How it works</a> ·
  <a href="docs/using-it.md">Using it</a> ·
  <a href="docs/troubleshooting.md">Troubleshooting</a> ·
  <a href="https://github.com/Heronimonimo/HeishaOpt/issues">Report an issue</a>
</p>

<a href="https://heronimonimo.github.io/HeishaOpt/demo/"><img alt="The HeishaOpt panel in Home Assistant: the plan for the next 48 hours (heat, electricity and price) and the room temperature within the comfort band. Synthetic data; click for the interactive demo." src="docs/images/panel-demo.png"></a>

<sub>The HeishaOpt panel with simulated data. <a href="https://heronimonimo.github.io/HeishaOpt/demo/">Try the interactive demo</a>: zoom, hover, switch tabs and change settings (nothing is saved).</sub>

> **Built for my own home, shared for anyone.** I originally built HeishaOpt for my own house and my own Panasonic heat pump. It is now open for others to use, and feedback is very welcome: open an [issue](https://github.com/Heronimonimo/HeishaOpt/issues) with what works, what doesn't, and what your heat pump and house do differently. Much of this integration was developed and researched with AI tools, and I encourage you to do the same: use your own heat pump's data and an AI assistant to test ideas, measure what your system actually does, and find further improvements. Share what you find, as an issue or a pull request.

A Home Assistant integration that heats your house when electricity is cheap and the heat pump runs efficiently, while keeping the rooms within your comfort band.

**Who it is for — any electricity tariff:**
- **Dynamic** (hourly or 15-minute prices, e.g. Nord Pool, ENTSO-e): the plan shifts heat to the cheap hours as well as to the efficient ones.
- **Fixed** (one price per kWh): the plan uses as little electricity as your comfort band allows: more heat in the mild hours (higher COP), the lowest water temperature that does the job, few starts, and the house's thermal mass to carry it through the cold hours. The Costs tab shows the measured saving in **kWh**. No price sensor needed.
- **Two-rate / time of use** (e.g. NL normaal/dal, BE dag/nacht, FR heures creuses, UK Economy 7): a peak and an off-peak price by the clock. No price sensor needed.

Every 15 minutes (30 seconds before the quarter hour) it plans up to 48 hours ahead, as far as the prices and the weather forecast reach. The plan uses a model of your **house**, learned every night from your own Home Assistant history, and a **unit map** of your heat pump Model, built from public data. It can just advise (`shadow`), or steer the heat pump itself (`on`) through the HeishaMon integration: the water target, the heating curve, on/off in planned off steps, and optionally the pump duty, the backup heater and (expert) the alternative outdoor sensor. Everything is shown in its own **HeishaOpt panel** in the sidebar.

> **Disclaimer: use at your own risk.** This is a hobby project, not a Panasonic product. It sends commands to your heat pump. Wrong settings, sensor faults or bugs can leave your house cold, cost money, or make the heat pump run in ways it wasn't set up for. Check what it does in `shadow` mode first, keep an eye on it after switching to `on`, and keep a fallback (the heat pump's own settings) ready. The authors accept no liability for any damage or costs.

## What it does on a sunny winter day
![A sunny winter day as planned: price, outdoor temperature, sun, planned heat and room temperature](docs/sunny-winter-day.svg)

A simulated day (about 0 °C at night, +6 °C in the afternoon) on a fitted 5 kW house. Solid lines are the sunny day; the dashed grey lines are the same day without sun.
- **Night:** it holds the room just above the comfort minimum, which is cheapest while it is cold.
- **Morning:** with the morning price peak and sun on the way, it heats less.
- **Midday:** while the sun shines and the price dips, it heats harder, storing heat in the building.
- **Evening:** through the price peak it coasts on that stored heat at minimum output, and the room drifts back towards the target.

On the cloudy day there is nothing to store, so it heats more evenly.

## What you need
- **A supported Panasonic Aquarea heat pump with HeishaMon**, whose entities are in Home Assistant through the HeishaMon integration. Supported now: the **J monobloc 5, 7 and 9 kW** (WH-MDC05J3E5, WH-MDC07J3E5, WH-MDC09J3E5) and, new and not yet tried on a real install, the **L Series 5, 7 and 9 kW** (split and All-In-One, outdoor units WH-WDG05/07/09LE5). HeishaOpt runs on a unit map per Model; a Model without one is **not supported: no plan and no steering**. [Supported Models](docs/supported-models.md) lists every HeishaMon Model and what is known for it.
- **Zone 1 heating in direct mode** (a water temperature, not the heat pump's own curve), for steering. Set this on the heat pump yourself: HeishaOpt does not switch the mode.
- **A room temperature sensor**, ideally an average over the main rooms.
- **A home location in Home Assistant** for the Open-Meteo forecast, plus an outdoor temperature sensor with statistics and a weather entity. The setup asks for both (found automatically); the weather entity is used only when Open-Meteo fails.
- **With a dynamic tariff: a price sensor with today's and tomorrow's prices** in its attributes (Nord Pool, ENTSO-e, GE-Spot, EPEX Spot, Energi Data Service). With a fixed or two-rate tariff you enter the prices in the setup.
- **Recorder history:** a few weeks of statistics, for a good first fit.
- **Recommended:** HeishaMon's *Installer settings* topics on (HeishaOpt can switch them on for you), the compressor frequency, and an S0 kWh meter on the heat pump for precise electricity.

## Install and set up
1. Install the integration:
   - **HACS:** HACS → ⋮ → *Custom repositories* → add `https://github.com/Heronimonimo/HeishaOpt`, type *Integration*. Then download *HeishaOpt* and restart Home Assistant.
   - **By hand:** copy `custom_components/wp_optimizer` to `/config/custom_components/` and restart Home Assistant.
2. Settings → Devices & services → Add integration → **HeishaOpt**. The first screen asks four things: your **HeishaMon** (found automatically), the **Model** (HeishaMon's, confirm it or pick another; the screen says whether it is supported), the **room temperature** to keep comfortable and your **electricity tariff** (*dynamic*, *fixed* or *two-rate*). The next screens ask what the tariff needs (price sensor or prices, and the tax parts when the price is not all-in). Everything else is found automatically; tick **More settings** to check the sources, set HeishaMon's address, or add a second heat source (hybrid) or other heat sources.
3. Open **HeishaOpt** in the sidebar. Leave it in `shadow` for a few days, then switch the Mode to `on`.

Later: every setting is edited on the panel's **Settings** tab (advanced settings, learned values, power limit schedules, and the HeishaMon setup and rules too), except the setup's choices: those it shows read-only, and **Reconfigure** (⋮ on the integration) asks the setup questions again with your values. **Configure** only hides the panel in the sidebar (and brings it back). Details: [Setup, Reconfigure and Configure](docs/setup.md); where each setting lives: [settings placement](docs/settings-placement.md).

## The HeishaOpt panel
A sidebar entry **HeishaOpt**, served by the integration itself: nothing to paste, no HACS cards, for every user, on a phone too; it follows your light or dark theme. (The YAML dashboard of earlier versions is gone; a copy you pasted can be deleted, with the HACS cards it needed if nothing else uses them.)
- **At the top:** the Mode, *Sensor health* and *Steering*; chips with what the heat pump does now, the power limits, the backup heater and the second heat source, and when the last fit and plan were made (red when old); banners when something needs a look (a heat-pump error, a Model that is not supported).
- **One zoomable time axis** for every graph: presets 4 h, 24 h and 48 h plan (further back: zoom out); drag to zoom, Ctrl/⌘ + wheel or pinch, a double-click resets. Grey is measured, blue the plan, orange minimum load; the *now* line splits history from the plan, so the legends name a series once ("Room", not "Room (measured)" and "Room (plan)"). What a graph shows is explained behind the (i) in its title row (hover, or tap on a phone); settings have the same (i).
- **HeishaOpt's own corrected values** are shown (water sensors' offset, flow sensor's zero, the house heat, the air at the outdoor unit); the raw HeishaMon flow, water temperatures and heat are not drawn where a corrected value exists (their values are in the chips' tooltips). The outdoor graph keeps the station and the heat pump's own sensor in its legend, off until clicked.
- **Tabs:**
  - *Now & plan*: heat, electricity and price; the room temperature with the comfort band.
  - *Heat pump*: heat, the hybrid, electricity with the power limits, COP, compressor frequency with the frequency control's moves, water temperatures, pump flow, and what the heat pump does now.
  - *Costs*: the electricity price and the cost per hour (on the shared time axis), the plan's cost and saving, and per day, week or month from the long-term statistics: heat, electricity, COP, cost and the **Measured saving** against a plain thermostat simulated on the same day ([how](docs/how-it-works.md#measured-saving)).
  - *Weather*: outdoor temperature, sun, wind and humidity, measured and forecast, and the learned air at the outdoor unit.
  - *What it learned*: key figures as tiles (last fit, model error and bias, heat loss, stored warmth, people and appliances, where it falls short, the radiators' maximum); heat demand against the most it can give, the warmest room it can hold, the heating curve, the Water loop model's emitter law, frequency limits and COP per outdoor temperature, the model checks; buttons to learn or plan again.
  - *Explore*: combine any series in one graph; presets, your own choice kept in the browser, a link to share it.
  - *Settings*: every setting, and only here: fold-outs in the order Mode, Comfort (both open), Costs and tariff, Power limits, Steering, Second heat source, Sources and sensors, Learned values, Advanced.
  - *Contribute*: report your Model's accuracy, share frequency or hardware data, ask for a Model, report a problem.

## Using it
- **Mode** (`select.wpo_mode`): `off`, `shadow` (the default: plans, advice and a dry run in `sensor.wpo_steering`) or `on` (steers; only for a supported Model).
- **Steering** goes only through the HeishaMon integration's entities, in direct mode: the water target (`SetZ1HeatRequestTemperature`), timed to the heat pump's once-a-minute check so the compressor goes to the planned frequency in one step ([how the Panasonic decides](docs/panasonic-direct-mode.md)). Each item has its own switch: *Steer the water target* (on), *Set the heating curve from the House model after each fit* (on), *Stop the heat pump and its pump in planned off steps* (on), *Steer the pump duty* (off; needs a pump calibration), *Steer the backup heater* (off) and, expert, *Steer the alternative outdoor sensor* (off). Defrosts are not steered.
- **Heating curve:** after each nightly fit HeishaOpt writes the heat pump's own zone 1 curve from the House model (`sensor.wpo_heat_curve`), the curve the heat pump runs when HeishaOpt is gone. In direct mode the curve's high point is the water target itself, so it is left to the steering.
- **Safety net:** HeishaOpt's HeishaMon rules take over with the heating curve after 3 hours without a new water target; in mode `on` the target changes at least every 2 hours so they stay quiet. Writes to the heat pump are counted in `sensor.wpo_hp_writes` (a repair issue above 60 an hour; nothing is throttled).
- **Comfort:** a *Comfort target* (21.5 °C), a *Free band* (± 0.3 K) where the plan is free, *Hard limits* (± 0.5 K), a *Night reduction* (0.5 K) of the lower side between *Night start* and *Day start*, and an optional *Day/night transition*.
- **Power limits:** *Power limit now* (`number.wpo_power_limit`, live, e.g. from your own load balancing), *Power limit for the plan* (`number.wpo_power_limit_plan`, a lasting cap the plan knows about) and *Power limit schedules* (schedule helpers with a kW limit).
- **More:** pump duty steering, the backup heater, other heat sources (stove, airco) the plan takes into account, a second heat source (hybrid, test version), the price forecast (NL), the corrected water sensors and heat counters for the Energy dashboard, and the alternative outdoor sensor (expert, needs HeishaOpt's defrost guard on HeishaMon). All in **[Using it](docs/using-it.md)**.

## Supported Models and unit maps
HeishaOpt takes the heat pump's heat and electricity (over outdoor air, humidity, return water, pump flow and compressor frequency) only from the Model's **unit map**: built off your machine from public data (Panasonic's tables, HP KEYMARK), checked on public metered units, downloaded once per version and used as it is: nothing about the heat pump is refitted locally ([ADR-0009](docs/adr/0009-unit-maps-built-per-model.md)). The Model catalogue (`custom_components/wp_optimizer/maps/manifest.json`) lists the supported Models with their maps, frequency limits, operating range and defrost condition. Today that is the J monobloc and the L Series, 5, 7 and 9 kW each. Your Model is not there yet? The panel's *Contribute* tab shares the frequency data that a new Model needs; see [Supported Models](docs/supported-models.md) and [Model reports](docs/model-reports.md).

## Versions and updates
HeishaOpt uses calendar versions like Home Assistant: `YYYY.M.P` (for example `2026.12.0`), betas `YYYY.M.PbN` (`2026.12.0b1`) and development builds `YYYY.M.P.devN`; the versions before December 2026 were 0.x. Stable versions are released from `main` and are what HACS installs; betas are offered by HACS only if you enable beta versions for this repository. Breaking changes are listed under *Breaking* in [CHANGELOG.md](CHANGELOG.md), with what to do after updating. Branches and the release process: [CONTRIBUTING.md](CONTRIBUTING.md).

## More
- **[Setup, Reconfigure and Configure](docs/setup.md)** and **[Using it](docs/using-it.md):** every setting and feature in detail.
- **[Supported Models](docs/supported-models.md):** every Model HeishaMon supports, with a checkmark for HeishaOpt support, Panasonic data, KEYMARK data, frequency limits, OEM validation and user validation. [How to help](docs/model-reports.md) with a Model report or a Frequency report.
- **[How it works](docs/how-it-works.md):** the House and Water loop models and their fits, the unit map, the plan, the water-target rules, frequency limits, humidity and defrosts, and the measured saving.
- **[Troubleshooting the fits](docs/troubleshooting.md)**.
- **[Hybrid](docs/hybrid.md):** a second heat source: settings, outputs, an OpenTherm example, and how to test the test version.
- **[Pump duty](docs/pump-duty.md):** what the max pump duty does, which duty is best, and how to calibrate and steer it.
- **[How the Panasonic decides its frequency](docs/panasonic-direct-mode.md):** the heat pump's own controller in direct mode, measured.
- **[HeishaOpt's rules for HeishaMon](docs/heishamon-rules.md):** the defrost guard and the fallback, how to get and install them.
- **Privacy:** everything runs locally in Home Assistant. Nothing is sent anywhere except the commands to your heat pump, and your home location rounded to 0.1° (about 10 km) to api.open-meteo.com. Downloaded: your Model's unit map (once per version, from this repository), and with the price forecast on the forecast file from stroomvoorspeller.nl. The GitHub reports in the *Contribute* tab are only sent when you submit them yourself. HeishaOpt keeps no data files of its own besides its state in `.storage` and the local weather history: the models read Home Assistant's recorder statistics.
- **Tests:** plain scripts, `python3 tests/test_*.py`; CI runs them on every push.

## License
MIT, see [LICENSE](LICENSE). Provided as is, without warranty; see the disclaimer above.
