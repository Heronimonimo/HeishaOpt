# Getting started

What you need, how to install HeishaOpt and the first setup. Every setup question in detail:
[Setup and Reconfigure](setup.md). After the setup: [First days, going live and going back](first-days.md).

<figure class="hd">
--8<-- "images/diagrams/overview.svg"
</figure>

??? note "Words used here"
    - **Model**: your heat pump's outdoor (or monobloc) unit code, e.g. WH-MDC05J3E5.
    - **Fitted model**: what your Model gives and uses at every outdoor temperature, water temperature and compressor
      frequency, [fitted on public data](heat-pump-model.md).
    - **Mode** `shadow` / `on`: in `shadow` (the default) HeishaOpt plans and shows what it would send, and sends
      nothing; in `on` it steers the heat pump. `off` does nothing.
    - **Fit**: HeishaOpt learning your house (heat loss, thermal mass, radiators) from your own Home Assistant history,
      once a day.
    - **Comfort target** and **comfort style**: the room temperature you want, and how firmly the plan holds it:
      *Comfort*, *Balanced* or *Flexible*.
    - **Direct mode**: the heat pump's setting in which zone 1 takes a water temperature instead of following its own
      heating curve; HeishaOpt steers only in direct mode.
    - **Zone 1**: the heat pump's first heating circuit (the only one HeishaOpt steers).
    - **Statistics**: the hourly (long-term) and 5-minute history Home Assistant's recorder keeps per sensor; the fits
      read them.

    All terms: the [glossary](https://github.com/Heronimonimo/HeishaOpt/blob/dev/GLOSSARY.md) (on GitHub).

## What you need

HeishaOpt has **four inputs**: your heat pump through **HeishaMon** (or, experimental, a [PanaProxy](panaproxy.md)), a **room temperature**, the **electricity price**
and the weather from **Open-Meteo**. The setup finds them itself and does not finish while a required one is missing.

1. **HeishaMon, in Home Assistant through the
   [HeishaMon integration](https://github.com/kamaradclimber/heishamon-homeassistant)** (HACS).
   [HeishaMon](https://github.com/Egyras/HeishaMon) is the small board on the heat pump's CN-CNT plug; the
   integration brings it in over MQTT (e.g. the Mosquitto add-on). HeishaOpt reads and writes that integration's
   entities and needs no MQTT itself. Home Assistant must also reach HeishaMon's IP address (for its rules and settings
   check). Other HeishaMon integrations are not supported (see below).
   *Check:* Settings → Devices & services → Devices shows a HeishaMon device with live values (outlet temperature,
   heat power, compressor frequency, outdoor temperature).
2. **A room temperature sensor**, the comfort reference: one sensor, or better an average of the main rooms (a
   *Combine the state of several sensors* helper, type *mean*). Avoid a thermostat in a poor spot (by a radiator, in the
   sun, in a draught): the plan holds whatever it reads.
   *Check:* the sensor shows a statistics graph in its history (it has a `state_class`).
3. **The electricity price.** For a **dynamic** tariff you need nothing in the Netherlands, Germany, Luxembourg, Austria,
   Belgium, France, Spain, Portugal, Denmark and Sweden: HeishaOpt fetches the market prices itself from
   [EpexPredictor](https://github.com/b3nn0/EpexPredictor). Keep your supplier's markup, the energy tax and the VAT at hand.
   Elsewhere, or when your supplier sets its own dynamic prices, you need a sensor with today's and tomorrow's prices in
   its attributes: [Nord Pool](https://github.com/custom-components/nordpool), ENTSO-e, GE-Spot, EPEX Spot, Energi Data
   Service or Zonneplan ([Setup → Sources](setup.md#sources); Tibber users: see there). With a **fixed** or **two-rate** tariff you
   type the prices in the setup.
   *Check (only with a price sensor):* its attributes (Developer tools → States) hold a list such as `raw_today` / `raw_tomorrow`.
4. **The weather: Open-Meteo, automatic.** Nothing to pick. HeishaOpt fetches the forecast for your Home Assistant
   home location (rounded, see [Privacy](#privacy)).
   *Check:* Settings → System → General has your home location, and Home Assistant can reach the internet.

??? note "PanaProxy instead of HeishaMon (experimental)"
    HeishaOpt can also read a [PanaProxy](https://github.com/IoTLabs-pl/PanaProxy), an ESPHome device, and steer
    through it, without a safety net when Home Assistant stops. What works and what doesn't: [PanaProxy](panaproxy.md).

??? note "Other HeishaMon integrations are not supported"
    HeishaOpt finds the heat pump by the HeishaMon integration's entities (platform `aquarea`, unique ids ending in
    HeishaMon's topic ids such as `-TOP6`) and writes through its `SET…` entities. Not supported:
    *Heishamon by Lutarym* ([Lutarym/Heishamon-by-Lutarym](https://github.com/Lutarym/Heishamon-by-Lutarym): HTTP,
    platform `heishamon_lutarym`) and *home-assistant-aquarea* (Panasonic's cloud: no HeishaMon readings or `SET…`
    entities; it also uses the `aquarea` domain, so it cannot be installed next to the HeishaMon integration).

**What it does with your Model** ([Supported Models](supported-models.md)):

<figure class="hd">
--8<-- "images/diagrams/model-support.svg"
</figure>

Steered today: the **J monobloc 5, 7 and 9 kW** (WH-MDC05/07/09J3E5), the **J split 5 and 9 kW** (WH-UD05/09JE5), the
**H monobloc 5 and 7 kW** (WH-MDC05/07H3E5), the **H split 7 kW** (WH-UD07HE5), the **K split 5, 7 and 9 kW** (WH-UDZ05/07/09KE5) and the
**L Series 5, 7 and 9 kW** (WH-WDG05/07/09LE5). The others get a plan in `shadow`; a frequency report from the panel
helps get them steered ([how to help](model-reports.md)).

**Optional** (asked when you tick their box or **More settings** in the setup):

- **An external electricity meter** (a kWh meter or smart plug on the heat pump) instead of HeishaMon's estimate
  ([Setup → Sources](setup.md#sources)).
- **A second heat source** (hybrid: a boiler, element, stove or airco) ([Hybrid](hybrid.md)).
- **A heat meter** on the heating water ([Setup → Heat meter](setup.md#heat-meter)).
- **Other heat sources** (a stove, airco or heater it observes, never steers)
  ([Using it → Other heat sources](using-it.md#other-heat-sources)).

**Also needed:**

- **History.** The fits read Home Assistant's statistics of these sensors. A few weeks of heating history give a good
  first fit; with less, the plan starts on default house values and gets better every day ([First days](first-days.md)).
- **For steering (mode `on`): zone 1 in direct mode.** Set it on the heat pump's remote control (zone 1 water
  temperature for heating: *direct* instead of *compensation curve*, and the zone 1 sensor on *water temperature*, not
  the internal thermostat); HeishaOpt does not switch it. Not needed in
  `shadow`. *Check:* the HeishaMon integration's `sensor.…_heating_mode` reads `direct`.
- **Recommended:** HeishaMon's *Installer settings* topics on (HeishaOpt checks this and can switch them on), and an
  S0 kWh meter on the heat pump for precise electricity. Once you are in `on`: HeishaOpt's
  [fallback rules on HeishaMon](heishamon-rules.md).

## Install and set up

1. Install the integration:
   - **Marketplace** (Home Assistant 2026.11 and newer, where HACS is built in as the Marketplace): Settings →
     Marketplace (accept its warning the first time) → *Add from link* (top right) → enter `https://github.com/Heronimonimo/HeishaOpt` →
     *Add*. Adding a link needs a GitHub connection; the Marketplace asks for it the first time. Then open *HeishaOpt*
     in the list → *Install*, and restart Home Assistant when it asks (a repair under Settings → System → Repairs can
     do it for you).
   - **HACS** (Home Assistant 2026.10 and older): HACS → ⋮ → *Custom repositories* → add `https://github.com/Heronimonimo/HeishaOpt`, type
     *Integration*. Then download *HeishaOpt* and restart Home Assistant.
   - **By hand:** copy `custom_components/wp_optimizer` to `/config/custom_components/` and restart Home Assistant.
2. Settings → Devices & services → Add integration → **HeishaOpt**. The first screen asks four things: your
   **HeishaMon** (found automatically), the **Model** (confirm it; the screen says whether it is supported), the **room
   temperature** and your **electricity tariff** (*dynamic*, *fixed* or *two-rate*). The next screens ask what the
   tariff needs. Everything else is found automatically; tick **More settings** to check the sources or add other heat
   sources.
3. Open **HeishaOpt** in the sidebar ([the panel](panel.md)): the first plan comes within a few minutes. Leave it in
   `shadow` for a few days, then switch the Mode to `on`: [First days](first-days.md).

Later: every setting is on the panel's **Settings** tab. The setup's own answers are changed with **Reconfigure** (⋮
on the integration). Details: [Setup](setup.md); [where each setting lives](settings-placement.md).

## Versions and updates

Calendar versions like Home Assistant: `YYYY.M.P` (e.g. `2026.12.0`), betas `YYYY.M.PbN`. The Marketplace and HACS
install the stable versions; betas only if you turn them on for HeishaOpt:

- **Marketplace:** Settings → Devices & services → Marketplace → the *HeishaOpt* device: enable its *Pre-release*
  entity (it is disabled at first) and switch it on. The newest beta then shows as an update.
- **HACS** (2026.10 and older): HACS → *HeishaOpt* → ⋮ → *Redownload*, tick *Show beta versions* and pick the beta.

Updates show under Settings → Updates; restart Home Assistant after one. Breaking changes and what to do after updating
are under *Breaking* in the [CHANGELOG](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CHANGELOG.md). Coming from 0.27.0: [Updating from 0.27](updating-from-0.27.md).

## Privacy

Everything runs locally in Home Assistant. HeishaOpt sends out only:

- the commands to your heat pump (through the HeishaMon integration, and to HeishaMon's own web page on your network
  for its rules and settings check);
- your home location rounded to 0.1° (about 10 km) to api.open-meteo.com, for the weather (no other data, no key).

With dynamic prices from EpexPredictor (the default in the countries it covers), or its price forecast on, it downloads the
prices for your price zone from epexpredictor.batzill.com (and, without the euro, the exchange rates from
www.ecb.europa.eu). The GitHub reports on the panel's *Contribute* tab are only sent when you
submit them yourself. HeishaOpt keeps only its state in `.storage`, a local weather history and the last forecast; the
models read Home Assistant's recorder statistics.
