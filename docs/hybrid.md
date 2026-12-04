# Hybrid: a gas boiler as a second heat source (test version)

> **Test version.** This is new in 0.26 and has not been tested on a real hybrid installation yet: the developer
> has no boiler. Try it in `shadow` mode first, wire the outputs yourself, and please report what you see in
> [issue #1](https://github.com/Heronimonimo/HeishaOpt/issues/1).

With *Hybrid: a gas boiler as a second heat source* switched on, the plan chooses per quarter hour, over the whole
48-hour horizon, between:

- the heat pump;
- the boiler;
- both (only with *Hybrid: heat pump and boiler may run at the same time*);
- neither, letting the building's stored heat carry the room.

It weighs the electricity price per step and the heat pump's COP against the gas price and the boiler's
efficiency. It does not simply take the cheapest source at each moment: heating earlier, or letting the room
drift, is part of the same optimisation.

## Settings

| Setting | Meaning | Default |
|---|---|---|
| *Hybrid: a gas boiler as a second heat source* | the hybrid part on or off; off is the heat pump alone, as before | off |
| *Hybrid: heat pump and boiler may run at the same time* | off: one at a time | off |
| *Hybrid: the boiler takes a water temperature* | off: an on/off boiler, which gives its maximum output when on | on |
| *Hybrid: gas price* | €/m³, all-in | 1.40 |
| *Hybrid: boiler efficiency* | % of the gas's calorific value that ends up as heat | 90 |
| *Hybrid: boiler minimum output* | kW (a modulating boiler is planned at 4 levels from minimum to maximum) | 4 |
| *Hybrid: boiler maximum output* | kW | 20 |
| *Hybrid: highest boiler water temperature* | °C | 60 |
| *Hybrid: gas calorific value* (expert) | kWh/m³ (Dutch gas: 9.77 upper value) | 9.77 |

From these, the cost of boiler heat is: gas price / (calorific value × efficiency), in € per kWh of heat. For
example, €2.00/m³ at 95 % is €0.215/kWh.

**Rules the plan follows:**
- The boiler has the same minimum on and off times as the heat pump (*Min on time*, *Min off time*).
- In parallel mode, the boiler adds to the heat pump only when the heat pump is at its highest planned output.
- The water temperature asked of the boiler is what the radiators need for the planned heat: the emitter model,
  the same one the heat pump's water target uses. It is limited by *Highest boiler water temperature*. In parallel
  mode it is the water temperature for the heat of both together.

## Outputs: wire them to your own boiler controller

| Entity | State |
|---|---|
| `sensor.wpo_boiler` | `on` / `off` for the current plan step. `unknown` without a valid plan or with hybrid off. Attributes: `water_temperature`, `heat_kw`, `source` (heat pump / boiler / both / off), `next_change`, `mode`, the gas price per kWh of heat |
| `sensor.wpo_boiler_water_temperature` | °C to ask while on (empty when off) |
| `sensor.wpo_boiler_heat` | kW planned for the boiler now (0 when off) |

`sensor.wpo_plan_cost` also shows the plan's gas use and gas cost per day (`gas_m3`, `gas_cost`,
`electricity_cost`).

**On the example dashboard** these appear only with *Hybrid* switched on: a chart *Heat by source* (heat pump and
boiler, planned), the boiler's recommendation now (labelled as such in `shadow` mode) with its water temperature,
the planned cost per day split into electricity and gas (with m³), and the boiler settings. Without hybrid only the
*Hybrid* switch itself is shown. The plan steps in `sensor.wpo_plan_heat` carry `q_boiler`, `boiler_flow`, `gas_m3`,
`gas_cost` and `source`.

The heat pump itself is steered as before. In a boiler-only step its planned heat is 0, so it gets the "off"
water target, and with *Stop the heat pump and its pump in planned off steps* it is switched off.

**Example for the OpenTherm Gateway integration.** Adapt the gateway id, and check the action names of your
interface. An ESPHome OpenTherm controller or a relay works the same way with its own entities.

```yaml
alias: Boiler from HeishaOpt
mode: restart
triggers:
  - trigger: state
    entity_id: [sensor.wpo_boiler, sensor.wpo_boiler_water_temperature, select.wpo_mode]
actions:
  - choose:
      - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_boiler', 'on') }}"
        sequence:
          - action: opentherm_gw.set_control_setpoint
            data:
              gateway_id: otgw
              temperature: "{{ states('sensor.wpo_boiler_water_temperature') | float(40) }}"
      - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_boiler', 'off') }}"
        sequence:
          - action: opentherm_gw.set_control_setpoint      # a low setpoint: the boiler does not fire
            data: {gateway_id: otgw, temperature: 10}
    default:                                               # no plan, hybrid off or not mode on:
      - action: opentherm_gw.set_control_setpoint          # 0 hands the boiler back to its own thermostat
        data: {gateway_id: otgw, temperature: 0}
```

**Example for an ESPHome OpenTherm controller** (contributed by vajpeters in
[issue #1](https://github.com/Heronimonimo/HeishaOpt/issues/1); verified in `shadow` mode, the active handover is not
yet tested). The design points, worth copying whatever controller you use:

- **One writer to `t_set`.** The controller's own room PID gives the default request. HeishaOpt's request is an
  override that the controller accepts only while `select.wpo_mode` is `on`, and that expires unless it is renewed
  (here after 2 minutes), so a stopped Home Assistant or an invalid plan hands control back to the PID by itself.
- **Matching limits.** Requests outside the controller's `ch_min_c`..`ch_max_c` are refused: set HeishaOpt's boiler
  water-temperature limits within that range.
- **Separate activity signals** for space heating and hot water as 0/1 sensors with statistics; use the space-heating
  one as *Boiler active* (see below).

The Home Assistant automation that calls `request_hybrid_space_heat` (with `sensor.wpo_boiler_water_temperature`
while `sensor.wpo_boiler` is `on`, 0 while `off`) every minute, and `release_hybrid_space_heat` otherwise, is separate.
`ch_min_c` and `ch_max_c` are decimal strings in `secrets.yaml`, because they are also substituted into C++ lambdas.

<details>
<summary>ESPHome YAML</summary>

```yaml
substitutions:
  hostname: "opentherm-controller"
  room_temperature_entity: !secret room_temperature_entity
  ch_min_c: !secret ch_min_c
  ch_max_c: !secret ch_max_c
  room_max_age_ms: "7200000"
  wpo_override_ms: "120000"

esphome:
  name: $hostname

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password

api:
  encryption:
    key: !secret api_encryption_key
  reboot_timeout: 0s
  actions:
    - action: request_hybrid_space_heat
      variables:
        temperature_c: float
      then:
        - lambda: |-
            if (id(wpo_mode).state != "on" ||
                !std::isfinite(temperature_c) ||
                (temperature_c != 0.0f &&
                 (temperature_c < ${ch_min_c}f || temperature_c > ${ch_max_c}f))) {
              id(wpo_override_requested) = false;
              return;
            }
            id(wpo_request_c) = temperature_c;
            id(wpo_request_at) = millis();
            id(wpo_override_requested) = true;
        - script.execute: update_ch_request
    - action: release_hybrid_space_heat
      then:
        - lambda: id(wpo_override_requested) = false;
        - script.execute: update_ch_request

ota:
  - platform: esphome
    password: !secret ota_password

logger:

esp8266:
  board: d1_mini

opentherm:
  in_pin: !secret opentherm_in_pin
  out_pin: !secret opentherm_out_pin
  dhw_enable: true

globals:
  - id: last_room_at
    type: uint32_t
    restore_value: false
    initial_value: '0'
  - id: room_sample_valid
    type: bool
    restore_value: false
    initial_value: 'false'
  - id: pid_demand
    type: float
    restore_value: false
    initial_value: '0.0'
  - id: wpo_override_requested
    type: bool
    restore_value: false
    initial_value: 'false'
  - id: wpo_request_at
    type: uint32_t
    restore_value: false
    initial_value: '0'
  - id: wpo_request_c
    type: float
    restore_value: false
    initial_value: '0.0'

text_sensor:
  - platform: homeassistant
    id: wpo_mode
    entity_id: select.wpo_mode
    internal: true
    on_value:
      then:
        - lambda: |-
            if (x != "on") id(wpo_override_requested) = false;
        - script.execute: update_ch_request

output:
  - platform: opentherm
    t_set:
      id: boiler_t_set
      min_value: 0
      max_value: ${ch_max_c}
      zero_means_zero: true
  - platform: template
    type: float
    id: pid_demand_output
    write_action:
      - lambda: id(pid_demand) = state;

interval:
  - interval: 1s
    then:
      - if:
          condition:
            not:
              api.connected:
                state_subscription_only: true
          then:
            - lambda: id(wpo_override_requested) = false;
      - script.execute: update_ch_request

script:
  - id: update_ch_request
    then:
      - lambda: |-
          const uint32_t now = millis();
          if (id(room_sample_valid) && now - id(last_room_at) >= ${room_max_age_ms}UL) {
            id(room_sample_valid) = false;
          }

          if (id(wpo_mode).state != "on" || !id(room_sample_valid) ||
              now - id(wpo_request_at) >= ${wpo_override_ms}UL) {
            id(wpo_override_requested) = false;
          }

          // Convert the PID's fraction using the configured CH temperature range.
          float requested_c = 0.0f;
          if (id(wpo_override_requested)) {
            requested_c = id(wpo_request_c);
          } else if (id(room_sample_valid) && std::isfinite(id(pid_demand)) && id(pid_demand) > 0.0f) {
            requested_c = ${ch_min_c}f + (${ch_max_c}f - ${ch_min_c}f) *
                std::min(id(pid_demand), 1.0f);
          }

          id(boiler_t_set).set_level(requested_c / ${ch_max_c}f);

sensor:
  - platform: opentherm
    rel_mod_level:
      name: "Boiler Relative modulation level"
    t_boiler:
      name: "Boiler water temperature"
    t_ret:
      name: "Boiler Return water temperature"

  - platform: homeassistant
    id: ch_room_temperature
    entity_id: ${room_temperature_entity}
    on_raw_value:
      then:
        - lambda: |-
            id(room_sample_valid) = std::isfinite(x);
            if (id(room_sample_valid)) id(last_room_at) = millis();
    filters:
      # Push room temperature every second to update PID parameters
      - heartbeat: 1s

  - platform: template
    name: "Boiler space heating active (history)"
    state_class: measurement
    accuracy_decimals: 0
    update_interval: 5s
    lambda: |-
      if (!id(boiler_ch_active).has_state()) return NAN;
      return id(boiler_ch_active).state ? 1.0f : 0.0f;

  - platform: template
    name: "Boiler hot water active (history)"
    state_class: measurement
    accuracy_decimals: 0
    update_interval: 5s
    lambda: |-
      if (!id(boiler_dhw_active).has_state()) return NAN;
      return id(boiler_dhw_active).state ? 1.0f : 0.0f;

binary_sensor:
  - platform: opentherm
    ch_active:
      id: boiler_ch_active
      name: "Boiler Central Heating active"
    dhw_active:
      id: boiler_dhw_active
      name: "Boiler Domestic Hot Water active"
    flame_on:
      name: "Boiler Flame on"
    fault_indication:
      name: "Boiler Fault indication"
      entity_category: diagnostic
    diagnostic_indication:
      name: "Boiler Diagnostic event"
      entity_category: diagnostic

switch:
  - platform: opentherm
    ch_enable:
      name: "Boiler Central Heating enabled"
      restore_mode: RESTORE_DEFAULT_ON

climate:
  - platform: pid
    name: "Central heating"
    heat_output: pid_demand_output
    default_target_temperature: !secret room_target_c
    sensor: ch_room_temperature
    control_parameters:
      kp: !secret room_pid_kp
      ki: !secret room_pid_ki
```

</details>

**An on/off boiler** (a relay or a thermostat input): switch *Hybrid: the boiler takes a water temperature* off,
set the maximum output to what the boiler gives, and use only `sensor.wpo_boiler` on/off.

## Tell it when the boiler really runs: the source *Boiler active*

In `shadow` mode, or whenever the boiler also runs on its own thermostat, the boiler heats the house without the
integration knowing. The house model then sees the room stay warm with little measured heat, and the fit can fail
with *no physical solution* ([issue #2](https://github.com/Heronimonimo/HeishaOpt/issues/2)). Set the optional
source **Boiler active** (*Settings → Devices & services → Heat pump optimiser → Configure*) to a sensor that shows
when the boiler heats:

- with OpenTherm, preferably **central heating active** (`ch_active`): it is on only while the boiler heats the
  house. Flame on and relative modulation are also on while the boiler heats hot water, so those hours are left out
  of the fits as well (harmless, just fewer hours); hot water active (`dhw_active`) shows those runs. To check
  which is which: with the heating off, open a hot tap. Hot water active and flame go on, central heating active
  stays off;
- otherwise the boiler's flame, modulation level or power;
- or a 0/1 template sensor from a binary sensor. It needs a state class, so Home Assistant keeps statistics for it:

```yaml
template:
  - sensor:
      - name: Boiler active
        unique_id: boiler_active_01
        state: "{{ 1 if is_state('binary_sensor.otgw_flame', 'on') else 0 }}"
        state_class: measurement
```

Every hour (and every 5 minutes for the short-term fits) in which it was above 0 is left out of the fits, and the
live bias correction and room filter pause while the boiler heats without a plan for it. A new template sensor only
has history from the day you create it: the fits get better as it builds up.

## What the models do with the boiler

- **The boiler's heat is not measured.** HeishaMon only measures the heat pump. For the live bias correction and
  the room filter, the planned boiler heat is added. Hours in which the boiler was planned on, or active according
  to *Boiler active*, are left out of every fit (house, COP, heat per Hz, the heating water, the drop after a stop),
  so the models stay those of the heat pump and the house.
- **Hot water by the boiler is out of scope.**

## How to test

1. **Install the test version.** In HACS, open *Heat pump optimiser*, choose *Redownload*, switch on *Show beta
   versions* and select **v0.26.0-beta.1**. Restart Home Assistant.
2. **Keep *Mode* on `shadow`.** Switch on *Hybrid*, set your gas price, the boiler's efficiency, minimum and
   maximum output and its highest water temperature, and say whether both may run together.
3. **Look at the plan for a day or two:**
   - the heat chart and `sensor.wpo_plan_heat` (`source`, `q_boiler`, `boiler_flow` per step);
   - `sensor.wpo_plan_cost` (gas m³ and cost per day);
   - `sensor.wpo_boiler`.

   Does it choose the boiler when you'd expect it to? Are the water temperatures sensible for your radiators?
4. **Wire the outputs** with an automation like the one above, first with a notification instead of the boiler
   action. Then, when it looks right, **switch *Mode* to `on`**.
5. **Report in [issue #1](https://github.com/Heronimonimo/HeishaOpt/issues/1):**
   - your setup: how the heat pump and boiler are connected hydraulically, and the boiler interface;
   - your settings;
   - a screenshot of the heat chart;
   - what looked wrong or right.
