# Hybrid: a second heat source (test version)

> **Test version.** Not yet tested on a real hybrid installation: the developer has none. Try it in `shadow` mode first, wire the outputs yourself, and please
> report what you see in [issue #1](https://github.com/Heronimonimo/HeishaOpt/issues/1).

With a second heat source set up (the setup's box *I have a second heat source*, or Reconfigure), the plan chooses per quarter hour, over the whole 48-hour horizon,
between the heat pump, the second source, both, or neither (letting the building's stored heat carry the room). It
weighs each step's electricity price and the heat pump's COP against the second source's cost per kWh of heat. It
does not simply take the cheapest source at each moment: heating earlier, or letting the room drift, is part of the
same optimisation. Only sources Home Assistant can switch (and, if they modulate, set) are supported.

<figure class="hd">
--8<-- "images/diagrams/hybrid.svg"
</figure>

| *Hybrid: the second heat source* | Heats | Cost per kWh of heat | Alongside the heat pump |
|---|---|---|---|
| `gas_boiler` | the heating water | fuel price ÷ (kWh per unit × efficiency) | only with *... may run at the same time* |
| `electric_element` | the heating water | the step's electricity price ÷ COP (1) | always: it supplements the heat pump |
| `pellet_stove` | the room directly | fuel price ÷ (kWh per unit × efficiency) | always |
| `airco` (air-to-air heat pump) | the room directly | the step's electricity price ÷ its COP | always |

A **room source** puts its heat straight into the room: no water temperature, and the radiators' limit does not
apply. A **water-circuit source** heats the heating water like the heat pump: the radiators must carry its heat, so
when the radiators are the limit (the water temperature at its maximum), it cannot add heat there. An **electric
element** costs at least as much per kWh as the heat pump (COP 1 against its COP), so the plan uses it only when the
heat pump cannot keep up (at its maximum output), or when the electricity price is below zero. The heat pump's own
backup heater needs no second heat source: switch on *Steer the backup heater*, see
[Using it](using-it.md#backup-heater).

## Settings

Set in the setup (Reconfigure → *Second heat source*); only *available now* and the *fuel price* are changed on the
panel (Settings → *Second heat source*) and as entities for automations.

| Setting | Meaning | Default |
|---|---|---|
| *Hybrid: a second heat source* | the hybrid part on or off; off is the heat pump alone, as before | off |
| *Hybrid: the second heat source* | `gas_boiler`, `electric_element`, `pellet_stove` or `airco` | `gas_boiler` |
| *Hybrid: second heat source available now* | off: the plan leaves the source off (for an automation: e.g. a stove only when someone is home). It holds for now; the plan is made every 15 minutes, so a change applies at once and the plan assumes it stays so | on |
| *Hybrid: heat pump and a water-circuit source may run at the same time* | for a boiler: off is one at a time (an element and a room source always may) | off |
| *Hybrid: the second heat source takes a level or water temperature* | off: on/off only, at its maximum output | on |
| *Hybrid: fuel price* | € per m³ of gas or per kg of pellets, all-in | 1.40 |
| *Hybrid: kWh per unit of fuel* (expert) | gas 9.77 per m³ (Dutch upper value), pellets about 4.8 per kg | 9.77 |
| *Hybrid: efficiency of a fuel source* | % of the fuel's energy that ends up as heat | 90 |
| *Hybrid: COP of an electric source at +7 °C* / *at −7 °C* | linear in between and beyond, never below 1. Element: 1 and 1; an airco e.g. 4 and 2.5 (from its datasheet) | 1 / 1 |
| *Hybrid: second heat source minimum / maximum output* | kW (a modulating source is planned at 4 levels from minimum to maximum) | 4 / 20 |
| *Hybrid: second heat source minimum on / off time* | its own, e.g. 60 min for a pellet stove; 0: the heat pump's | 0 / 0 |
| *Hybrid: highest water temperature* | °C, a water-circuit source | 60 |

For example, gas at €2.00/m³ and 95 % is €0.215 per kWh of heat; pellets at €0.40/kg, 4.8 kWh/kg and 88 % €0.095.

**Rules the plan follows:**

- The second source keeps its own minimum on and off times (else the heat pump's *Min on time*, *Min off time*).
- Alongside the second source the heat pump gets its own best output.
- The water temperature asked of a water-circuit source is what the radiators need for the planned heat (the
  emitter model, as for the heat pump), at most *Highest water temperature*; running together, for the heat of both.

## Outputs: wire them to your own controller

| Entity | State |
|---|---|
| `sensor.wpo_second_heat_source` (*Second heat source*) | `on` / `off` for the current plan step. `unknown` without a valid plan or with hybrid off. Attributes: `kind`, `in` (water / room), `available`, `heat_kw`, `level` (share of the maximum output), `water_temperature` (a water-circuit source), `source` (heat pump / boiler / both / off; "boiler" means the second source), `next_change`, `mode`, its cost per kWh of heat (`eur_kwh_heat`, or for an electric source `cop_now` and `eur_kwh_heat_now`), `how` |
| `sensor.wpo_second_heat_source_water_temperature` | °C to ask while on (a water-circuit source; empty when off) |
| `sensor.wpo_second_heat_source_heat` | kW planned for the second source now (0 when off) |

`sensor.wpo_plan_cost` also shows the second source's use and cost per day (`gas_m3`: m³ or kg of fuel, `gas_cost`:
its cost, fuel or electricity; `electricity_cost`: the heat pump's). The entity ids keep their *boiler* / *gas* names
from 0.26, so existing automations keep working. Plan steps also carry `source_el_kwh` (an electric source).

**In the HeishaOpt panel** these appear only with *Hybrid* switched on, named after the kind you chose (*Hybrid
boiler*, *Electric element*, *Pellet stove* or *Airco*): a chart *Heat pump and Hybrid boiler, plan* (tab *Heat pump*),
a chip at the top while it runs, its recommendation now (labelled as such in `shadow` mode) with its water
temperature, the planned cost per day split into electricity and fuel (with m³ or kg), and its settings (Settings →
*Second heat source*). The plan steps in `sensor.wpo_plan_heat` carry `q_boiler`, `boiler_flow`, `gas_m3`,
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
    entity_id: [sensor.wpo_second_heat_source, sensor.wpo_second_heat_source_water_temperature, select.wpo_mode]
actions:
  - choose:
      - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_second_heat_source', 'on') }}"
        sequence:
          - action: opentherm_gw.set_control_setpoint
            data:
              gateway_id: otgw
              temperature: "{{ states('sensor.wpo_second_heat_source_water_temperature') | float(40) }}"
      - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_second_heat_source', 'off') }}"
        sequence:
          - action: opentherm_gw.set_control_setpoint      # a low setpoint: the boiler does not fire
            data: {gateway_id: otgw, temperature: 10}
    default:                                               # no plan, hybrid off or not mode on:
      - action: opentherm_gw.set_control_setpoint          # 0 hands the boiler back to its own thermostat
        data: {gateway_id: otgw, temperature: 0}
```

??? example "An ESPHome OpenTherm controller (contributed in issue #1)"
    **Example for an ESPHome OpenTherm controller** (contributed by vajpeters in
    [issue #1](https://github.com/Heronimonimo/HeishaOpt/issues/1); verified in `shadow` mode, the active handover is not
    yet tested): [`docs/examples/esphome-opentherm-remeha.yaml`](https://github.com/Heronimonimo/HeishaOpt/blob/dev/docs/examples/esphome-opentherm-remeha.yaml). The design
    points, worth copying whatever controller you use:

    - **One writer to `t_set`.** The controller's own room PID gives the default request. HeishaOpt's request is an
      override that the controller accepts only while `select.wpo_mode` is `on`, and that expires unless it is renewed
      (here after 2 minutes), so a stopped Home Assistant or an invalid plan hands control back to the PID by itself.
    - **Matching limits.** Requests outside the controller's `ch_min_c`..`ch_max_c` are refused: set HeishaOpt's boiler
      water-temperature limits within that range.
    - **Separate activity signals** for space heating and hot water as 0/1 sensors with statistics; use the space-heating
      one as *Second heat source active* (see below).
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
        entity_id: [sensor.wpo_second_heat_source, sensor.wpo_second_heat_source_water_temperature, select.wpo_mode]
    actions:
      - choose:
          - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_second_heat_source', 'on') }}"
            sequence:
              - action: esphome.opentherm_controller_request_hybrid_space_heat
                data:
                  temperature_c: "{{ states('sensor.wpo_second_heat_source_water_temperature') | float(0) }}"
          - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_second_heat_source', 'off') }}"
            sequence:
              - action: esphome.opentherm_controller_request_hybrid_space_heat   # 0: no space heating by the boiler
                data: {temperature_c: 0}
        default:                                                                  # not mode on, or no plan:
          - action: esphome.opentherm_controller_release_hybrid_space_heat      # back to the controller's PID
    ```

??? example "An airco or a pellet stove"
    **An airco or a pellet stove** (a `climate` entity; adapt the entity and how your device takes a level):

    ```yaml
    alias: Airco from HeishaOpt
    mode: restart
    triggers:
      - trigger: state
        entity_id: [sensor.wpo_second_heat_source, sensor.wpo_second_heat_source_heat, select.wpo_mode]
    actions:
      - choose:
          - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_second_heat_source', 'on') }}"
            sequence:
              - action: climate.set_hvac_mode
                target: {entity_id: climate.living_room_airco}
                data: {hvac_mode: heat}
              - action: climate.set_fan_mode                    # a level from the planned share of its maximum
                target: {entity_id: climate.living_room_airco}
                data:
                  fan_mode: "{{ 'high' if state_attr('sensor.wpo_second_heat_source', 'level') | float(0) > 0.66 else
                                'medium' if state_attr('sensor.wpo_second_heat_source', 'level') | float(0) > 0.33 else 'low' }}"
          - conditions: "{{ is_state('select.wpo_mode', 'on') and is_state('sensor.wpo_second_heat_source', 'off') }}"
            sequence:
              - action: climate.set_hvac_mode
                target: {entity_id: climate.living_room_airco}
                data: {hvac_mode: "off"}
    ```

??? example "The source available only when someone is home"
    And for *second source available now*, e.g. a stove only when someone is home:

    ```yaml
    alias: Stove available when home
    triggers:
      - trigger: state
        entity_id: zone.home
    actions:
      - action: "switch.turn_{{ 'on' if states('zone.home') | int(0) > 0 else 'off' }}"
        target: {entity_id: switch.wpo_hybrid_available}
    ```

**An on/off boiler** (a relay or a thermostat input): switch *Hybrid: the second heat source takes a level or water temperature* off,
set the maximum output to what the boiler gives, and use only `sensor.wpo_second_heat_source` on/off.

## Tell it when the boiler really runs: the source *Second heat source active*

In `shadow` mode, or whenever the boiler also runs on its own thermostat, the boiler heats the house without the
integration knowing. The house model then sees the room stay warm with little measured heat, and the fit can fail
with *no physical solution* ([issue #2](https://github.com/Heronimonimo/HeishaOpt/issues/2)). Set the optional
source **Second heat source active** (*Settings → Devices & services → HeishaOpt → Reconfigure*, *More settings*) to a sensor that shows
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
  to *Second heat source active*, are left out of every fit (house, the heating water, the drop after a stop),
  so the models stay those of the heat pump and the house.
- **Hot water by the boiler is out of scope.**

??? info "Monitoring the boiler's output (estimated)"
    HeishaOpt does not measure the boiler's heat, and it does not need to. To see what the boiler delivers next to the
    plan, the ESPHome example (suggested by vajpeters in [issue #1](https://github.com/Heronimonimo/HeishaOpt/issues/1))
    has two template sensors, **Boiler space heating power (estimated)** and **Boiler hot water power (estimated)**, in kW:

    - **From the modulation level during a confirmed burn** (`flame_on`): P = P<sub>min</sub> + (P<sub>max</sub> −
      P<sub>min</sub>) × modulation / 100. A reported 0 % with the flame on is minimum fire, not zero.
    - **Per circuit, with its own limits:** `ch_kw_min` / `ch_kw_max` and `dhw_kw_min` / `dhw_kw_max` (substitutions, kW
      of heat). Take them from the boiler's ratings and any power limit set in its installer menu. Boilers that support
      OpenTherm data id 15 report their maximum capacity and minimum modulation (ESPHome `max_capacity`,
      `min_mod_level`): a useful check.
    - **Attributed with `ch_active` and `dhw_active`.** On a combi boiler with hot-water priority a burn during a
      hot-water run counts as hot water. A circuit that is confirmed inactive (or the flame off) reads 0; the value is
      *unknown* when the needed telemetry is missing or more than a minute old.
    - **kWh:** add a *Riemann sum integral* helper (method *left*) in Home Assistant on each sensor.

    These are **estimates**: label them so when you show them next to the plan or next to a heat meter. A water-side
    measurement needs the circuit's own flow and its temperature difference, P ≈ 0.0697 × flow (l/min) × ΔT (K) for
    water. OpenTherm gives the boiler's supply and return (`t_boiler`, data id 25; `t_ret`, id 28) but no central-heating
    flow; `dhw_flow_rate` (id 19) is tap-water flow on boilers that expose it, to pair with the hot-water outlet and the
    cold inlet temperature. HeishaOpt does not use these sensors (yet): *Second heat source active* still leaves the boiler's hours
    out of the fits.

## How to test

1. **Set it up.** Reconfigure → tick *I have a second heat source*: the kind, its fuel price, efficiency, minimum and
   maximum output and highest water temperature, and whether both may run together.
2. **Keep *Mode* on `shadow`.**
3. **Look at the plan for a day or two:**
   - the heat chart and `sensor.wpo_plan_heat` (`source`, `q_boiler`, `boiler_flow` per step);
   - `sensor.wpo_plan_cost` (gas m³ and cost per day);
   - `sensor.wpo_second_heat_source`.

   Does it choose the boiler when you'd expect it to? Are the water temperatures sensible for your radiators?

4. **Wire the outputs** with an automation like the one above, first with a notification instead of the boiler
   action. Then, when it looks right, **switch *Mode* to `on`**.
5. **Report in [issue #1](https://github.com/Heronimonimo/HeishaOpt/issues/1):**
   - your setup: how the heat pump and boiler are connected hydraulically, and the boiler interface;
   - your settings;
   - a screenshot of the heat chart;
   - what looked wrong or right.
