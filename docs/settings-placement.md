# Where each setting lives

Four places, by what a setting is for:

| Place | What | Where you change it |
|---|---|---|
| **Setup** | what describes your installation: HeishaMon and its address, the Model, the room sensor, the tariff and prices, the sources, the heat meter, the second heat source, other heat sources | Settings → Devices & services → HeishaOpt → ⋮ → **Reconfigure**; the panel shows them read-only |
| **Daily use** | mode, comfort, power limits, steering, the second source's availability and fuel price | the panel's **Settings** tab; also entities (`*.wpo_*`) for automations |
| **Advanced** | settings most installs never change | the panel's **Settings** → *Advanced* |
| **Learned values** | the House and Water loop models, fitted every day | the panel's **Settings** → *Learned values*: a manual override, replaced by the next applied fit (turn off *Apply fit automatically* to keep it) |

**Configure** (the integration's options) only has *Hide the HeishaOpt panel in the sidebar*, so a hidden panel can be
brought back. Each setting's place is its `place` in `custom_components/wp_optimizer/settings.yaml`.

## The panel's Settings tab

Every setting is on the **Settings** tab only (the setup's values read-only); the other tabs show graphs and status.
The tab is a column of fold-outs, each setting's explanation behind its (i):

| Fold-out (order) | Settings |
|---|---|
| Mode (open) | `mode` (also in the top bar); the action *Plan again now* |
| Comfort (open) | `target_temp`, `soft_band`, `hard_band`, `night_reduction`, `day_start`, `night_start`, `night_transition_min` |
| Costs and tariff | read-only (setup): `tariff` and its `tariff_*` values, `price_incl`, `markup`, `energy_tax`, `vat`, `price_forecast`, `price_zone` |
| Power limits | `power_limit`, `power_limit_plan`, the Power limit schedules (edited here) |
| Steering (mode on) | `control_target`, `control_curve`, `control_hp_off`, `control_pump`, `control_heater` (`plan_hot_water`: under Advanced → *Hot-water tank*) |
| Second heat source | `hybrid_available`, `hybrid_gas_price`; read-only (setup): `hybrid` and the other `hybrid_*` values |
| Sources and sensors | read-only (setup): the sources, the HeishaMon device and address, `hp_model`, the Other heat sources |
| Learned values | the actions *Busy with* (status), *Learn now*, *Use the learned values*; the `p_*` values (a manual override) |
| Advanced | `flow_max`, `fallback_target`, `min_on`, `min_off`, `pump_min_flow`, `pump_max_flow`, `pump_dt_k`, the action *Calibrate the pump* (after a confirmation: it turns the compressor off for about 15 minutes), the action *Switch the pump to maximum duty mode* (only when HeishaMon's pump flow rate mode is ΔT; after a confirmation), `heater_kw`, `use_alt`, `control_alt`, `alt_offset_k`, `alt_slope` (with the defrost guard), `fit_days`, `fit_auto_apply`, `correct_water_temps`; *Hot-water tank* (only with a tank): `plan_hot_water`, `tank_floor`, `tank_target_normal`, `tank_target_max`, `tank_min_run`, `dhw_from`, `dhw_until`, `control_dhw_only`; *HeishaMon*: check and turn on HeishaMon's setup, install HeishaOpt's rules (each after a confirmation); the panel's own *Hide the panel* |

The hot-water settings (ADR-0012) are the three *Hot-water tank* rows under Advanced, shown only with a tank.

## Every setting

### Setup (Reconfigure; read-only on the panel)

| Key | Name | Default |
|---|---|---|
| `energy_tax` | Energy tax | 0.0916 €/kWh |
| `hp_model` | Heat pump model | auto |
| `hybrid_boiler_eff` | Hybrid: efficiency of a fuel source (boiler, pellet stove) | 90 % |
| `hybrid_boiler_flow_max` | Hybrid: highest water temperature (a source in the water circuit) | 60 °C |
| `hybrid_boiler_max_kw` | Hybrid: second heat source maximum output | 20.0 kW |
| `hybrid_boiler_min_kw` | Hybrid: second heat source minimum output | 4.0 kW |
| `hybrid_cop_7` | Hybrid: COP of an electric source at +7 °C (element 1, airco e.g. 4) | 1.0 |
| `hybrid_cop_m7` | Hybrid: COP of an electric source at −7 °C (element 1, airco e.g. 2.5) | 1.0 |
| `hybrid_gas_kwh_m3` | Hybrid: kWh per unit of fuel (gas 9.77 per m³, pellets about 4.8 per kg) | 9.77 kWh |
| `hybrid_min_off` | Hybrid: second heat source minimum off time (0: as the heat pump) | 0 min |
| `hybrid_min_on` | Hybrid: second heat source minimum on time (0: as the heat pump) | 0 min |
| `hybrid_modulating` | Hybrid: the second heat source takes a level or water temperature (off: on/off only, at its maximum) | true |
| `hybrid_parallel` | Hybrid: heat pump and a water-circuit source may run at the same time (a room source always may) | false |
| `hybrid_source` | Hybrid: the second heat source | gas_boiler |
| `hybrid` | Hybrid: a second heat source (gas boiler, electric element, pellet stove, airco) | false |
| `markup` | Supplier markup | 0.02 €/kWh |
| `price_forecast` | Plan past the last known price with a price forecast (EpexPredictor) | false |
| `price_zone` | Price zone of the price forecast (auto: from Home Assistant's country) | auto |
| `price_incl` | Price already includes tax and VAT | false |
| `vat` | VAT | 21 % |

### Daily use (entities, also for automations)

| Key | Name | Default |
|---|---|---|
| `control_curve` | Set the heat pump's heating curve from the House model after each fit (mode on) | true |
| `control_heater` | Steer the backup heater (mode on): free only when the heat pump cannot keep up, within the power limit | false |
| `plan_hot_water` | Plan hot water (mode on): start the planned Tank runs with the Tank target and Force DHW | false |
| `control_hp_off` | Stop the heat pump and its pump in planned off steps (mode on; not with a hot-water tank) | true |
| `control_pump` | Steer the pump duty (mode on; needs a pump calibration) | true |
| `control_target` | Steer the water target (mode on) | true |
| `day_start` | Day start | 06:00 |
| `hard_band` | Hard limits around the target (±) | 0.5 K |
| `hybrid_available` | Hybrid: second heat source available now (off: the plan leaves it off; for an automation, e.g. home or away) | true |
| `hybrid_gas_price` | Hybrid: fuel price (gas per m³, pellets per kg) | 1.40 € |
| `mode` | Mode (shadow: advice and what it would send; on: steers the heat pump) | shadow |
| `night_reduction` | Night reduction (lower side) | 0.5 K |
| `night_start` | Night start | 22:00 |
| `night_transition_min` | Day/night transition (warm by the day start, cooling from the night start) | 0 min |
| `power_limit_plan` | Power limit for the plan (0: none) | 0 W |
| `power_limit` | Power limit now (0: none) | 0 W |
| `soft_band` | Free band around the target (±) | 0.3 K |
| `target_temp` | Comfort target | 21.5 °C |

### Advanced (the panel's Settings → Advanced)

| Key | Name | Default |
|---|---|---|
| `alt_offset_k` | Alternative sensor: reading offset at 0 °C (reading = T + offset + slope × T) | -6.0 K |
| `alt_slope` | Alternative sensor: slope of the offset per K outdoor | -0.16 K/K |
| `control_alt` | Steer the alternative outdoor sensor (mode on; expert, see README) | false |
| `correct_water_temps` | Correct the water temperatures for the sensors' offset (the models; the steering keeps the heat pump's readings) | true |
| `fallback_target` | Fallback water target (mode on, no valid plan) | 35 °C |
| `fit_auto_apply` | Apply fit automatically | true |
| `fit_days` | Fit window: the last ... heating days (house and water loop) | 40 d |
| `flow_max` | Max flow temperature | 45 °C |
| `heater_kw` | Backup heater power (0: from HeishaMon TOP147 or the model code, e.g. WH-MDC05J3E5: 3 kW) | 0 kW |
| `min_off` | Min off time | 15 min |
| `tank_floor` | Tank floor (the plan never lets the tank fall below it) | 40 °C (30–55, at least 40 less the reheat delta) |
| `tank_target_normal` | Normal tank target (a Tank run heats the tank to it) | 48 °C (40–60, at most what the heat pump reaches by itself) |
| `tank_target_max` | Maximum tank target (a planned Tank run may heat the tank this far, to store heat for expensive hours) | 53 °C (40–60, at most what the heat pump reaches by itself) |
| `tank_min_run` | Minimum run time of a Tank run | 30 min (15–120, steps of 15) |
| `dhw_from` | Hot water from (planned Tank runs only in these hours; the same time as until: any hour) | 00:00 |
| `dhw_until` | Hot water until | 00:00 |
| `control_dhw_only` | Stop the water pump between runs with a hot-water tank: DHW only in planned stops (mode on; needs HeishaOpt's rules on HeishaMon) | false |
| `min_on` | Min on time | 15 min |
| `pump_dt_k` | Pump: ΔT to aim for without a usable power curve (steer pump duty) | 3.2 K |
| `pump_min_flow` | Pump: minimum flow while running (steer pump duty) | 10 L/min |
| `pump_max_flow` | Pump: maximum flow while heating (0: no limit; steer pump duty) | 0 (no limit) |
| `use_alt` | Use the alternative outdoor sensor to boost capacity (expert: risk of late defrosts without the defrost guard, see README) | false |

### Learned values (Settings → Learned values)

| Key | Name | Default |
|---|---|---|
| `p_air_offset` | Air at the outdoor unit: offset to the station | K |
| `p_air_sun` | Air at the outdoor unit: change per 100 W/m² sun | K |
| `p_air_wind` | Air at the outdoor unit: change per 10 km/h wind | K |
| `p_emitter_n` | Water loop model: emitter exponent (in use: the Water loop model's fit when certain, else 1.2 or the set emitter type's) |  |
| `p_emitter_u` | Water loop model: emitter coefficient | kW/K^n |
| `p_heat_loss_wind` | Model extra heat loss per km/h wind | kW/K/(km/h) |
| `p_heat_loss` | Model heat loss | kW/K |
| `p_internal_heat_gain_c1` | Model internal heat gains, daily profile (24 h cos) | kW |
| `p_internal_heat_gain_c2` | Model internal heat gains, daily profile (12 h cos) | kW |
| `p_internal_heat_gain_s1` | Model internal heat gains, daily profile (24 h sin) | kW |
| `p_internal_heat_gain_s2` | Model internal heat gains, daily profile (12 h sin) | kW |
| `p_internal_heat_gain` | Model internal gain | kW |
| `p_mass_coupling` | Model building-mass coupling | kW/K |
| `p_off_drop` | Water loop model: drop after the heat stops | K |
| `p_sun_heat_gain_slow` | Model delayed sun gain (3 h smoothed) | kW/(W/m²) |
| `p_sun_heat_gain` | Model sun gain | kW/(W/m²) |
| `p_thermal_mass` | Model thermal mass (room air and furnishings) | kWh/K |
| `p_water_mass` | Water loop model: water heat capacity | kWh/K |
| `p_water_resistance` | Water loop model: resistance between the water and its store | K/kW |

How the places were decided, and the settings that became internal constants or were dropped:
[the approved record](settings-placement-record.md).
