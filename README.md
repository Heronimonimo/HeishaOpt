<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/heishaopt-logo-dark.svg">
    <img alt="HeishaOpt" src="docs/images/heishaopt-logo-light.svg" width="360">
  </picture>
</h1>

*A heat pump optimiser for Panasonic Aquarea, through HeishaMon or PanaProxy (experimental).*

[![Buy me a coffee on Ko-fi](https://img.shields.io/badge/Buy%20me%20a%20coffee-Ko--fi-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white)](https://ko-fi.com/heronimonimo)

HeishaOpt is free and stays free. If it saves you money, you can buy me a coffee; there is no obligation.

> **Beta out now: [2026.12.0b57](https://github.com/Heronimonimo/HeishaOpt/releases/tag/v2026.12.0b57)**: Resume steering after a pause, the water loop as Panasonic pipes it, no scroll jump on iPhone, steadier steering when the outlet moves fast, the weather in Energy flows, diagnostics for an issue in one download, fewer writes at minimum load, the backup heater's power measured, sources found automatically that work, the panel in French, Polish and Danish, install steps for Home Assistant's Marketplace, *Why this plan* on Now & plan, a livelier Energy flows, a clear notice when zone 1 is not in direct mode, glycol in the heating loop corrected for, a cleaner frequency report, Zonneplan's tariff sensor fixed, a stove that heats only its own room, pounds and Octopus Energy prices for UK users, heat pumps that HeishaMon does not list yet recognised by themselves, planned hot-water tank runs (opt-in *Plan hot water*), maps for 39 Models and the panel in Dutch and German. Betas: switch on *Pre-release* for HeishaOpt in the Marketplace (or beta versions in HACS on Home Assistant 2026.10 and older). Take a Home Assistant backup before updating.

**Works with** (by Model, the outdoor or monobloc unit; [all Models](https://heronimonimo.github.io/HeishaOpt/supported-models/)):
- **Steers:** Aquarea J monobloc WH-MDC05/07/09J3E5, J split 9 kW WH-UD09JE5, H monobloc WH-MDC05H3E5, H split 7 kW WH-UD07HE5, K split 5, 7 and 9 kW WH-UDZ05/07/09KE5, L Series WH-WDG05/07/09LE5.
- **Plans, doesn't steer yet:** H monobloc WH-MDC07/09H3E5; T-CAP J WH-MXC09J3E5, WH-MXC09J3E8, WH-MXC12J6E5, WH-MXC12/16J9E8; T-CAP H WH-MXC09H3E8, WH-MXC12/16H9E8; split J WH-UD03/05/07JE5; split H WH-UD03/05/09/12/16HE5, WH-UD09/12/16HE8; K WH-UDZ03KE5, WH-UDZ09/12/16KE8; T-CAP split H WH-UX09/12HE5, WH-UX09/12/16HE8, WH-UQ09/12/16HE8; T-CAP split K WH-UXZ09/12KE5, WH-UXZ09/12/16KE8; M WH-WXG09/12ME5, WH-WXG09/12/16ME8. HeishaOpt plans for these and shows what it would do (`shadow`); steering needs verified frequency limits. [Help by sending a frequency report](https://heronimonimo.github.io/HeishaOpt/model-reports/).
- **Other Models:** not in the catalogue yet, so HeishaOpt installs but makes no plan; [help add yours](https://heronimonimo.github.io/HeishaOpt/model-reports/).

**Connects through:**
- **HeishaMon**, with its Home Assistant integration: fully supported.
- **PanaProxy** (ESPHome): experimental, in `shadow` only; HeishaOpt plans and shows what it would do, but sends nothing to the heat pump. [More about PanaProxy](https://github.com/Heronimonimo/HeishaOpt/blob/main/docs/panaproxy.md).

<p>
  <a href="https://heronimonimo.github.io/HeishaOpt/demo/"><b>Live demo</b></a> ·
  <a href="https://heronimonimo.github.io/HeishaOpt/getting-started/"><b>Getting started</b></a> ·
  <a href="https://heronimonimo.github.io/HeishaOpt/supported-models/">Supported heat pumps</a> ·
  <a href="https://heronimonimo.github.io/HeishaOpt/how-it-works/">How it works</a> ·
  <a href="https://heronimonimo.github.io/HeishaOpt/using-it/">Using it</a> ·
  <a href="https://heronimonimo.github.io/HeishaOpt/troubleshooting/">Troubleshooting</a> ·
  <a href="https://github.com/Heronimonimo/HeishaOpt/issues">Report an issue</a>
</p>

<a href="https://heronimonimo.github.io/HeishaOpt/demo/"><img alt="The HeishaOpt panel in Home Assistant: the plan for the next 48 hours (heat, electricity and price) and the room temperature within the comfort band. Synthetic data; click for the interactive demo." src="https://heronimonimo.github.io/HeishaOpt/images/panel-demo.png"></a>

<sub>The HeishaOpt panel with simulated data. <a href="https://heronimonimo.github.io/HeishaOpt/demo/">Try the interactive demo</a>.</sub>

A Home Assistant integration that heats your house when electricity is cheap and the heat pump runs efficiently, while keeping the rooms within your comfort band. Every 15 minutes it plans up to 48 hours ahead with a model of your **house**, learned every day from your own Home Assistant history, and a **model of the heat pump**, fitted on public data. It can just advise (`shadow`) or steer the heat pump itself (`on`) through the HeishaMon integration, and shows everything in its own **HeishaOpt panel** in the sidebar. Supported now: the J monobloc and the L Series, 5, 7 and 9 kW ([all Models](https://heronimonimo.github.io/HeishaOpt/supported-models/)).

**Any electricity tariff:**
- **Dynamic** (hourly or 15-minute prices, e.g. Nord Pool, ENTSO-e): heat moves to the cheap and the efficient hours.
- **Fixed** (one price per kWh): as little electricity as your comfort band allows; no price sensor needed.
- **Two-rate / time of use** (e.g. NL normaal/dal, UK Economy 7): a peak and an off-peak price by the clock; no price sensor needed.

> **Built for my own home, shared for anyone.** HeishaOpt started for my own house and Panasonic heat pump. Feedback is very welcome in the [issues](https://github.com/Heronimonimo/HeishaOpt/issues): what works, what doesn't, and what your heat pump and house do differently. Much of it was developed with AI tools; use your own data and an AI assistant to find further improvements, and share them as an issue or a pull request.

> **Safe by default:** HeishaOpt starts in `shadow`: it plans and shows what it would do, and sends nothing to the heat pump.
> You switch the Mode to `on` yourself, when the plans look right ([First days, going live and going back](https://heronimonimo.github.io/HeishaOpt/first-days/)).

> **Disclaimer: use at your own risk.** A hobby project, not a Panasonic product. It sends commands to your heat pump: wrong settings, sensor faults or bugs can leave your house cold, cost money, or run the heat pump in ways it wasn't set up for. Watch it in `shadow` mode first, keep an eye on it in `on`, and keep the heat pump's own settings ready as a fallback. The authors accept no liability for any damage or costs.

## Install

1. **Marketplace** (Home Assistant 2026.11 and newer, where HACS is built in): Settings → Marketplace → *Add from link* → `https://github.com/Heronimonimo/HeishaOpt` → *Add*; open *HeishaOpt* → *Install*, and restart Home Assistant when asked. **HACS** (2026.10 and older): HACS → ⋮ → *Custom repositories* → add the same link, type *Integration*; download *HeishaOpt* and restart Home Assistant. (By hand: copy `custom_components/wp_optimizer` to `/config/custom_components/`.) Betas: [Versions and updates](https://heronimonimo.github.io/HeishaOpt/getting-started/#versions-and-updates).
2. Settings → Devices & services → Add integration → **HeishaOpt**, then open **HeishaOpt** in the sidebar. Leave it in `shadow` for a few days before switching the Mode to `on` ([First days](https://heronimonimo.github.io/HeishaOpt/first-days/)).

What you need (HeishaMon or, experimental, a PanaProxy; zone 1 in direct mode, a room sensor, …) and every setup step: **[Getting started](https://heronimonimo.github.io/HeishaOpt/getting-started/)**. Still on 0.27.0? **[Updating from 0.27](https://heronimonimo.github.io/HeishaOpt/updating-from-0.27/)**. All documentation: **https://heronimonimo.github.io/HeishaOpt/** (also readable in [`docs/`](docs/)). The panel's Dutch and German words next to the English ones: [Woordenlijst](https://heronimonimo.github.io/HeishaOpt/woordenlijst/), [Glossar](https://heronimonimo.github.io/HeishaOpt/glossar/).

## License

MIT, see [LICENSE](LICENSE). Provided as is, without warranty; see the disclaimer above.
