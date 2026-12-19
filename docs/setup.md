# Setup, Reconfigure and Configure

The details behind [Getting started](getting-started.md#install-and-set-up). Where every setting lives:
[settings placement](settings-placement.md).

## The setup (and Reconfigure)

Settings → Devices & services → Add integration → **HeishaOpt**. The same questions come back with **Reconfigure**
(Settings → Devices & services → HeishaOpt → ⋮ → Reconfigure), filled in with your values; entities and history are
kept, and HeishaOpt reloads.

**First screen** (four questions and three tick boxes):

- **HeishaMon (heat pump):** the HeishaMon device of the
  [HeishaMon integration](https://github.com/kamaradclimber/heishamon-homeassistant); found automatically.
- **Model:** *auto* takes the Model HeishaMon reports; pick another to override. The screen says whether HeishaOpt
  supports it ([Supported Models](supported-models.md)). For a Model HeishaOpt does not steer a warning screen follows:
  *Back* to pick another, or *Continue anyway* (for example to share your unit's frequency data from the panel, which
  is how a Model gets supported).
- **Room temperature (comfort reference):** one sensor or an average of the main rooms. Required. For an average, make
  a *Combine the state of several sensors* helper (Settings → Devices & services → Helpers) with type *mean*.
- **Electricity tariff:** *dynamic*, *fixed* or *two-rate*.
- **I have a second heat source** → the step *Second heat source (hybrid)* ([Hybrid](hybrid.md)).
- **I have a heat meter** → the step *Heat meter* ([below](#heat-meter)). Unticking it later drops its sensors.
- **More settings** → the steps *Sources* (below) and *Other heat sources*
  ([Using it](using-it.md#other-heat-sources)). Without the tick, *Sources* only shows when a required source was not
  found.

**Then, per tariff:**

- *Dynamic:* the price sensor (found automatically), *Price already includes tax and VAT* and *Plan past the last
  known price with a price forecast* (NL, [stroomvoorspeller.nl](https://stroomvoorspeller.nl)).
- *Fixed:* the price per kWh and *Price already includes tax and VAT*.
- *Two-rate:* the normal (peak) and off-peak price, the off-peak hours in local time (crossing midnight is fine), an
  optional second off-peak window (e.g. French *heures creuses*), weekends and public holidays off-peak all day or
  not (the holidays of the country set in Home Assistant), and *Price already includes tax and VAT*.
- *Price already includes tax and VAT* is on by default for a fixed or two-rate tariff (a contract price is usually
  all-in) and off for a dynamic one (spot prices are without tax). With it off, a *Price parts* step asks the
  *Supplier markup*, *Energy tax* and *VAT*. The defaults are **Dutch values (2026)**: 0.02 per kWh, 0.1016 per kWh and
  21 %; change them for your country. All-in price = (price + markup + energy tax) × (1 + VAT), in the currency set in
  Home Assistant (Settings → System → General → Currency): the panel, the entities and the forms show that currency
  (£ and pence for GBP), nothing is converted.

**At the end** a notification says what happens now: HeishaOpt runs in `shadow` (nothing is sent), the panel is in
the sidebar, the first plan comes within minutes and the house is learned once a day ([First days](first-days.md)).

## Sources

Everything is found automatically; leave a field empty to keep the automatic choice. The *Found* list shows what will
be used. `sensor.wpo_sources` shows which entity each source uses and how it was found, and names disabled entities so
you can enable them.

Required: the room, HeishaMon's heat output, electricity, outlet and outdoor temperature (with long-term statistics),
and with a dynamic tariff the price sensor.

- **Heat pump:** every HeishaMon (`aquarea` platform) sensor; the older `sensor.aquarea_*` and the newer
  `sensor.panasonic_heat_pump_main_*` IDs both work.
- **Weather:** Open-Meteo only, nothing to set ([Troubleshooting](troubleshooting.md#no-weather-forecast) when it
  cannot be reached).
- **Price (dynamic tariff):** a sensor with today/tomorrow prices in its attributes: Nord Pool (HACS `nordpool`),
  ENTSO-e (`entsoe`), GE-Spot (`ge_spot`), EPEX Spot (HACS `epex_spot`), Energi Data Service (HACS
  `energidataservice`), Zonneplan (HACS `zonneplan_one`, its *Current hourly* or *Current quarter hourly electricity tariff*: the price with tax, as the sensor shows it: if that is the all-in price on your bill, turn on *Price already includes tax and VAT*), or plain `today`/`tomorrow` lists. 15-minute and hourly prices both work; €/MWh is converted.
  **Octopus Energy (UK):** the HACS integration [Octopus Energy](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy):
  pick its *Current Rate* sensor of your import meter (`sensor.octopus_energy_electricity_…_current_rate`). HeishaOpt
  reads the rates from the same meter's *Current Day Rates* and *Next Day Rates* event entities by itself, so Agile,
  Go, Cosy, Flux and Tracker all plan on their real half-hours. The rates include VAT: turn on *Price already includes
  tax and VAT* and leave the markup and energy tax at 0.
  **Tibber:** its own integration has no price list in its attributes; use Nord Pool or ENTSO-e for your area and enter
  Tibber's markup as the supplier markup.
- **Electricity:** HeishaMon's estimate, or its S0 kWh meter; or an **external meter** (a kWh meter or smart plug on
  the heat pump: its power in W, or its kWh total).
- **Optional, found automatically:** the alternative outdoor sensor switch, compressor frequency, pump flow, speed and
  duty, defrost state, three-way valve, the backup heater's set and state (HeishaMon 4.2+), and more.
- **Hot-water tank (optional, found automatically):** the tank temperature (TOP10), the Tank target (SET11
  *SetDHWTemp*, a number; TOP9 on older HeishaMon versions), the reheat delta (TOP22), the hot water electricity
  (TOP41), the run mode, read only (*DHW capacity* TOP145 on J, *Smart DHW* TOP140 on K and L) and *Force DHW* (SET10,
  not written yet). With a tank (HeishaMon's *DHW installed*, TOP100, on) HeishaOpt learns the tank model from them
  (*What it learned*: standing loss, daily use, heat capacity; a Tank run's heat, electricity, compressor frequency and
  length as measured, per run mode and outdoor temperature; [ADR-0012](adr/0012-planned-tank-runs.md)) and shows the
  tank temperature and the run mode on the Energy flows card. Without a tank they are ignored.
- **Heating liquid (optional, found automatically):** HeishaMon's *Liquid type* (TOP107): Water or Glycol. Glycol
  carries less heat per litre per degree than water, so with glycol HeishaOpt corrects the heat it calculates from the
  flow and the temperature difference: the House model, the COP, the unit map's correction and the planned flow
  temperatures. Settings → Advanced: *Heating liquid* (auto, water or glycol, for a unit without TOP107) and *Glycol
  share* (propylene glycol, % by volume, 30 % by default: about 5 % less heat per litre). The house heat HeishaOpt
  recorded before is brought to the same factor in the fits. HeishaMon's own heat figure (TOP15) is left as the unit
  gives it.
- **Shown in Energy flows only (optional, found automatically):** HeishaMon's *External heater state* (TOP61),
  *Sterilization state* (TOP69), *Quiet mode level* (TOP18) and *Powerful mode time* (TOP17). They change nothing in
  the plan.
- **HeishaMon address:** empty = the HeishaMon device's configuration URL. Used for the HeishaMon setup check and the
  rules.

**S0 meters:** HeishaMon's *power consumption* can be an S0 pulse counter on a real kWh meter (*Watt* or
*WattHourTotal*). That is far more precise than the heat pump's own estimate (steps of about 200 W). An S0 meter
measures everything behind it, hot water included; the fits already leave hot-water hours out.

## Heat meter

Only with *I have a heat meter* ticked. If a (MID) heat meter measures the heating water, pick its **water flow**
(l/min, l/h or m³/h), **outlet (flow) temperature** and **inlet (return) temperature**, and its **heat power** if it
gives one (else the heat is flow × ΔT).

- **The meter is the measured truth.** Its readings replace HeishaMon's: the *Corrected flow temperature*, *Corrected
  return temperature* and *Corrected flow rate* sensors and the heat power show the meter's values, without HeishaMon's
  sensor corrections.
- **The heat pump still controls on its own sensors.** HeishaOpt learns the difference between HeishaMon's outlet and
  the meter's while both run (the median of up to 48 h) and adds it to every water temperature it sends. Until about
  30 minutes of parallel readings are in, HeishaMon's own correction is used.
- **The fits** take the meter's statistics where it has them, HeishaMon's corrected values before that.

## The panel's Settings tab

Every setting is edited on the HeishaOpt panel's **Settings** tab (admin only), except the setup's answers above: the
panel shows those read-only, with a pointer to **Reconfigure**. What is in each fold-out:
[settings placement](settings-placement.md). A change to an advanced setting or a schedule reloads HeishaOpt (a few
seconds).

**Configure** (Settings → Devices & services → HeishaOpt → Configure) only has *Hide the HeishaOpt panel in the
sidebar*, so a hidden panel can be brought back.

## HeishaMon setup

HeishaOpt works best with HeishaMon's **Installer settings** topics and **Publish rule executions to MQTT** on. Without
the installer topics the max pump duty and the alternative sensor are never reported back, every command is sent three
times, and a repair issue says so.

The panel's **Settings → Advanced → HeishaMon → Check HeishaMon's settings** (also offered by that repair issue) reads
HeishaMon's settings page and shows what is off. Only after you press *Turn on* does it save HeishaMon's settings with
these two turned on: every other field is sent back as it was (passwords stay masked and are never logged). It then
reads them back to check.
