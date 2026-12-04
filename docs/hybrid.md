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
yet tested): [`docs/examples/esphome-opentherm-remeha.yaml`](examples/esphome-opentherm-remeha.yaml). The design
points, worth copying whatever controller you use:

- **One writer to `t_set`.** The controller's own room PID gives the default request. HeishaOpt's request is an
  override that the controller accepts only while `select.wpo_mode` is `on`, and that expires unless it is renewed
  (here after 2 minutes), so a stopped Home Assistant or an invalid plan hands control back to the PID by itself.
- **Matching limits.** Requests outside the controller's `ch_min_c`..`ch_max_c` are refused: set HeishaOpt's boiler
  water-temperature limits within that range.
- **Separate activity signals** for space heating and hot water as 0/1 sensors with statistics; use the space-heating
  one as *Boiler active* (see below).
- **Things to check on the device:** a sensor mirrors `select.wpo_mode`, so you can see which mode reached the
  controller; another shows the last central-heating setpoint actually written to the boiler (OpenTherm data id 1),
  to compare with HeishaOpt's planned water temperature and the measured flow (it does not prove the boiler accepted
  it); the PID's Kp, Ki, Kd and its live P, I and D terms are exposed.
- **Hot water and maximum CH temperature** are separate settings, written only after checking the boiler's writable
  flags and reported limits (OpenTherm readback); they do not touch the live CH setpoint.

The Home Assistant side renews the request **every minute** (the controller drops it after 2 minutes), and releases it
when HeishaOpt does not want the boiler or is not in mode `on`. Adapt the device name in the action names:

```yaml
alias: Boiler request to the ESPHome OpenTherm controller
mode: restart
triggers:
  - trigger: time_pattern
    minutes: "/1"
  - trigger: state
    entity_id: [sensor.wpo_boiler, sensor.wpo_boiler_water_temperature, select.wpo_mode]
actions:
  - choose:
      - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_boiler', 'on') }}"
        sequence:
          - action: esphome.opentherm_controller_request_hybrid_space_heat
            data:
              temperature_c: "{{ states('sensor.wpo_boiler_water_temperature') | float(0) }}"
      - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_boiler', 'off') }}"
        sequence:
          - action: esphome.opentherm_controller_request_hybrid_space_heat   # 0: no space heating by the boiler
            data: {temperature_c: 0}
    default:                                                                  # not mode on, or no plan:
      - action: esphome.opentherm_controller_release_hybrid_space_heat      # back to the controller's PID
```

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
