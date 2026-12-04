# Heat pump optimiser

> **Built for my own home, shared for anyone.** I originally built HeishaOpt for my own house and my own Panasonic heat pump. It is now open for others to use, and feedback is very welcome: open an [issue](https://github.com/Heronimonimo/HeishaOpt/issues) with what works, what doesn't, and what your heat pump and house do differently. Much of this integration was developed and researched with AI tools, and I encourage you to do the same: use your own heat pump's data and an AI assistant to test ideas, measure what your system actually does, and find further improvements. Share what you find, as an issue or a pull request.

A Home Assistant integration that heats your house when electricity is cheap and the heat pump runs efficiently, while keeping the rooms within your comfort band. It is made for **Panasonic Aquarea J-series** heat pumps connected through **HeishaMon**.

30 seconds before every quarter hour it fetches the forecasts and plans up to 48 hours ahead, so the new step starts exactly on the quarter hour (as far as prices and the weather forecast reach) against the dynamic electricity price and the weather forecast. `sensor.wpo_plan_cost` and `sensor.wpo_plan_saving` report the plan per 24 hours. It uses a model of your house and heat pump that it learns from your own Home Assistant history. It can just advise (`shadow`), or steer the heat pump itself (`on`): the water target, the alternative outdoor sensor and defrosts.

> **Disclaimer: use at your own risk.** This is a hobby project, not a Panasonic product. It sends commands to your heat pump. Wrong settings, sensor faults or bugs can leave your house cold, cost money, or make the heat pump run in ways it wasn't set up for. Check what it does in `shadow` mode first, keep an eye on it after switching to `on`, and keep a fallback (the heat pump's own settings) ready. The authors accept no liability for any damage or costs.

## What it does on a sunny winter day
![A sunny winter day as planned: price, outdoor temperature, sun, planned heat and room temperature](docs/sunny-winter-day.svg)

A simulated day (about 0 °C at night, +6 °C in the afternoon) on a fitted 5 kW house. Solid lines are the sunny day; the dashed grey lines are the same day without sun.
- **Night:** it holds the room just above the comfort minimum, which is cheapest while it is cold.
- **Morning:** with the morning price peak and sun on the way, it heats less.
- **Midday:** while the sun shines and the price dips, it heats harder. Sun and heat together lift the house to about 21.8 °C, storing heat in the building.
- **Evening:** through the price peak it coasts on that stored heat at minimum output, and the room drifts back towards the target.

On the cloudy day there is nothing to store, so it heats more evenly. The sunny day needs 3 kWh less heat, and costs about 5 % less.

## What you need
- **A Panasonic Aquarea heat pump with HeishaMon**, whose entities are in Home Assistant. It was developed on a J-series WH-MDC05J3E5. Service-manual capacity tables (heat output and COP over outdoor and water temperature) are included for 39 outdoor units:
  - **H** (R410A): monobloc WH-MDC05/07/09H3E5; split WH-UD03/05/07/09HE5, UD12/16HE5, UD09/12/16HE8; T-CAP WH-UX09/12HE5, UX09/12/16HE8, Super Quiet WH-UQ09/12/16HE8, T-CAP monobloc WH-MXC09H3E8, MXC12/16H9E8.
  - **J** (R32): monobloc WH-MDC05/07/09J3E5; split WH-UD03/05/07/09JE5; T-CAP monobloc WH-MXC09J3E8, MXC12J9E8.
  - **K** (R32): split WH-UDZ03/05/07/09KE5.
  - **L** (R290): WH-WDG05/07/09LE5.

  Models that are the same machine (same refrigerant charge and compressor, tables that agree) share one COP curve over the output. Other models (K T-CAP, M, MXC09H3E5) work with the fitted COP model and the learned limits or the min/max output settings.
- **A price sensor with today's and tomorrow's prices** in its attributes, e.g. Nord Pool.
- **A weather entity with an hourly forecast**, e.g. KNMI or Met.no. Or use the built-in Open-Meteo forecast (see *Forecast* below).
- **A room temperature sensor**, ideally an average over the main rooms.
- **Recorder history:** a few weeks of statistics, for a good first fit.
- **Optional:** an S0 kWh meter on the heat pump (more precise electricity), the heat pump's outdoor reading and compressor frequency (capacity limits), and the alternative outdoor sensor (see below).

## Install
1. Install the integration:
   - **HACS:** HACS → ⋮ → *Custom repositories* → add `https://github.com/Heronimonimo/HeishaOpt`, type *Integration*. Then download *Heat pump optimiser* and restart Home Assistant.
   - **By hand:** copy `custom_components/wp_optimizer` to `/config/custom_components/` and restart Home Assistant.
2. Go to Settings → Devices & services → Add integration → "Heat pump optimiser". The sources are found automatically, and the form shows what was found:
   - **Heat pump:** every HeishaMon (`aquarea` platform) sensor. Both the older `sensor.aquarea_*` IDs and the newer `sensor.panasonic_heat_pump_main_*` IDs work.
   - **Weather:** the KNMI weather entity, plus the KNMI temperature, wind and irradiance sensors, and an outdoor humidity sensor (KNMI or Buienradar; an enabled sensor wins over a disabled one).
   - **Price:** a price sensor that carries a price list (Nord Pool, ENTSO-e, GE-Spot, EPEX Spot or Energi Data Service).
   - **Room:** an average indoor temperature, if there's an obvious one.

   **S0 meters (electricity only):** *power consumption* can be a HeishaMon S0 pulse counter on a real kWh meter, either its power (W) or its kWh total. Heat output stays the HeishaMon sensor or the net-heat meter. That is far more precise than the heat pump's own estimate, which comes in steps of about 200 W.
   - **How an energy meter is used:** the fit uses its hourly change, and live power is computed from successive readings.
   - **Which sensor to pick:** the setup form lists the S0 sensors it finds, but doesn't choose one. Use the *Watt* sensor or the cumulative *WattHourTotal*.
   - **Hot water:** an S0 meter measures everything behind it, hot water included. Hot-water hours are already left out of the fits.
   Leave a field empty to keep the automatic choice. Auto choices are refreshed every 5 minutes, and `sensor.wpo_sources` shows which entity each source uses and how it was found. Disabled entities are named there so you can enable them. The fields, if you set them by hand:
   - **Room:** the comfort reference, e.g. an average of your room thermometers.
   - **Outdoor (history):** must have long-term statistics.
   - **Wind / irradiance (history):** optional.
   - **Outdoor relative humidity (history and now):** optional, for the COP (see *Humidity and defrosts* below). Without it, the weather entity's humidity is used live; for the fit the hours then have no humidity.
   - **Weather:** a weather entity with an hourly forecast (e.g. KNMI).
   - **Price:** a sensor with today/tomorrow prices in its attributes: **Nord Pool** (HACS `nordpool`), **ENTSO-e** (`entsoe`), **GE-Spot** (`ge_spot`, its price sensor per kWh), **EPEX Spot** (HACS `epex_spot`), **Energi Data Service** (HACS `energidataservice`), or plain `today`/`tomorrow` lists. 15-minute and hourly prices both work; €/MWh is converted. Energi Data Service's Carnot forecast is not used as a price.
   - **HeishaMon:** heat output, power consumption and DHW output for space heating (W or kW), and the outlet temperature.
   - **Heat pump's own outdoor reading and the alternative outdoor sensor switch** (optional, auto-found in HeishaMon): for the compressor's frequency limit and the advice when to switch to the alternative sensor.
3. Install **apexcharts-card** and **expander-card** (HACS → Frontend).
4. Create a dashboard and paste `dashboards/wp_optimizer_dashboard.yaml` into its raw configuration editor. Replace the house-specific sensors named at its top with yours. It shows the last 6 hours measured (grey) and the plan for the next 48 (blue). The room temperature is always shown; the rest is in fold-outs, closed by default: weather; price and cost per hour; the heat pump (heat, electricity, COP, frequency, flow and return, pump flow), with shaded bands where the heat pump runs; and below them costs and savings, what it does now, the settings and what it learned.

## Versions and updates
Stable versions are released from `main` and are what HACS installs; each release's notes and the full history are in [CHANGELOG.md](CHANGELOG.md). Development happens on `dev`; occasional pre-releases (`vX.Y.Z-beta.N`) are offered by HACS only if you enable beta versions. See [CONTRIBUTING.md](CONTRIBUTING.md) for the branch and release process.

## Using it
- **Mode** (`select.wpo_mode`):
  - `off`: nothing.
  - `shadow` (the default): plans, advice, and a dry run of what it *would* send (`sensor.wpo_steering`).
  - `on`: it steers the heat pump through HeishaMon. The water target goes in direct mode (`SetZ1HeatRequestTemperature`). Each item has its own switch: *Steer the water target*, *Steer the alternative outdoor sensor*, *Steer defrosts*.
- **Control by** (`select.wpo_control_by`): `frequency` (the default for new installs) steers the compressor to the planned frequency; `water_temperature` sends the planned water temperature instead and leaves the power to the heat pump. The heat pump looks at its target once a minute; frequency control learns that moment from the heat pump's own steps (and keeps it across a restart) and sends each change just before it, so the frequency moves in one step without overshoot ([how the Panasonic decides](docs/panasonic-direct-mode.md)).
- **Hybrid with a gas boiler (test version):** switch on *Hybrid: a gas boiler as a second heat source*, set the gas price (€/m³), the boiler's efficiency and minimum / maximum output, and whether heat pump and boiler may run together. The plan then chooses per quarter hour between heat pump, boiler, both or neither, over the whole horizon, and outputs the boiler's on/off and water temperature (`sensor.wpo_boiler`, `sensor.wpo_boiler_water_temperature`) for you to wire to your own boiler controller (OpenTherm, ESPHome, a relay; on/off boilers too). See [Hybrid](docs/hybrid.md).
- **Pump in off steps:** with the compressor stopped, the Panasonic keeps its circulation pump running as long as it is switched on. *Stop the heat pump and its pump in planned off steps* (on by default, mode `on`) switches the heat pump off (HeishaMon SET1) in a planned off step once the compressor has stopped, and on again 3 minutes before the next heating step, or earlier for test mode, a pump calibration or the switch turned off (without a valid plan only after 15 minutes). It only switches on what it switched off itself, and never stops a heat pump with a hot-water tank (HeishaMon TOP100), since switched off it would not heat the tank. That saves the pump's 10–22 W and the heat the circulating water loses in the outdoor unit and the outside pipes.
- **Pump duty:** press *Calibrate the pump* once (mode `on`): during the next long enough off block the integration measures what HeishaMon's *Max pump duty* does on your heat pump (speed, flow and watts, about 37 minutes) and sets your duty back. *Steer the pump duty* (on by default; it does nothing before a calibration) then sets, while heating, the duty with the least pump plus compressor electricity (a ΔT of about 3.2 K on the developer's heat pump), and the lowest duty in off steps if the heat pump is not switched off. See [Pump duty](docs/pump-duty.md).
- **Comfort:** set a *Comfort target*, a *Free band* and *Hard limits* around it, a *Night reduction*, and when the night and day start. Inside the free band (target ± 0.3 K by default) the plan is free: it heats more when it is cheap and lets the room drift when it is expensive. Between the free band and the hard limits (± 0.5 K) the room may go, at a cost that grows smoothly, so a few hundredths outside the free band lead to a little extra heat later, not a burst at full power. Beyond the hard limits the cost is steep. At night only the lower side drops by the night reduction: the free band widens downwards and the maximum stays, so cheap night hours can still pre-heat. With a *Day/night transition* (minutes, 0 by default) the drop happens gradually instead of at once: linearly over that many minutes, centred on the night and day start times. The plan starts from a filtered room temperature (the heat stored in the house, not the air at this moment), so a fast room sensor doesn't make it chase noise. Settings from before v0.24 (day/night minimum, maximum) are converted once: the old band becomes the hard limits.
- **Forecast:** by default the hourly forecast of the weather entity is used. Set *Forecast source* to `open_meteo` to fetch it from [Open-Meteo](https://open-meteo.com) instead (free, no key): 3 days of hourly temperature to 0.1 °C, wind in km/h, solar radiation and relative humidity. Many weather integrations give only 24 hours, whole degrees or no radiation. It is fetched at every plan (96 times a day, well within Open-Meteo's free limit of 10,000 calls a day for non-commercial use). If Open-Meteo fails, the weather entity is used again. Weather data by [Open-Meteo.com](https://open-meteo.com), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Price forecast (NL):** day-ahead prices are published around 13:00, so in the morning the plan reaches only to midnight. Switch on *Plan past the last known price with a price forecast* to continue it with the hourly forecast of [stroomvoorspeller.nl](https://stroomvoorspeller.nl) (an absolute spot-price forecast, used as it is; with *Price already includes tax and VAT* on, the markup, energy tax and VAT settings are added to it, so keep them right). *Max planning horizon* (48 h by default) lets the plan use it. Estimated prices are dashed on the dashboard and replaced as soon as the real ones arrive. The forecast is checked at every plan with a conditional request, so it is only downloaded when it changed; stroomvoorspeller.nl publishes its data free to use with attribution.
- **Prices:** set the *Supplier markup*, *Energy tax* and *VAT*, or switch on *Price already includes tax and VAT*. The defaults are Dutch.
- **House model:** two parts: the room air with furnishings, and the structure (walls, floors) that follows the room with a 12-hour delay. A long pre-heat also warms the walls, and after a cold spell they keep drawing heat for hours; with this the room forecast a day ahead was 20–50 % more accurate. The structure's temperature needs no sensor: it is the room temperature smoothed over 12 hours.
- **Learning:** the house and heat-pump models are fitted on the last 60 heating days (*Fit window*), at start-up and then once a day, when the next day's prices arrive (or after 36 hours without new prices). With *Apply fit automatically* on (the default), a fit is applied when its 24-hour simulation error is small enough; otherwise press *Apply fitted parameters*. `sensor.wpo_fit_status` shows the result.
- **Before switching to `on`:** run in `shadow` for a few days and compare the steering log with what your heat pump does. Turn off any other controller of the same values (an automation or Node-RED flow), or they will fight. If someone else changes a value, the integration pauses that item for 2 hours.
- **Health:** `sensor.wpo_health` is `ok`, `degraded` or `no plan`, with the reasons. After a restart the last saved plan (if still current) steers right away; the first new plan waits 3 minutes, because room averages often read low while their sensors come back, and then takes a few minutes to compute. *Min on time* and *Min off time* are also enforced live on the heat pump itself, whatever a plan says (a plan is computed from the state minutes before it arrives); right after a restart, and during hot water, they don't apply. Without a valid plan, steering sends the *Fallback water target* once and then waits.
- **Efficiency (COP):** the plan reads the COP from the service-manual tables. For the J monobloc the 05, 07 and 09 are the same machine with a different maximum frequency, so their tables form one COP curve over the heat output: an owner of any of the three uses the same model, and more output above about 5 kW costs about 3 % COP per kW in mild weather (from the 07/09 tables). Below that, where the heat pump usually runs, it does better than the table; that gain is learned from your own last 60 heating days. Above 3 °C the table's 7 and 25 °C rating rows are replaced by an even 4.6 % better COP per degree, as measured at winter part load. The table is read at the temperature of the air the outdoor unit draws in: the weather station plus an offset and a wind shift, learned over the same last 60 heating days from the heat pump's own outdoor reading against the station (its sun shift is kept for the frequency limit, which goes by that reading; the sun warms the sensor, not the air through the coil); wind comes from the forecast.
- **Humidity and defrosts:** humid air gives the heat pump's outdoor coil latent heat, so the heat pump does better in humid than in dry air, even at the same temperature (also in frost: freezing moisture releases latent heat too). The plan reads the service-manual COP table at an *effective* outdoor temperature that includes this (the wet-bulb temperature against the table's rating humidity of 85 %; no fitted parameter), using the humidity forecast. Defrosts themselves are not counted in the plan: tested on three winters, their cost and the humidity gain cancelled, and pricing defrosts made frosty days about 10 % too expensive. With the alternative outdoor sensor on, the heat pump's own defrost rule sees the lowered reading and comes too late, so the integration applies the service manual's rule at the real outdoor temperature and forces the defrost (`sensor.wpo_defrost_advice`, *Steer defrosts*). The dashboard shows the humidity, measured and forecast.
- **Tunable values:** thresholds, time limits and control constants are in `custom_components/wp_optimizer/settings.yaml`, each with a short explanation. The file is replaced on every update: personal values belong in the setting entities.
- **Expert settings** and the learned model parameters are hidden by default. Show them under Settings → Entities if you need them.

## Alternative outdoor sensor (optional)
The compressor's maximum frequency depends on the heat pump's own outdoor reading, in steps. A known trick unlocks a higher step when more heat is needed:
- **The hardware:** connect an **NTC 3950 thermistor**, a cheap common type, to the heat pump's alternative outdoor sensor input. Place it outside next to the heat pump's own sensor.
- **Why it works:** its resistance curve differs from Panasonic's sensor, so the heat pump reads it about 4–5 K colder.
- **Switching:** HeishaMon's *Alt external sensor* switch chooses between the two sensors.
- **The cost:** more heat, but at a somewhat lower COP (the plan takes it from the 07/09 tables of the same machine) and with faster frosting.
- **Side effects:** everything the heat pump decides from its outdoor reading sees the colder value, including its own heating curve (if not in direct mode) and the defrost rule.

The integration ignores the alternative sensor until you switch on *Use the alternative outdoor sensor* (off by default). With it on, it learns the reading offsets, judges which sensor is active, and advises when to switch; in mode `on` it also switches. **Use it at your own risk.**

## More
- **[How it works](docs/how-it-works.md):** the house and COP fits, the plan, the water-target rules, capacity and frequency limits, humidity and defrosts, and how model errors are handled.
- **[Hybrid](docs/hybrid.md):** a gas boiler as a second heat source: settings, outputs, an OpenTherm example, how the models treat the boiler, and how to test the test version.
- **[Pump duty](docs/pump-duty.md):** what the max pump duty does (speed, flow, watts: measured and fitted), which duty is best with the compressor off and while heating, and how to calibrate and steer it on your heat pump.
- **[How the Panasonic decides its frequency](docs/panasonic-direct-mode.md):** the heat pump's own controller in direct mode, measured: a check once a minute, the dead band, the step per gap, the fast route; with scripts to repeat the measurements.
- **Privacy:** everything runs locally in Home Assistant. Nothing is sent anywhere except the commands to your heat pump, and, only with *Forecast source* `open_meteo`, your home location rounded to 0.1° (about 10 km) to api.open-meteo.com. With the price forecast on, the forecast file is downloaded from stroomvoorspeller.nl (nothing is sent). A forecast log (the weather forecast next to your measured outdoor weather, once an hour, 90 days) is kept locally in `wp_optimizer/forecast_log_<entry>.jsonl` in your config folder, for fitting a forecast correction later; about 1 MB a month.
- **Tests:** plain scripts, `python3 tests/test_*.py`.

## License
MIT, see [LICENSE](LICENSE). Provided as is, without warranty; see the disclaimer above.
