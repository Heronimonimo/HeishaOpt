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

Check each item before you start. **Required** items must be there for the setup to finish and for a plan;
**optional** ones make HeishaOpt better. The setup finds the entities itself; the required sources are those of
`const.REQUIRED_SOURCES`: the room temperature, the outdoor temperature, a weather entity, the heat output, the
electricity, the outlet temperature, and with a dynamic tariff the price sensor.

1. **Required: a Panasonic Aquarea heat pump with HeishaMon.** [HeishaMon](https://github.com/Egyras/HeishaMon) is the
   small board on the heat pump's CN-CNT connector that reads and writes its settings. What HeishaOpt does depends on
   your Model ([Supported Models](supported-models.md)):
    - **Steers** (Steerable: a unit map and verified frequency limits): the **J monobloc 5, 7 and 9 kW**
      (WH-MDC05J3E5, WH-MDC07J3E5, WH-MDC09J3E5) and the **L Series 5, 7 and 9 kW** (split and All-In-One, outdoor
      units WH-WDG05/07/09LE5; not yet tried on a real install).
    - **Plans, doesn't steer yet** (Supported: a unit map, frequency limits not verified yet): none yet; more Models
      follow with the next unit maps. Such a Model gets a plan in `shadow`; steering needs verified limits, and a
      frequency report from the panel helps ([how to help](model-reports.md)).
    - **Other Models** (Unsupported: no unit map yet): HeishaOpt installs but makes no plan.
   *Check before you start:* HeishaMon's web page opens on your network and shows live values of your heat pump.
2. **Required: HeishaMon connected to Home Assistant through the HeishaMon integration**
   ([kamaradclimber/heishamon-homeassistant](https://github.com/kamaradclimber/heishamon-homeassistant), in HACS; its
   entities are the `aquarea` platform HeishaOpt looks for). That integration uses MQTT: HeishaMon publishes to an MQTT
   broker (e.g. the Mosquitto add-on) and Home Assistant's MQTT integration passes it on. HeishaOpt itself needs no
   MQTT: it reads and writes the HeishaMon integration's entities.
   *Check before you start:* Settings → Devices & services → Devices shows a HeishaMon (Panasonic heat pump) device
   whose entities (outlet temperature, heat power, compressor frequency, …) have live values.
   HeishaOpt also reaches **HeishaMon's web interface** on your local network (the HeishaMon settings check and
   installing its rules), so Home Assistant must be able to reach HeishaMon's IP address.
3. **Required for steering: zone 1 heating in direct mode.** In direct mode the heat pump heats to a water
   temperature it is given instead of following its own heating curve; HeishaOpt sends that water temperature
   (HeishaMon's `SetZ1HeatRequestTemperature`). Set it on the heat pump (its remote control, the zone 1 water
   temperature for heating: *direct* instead of *compensation curve*); HeishaOpt does not switch it. In `shadow` it is
   not needed. *Check before you start:* the HeishaMon integration's *heating mode* sensor
   (`sensor.…_heating_mode`) reads `direct`.
4. **Required: a room temperature sensor**, the comfort reference: one sensor, or better an average over the main
   rooms (a template or *Combine the state of several sensors* helper). Without one the setup does not finish: the
   plan is made for a room temperature, and without a reading there is no plan.
   *Check before you start:* the sensor has a `state_class` (it shows a statistics graph in its history).
5. **Required: weather.** The forecast comes from **Open-Meteo** automatically, for your Home Assistant home location
   (rounded to 0.1°, see *Privacy* below); the fits take the outdoor temperature, wind, sun and humidity from the same
   local weather history. Where that history has no hours, the fits use an outdoor temperature sensor: KNMI if found,
   else the heat pump's own outdoor sensor (HeishaMon), so nothing extra is needed. The setup also asks for a
   **weather entity**: any one will do (the Met.no one Home Assistant creates is fine); it is used only when Open-Meteo
   cannot be reached. Wind, sun and humidity sensors are optional extras.
   *Check before you start:* Settings → System → General has your home location; there is at least one `weather.*`
   entity.
6. **Required with a dynamic tariff: an electricity price source**: a sensor with today's and tomorrow's prices in its
   attributes: [Nord Pool](https://github.com/custom-components/nordpool), ENTSO-e, GE-Spot, EPEX Spot or Energi Data
   Service ([Setup → Sources](setup.md#sources)). Tibber's own integration has no price list in its sensor: use Nord
   Pool or ENTSO-e with Tibber's markup as the supplier markup. With a **fixed** or **two-rate** tariff you type the
   prices in the setup and need no sensor.
   *Check before you start:* the price sensor's attributes (Developer tools → States) hold a list such as `raw_today`
   / `raw_tomorrow` or `prices_today`.
7. **Required, and the more the better: statistics (recorder history).** The fits read Home Assistant's long-term
   (hourly) statistics of the room, outdoor, heat and electricity sensors, and the 5-minute statistics (kept for
   `purge_keep_days`, default 10 days) for the water loop. A few weeks of heating history give a good first fit;
   with less, the first fits fail or are rough and the plan uses default house values until they succeed
   ([First days](first-days.md)).
   *Check before you start:* the recorder is on (the default) and these sensors show a statistics graph.
8. **Recommended:** HeishaMon's *Installer settings* topics on (HeishaOpt checks and can switch them on for you), the
   compressor frequency, and an S0 kWh meter on the heat pump for precise electricity.
9. **Recommended before you switch to `on`: HeishaOpt's fallback rules on HeishaMon** ([Rules for
   HeishaMon](heishamon-rules.md)). If HeishaOpt or Home Assistant stops sending a water target for 3 hours, they put
   the heat pump back on a heating curve by themselves. The panel installs them only in mode `on` (in `shadow` no water
   targets come, so the fallback would take over): install them right after you switch to `on`
   ([First days](first-days.md#ready-for-on)).

## Install and set up

1. Install the integration:
   - **HACS:** HACS → ⋮ → *Custom repositories* → add `https://github.com/Heronimonimo/HeishaOpt`, type *Integration*. Then download *HeishaOpt* and restart Home Assistant.
   - **By hand:** copy `custom_components/wp_optimizer` to `/config/custom_components/` and restart Home Assistant.
2. Settings → Devices & services → Add integration → **HeishaOpt**. The first screen asks four things: your **HeishaMon** (found automatically), the **Model** (HeishaMon's, confirm it or pick another; the screen says whether it is supported, and a Model HeishaOpt does not steer gets a warning screen where you go back or continue anyway), the **room temperature** to keep comfortable and your **electricity tariff** (*dynamic*, *fixed* or *two-rate*). The next screens ask what the tariff needs (price sensor or prices, and the tax parts when the price is not all-in). Everything else is found automatically; tick **More settings** to check the sources, set HeishaMon's address, or add a second heat source (hybrid) or other heat sources.
3. A notification says what happens now. Open **HeishaOpt** in the sidebar ([the panel](panel.md)): the first plan comes within a few minutes. Leave it in `shadow` for a few days, then switch the Mode to `on`: [First days, going live and going back](first-days.md).

Later: every setting is edited on the panel's **Settings** tab (advanced settings, learned values, power limit schedules, and the HeishaMon setup and rules too), except the setup's choices: those it shows read-only, and **Reconfigure** (⋮ on the integration) asks the setup questions again with your values. **Configure** only hides the panel in the sidebar (and brings it back). Details: [Setup, Reconfigure and Configure](setup.md); where each setting lives: [settings placement](settings-placement.md).

## Versions and updates

HeishaOpt uses calendar versions like Home Assistant: `YYYY.M.P` (for example `2026.12.0`), betas `YYYY.M.PbN` (`2026.12.0b1`) and development builds `YYYY.M.P.devN`; the versions before December 2026 were 0.x. Stable versions are released from `main` and are what HACS installs; betas are offered by HACS only if you enable beta versions for this repository. Breaking changes are listed under *Breaking* in the [CHANGELOG](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CHANGELOG.md), with what to do after updating. Branches and the release process: [CONTRIBUTING.md](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CONTRIBUTING.md).

## Privacy

Everything runs locally in Home Assistant. Nothing is sent anywhere except the commands to your heat pump (through the HeishaMon integration, and to HeishaMon's own web interface on your network for its settings check and rules), and your home location rounded to 0.1° (about 10 km) to api.open-meteo.com for the weather. Downloaded: your Model's unit map (once per version, from this repository), and with the price forecast on the forecast file from stroomvoorspeller.nl. The GitHub reports in the *Contribute* tab are only sent when you submit them yourself. HeishaOpt keeps no data files of its own besides its state in `.storage` and the local weather history: the models read Home Assistant's recorder statistics.
