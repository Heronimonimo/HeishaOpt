# Getting started

What you need, how to install HeishaOpt and the first setup. Every setup question in detail:
[Setup, Reconfigure and Configure](setup.md). After the setup: [First days, going live and going back](first-days.md).

!!! note "Words used here"
    - **Model**: your heat pump's outdoor (or monobloc) unit code, e.g. WH-MDC05J3E5. HeishaOpt *supports* a Model
      when it has a unit map for it, and *steers* it (mode `on`) only when its frequency limits are verified
      (*Steerable*).
    - **Unit map**: HeishaOpt's table of your Model's heat output and electricity at every outdoor temperature, water
      temperature and compressor frequency, built from public data and downloaded once.
    - **Mode** `shadow` / `on`: in `shadow` (the default) HeishaOpt plans and shows what it would send, and sends
      nothing; in `on` it steers the heat pump. `off` does nothing.
    - **Fit**: HeishaOpt learning your house (heat loss, thermal mass, radiators) from your own Home Assistant history,
      once a day.
    - **Comfort band**: the room temperatures the plan keeps to: your comfort target with a free band around it and
      hard limits it never plans past.
    - **Direct mode**: the heat pump's setting in which zone 1 takes a water temperature instead of following its own
      heating curve; HeishaOpt steers only in direct mode.
    - **Zone 1**: the heat pump's first heating circuit (the only one HeishaOpt steers).
    - **Statistics**: the hourly (long-term) and 5-minute history Home Assistant's recorder keeps per sensor; the fits
      read them.

    All terms: the [glossary](https://github.com/Heronimonimo/HeishaOpt/blob/dev/GLOSSARY.md) (on GitHub).

## What you need

HeishaOpt has exactly **four inputs**: your heat pump through **HeishaMon**, a **room temperature**, the **electricity
price** and the weather from **Open-Meteo**. Check each before you start; the setup finds the entities itself and
does not finish while a required one is missing (`const.REQUIRED_SOURCES`: the room, HeishaMon's heat output,
electricity, outlet and outdoor temperature, and with a dynamic tariff the price sensor).

1. **HeishaMon, connected to Home Assistant through the HeishaMon integration.**
   [HeishaMon](https://github.com/Egyras/HeishaMon) is the small board on the heat pump's CN-CNT connector that reads
   and writes its settings; the HeishaMon integration
   ([kamaradclimber/heishamon-homeassistant](https://github.com/kamaradclimber/heishamon-homeassistant), in HACS; its
   entities are the `aquarea` platform HeishaOpt looks for) brings it into Home Assistant. That integration uses MQTT:
   HeishaMon publishes to an MQTT broker (e.g. the Mosquitto add-on) and Home Assistant's MQTT integration passes it
   on. HeishaOpt itself needs no MQTT: it reads and writes the HeishaMon integration's entities, including HeishaMon's
   own outdoor sensor and, if you have one, its S0 kWh meter.
   **Only this integration is supported.** HeishaOpt finds the heat pump by that integration's entities (platform
   `aquarea`, unique ids ending in HeishaMon's topic ids such as `-TOP6`, and its entity names) and writes through its
   `SET…` entities. Other integrations are not supported: *Heishamon by Lutarym*
   ([Lutarym/Heishamon-by-Lutarym](https://github.com/Lutarym/Heishamon-by-Lutarym), HTTP without MQTT; its own
   platform `heishamon_lutarym`, which neither discovery nor the setup's HeishaMon picker looks for) and
   *home-assistant-aquarea* (Panasonic's cloud: no HeishaMon readings or `SET…` entities; it also uses the `aquarea`
   domain, so it cannot be installed next to the HeishaMon integration).
   *Check before you start:* Settings → Devices & services → Devices shows a HeishaMon (Panasonic heat pump) device
   whose entities (outlet temperature, heat power, compressor frequency, outdoor temperature, …) have live values.
   HeishaOpt also reaches **HeishaMon's web interface** on your local network (the HeishaMon settings check and
   installing its rules), so Home Assistant must be able to reach HeishaMon's IP address.

   What HeishaOpt does depends on your Model ([Supported Models](supported-models.md)):
    - **Steers** (Steerable: a unit map and verified frequency limits): the **J monobloc 5, 7 and 9 kW**
      (WH-MDC05J3E5, WH-MDC07J3E5, WH-MDC09J3E5) and the **L Series 5, 7 and 9 kW** (split and All-In-One, outdoor
      units WH-WDG05/07/09LE5; not yet tried on a real install).
    - **Plans, doesn't steer yet** (Supported: a unit map, frequency limits not verified yet): the T-CAP J and H, the
      split J, H and K, and the T-CAP split H and K: 30 Models, listed on [Supported heat pumps](supported-models.md).
      Such a Model gets a plan in `shadow`; steering needs verified limits, and a
      frequency report from the panel helps ([how to help](model-reports.md)).
    - **Other Models** (Unsupported: no unit map yet): HeishaOpt installs but makes no plan.
2. **A room temperature sensor**, the comfort reference: one sensor, or better an average over the main rooms:
   combine several room sensors in a *Combine the state of several sensors* helper (`min_max`, type *mean*) and pick
   that helper as the room sensor. Do not rely on a thermostat in a poor spot (by a radiator, in the sun or a draught,
   in the hallway): the plan holds whatever it reads. Without a room sensor the setup does not finish: the plan is
   made for a room temperature, and without a reading there is no plan.
   *Check before you start:* the sensor has a `state_class` (it shows a statistics graph in its history).
3. **The electricity price.** With a **dynamic** tariff: a sensor with today's and tomorrow's prices in its
   attributes: [Nord Pool](https://github.com/custom-components/nordpool), ENTSO-e, GE-Spot, EPEX Spot or Energi Data
   Service ([Setup → Sources](setup.md#sources)). Tibber's own integration has no price list in its sensor: use Nord
   Pool or ENTSO-e with Tibber's markup as the supplier markup. With a **fixed** or **two-rate** tariff you type the
   prices in the setup and need no sensor.
   *Check before you start:* the price sensor's attributes (Developer tools → States) hold a list such as `raw_today`
   / `raw_tomorrow` or `prices_today`.
4. **The weather: Open-Meteo, automatic.** HeishaOpt fetches the hourly forecast (temperature, wind, sun, humidity)
   from [Open-Meteo](https://open-meteo.com) for your Home Assistant home location, rounded to 0.1° (see *Privacy*
   below), and keeps a local weather history from it for the fits. There is nothing to pick: no weather entity, no
   KNMI or other weather sensors. When Open-Meteo cannot be reached, the plan keeps using the last forecast it fetched
   while that still covers the planning horizon (48 h); after that it holds HeishaMon's own outdoor reading flat and
   raises the repair issue *No weather forecast* ([Troubleshooting](troubleshooting.md#no-weather-forecast)).
   *Check before you start:* Settings → System → General has your home location, and Home Assistant can reach the
   internet.

**Optional extras** (asked only when you tick their box or **More settings** in the setup):

- **An external electricity meter** (a kWh meter or smart plug on the heat pump) instead of HeishaMon's estimate or
  S0 meter, for *Electrical power consumption* ([Setup → Sources](setup.md#sources)).
- **Hybrid: the second heat source** (box *I have a second heat source*) and its activity (a flame, modulation or
  power entity of the boiler), with the hybrid settings ([Hybrid](hybrid.md)).
- **A heat meter** (a MID meter on the heating water; box *I have a heat meter*): its flow, outlet and inlet (and heat)
  replace HeishaMon's readings as the measured values ([Setup → Heat meter](setup.md#heat-meter)).
- **Other heat sources** (a stove, airco or heater outside the water loop), observed, never steered
  ([Using it → Other heat sources](using-it.md#other-heat-sources)).

**Also needed:**

- **Statistics (recorder history), the more the better.** The fits read Home Assistant's long-term (hourly)
  statistics of the room, heat and electricity sensors and HeishaMon's outdoor sensor, and the 5-minute statistics
  (kept for `purge_keep_days`, default 10 days) for the water loop. A few weeks of heating history give a good first
  fit; with less, the first fits fail or are rough and the plan uses default house values until they succeed
  ([First days](first-days.md)).
  *Check before you start:* the recorder is on (the default) and these sensors show a statistics graph.
- **For steering: zone 1 heating in direct mode.** In direct mode the heat pump heats to a water temperature it is
  given instead of following its own heating curve; HeishaOpt sends that water temperature (HeishaMon's
  `SetZ1HeatRequestTemperature`). Set it on the heat pump (its remote control, the zone 1 water temperature for
  heating: *direct* instead of *compensation curve*); HeishaOpt does not switch it. In `shadow` it is not needed.
  *Check before you start:* the HeishaMon integration's *heating mode* sensor (`sensor.…_heating_mode`) reads
  `direct`.
- **Recommended:** HeishaMon's *Installer settings* topics on (HeishaOpt checks and can switch them on for you), the
  compressor frequency, and an S0 kWh meter on the heat pump for precise electricity.
- **Recommended before you switch to `on`: HeishaOpt's fallback rules on HeishaMon** ([Rules for
  HeishaMon](heishamon-rules.md)). If HeishaOpt or Home Assistant stops sending a water target for 3 hours, they put
  the heat pump back on a heating curve by themselves. The panel installs them only in mode `on` (in `shadow` no water
  targets come, so the fallback would take over): install them right after you switch to `on`
  ([First days](first-days.md#ready-for-on)).

## Install and set up

1. Install the integration:
   - **HACS:** HACS → ⋮ → *Custom repositories* → add `https://github.com/Heronimonimo/HeishaOpt`, type *Integration*. Then download *HeishaOpt* and restart Home Assistant.
   - **By hand:** copy `custom_components/wp_optimizer` to `/config/custom_components/` and restart Home Assistant.
2. Settings → Devices & services → Add integration → **HeishaOpt**. The first screen asks four things: your **HeishaMon** (found automatically), the **Model** (HeishaMon's, confirm it or pick another; the screen says whether it is supported, and a Model HeishaOpt does not steer gets a warning screen where you go back or continue anyway), the **room temperature** to keep comfortable and your **electricity tariff** (*dynamic*, *fixed* or *two-rate*). The next screens ask what the tariff needs (price sensor or prices, and the tax parts when the price is not all-in). Everything else is found automatically, the weather included (Open-Meteo); tick **More settings** to check the sources (an external electricity meter, for example), set HeishaMon's address, or add a second heat source (hybrid) or other heat sources.
3. A notification says what happens now. Open **HeishaOpt** in the sidebar ([the panel](panel.md)): the first plan comes within a few minutes. Leave it in `shadow` for a few days, then switch the Mode to `on`: [First days, going live and going back](first-days.md).

Later: every setting is edited on the panel's **Settings** tab (advanced settings, learned values, power limit schedules, and the HeishaMon setup and rules too), except the setup's choices: those it shows read-only, and **Reconfigure** (⋮ on the integration) asks the setup questions again with your values. **Configure** only hides the panel in the sidebar (and brings it back). Details: [Setup, Reconfigure and Configure](setup.md); where each setting lives: [settings placement](settings-placement.md).

## Versions and updates

HeishaOpt uses calendar versions like Home Assistant: `YYYY.M.P` (for example `2026.12.0`), betas `YYYY.M.PbN` (`2026.12.0b1`) and development builds `YYYY.M.P.devN`; the versions before December 2026 were 0.x. Stable versions are released from `main` and are what HACS installs; betas are offered by HACS only if you enable beta versions for this repository. Breaking changes are listed under *Breaking* in the [CHANGELOG](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CHANGELOG.md), with what to do after updating. Branches and the release process: [CONTRIBUTING.md](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CONTRIBUTING.md).

## Privacy

Everything runs locally in Home Assistant. Nothing is sent anywhere except the commands to your heat pump (through the HeishaMon integration, and to HeishaMon's own web interface on your network for its settings check and rules), and your home location rounded to 0.1° (about 10 km) to api.open-meteo.com for the weather (forecast and past days; no other data, no key). Downloaded: your Model's unit map (once per version, from this repository), and with the price forecast on the forecast file from stroomvoorspeller.nl. The GitHub reports in the *Contribute* tab are only sent when you submit them yourself. HeishaOpt keeps no data files of its own besides its state in `.storage`, the local weather history and the last Open-Meteo forecast: the models read Home Assistant's recorder statistics.
