# Getting started

What you need, how to install HeishaOpt and the first setup. Every setup question in detail:
[Setup, Reconfigure and Configure](setup.md).

## What you need

- **A supported Panasonic Aquarea heat pump with HeishaMon**, whose entities are in Home Assistant through the HeishaMon integration. Supported now: the **J monobloc 5, 7 and 9 kW** (WH-MDC05J3E5, WH-MDC07J3E5, WH-MDC09J3E5) and, new and not yet tried on a real install, the **L Series 5, 7 and 9 kW** (split and All-In-One, outdoor units WH-WDG05/07/09LE5). HeishaOpt runs on a unit map per Model; a Model without one is **not supported: no plan and no steering**. [Supported Models](supported-models.md) lists every HeishaMon Model and what is known for it.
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
3. Open **HeishaOpt** in the sidebar ([the panel](panel.md)). Leave it in `shadow` for a few days, then switch the Mode to `on`.

Later: every setting is edited on the panel's **Settings** tab (advanced settings, learned values, power limit schedules, and the HeishaMon setup and rules too), except the setup's choices: those it shows read-only, and **Reconfigure** (⋮ on the integration) asks the setup questions again with your values. **Configure** only hides the panel in the sidebar (and brings it back). Details: [Setup, Reconfigure and Configure](setup.md); where each setting lives: [settings placement](settings-placement.md).

## Versions and updates

HeishaOpt uses calendar versions like Home Assistant: `YYYY.M.P` (for example `2026.12.0`), betas `YYYY.M.PbN` (`2026.12.0b1`) and development builds `YYYY.M.P.devN`; the versions before December 2026 were 0.x. Stable versions are released from `main` and are what HACS installs; betas are offered by HACS only if you enable beta versions for this repository. Breaking changes are listed under *Breaking* in the [CHANGELOG](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CHANGELOG.md), with what to do after updating. Branches and the release process: [CONTRIBUTING.md](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CONTRIBUTING.md).

## Privacy

Everything runs locally in Home Assistant. Nothing is sent anywhere except the commands to your heat pump, and your home location rounded to 0.1° (about 10 km) to api.open-meteo.com. Downloaded: your Model's unit map (once per version, from this repository), and with the price forecast on the forecast file from stroomvoorspeller.nl. The GitHub reports in the *Contribute* tab are only sent when you submit them yourself. HeishaOpt keeps no data files of its own besides its state in `.storage` and the local weather history: the models read Home Assistant's recorder statistics.
