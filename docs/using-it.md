# Using HeishaOpt: the features in detail

The details behind the [overview](index.md) and [the panel](panel.md). How the models and the plan work inside:
[How it works](how-it-works.md). Where each setting lives: [settings-placement.md](settings-placement.md).

## At a glance

- **Mode** (`select.wpo_mode`): `off`, `shadow` (the default: plans, advice and a dry run in `sensor.wpo_steering`) or `on` (steers; only for a Steerable Model, one whose frequency limits are verified).
- **Steering** goes only through the HeishaMon integration's entities, in direct mode: the water target (`SetZ1HeatRequestTemperature`), timed to the heat pump's once-a-minute check so the compressor goes to the planned frequency in one step ([how the Panasonic decides](panasonic-direct-mode.md)). Each item has its own switch: *Steer the water target* (on), *Set the heating curve from the House model after each fit* (on), *Stop the heat pump and its pump in planned off steps* (on), *Steer the pump duty* (off; needs a pump calibration), *Steer the backup heater* (off) and, expert, *Steer the alternative outdoor sensor* (off). Defrosts are not steered.
- **Heating curve:** after each applied daily fit HeishaOpt writes the heat pump's own zone 1 curve from the House model (`sensor.wpo_heat_curve`), the curve the heat pump runs when HeishaOpt is gone. In direct mode the curve's high point is the water target itself, so it is left to the steering.
- **Safety net:** HeishaOpt's HeishaMon rules take over with the heating curve after 3 hours without a new water target; in mode `on` the target changes at least every 2 hours so they stay quiet. Writes to the heat pump are counted in `sensor.wpo_hp_writes` (a repair issue above 60 an hour; nothing is throttled).
- **Comfort:** a *Comfort target* (21.5 °C), a *Free band* (± 0.3 K) where the plan is free, *Hard limits* (± 0.5 K), a *Night reduction* (0.5 K) of the lower side between *Night start* and *Day start*, and an optional *Day/night transition*.
- **Power limits:** *Power limit now* (`number.wpo_power_limit`, live, e.g. from your own load balancing), *Power limit for the plan* (`number.wpo_power_limit_plan`, a lasting cap the plan knows about) and *Power limit schedules* (schedule helpers with a kW limit).
- **More:** pump duty steering, the backup heater, other heat sources (stove, airco) the plan takes into account, a second heat source ([hybrid](hybrid.md), test version), the price forecast (NL), the corrected water sensors and heat counters for the Energy dashboard, and the alternative outdoor sensor (expert, needs HeishaOpt's defrost guard on HeishaMon). All in detail below.

## Mode and steering

- **Mode** (`select.wpo_mode`): `off` does nothing; `shadow` (the default) plans, advises and shows a dry run of what
  it *would* send (`sensor.wpo_steering`); `on` steers the heat pump. Mode `on` is offered only for a **Steerable** Model: a
  Supported one (with a unit map) whose minimum and maximum compressor frequency are verified; a Supported Model that is
  not Steerable runs in `shadow` ([Troubleshooting](troubleshooting.md#mode-on-is-missing-from-the-list)). For a
  Steerable Model not yet tried on a user's own unit (today the L Series) choosing `on` asks for a confirmation in the
  panel and raises a repair issue once ([First days](first-days.md#ready-for-on)).
- **How it steers:** only through the HeishaMon integration's entities in Home Assistant, with the heat pump's zone 1
  in **direct mode**: the water target is HeishaMon's `SetZ1HeatRequestTemperature`. Each item has its own switch
  (mode `on`; the panel's *Settings → Steering*):
  - *Steer the water target* (on by default);
  - *Set the heating curve from the House model after each fit* (on by default; see *Heating curve* below);
  - *Stop the heat pump and its pump in planned off steps* (on by default; see *Pump in off steps*);
  - *Steer the pump duty* (off by default; needs a pump calibration first; see *Pump duty*);
  - *Steer the backup heater* (off by default; see *Backup heater*);
  - *Steer the alternative outdoor sensor* (expert, off by default; see *Alternative outdoor sensor*).
  Defrosts are not steered: with the alternative sensor HeishaOpt's HeishaMon rules force them.
- **Frequency control:** HeishaOpt steers the compressor to the planned frequency through the water target. The heat
  pump looks at its target once a minute; HeishaOpt learns that moment from the heat pump's own steps (and keeps it
  across a restart) and sends each change just before it, so the frequency moves in one step without overshoot
  ([how the Panasonic decides](panasonic-direct-mode.md)). Only an install without a compressor-frequency source
  sends the planned water temperature instead.
- **Heartbeat for the fallback rules:** in mode `on` the water target changes at least every 2 hours (±1 K inside the
  heat pump's dead band), so HeishaOpt's HeishaMon fallback rules, which take over with the heating curve after 3
  hours without a change, stay quiet while HeishaOpt runs.
- **Heating curve** (`sensor.wpo_heat_curve`): after each applied daily fit (in mode `on`) HeishaOpt computes the water temperature
  the House model needs, from the coldest hour in the local weather history to the warm end, and writes the points of
  the heat pump's zone 1 curve that moved 0.5 K or more. In direct mode the curve's high point
  (`Z1_Heat_Curve_Target_High_Temp`) is the direct water target itself, so HeishaOpt leaves it to the steering and
  writes only the other points. This is the curve the heat pump runs when the fallback rules take over or HeishaOpt
  is gone.
- **Writes to the heat pump** (`sensor.wpo_hp_writes`, *Heat pump writes (last hour)*): per item, with the HeishaMon
  integration's resends and a 24-hour total. Above 60 in an hour a repair issue appears; nothing is throttled. Turn on
  HeishaMon's *Installer settings* topics ([setup](setup.md#heishamon-setup)) or every command is resent three times.
- **Before switching to `on`:** run in `shadow` for a few days and compare the steering log with what your heat pump
  does. Turn off any other controller of the same values (an automation or Node-RED flow), or they will fight. If
  someone else changes a value, HeishaOpt pauses that item for 2 hours. Not counted as someone else: values in the
  first 5 minutes after a start or after its own on/off command, and a max pump duty that HeishaMon republishes stale.
- **Health** (`sensor.wpo_health`: `ok`, `degraded` or `no plan`, with the reasons). After a restart the last saved
  plan (if still current) steers right away; the first new plan waits 3 minutes. *Min on time* and *Min off time*
  are also enforced live on the heat pump. Without a valid plan, steering sends the *Fallback water target* once and
  then waits. Live control waits until the unit map is loaded (`sensor.wpo_water_target` shows `waiting`).
- **What it is busy with:** `sensor.wpo_activity` (*fitting*, *planning*, *calibrating the pump*, *idle*, ...).
- **Heat-pump errors:** `sensor.wpo_heat_pump_error` follows HeishaMon's error code, with its meaning from the
  Series' service manual; a new code shows as a banner in the panel for 24 hours.

## Comfort

In the panel's **Settings** tab, fold-out *Comfort*: set a *Comfort target* (default 21.5 °C), a *Free band* (± 0.3 K)
and *Hard limits* (± 0.5 K) around it, a *Night reduction* (0.5 K), and when the night (22:00) and day (06:00) start.
Inside the free band the plan is free: it heats more when it is cheap and lets the room drift when it is expensive.
Between the free band and the hard limits the room may go, at a cost that grows smoothly; beyond the hard limits the
cost is steep. At night only the lower side drops by the night reduction, so cheap night hours can still pre-heat.
With a *Day/night transition* (minutes, 0 by default) the drop happens linearly over that many minutes: the morning
rise ends at the day start and the evening drop begins at the night start. The plan starts from a filtered room
temperature (the heat stored in the house), so a fast room sensor doesn't make it chase noise.

## Tariff, prices and forecast

- **Tariff:** *dynamic*, *fixed* or *two-rate*, chosen in the setup ([setup](setup.md#the-setup-and-reconfigure)). With a
  fixed tariff the plan uses as little electricity as the comfort band allows, and the Costs tab shows the measured
  saving in kWh first.
- **Price forecast (NL):** day-ahead prices are published around 13:00, so in the morning the plan reaches only to
  midnight. *Plan past the last known price with a price forecast* continues it with the hourly forecast of
  [stroomvoorspeller.nl](https://stroomvoorspeller.nl) (a spot-price forecast; markup, energy tax and VAT are added as
  set). Estimated prices are dashed in the panel and replaced as soon as the real ones arrive.
- **Weather forecast:** [Open-Meteo](https://open-meteo.com) for your home location (free, no key), the only forecast
  source (since 2026.12 also the only weather source: no weather entity or weather sensors): 3 days of hourly
  temperature, wind, solar radiation and relative humidity, fetched at every plan and stored. If Open-Meteo cannot be
  reached, the plan keeps using the last forecast while it still covers the planning horizon (48 h); after that it
  holds HeishaMon's own outdoor reading flat, `sensor.wpo_health` says so and the repair issue *No weather forecast*
  appears until the next forecast comes ([Troubleshooting](troubleshooting.md#no-weather-forecast)). HeishaOpt keeps a local
  history of Open-Meteo's past days for the fits (92 days back the first time, kept 400 days). Once a year it fetches 30
  winters of daily mean temperatures for your location (ERA5) for the *days a year* line in *What it learned*. Weather
  data by [Open-Meteo.com](https://open-meteo.com), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Power limits

- **Power limit now** (`number.wpo_power_limit`, W; 0 = none) caps the heat pump's electricity live, e.g. set by your
  own automation from the house's total load or a charger. It works as a frequency limit under the current
  conditions: the highest frequency whose expected electricity (from the unit map, with a correction learned from the
  measured electricity) fits. Down to the minimum load's electricity it keeps running; below that it goes off and
  starts again as soon as the limit allows the minimum load and *Min off time* has passed. No margin is added. Hot
  water and defrosts are not limited; the heat pump's own start ramp can exceed the limit for a few minutes. Needs the
  compressor-frequency source.
- **Power limit for the plan** (`number.wpo_power_limit_plan`, W; 0 = none): a lasting cap, e.g. a grid-connection
  limit, that the plan knows about: each step may only plan heat whose expected electricity fits under it, so the plan
  shifts heat to other hours. Live, the lower of the two limits is in force.
- **Power limit schedules** (the panel's *Settings → Power limits*): link a Home Assistant
  *schedule* helper with a kW limit, e.g. `schedule.cooking_hours` → 1.5 kW. While a schedule is on, the lowest of all
  limits in force applies live; the plan takes each schedule into account per 15-minute step, so it heats ahead of a
  block. A missing or unavailable helper is ignored (a note in `sensor.wpo_power_limit_hz`, attribute `schedules`).

The graphs show per step the maximum under the weather and capacity (grey), under the plan limit (orange) and the live
cap of the limit in force (red; `sensor.wpo_power_limit_hz`).

![Power limit for the plan on a live plan: grey the maximum under the weather, orange under the limit, blue the plan](images/power-limits.svg)

## Backup heater

*Steer the backup heater* (mode `on`; needs HeishaMon 4.2+ with `SetRoomHeaterState`, found automatically) keeps the
heat pump's electric backup heater `blocked` and sets it `free` only when the heat pump cannot keep up: running at
(nearly) the most the plan step allows while the room is 0.1 K below the comfort band's lower edge, until the room is
back at the edge. Within *Power limit now* it is free only if the heat pump's electricity plus the heater's power fits.
Otherwise at most one change per 10 minutes. While steered, *Heater on outdoor temp* (SET46) is set to 20 °C so its
outdoor rule never blocks (your own value is put back when steering stops), and while the heater is wanted but off the
water target goes to outlet + 6 K. The heater's power: the expert setting *Backup heater power*, else the installer
menu's value (HeishaMon TOP147, if published), else the Model's heater from the Model catalogue. Status in
`sensor.wpo_water_target` (`backup_heater`). Hot water: blocked; a defrost: left as it is.

![Backup heater steering: blocked unless the heat pump cannot keep up](images/backup-heater.svg)

## Pump

- **Pump in off steps:** *Stop the heat pump and its pump in planned off steps* (on by default, mode `on`) switches the
  heat pump off (HeishaMon SET1) in a planned off step once the compressor has stopped, and on again 3 minutes before
  the next heating step. It only switches on what it switched off itself, and never stops a heat pump with a
  hot-water tank. That saves the pump's 10–22 W and the heat the circulating water loses outside.
- **Pump duty:** press *Calibrate the pump* once (the panel's Settings → Advanced → Pump; mode `on`): during the next long enough off block HeishaOpt measures
  what HeishaMon's *Max pump duty* does on your heat pump (speed, flow and watts, about 37 minutes) and sets your duty
  back. *Steer the pump duty* can be switched on only after a calibration; the plan then picks per heating step the
  pump flow with the least heat pump + pump electricity, and the steering sets the lowest duty that gives it. See
  [Pump duty](pump-duty.md).
- **Flow sensor zero:** HeishaMon's flow sensor can drift and read flow with the pump off, which makes flow and heat
  read high. HeishaOpt measures the zero at every pump stop and corrects the flow everywhere. An offset above 0.4 l/min
  is reported (check the sensor's plug and the filter); the panel shows it on the *Heat pump* tab under *Water
  sensors, flow sensor and Water loop model*.

  ![The flow sensor's zero reading with the pump off, 2023-2026](images/flow-zero.svg)

## Measured values

- **Corrected water side:** the flow sensor's zero and the water sensors' absolute offset (from circulation with the
  compressor off) are corrected first. The corrected values are sensors: *Corrected flow temperature*, *Corrected
  return temperature*, *Corrected flow rate*, with the corrections in force as attributes. With a heat meter
  ([Setup → Heat meter](setup.md#heat-meter)) they show the meter's readings instead, uncorrected, and
  `water_offset_k` is the learned difference of HeishaMon's outlet to the meter's (what every write adds).
- **Heat power:** `sensor.wpo_heat_power` is all heat into the water (the hot-water tank included; negative in a
  defrost or cooling), `sensor.wpo_house_heat_power` the house's part and `sensor.wpo_hot_water_heat_power` the
  tank's.
- **Energy counters** for the Energy dashboard (kWh): *Heat delivered* (`sensor.wpo_heat_delivered`) = *Heat delivered
  to house* + *Heat delivered to hot water*, *Heat removed by cooling*, *Heat removed by defrost*.
- **Outdoor air at the unit** (`sensor.wpo_outdoor_air`): Open-Meteo's temperature + the learned local shift for sun
  and wind. The heat pump's own reading is never used for the models (it reads about 5 K low with the alternative
  sensor on).

## Energy flows

The first card on the panel's *Now & plan* tab is a schematic of where the heat comes from and where it goes:

- **Outdoors:** the outdoor air, wind, sun and humidity (Open-Meteo, the air shifted to the unit like *Outdoor air at the unit*).
- **Heat pump:** the energy from the outdoor air (heat − electricity), the electricity and the heat into the water, as
  arrows whose widths add up (air + electricity = heat), with the compressor frequency by the compressor, small arrows
  showing which way the refrigerant goes, the COP for a past or planned hour and, when HeishaMon has
  them, the fan speed, the hot gas with the high pressure, the liquid line (the refrigerant from the condenser to the
  expansion valve), the evaporator outlet and the outdoor pipe (the temperature the unit starts and
  ends a defrost by), each on its own pipe; the water leaving the heat exchanger next to the heat; *Defrost* at the
  outdoor coil while it defrosts. While a power limit is in force (now, or in a plan hour) its value is shown at the electricity,
  with *limiting* when it holds the compressor back. While the backup heater is on, its power is drawn as a second
  electricity arrow into the water after the heat exchanger.
- **Water loop:** flow and return (coloured from cold to warm), the spread and the flow rate (the dots move faster with
  more flow); a heat meter's readings when you have one; the hot-water tank on its three-way valve when DHW is
  installed (HeishaMon's *DHW installed*); the second heat source when a hybrid is set up.
- **House:** the heat from the emitters, the sun through the windows, people and appliances (internal heat gains),
  other heat sources and the second heat source in, the loss through the walls (transmission) and the extra loss by
  the wind out, and the rest: **stored heat** taken up by, or drawn from, the room air and the walls and floors.
  In each hour the arrows in equal the arrows out plus the stored heat. The house is drawn as one heat store with one
  arrow that points into it while it fills and out of it while it gives heat back. The store is empty at the lower
  hard limit and full at the upper one, coloured as on the room's comfort graph: green the free band, orange the hard
  zones up to the hard limits, with a line at its fill level as on the room bar. Next to it what it holds (kWh, of
  what it holds at the upper limit); on its arrow how
  fast it fills or empties (kW), like the other flows.
  The room temperature is shown on the same bands: the free band green, the hard zones orange up to the hard limits.

All arrows are on one kW scale. Solid outlines are measured (corrected) values; **dashed outlines are estimates from
the fitted House model** (the sun, internal heat gains, the losses and the stored heat). Before the first applied fit
only the heat pump and the water loop are drawn, with a line saying the house's flows come after the first fit.
The dots along the pipes move with the flow when animations are on: *Animate* on the card turns them on or off
(it starts from your system's animation setting and remembers your choice in this browser). Tap any part for its value, what it is and where it comes from. A measured value opens its Home Assistant entity:
with a mouse a click opens it, on a phone the tooltip has the link.

The time strip above it picks an hour: *Now* (live), the last 24 h (measured, hourly means from the recorder) or the
plan's next 24 h (planned; marked *PLAN*). The animation stops when the system asks for reduced motion.

## Models and learning

- **Unit map:** the heat pump's heat and electricity come only from the Model's unit map (over outdoor air, humidity,
  return water, pump flow and frequency), built off your machine from public data and downloaded once per version.
  It is never refitted or scaled locally (ADR-0009). `sensor.wpo_unit_map` (*Unit map: power now*) compares the map
  with the measured electricity live; it steers nothing. `sensor.wpo_model` shows the Model in use.
- **Humidity and defrosts:** outdoor humidity is an axis of the unit map, and the plan passes the forecast humidity. The
  defrosts are in the map on average (the KEYMARK points it is built from include them).
- **House model:** two parts: the room air with furnishings, and the structure (walls, floors) that follows the room
  with a 12-hour delay. It gets its heat from the **Water loop model** (the water's heat capacity and the emitters'
  law U·ΔT^n), so after a stop the cooling water keeps warming the room.
- **Learning:** once a day (when the next day's prices arrive, or after 36 hours) and at start-up, the Water loop model
  is fitted on the last 7 days of the recorder's 5-minute statistics, then the House model on the last *Fit window*
  heating days with complete data (default 40) of hourly statistics. With *Apply fit automatically* on (the default)
  a fit is applied when its 24-hour simulation error is small enough; otherwise press *Apply fitted parameters*.
  `sensor.wpo_fit_status` and `sensor.wpo_water_loop_model` show the results. HeishaOpt keeps no history files of its
  own.
- **Measured saving:** every night HeishaOpt compares the day before with a plain thermostat (a weather-compensated
  heating curve without optimisation) simulated on the same day, in € and in kWh. See
  [How it works, Measured saving](how-it-works.md#measured-saving).
- **Tunable values:** thresholds, time limits and control constants are in
  `custom_components/wp_optimizer/settings.yaml`, each with a short explanation. The file is replaced on every update:
  personal values belong in the settings.

## Other heat sources

Heat in the house that is not on the heat pump's water loop and that HeishaOpt does not steer, only observes: a wood
stove, a fireplace, an airco / split unit, an electric heater (setup or Reconfigure → *More settings* → *Other heat
sources*, or the panel's Settings). Per source: a name, the entity that says when it is on (a switch or binary sensor; a
climate entity while its `hvac_action` is heating; or a power sensor above 50 W or a temperature sensor near a stove
above 40 °C), its kind (*electric heater*: COP 1; *airco*: COP from a default curve over the outdoor temperature;
*stove / fuel*: unknown) and optionally its electricity sensor. With an electricity sensor its heat is measured; without
one the House model fit learns its heat while on (with fewer than 12 on-hours in the fit window the hours it was on are
left out). The plan counts the heat a source gives now and lets it fade out; it does not forecast what you do.
`sensor.wpo_other_heat` shows each source. Different from *Hybrid* ([hybrid.md](hybrid.md)): that is a source the
plan steers.

## Alternative outdoor sensor (expert)

The compressor's maximum frequency depends on the heat pump's own outdoor reading, in steps. A known trick unlocks a
higher step when more heat is needed: an **NTC 3950 thermistor** on the heat pump's alternative outdoor sensor input,
next to its own sensor, reads about 4–5 K colder; HeishaMon's *Alt external sensor* switch chooses between the two.
The cost: a somewhat lower COP at the higher frequency, faster frosting, and everything the heat pump decides from its
outdoor reading sees the colder value, including its own defrost rule.

HeishaOpt ignores the sensor until you switch on *Use the alternative outdoor sensor* (the panel's Settings →
Advanced; off by default; *Steer the alternative outdoor sensor* is expert and off by default too).
It then expects the reading with the sensor on to be T + offset + slope × T (expert settings, default −6.0 K and −0.16
K/K), learns that line from the hours the sensor was on (at least 24 hours over 4 K of outdoor temperature; a new line
replaces the one in use only when it moved more than 0.5 K), judges which sensor is active, and advises when to
switch; in mode `on` with the steering switch on it also switches.

**Risk: late defrosts.** With the sensor on the heat pump judges its defrosts at the lowered reading and defrosts too
late. HeishaOpt does not force defrosts itself. As a fail-safe, a sensor HeishaOpt switched on is switched off when the
integration unloads, when Home Assistant stops, and at start-up if it is still on. **Use it at your own risk.**

**The defrost guard on HeishaMon (required).** The boost can only be switched on while HeishaMon's rules hold
HeishaOpt's *defrost guard*: rules that evaluate your Model's deice condition from the service manual on the real
outdoor temperature behind the lowered reading and force the defrost, plus a dead-man fallback (after 3 hours without
a new water target from HeishaOpt: the alternative sensor back to normal, the heat pump on, your pump duty, the water
target from the heating curve). HeishaOpt generates them with your Model's values and your offset and slope:

1. Get the rules: the panel → Settings → Advanced → *HeishaMon rules to paste*, or the service
   `wp_optimizer.heishamon_rules`.
2. Paste them into HeishaMon's web page → *Rules* → *Save Rules*, or press *Install HeishaOpt's rules on HeishaMon* in
   the panel → Settings → Advanced → *HeishaMon* (mode `on`; HeishaOpt reads HeishaMon's rules first and says what
   installing does; other rules are backed up, then overwritten; nothing changes before you confirm). See
   [heishamon-rules.md](heishamon-rules.md).
3. Switch *Use the alternative outdoor sensor* on. HeishaOpt reads HeishaMon's rules (read-only) and refuses when the
   guard is missing or made for other values, HeishaMon cannot be reached, or your Model has no known defrost
   condition.

While the boost is on, the guard is checked after every start, daily and after you change the offset or slope; when it
is gone or outdated the boost is switched off at once with a repair issue. The status is in the panel's *Settings →
Advanced* and in the `defrost_guard` attribute of `sensor.wpo_alt_sensor`. HeishaOpt never changes HeishaMon's rules on
its own (only through the opt-in install).

## Sharing your heat pump's frequency limits and hardware data

HeishaOpt does not learn the compressor's frequency limits from your history: it uses the table it ships with, and
steers a Model only once its limits there are verified. To get your Model's limits in (or corrected), send a
**Frequency report**: *Share frequency data* on the panel's *Contribute* tab opens a prefilled GitHub issue with only the
lowest and highest hourly frequency per 1 °C of your unit's own outdoor reading (no time series, no location, no entity
names); you review and submit it. The *Contribute* tab also opens a prefilled *Model report* (your local model
accuracy); see [Model reports](model-reports.md). A correction of another value in the hardware files
(`tools/modelbuild/hw/hardware/`, each value with its source) goes through the **Hardware data** issue form.
