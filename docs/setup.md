# Setup, Reconfigure and Configure

The details behind [Getting started](getting-started.md#install-and-set-up). Where every single setting lives:
[settings-placement.md](settings-placement.md).

## The setup (and Reconfigure)

Settings → Devices & services → Add integration → **HeishaOpt**. The same questions come back with **Reconfigure**
(Settings → Devices & services → HeishaOpt → ⋮ → Reconfigure), filled in with your values; entities and history are
kept, and HeishaOpt reloads.

**First screen** (four questions and three tick boxes):

- **HeishaMon (heat pump):** the HeishaMon device of the HeishaMon integration
  ([kamaradclimber/heishamon-homeassistant](https://github.com/kamaradclimber/heishamon-homeassistant)); found
  automatically. Other integrations are not supported ([Getting started](getting-started.md#what-you-need)).
- **Model:** *auto* takes the Model HeishaMon reports; pick another to override. The screen says whether HeishaOpt
  supports it. A Model without a unit map is not supported: no plan, no steering
  ([Supported Models](supported-models.md)). For a Model HeishaOpt does not steer (not supported, shadow only, or none
  reported yet) a warning screen follows: *Back* to pick another Model, or *Continue anyway* (for example to share
  your unit's frequency data from the panel, which is how a Model gets supported).
- **Room temperature (comfort reference):** one sensor or an average of the main rooms. Required. To combine several
  room sensors, make a *Combine the state of several sensors* helper (Settings → Devices & services → Helpers; the
  `min_max` integration) with type *mean* and pick that helper here. Avoid a thermostat in a poor spot (next to a
  radiator, in the sun, in a draught or a hallway) as the only sensor: the plan holds whatever it reads.
- **Electricity tariff:** *dynamic*, *fixed* or *two-rate*.
- **I have a second heat source** and **I have a heat meter:** each opens its own step after this form (below).
- **More settings:** extra steps after this form: the sources and other heat sources.

**Then, per tariff:**

- *Dynamic:* the price sensor (found automatically), *Price already includes tax and VAT* and *Plan past the last
  known price with a price forecast* (NL, [stroomvoorspeller.nl](https://stroomvoorspeller.nl)).
- *Fixed:* the price per kWh and *Price already includes tax and VAT*. No price sensor.
- *Two-rate:* the normal (peak) and off-peak price, the off-peak hours in local time (crossing midnight is fine), an
  optional second off-peak window (e.g. French *heures creuses*), weekends and public holidays off-peak all day or
  not, and *Price already includes tax and VAT*. Public holidays are those of the country set in Home Assistant.
- *Price already includes tax and VAT* is on by default for a fixed or two-rate tariff (a contract price is usually
  all-in) and off for a dynamic one (spot prices are without tax).
- With it off, a *Price parts* step asks the *Supplier markup*, *Energy tax* and *VAT*. The defaults are **Dutch values
  (2026)**: 0.02 per kWh, 0.1016 per kWh and 21 %; change them for your country. The all-in price = (price + markup +
  energy tax) × (1 + VAT). Prices are in the currency set in Home Assistant (Settings → System → General); the setup
  shows its sign, and a € elsewhere in HeishaOpt means that currency.

**At the end** of a new setup a notification says what happens now: HeishaOpt runs in `shadow` (nothing is sent), the
panel is in the sidebar, the first plan comes within minutes and the house is learned once a day
([First days](first-days.md)).

**Two boxes on the first screen, each with its own step:** *I have a second heat source* → *Second heat source
(hybrid)* ([hybrid.md](hybrid.md)); *I have a heat meter* → *Heat meter* ([below](#heat-meter)). Unticked, nothing
about them is asked and HeishaOpt works with the heat pump and HeishaMon's readings alone; Reconfigure shows the boxes
with your choice, and unticking the heat meter drops its sensors.

**With *More settings* ticked:** *Sources* (below, with *HeishaMon address*) and *Other heat sources*
([Using it](using-it.md#other-heat-sources)). Without the tick the *Sources* step only shows when a required source
was not found.

## Sources

Everything is found automatically. Leave a field empty to keep the automatic choice. The step's *Found* list shows what
will be used: the HeishaMon device chosen on the first screen and the sources you set. Auto choices are refreshed every
5 minutes; `sensor.wpo_sources` shows which entity each source uses and how it was found, and names disabled
entities so you can enable them.

HeishaOpt's inputs are the price, HeishaMon, Open-Meteo and the room sensor. Required (the setup asks for the missing
ones): the room, HeishaMon's heat output, electricity, outlet and outdoor temperature (with long-term statistics), and
with a dynamic tariff the price sensor. There is no weather entity or weather sensor to choose: the weather comes from
Open-Meteo only.

- **Heat pump:** every HeishaMon (`aquarea` platform) sensor. Both the older `sensor.aquarea_*` IDs and the newer
  `sensor.panasonic_heat_pump_main_*` IDs work. With the inlet (return) temperature too, the heating water is
  modelled as the loop's mean temperature.
- **Weather: Open-Meteo, nothing to set.** HeishaOpt fetches the forecast from **Open-Meteo** for your Home Assistant
  home location rounded to 0.1° (the only data HeishaOpt sends out, see [Privacy](getting-started.md#privacy)): the
  plan's forecast, and a local weather history (92 days back at the first fetch, then every forecast adds its past
  hours; 400 days kept) from which the fits take the outdoor temperature, wind, sun and humidity. Where that history
  has no hours, the fits use HeishaMon's own outdoor sensor (without wind, sun or humidity). When Open-Meteo cannot
  be reached, the plan keeps using the last forecast fetched (stored, so also after a restart) while it covers the
  planning horizon; then it holds HeishaMon's outdoor reading flat and raises the repair issue *No weather forecast*
  ([Troubleshooting](troubleshooting.md#no-weather-forecast)). Since 2026.12 a weather entity, a KNMI or other outdoor
  temperature sensor and wind, irradiance or humidity sensors can no longer be set; an update removes them from the
  configuration by itself.
- **Price (dynamic tariff):** a sensor with today/tomorrow prices in its attributes: Nord Pool (HACS `nordpool`),
  ENTSO-e (`entsoe`), GE-Spot (`ge_spot`), EPEX Spot (HACS `epex_spot`), Energi Data Service (HACS
  `energidataservice`), or plain `today`/`tomorrow` lists. 15-minute and hourly prices both work; €/MWh is converted.
  **Tibber:** its own Home Assistant integration has no price list in the sensor's attributes, so it does not work as
  the price sensor; use Nord Pool or ENTSO-e for your area (Tibber's hourly price is the day-ahead spot price) and
  enter Tibber's markup as the supplier markup.
- **Electricity:** HeishaMon's estimate, or its S0 kWh meter; an **external meter** (a kWh meter or smart plug on the
  heat pump: its power in W, or its kWh total) can be set here instead, the one input outside HeishaMon you may add
  here (with the hybrid's *Second heat source active* and *Other heat sources* in their own steps).
- **Optional, found automatically:** the alternative outdoor sensor switch, compressor frequency, pump flow, speed and duty, defrost state, three-way valve, the backup heater's set and state
  (HeishaMon 4.2+), and more.
- **HeishaMon address:** empty = the HeishaMon device's configuration URL. Used for *HeishaMon setup*, the rules and the
  defrost-guard check.

**S0 meters (electricity only):** *power consumption* can be a HeishaMon S0 pulse counter on a real kWh meter, its
power (W) or its kWh total (*Watt* or *WattHourTotal*). That is far more precise than the heat pump's own estimate (steps
of about 200 W). The fit uses the meter's hourly change; live power comes from successive readings. An S0 meter
measures everything behind it, hot water included; hot-water hours are already left out of the fits.

## Heat meter

Only with *I have a heat meter* ticked. If a (MID) heat meter measures the heating water, pick its **water flow**
(l/min, l/h or m³/h: converted to l/min), **outlet (flow) temperature** and **inlet (return) temperature**, and its
**heat power** (W or kW) if it gives one (else the heat is flow × ΔT from the three).

- **The meter is the measured truth.** Its readings replace HeishaMon's corrected ones: the *Corrected flow
  temperature*, *Corrected return temperature* and *Corrected flow rate* sensors and the heat power show the meter's
  values, and no flow-zero or water-offset correction is applied to them (those exist to fix HeishaMon's sensors).
- **The heat pump still controls on its own sensors.** HeishaOpt learns the difference between HeishaMon's outlet and
  the meter's while both run (water circulating, no defrost, the meter's outlet steady; the median of up to 48 h),
  and adds it to every water temperature it sends: the water target and the heating curve stay on the heat pump's own
  scale. Until about 30 minutes of parallel readings are in, HeishaMon's own correction is used for that
  (`water_offset_k` on the corrected sensors).
- **The fits** take the meter's statistics for the hours it has them, HeishaMon's corrected values before that. The
  fit message says in how many hours (*flow, water and heat from the heat meter in N h*).

## The panel's Settings tab

Every setting is edited on the HeishaOpt panel's **Settings** tab (admin only, the same ranges and checks as the setup),
except the setup's choices above: the panel shows those read-only, with a pointer to **Reconfigure** in each fold-out
that has them (Costs and tariff, Second heat source, Sources and sensors). Edited there:

- **Advanced:** *water* (min / max flow temperature, lowest water target, fallback water target), *controller* (min on /
  off time), *pump* (minimum flow, ΔT without a power curve), *backup heater* (its power), *alternative sensor* (use it,
  steer it, the reading's offset and slope), *fitting* (fit window, apply fit automatically, correct the water
  temperatures). Switching the alternative sensor on is refused without HeishaOpt's defrost guard on HeishaMon
  ([Using it](using-it.md#alternative-outdoor-sensor-expert)).
- **Learned values (manual override):** the House model, Water loop model and air-at-the-unit values. A value set here is
  used at once; the next applied fit replaces it (turn off *Apply fit automatically* to keep it).
- **Power limits:** the Power limit schedules, schedule helpers each with a kW limit ([Using it](using-it.md#power-limits)).
- **Advanced → HeishaMon:** *Check HeishaMon's settings* (and turn on *Installer settings* and *Publish rule executions
  to MQTT* after your confirmation, see below) and *Install HeishaOpt's rules on HeishaMon* (mode `on`, after a
  confirmation; [heishamon-rules.md](heishamon-rules.md)). HeishaOpt talks to HeishaMon itself; the panel never sees a
  password.
- **Advanced → Panel:** hide the HeishaOpt panel in the sidebar.

A change to an advanced setting, a schedule or the panel switch reloads HeishaOpt: the panel shows *reloading…* and
picks up the new values when HeishaOpt is back (a few seconds). The daily-use settings (mode, comfort, power limits,
steering, the hybrid's availability and fuel price) are entities, also for automations.

## Configure (the options menu)

Settings → Devices & services → HeishaOpt → **Configure** only has *Hide the HeishaOpt panel in the sidebar*, so a
hidden panel can be brought back. Settings stored by the Configure steps of earlier versions keep their values and are
now edited on the panel.

## HeishaMon setup

HeishaOpt works best with HeishaMon's **Installer settings** topics and **Publish rule executions to MQTT** on. Without
the installer topics the max pump duty and the alternative sensor are never reported back, the HeishaMon integration
resends each command three times, and a repair issue says so. The panel's **Settings → Advanced → HeishaMon → Check
HeishaMon's settings** (also offered by that
repair issue) reads HeishaMon's settings page (`/getsettings`), shows what is off and, only after you press *Turn on*, saves HeishaMon's settings with exactly these two turned on: every other field is sent back as it is
(masked passwords are sent masked, which HeishaMon keeps unchanged; passwords are never logged), then reads them back
to check.
