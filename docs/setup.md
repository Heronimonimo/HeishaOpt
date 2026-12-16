# Setup, Reconfigure and Configure

The details behind [Getting started](getting-started.md#install-and-set-up). Where every single setting lives:
[settings-placement.md](settings-placement.md).

## The setup (and Reconfigure)

Settings → Devices & services → Add integration → **HeishaOpt**. The same questions come back with **Reconfigure**
(Settings → Devices & services → HeishaOpt → ⋮ → Reconfigure), filled in with your values; entities and history are
kept, and HeishaOpt reloads.

**First screen** (four questions and a tick box):

- **HeishaMon (heat pump):** the HeishaMon device; found automatically.
- **Model:** *auto* takes the Model HeishaMon reports; pick another to override. The screen says whether HeishaOpt
  supports it. A Model without a unit map is not supported: no plan, no steering
  ([Supported Models](supported-models.md)). For a Model HeishaOpt does not steer (not supported, shadow only, or none
  reported yet) a warning screen follows: *Back* to pick another Model, or *Continue anyway* (for example to share
  your unit's frequency data from the panel, which is how a Model gets supported).
- **Room temperature (comfort reference):** one sensor or an average of the main rooms. Required.
- **Electricity tariff:** *dynamic*, *fixed* or *two-rate*.
- **More settings:** extra steps after this form: the sources, a second heat source (hybrid) and other heat sources.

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

**With *More settings* ticked:** *Sources* (below, with *HeishaMon address*), *Second heat source (hybrid)*
([hybrid.md](hybrid.md)) and *Other heat sources* ([Using it](using-it.md#other-heat-sources)). Without the tick
the *Sources* step only shows when a required source was not found.

## Sources

Everything is found automatically. Leave a field empty to keep the automatic choice. The step's *Found* list shows what
will be used: the HeishaMon device chosen on the first screen and the sources you set. Auto choices are refreshed every
5 minutes; `sensor.wpo_sources` shows which entity each source uses and how it was found, and names disabled
entities so you can enable them.

Required (the setup asks for the missing ones): room, outdoor temperature (with long-term statistics), a weather
entity, heat output, electricity, outlet temperature, and with a dynamic tariff the price sensor. The weather entity is
asked for because the plan needs a forecast even when Open-Meteo cannot be reached; any `weather.*` entity will do
(Home Assistant's own Met.no one is fine). The outdoor temperature is found by itself: KNMI if you have it, else the heat
pump's own outdoor sensor (HeishaMon).

- **Heat pump:** every HeishaMon (`aquarea` platform) sensor. Both the older `sensor.aquarea_*` IDs and the newer
  `sensor.panasonic_heat_pump_main_*` IDs work. With the inlet (return) temperature too, the heating water is
  modelled as the loop's mean temperature.
- **Weather:** comes from **Open-Meteo** automatically, for your Home Assistant home location rounded to 0.1° (the
  only data HeishaOpt sends out, see [Privacy](getting-started.md#privacy)): the plan's forecast, and a local weather
  history (92 days back at the first fetch, then every forecast adds its past hours; 400 days kept) from which the fits
  take the outdoor temperature, wind, sun and humidity. Where that history has no hours, the fits use the outdoor
  temperature source (KNMI, else the heat pump's own outdoor sensor). The weather entity (KNMI preferred, else any) is
  used only when Open-Meteo fails or Home Assistant has no home location. Wind, irradiance and outdoor humidity sensors
  (KNMI or Buienradar) are optional extras, for diagnostics.
- **Price (dynamic tariff):** a sensor with today/tomorrow prices in its attributes: Nord Pool (HACS `nordpool`),
  ENTSO-e (`entsoe`), GE-Spot (`ge_spot`), EPEX Spot (HACS `epex_spot`), Energi Data Service (HACS
  `energidataservice`), or plain `today`/`tomorrow` lists. 15-minute and hourly prices both work; €/MWh is converted.
  **Tibber:** its own Home Assistant integration has no price list in the sensor's attributes, so it does not work as
  the price sensor; use Nord Pool or ENTSO-e for your area (Tibber's hourly price is the day-ahead spot price) and
  enter Tibber's markup as the supplier markup.
- **Optional, found automatically:** the heat pump's own outdoor reading and the alternative outdoor sensor switch,
  compressor frequency, pump flow, speed and duty, defrost state, three-way valve, the backup heater's set and state
  (HeishaMon 4.2+), and more.
- **HeishaMon address:** empty = the HeishaMon device's configuration URL. Used for *HeishaMon setup*, the rules and the
  defrost-guard check.

**S0 meters (electricity only):** *power consumption* can be a HeishaMon S0 pulse counter on a real kWh meter, its
power (W) or its kWh total (*Watt* or *WattHourTotal*). That is far more precise than the heat pump's own estimate (steps
of about 200 W). The fit uses the meter's hourly change; live power comes from successive readings. An S0 meter
measures everything behind it, hot water included; hot-water hours are already left out of the fits.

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
