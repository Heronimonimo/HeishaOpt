# Setup and Reconfigure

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
  a *Combine the state of several sensors* helper (Settings → Devices & services → Helpers) with type *mean*. Use sensors
  with steps of 0.1 °C that report every few minutes or at every change. A thermostat in whole or half degrees, or a
  sensor that updates once an hour, is not good enough to learn your house from: HeishaOpt warns about it under
  Settings → Repairs.
- **Electricity tariff:** *dynamic*, *fixed* or *two-rate*.
- **I have a second heat source** → the step *Second heat source (hybrid)* ([Hybrid](hybrid.md)).
- **I have a heat meter** → the step *Heat meter* ([below](#heat-meter)). Unticking it later drops its sensors.
- **More settings** → the steps *Sources* (below) and *Other heat sources*
  ([Using it](using-it.md#other-heat-sources)). Without the tick, *Sources* only shows when a required source was not
  found.

**Then, your comfort** (only the first time; later on the panel's **Settings** tab → *Comfort*):

- **Comfort target:** the room temperature you want, day and night, filled in with your room sensor's average of the
  past week.
- **How HeishaOpt may use your house:** *Comfort*, *Balanced* (the default) or *Flexible*
  ([what they do](using-it.md#comfort)).

**Then, per tariff:**

- *Dynamic:* what your supplier and the government add to the market price: the *Supplier markup*, *Energy tax* and
  *VAT*, and whether your supplier bills per hour or per quarter hour. The market prices themselves come from
  [EpexPredictor](https://github.com/b3nn0/EpexPredictor), without a price sensor: NL, DE (with Luxembourg), AT, BE,
  FR, ES, PT, DK1, DK2 and SE1-SE4, by the country set in Home Assistant. Denmark and Sweden have several price zones, so
  there you choose yours.
- *Dynamic with your own price sensor:* tick *Use my own price sensor instead*, for example when your supplier sets its
  own prices. In other countries HeishaOpt asks for the sensor straight away. You get the price sensor (found
  automatically), *Price already includes tax and VAT* and *Plan past the last known price with a price forecast*, on by
  default where EpexPredictor has prices. A setup from before 2027.1.0b1 keeps its price sensor.
- *Fixed:* the price per kWh and *Price already includes tax and VAT*.
- *Two-rate:* the normal (peak) and off-peak price, the off-peak hours in local time (crossing midnight is fine), an
  optional second off-peak window (e.g. French *heures creuses*), weekends and public holidays off-peak all day or
  not (the holidays of the country set in Home Assistant), and *Price already includes tax and VAT*.
- *Price already includes tax and VAT* is on by default for a fixed or two-rate tariff (a contract price is usually
  all-in) and off for a dynamic one (spot prices are without tax). With it off, or with the price forecast on (its
  prices are without tax), a *Price parts* step asks the *Supplier markup*, *Energy tax* and *VAT*. The defaults are
  **Dutch values (2027)**: 0.02 per kWh, 0.088 per kWh and 21 %; change them for your country. All-in price = (price + markup + energy tax) × (1 + VAT), in the currency set in
  Home Assistant (Settings → System → General → Currency): the panel, the entities and the forms show that currency
  (£ and pence for GBP), nothing is converted.

**At the end** a notification says what happens now: HeishaOpt runs in `shadow` (nothing is sent), the panel is in
the sidebar, the first plan comes within minutes and the house is learned once a day ([First days](first-days.md)).

## Sources

Everything is found automatically; leave a field as it is, or empty, to keep the automatic choice. The *Found* list shows what will
be used. `sensor.wpo_sources` shows which entity each source uses and how it was found, and names disabled entities so
you can enable them.

Required: the room, HeishaMon's heat output, electricity, outlet and outdoor temperature (with long-term statistics),
and the price sensor when your dynamic prices come from one.

- **Heat pump:** every HeishaMon (`aquarea` platform) sensor; the older `sensor.aquarea_*` and the newer
  `sensor.panasonic_heat_pump_main_*` IDs both work.
- **Weather:** Open-Meteo only, nothing to set ([Troubleshooting](troubleshooting.md#no-weather-forecast) when it
  cannot be reached).
- **Price (your own price sensor):** a sensor with today/tomorrow prices in its attributes: Nord Pool (HACS `nordpool`),
  ENTSO-e (`entsoe`), GE-Spot (`ge_spot`), EPEX Spot (HACS `epex_spot`), Energi Data Service (HACS
  `energidataservice`), Zonneplan (HACS `zonneplan_one`, its *Current hourly* or *Current quarter hourly electricity tariff*: the price with tax, as the sensor shows it: if that is the all-in price on your bill, turn on *Price already includes tax and VAT*), or plain `today`/`tomorrow` lists. 15-minute and hourly prices both work; prices per MWh or in cents are converted.
  **Octopus Energy (UK):** the HACS integration [Octopus Energy](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy):
  pick its *Current Rate* sensor of your import meter (`sensor.octopus_energy_electricity_…_current_rate`). HeishaOpt
  reads the rates from the same meter's *Current Day Rates* and *Next Day Rates* event entities by itself, so Agile,
  Go, Cosy, Flux and Tracker all plan on their real half-hours. The rates include VAT: turn on *Price already includes
  tax and VAT* and leave the markup and energy tax at 0.
  **Tibber:** its own integration has no price list in its attributes; use Nord Pool or ENTSO-e for your area and enter
  Tibber's markup as the supplier markup.
  **EDF Tempo (France):** a template sensor turns the colours of the RTE Tempo integration into prices: see
  [Example: EDF Tempo](#example-edf-tempo-with-a-template-sensor).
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
- **A tank only when HeishaMon says so:** HeishaOpt sees a hot-water tank only when HeishaMon's *DHW installed*
  (TOP100) says *Installed*. *Not installed*, or the entity disabled in Home Assistant, means no
  tank. If HeishaMon gives no *DHW installed* at all (some K units), a real tank temperature counts as a tank. Without
  one the tank stays out of the panel and the plan, and the setup does not fill in the tank sensors (it says why).
  With a tank on the heat pump, make sure the *DHW installed* entity is enabled in Home Assistant. Hot-water runs are
  still recognised by the three-way valve, so they stay out of the model either way.
- **Heating liquid (optional, found automatically):** HeishaMon's *Liquid type* (TOP107): Water or Glycol. Glycol
  carries less heat per litre per degree than water, so with glycol HeishaOpt corrects the heat it calculates from the
  flow and the temperature difference: the House model, the COP, the fitted model's correction and the planned flow
  temperatures. With glycol, set its share under Settings → Advanced: *Glycol share* (propylene glycol, % by volume,
  30 % by default: about 5 % less heat per litre). Glycol in the system, but HeishaMon says water? Then change it in the
  heat pump's own settings. The house heat HeishaOpt
  recorded before is brought to the same factor in the fits. HeishaMon's own heat figure (TOP15) is left as the unit
  gives it.
- **Shown in Energy flows only (optional, found automatically):** HeishaMon's *External heater state* (TOP61),
  *Sterilization state* (TOP69), *Quiet mode level* (TOP18) and *Powerful mode time* (TOP17). They change nothing in
  the plan.
- **Found automatically, and which one:** an empty field is filled by HeishaOpt itself. Of several matching
  entities it takes one that is enabled and has a value, not a leftover of an old HeishaMon device that is unavailable
  since. An optional source that is disabled in Home Assistant is left out (Reconfigure notes it): enable the entity
  to use it. A source you pick yourself is always used as you set it.
- **HeishaMon address:** empty = the HeishaMon device's configuration URL. Used for the HeishaMon setup check and the
  rules.

**S0 meters:** HeishaMon's *power consumption* can be an S0 pulse counter on a real kWh meter (*Watt* or
*WattHourTotal*). That is far more precise than the heat pump's own estimate (steps of about 200 W). An S0 meter
measures everything behind it, hot water included; the fits already leave hot-water hours out.

**Backup heater power (optional):** a meter on the backup heater alone, such as HeishaMon's second S0 input (W, kW or
its kWh total). Energy flows then shows what the heater really draws, the backup heater steering checks the
*Power limit now* with it, and the live COP leaves the heater's share out. Without one, HeishaOpt measures the heater
with your own electricity meter (the one set above) while the compressor stands still, when the heater is nearly all
it draws; with the compressor running too it shows *~* the capacity set on the heat pump (TOP147), else the model's, an estimate, and the live
COP leaves those minutes out. HeishaMon's own estimate is not used for this.

### Example: EDF Tempo with a template sensor

EDF's *Tempo* tariff has blue, white and red days, each with a peak price (06:00–22:00) and an off-peak price
(22:00–06:00); a Tempo day runs from 06:00 to 06:00. The HACS integration [RTE Tempo](https://github.com/hekmon/rtetempo)
gives the colour of the current Tempo day (*Couleur actuelle*) and of the next one (*Prochaine couleur*, known from
about 11:00 the day before), but no prices. This template sensor adds them: its state is the price now, and its
`today` and `tomorrow` attributes are the 24 hourly prices from midnight, which HeishaOpt reads as a price list.

Put it in `configuration.yaml` (or a file it includes) and restart Home Assistant. Then:

- replace the **example prices** in the three `p = {...}` lines with your own contract's, all-in per kWh:
  `[off-peak, peak]` for `Bleu`, `Blanc` and `Rouge`;
- check the two RTE Tempo entity ids under Developer tools → States and change them if yours differ;
- in HeishaOpt's Reconfigure: tariff *Dynamic*, *Use my own price sensor instead*, price sensor *Tempo price*, and *Price already includes tax and VAT*
  on.

```yaml
template:
  - sensor:
      - name: "Tempo price"
        unique_id: tempo_price
        unit_of_measurement: "€/kWh"
        state_class: measurement
        # the price now: peak 06:00-22:00, off-peak 22:00-06:00, by the colour of the current Tempo day
        state: >
          {% set p = {'Bleu': [0.1325, 0.1612], 'Blanc': [0.1499, 0.1871], 'Rouge': [0.1575, 0.7060]} %}
          {% set c = states('sensor.rte_tempo_couleur_actuelle') %}
          {% if c in p %}{{ p[c][1] if 6 <= now().hour < 22 else p[c][0] }}{% else %}unavailable{% endif %}
        availability: "{{ states('sensor.rte_tempo_couleur_actuelle') in ['Bleu', 'Blanc', 'Rouge'] }}"
        attributes:
          # 24 hourly prices from midnight; a Tempo day runs 06:00-06:00
          today: >
            {% set p = {'Bleu': [0.1325, 0.1612], 'Blanc': [0.1499, 0.1871], 'Rouge': [0.1575, 0.7060]} %}
            {% set cur = states('sensor.rte_tempo_couleur_actuelle') %}
            {% set nxt = states('sensor.rte_tempo_prochaine_couleur') %}
            {% set day = nxt if now().hour < 6 else cur %}
            {% set ns = namespace(v=[], stop=false) %}
            {% for h in range(24) %}
              {% set c = cur if h < 6 else day %}
              {% if c not in p %}{% set ns.stop = true %}{% endif %}
              {% if not ns.stop %}{% set ns.v = ns.v + [p[c][1] if 6 <= h < 22 else p[c][0]] %}{% endif %}
            {% endfor %}
            {{ ns.v }}
          # tomorrow: 00:00-06:00 belongs to today's Tempo day; from 06:00 once RTE has published tomorrow's colour
          tomorrow: >
            {% set p = {'Bleu': [0.1325, 0.1612], 'Blanc': [0.1499, 0.1871], 'Rouge': [0.1575, 0.7060]} %}
            {% set cur = states('sensor.rte_tempo_couleur_actuelle') %}
            {% set nxt = states('sensor.rte_tempo_prochaine_couleur') %}
            {% set day = nxt if now().hour < 6 else cur %}
            {% set next_day = nxt if now().hour >= 6 else 'unknown' %}
            {% set ns = namespace(v=[], stop=false) %}
            {% for h in range(24) %}
              {% set c = day if h < 6 else next_day %}
              {% if c not in p %}{% set ns.stop = true %}{% endif %}
              {% if not ns.stop %}{% set ns.v = ns.v + [p[c][1] if 6 <= h < 22 else p[c][0]] %}{% endif %}
            {% endfor %}
            {{ ns.v }}
```

Until RTE publishes tomorrow's colour, `tomorrow` holds only 00:00–06:00 (still today's Tempo day), so the plan
reaches 06:00 tomorrow; from about 11:00 it sees the whole next day and can heat ahead before a red day. A wood stove
used on red days can be set up as another heat source ([Other heat sources](using-it.md#other-heat-sources)), so the plan counts its heat.
The same pattern works for any tariff whose prices follow a known calendar: build the `today` and `tomorrow` lists
from it.

## Heat meter

Only with *I have a heat meter* ticked. If a (MID) heat meter measures the heating water, pick its **water flow**
(l/min, l/h or m³/h), **outlet (flow) temperature** and **inlet (return) temperature**, and its **heat power** if it
gives one (else the heat is flow × ΔT). Two accurate temperature sensors on the supply and return pipe, with
HeishaMon's own pump flow as the water flow, work too: useful when one of the heat pump's water sensors reads wrong.

- **The meter is the measured truth.** Its readings replace HeishaMon's: the *Corrected flow temperature*, *Corrected
  return temperature* and *Corrected flow rate* sensors and the heat power show the meter's values, without HeishaMon's
  sensor corrections.
- **The heat pump still controls on its own sensors.** HeishaOpt learns the difference between HeishaMon's outlet and
  the meter's while both run (the median of up to 48 h) and adds it to every water temperature it sends. Until about
  30 minutes of parallel readings are in, HeishaMon's own correction is used.
- **The fits** take the meter's statistics where it has them, HeishaMon's corrected values before that. The water
  loop is fitted on the meter's temperatures too, also with *Correct the water temperatures* off.

## The panel's Settings tab

Every setting is edited on the HeishaOpt panel's **Settings** tab (admin only), except the setup's answers above: the
panel shows those read-only, with a pointer to **Reconfigure**. What is in each fold-out:
[settings placement](settings-placement.md). A change to an advanced setting or a schedule is saved at once.
HeishaOpt then reloads (a few seconds), once, about 10 seconds after your last change.

## HeishaMon setup

HeishaOpt works best with HeishaMon's **Installer settings** topics and **Publish rule executions to MQTT** on. Without
the installer topics the max pump duty and the alternative sensor are never reported back, every command is sent three
times, and a repair issue says so.

The panel's **Settings → Advanced → HeishaMon → Check HeishaMon's settings** (also offered by that repair issue) reads
HeishaMon's settings page and shows what is off. Only after you press *Turn on* does it save HeishaMon's settings with
these two turned on: every other field is sent back as it was (passwords stay masked and are never logged). It then
reads them back to check.
