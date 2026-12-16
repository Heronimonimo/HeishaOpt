# Where each setting lives (settings placement)

Approved by the maintainer on 9 Dec 2026 and implemented in refactor step 8 (2026.12.0). Before, every setting was an
entity. Now:

1. **Setup flow** (Settings → Devices & services → Add integration, and later **Reconfigure**): the questions that
   describe the installation. The first screen asks only the HeishaMon device, the Model (supported or not),
   the room sensor and the tariff kind (dynamic: price sensor, tax switch, price forecast; fixed: one price; two-rate:
   two prices and the off-peak hours); price parts, sources and the second heat source follow when needed or under
   *More settings*.
2. **Options flow** (**Configure → Expert settings**): settings most installs never change, in groups.
3. **Entities**: the settings of daily use and for automations (mode, comfort, power limits, steering, the hybrid's
   availability and fuel price).
4. **Learned values**: fitted every night; a manual override in the panel's Settings tab or under **Configure →
   Learned values**.

Every setting of 1, 2 and 4 (and the sources, schedules and Other heat sources) can also be changed in the
panel's **Settings** tab, with the same checks; only HeishaMon's address (Reconfigure → *More settings* → *Sources*), the HeishaMon setup and the rules stay in the flows.

**In the panel** (since the panel-comfort change, December 2026) every setting, entities included, is edited on the
**Settings** tab only; the other tabs show graphs and status, no setting inputs. The tab is a column of fold-outs, each
setting's explanation behind its (i):

| Fold-out (order) | Settings |
|---|---|
| Mode (open) | `mode` (also in the top bar) |
| Comfort (open) | `target_temp`, `soft_band`, `hard_band`, `night_reduction`, `day_start`, `night_start`, `night_transition_min` |
| Costs and tariff | `tariff` and its `tariff_*` values, `price_incl`, `markup`, `energy_tax`, `vat`, `price_forecast` |
| Power limits | `power_limit`, `power_limit_plan`, the Power limit schedules |
| Steering (mode on) | `control_target`, `control_curve`, `control_hp_off`, `control_pump`, `control_heater` |
| Second heat source | `hybrid_available`, `hybrid_gas_price`, `hybrid` and the other `hybrid_*` setup values |
| Sources and sensors | the sources and the HeishaMon device, `hp_model`, the Other heat sources |
| Learned values | the `p_*` values |
| Advanced | `flow_min`, `flow_max`, `target_low`, `fallback_target`, `min_on`, `min_off`, `pump_min_flow`, `pump_dt_k`, `heater_kw`, `use_alt`, `control_alt`, `alt_offset_k`, `alt_slope` (with the defrost guard), `fit_days`, `fit_auto_apply`, `correct_water_temps`, the panel's own *Hide the panel* |

There are no hot-water settings. The Group column in the tables below is the approved grouping of the flows and entities.
5. **Dropped** in step 7 (fixed or removed).

The place of each setting is its `place` in `custom_components/wp_optimizer/settings.yaml` (`setup`, `options`; no
`place`: an entity; `p_*`: learned). At the first start after the update the values of the former entities move into
the config entry and the store, and the entities are removed; a repair issue lists automations or scripts that still
use one. New settings follow the same logic: describes the installation → setup; expert tuning → options; changed in
daily use or by automations → entity; fitted → learned.

The tables below are the approved list (step 7 numbering; "Expert now" = an expert entity before step 8). Since then
`p_qmax0`/`p_qmax1` were removed with the step-7 fits and `hp_model`'s place is the first setup screen.

Count (approved list): 1. Setup flow 19, 3. Entities 17, 2. Options flow 40 (of which 24 became internal constants or the `test_run` service in step 7; 16 remain), 4. Learned values 20 (18 since step 7), 5. Drop 11


## 1. Setup flow (also via Reconfigure) (19)

| Key | Name | Default | Expert now | Group |
|---|---|---|---|---|
| `hybrid_gas_kwh_m3` | Hybrid: kWh per unit of fuel (gas 9.77 per m³, pellets about 4.8 per kg) | 9.77 kWh | yes | Second heat source |
| `hybrid_boiler_eff` | Hybrid: efficiency of a fuel source (boiler, pellet stove) | 90 % |  | Second heat source |
| `hybrid_boiler_min_kw` | Hybrid: second heat source minimum output | 4.0 kW |  | Second heat source |
| `hybrid_boiler_max_kw` | Hybrid: second heat source maximum output | 20.0 kW |  | Second heat source |
| `hybrid_boiler_flow_max` | Hybrid: highest water temperature (a source in the water circuit) | 60 °C |  | Second heat source |
| `hybrid_cop_7` | Hybrid: COP of an electric source at +7 °C (element 1, airco e.g. 4) | 1.0 |  | Second heat source |
| `hybrid_cop_m7` | Hybrid: COP of an electric source at −7 °C (element 1, airco e.g. 2.5) | 1.0 |  | Second heat source |
| `hybrid_min_on` | Hybrid: second heat source minimum on time (0: as the heat pump) | 0 min |  | Second heat source |
| `hybrid_min_off` | Hybrid: second heat source minimum off time (0: as the heat pump) | 0 min |  | Second heat source |
| `markup` | Supplier markup | 0.02 €/kWh |  | Prices |
| `energy_tax` | Energy tax | 0.1016 €/kWh |  | Prices |
| `vat` | VAT | 21 % |  | Prices |
| `hp_model` | Heat pump model | auto | yes | Heat pump (Model from HeishaMon, confirm) |
| `hybrid_source` | Hybrid: the second heat source | gas_boiler |  | Second heat source |
| `price_incl` | Price already includes tax and VAT | false |  | Prices |
| `price_forecast` | Plan past the last known price with a price forecast (stroomvoorspeller.nl, NL) | false |  | Prices |
| `hybrid` | Hybrid: a second heat source (gas boiler, electric element, pellet stove, airco) | false |  | Second heat source |
| `hybrid_parallel` | Hybrid: heat pump and a water-circuit source may run at the same time (a room source always may) | false |  | Second heat source |
| `hybrid_modulating` | Hybrid: the second heat source takes a level or water temperature (off: on/off only, at its maximum) | true |  | Second heat source |

## 3. Entities: daily use and automations (17)

| Key | Name | Default | Expert now | Group |
|---|---|---|---|---|
| `target_temp` | Comfort target | 21.5 °C |  | Comfort |
| `night_reduction` | Night reduction (lower side) | 0.5 K |  | Comfort |
| `night_transition_min` | Day/night transition (warm by the day start, cooling from the night start) | 0 min |  | Comfort |
| `soft_band` | Free band around the target (±) | 0.3 K |  | Comfort |
| `hard_band` | Hard limits around the target (±) | 0.5 K |  | Comfort |
| `hybrid_gas_price` | Hybrid: fuel price (gas per m³, pellets per kg) | 1.40 € |  | Second heat source |
| `power_limit` | Power limit now (0: none) | 0 W |  | Power limits |
| `power_limit_plan` | Power limit for the plan (0: none) | 0 W |  | Power limits |
| `mode` | Mode (shadow: advice and what it would send; on: steers the heat pump) | shadow |  | Mode (and the top bar) |
| `control_curve` | Set the heat pump's heating curve from the House model after each fit (mode on) | true |  | Steering |
| `control_target` | Steer the water target (mode on) | true |  | Steering |
| `control_heater` | Steer the backup heater (mode on): free only when the heat pump cannot keep up, within the power limit | false |  | Steering |
| `hybrid_available` | Hybrid: second heat source available now (off: the plan leaves it off; for an automation, e.g. home or away) | true |  | Second heat source |
| `control_hp_off` | Stop the heat pump and its pump in planned off steps (mode on; not with a hot-water tank) | true |  | Steering |
| `control_pump` | Steer the pump duty (mode on; needs a pump calibration) | true |  | Steering |
| `night_start` | Night start | 22:00 |  | Comfort |
| `day_start` | Day start | 06:00 |  | Comfort |

## 2. Options flow (Configure), not an entity (40)

| Key | Name | Default | Expert now | Group |
|---|---|---|---|---|
| `horizon_h` | Max planning horizon (the plan also ends at the forecast) | 48 h | yes | Planning (expert) |
| `replan_min` | Replan interval | 15 min | yes | Planning (expert) |
| `plan_stale_min` | Plan counts as stale after | 60 min | yes | Planning (expert) |
| `below_min_penalty` | Penalty slope at and beyond the hard limits | 5 €/K·h | yes | Planning (expert) |
| `room_filter` | Room temperature filter (share of the reading per 15 min; 1 = raw) | 0.5 | yes | Planning (expert) |
| `terminal_below` | End of horizon allowed below target | 0.0 K | yes | Planning (expert) |
| `flow_min` | Min flow temperature | 22 °C | yes | Water limits |
| `flow_max` | Max flow temperature | 40 °C |  | Water limits |
| `pump_min_flow` | Pump: minimum flow while running (steer pump duty) | 10 L/min | yes | Pump |
| `pump_dt_k` | Pump: ΔT to aim for without a usable power curve (steer pump duty) | 3.2 K | yes | Pump |
| `heater_kw` | Backup heater power (0: from HeishaMon TOP147 or the model code, e.g. WH-MDC05J3E5: 3 kW) | 0 kW | yes | Backup heater |
| `fallback_target` | Fallback water target (mode on, no valid plan) | 35 °C |  | Water limits |
| `alt_offset_k` | Alternative sensor: reading offset at 0 °C (reading = T + offset + slope × T) | -6.0 K | yes | Alternative sensor (expert) |
| `alt_slope` | Alternative sensor: slope of the offset per K outdoor | -0.16 K/K | yes | Alternative sensor (expert) |
| `min_on` | Min on time | 15 min | yes | Controller tuning (expert) |
| `min_off` | Min off time | 15 min | yes | Controller tuning (expert) |
| `start_ramp_min` | Start-up ramp (linear profile) | 10 min | yes | Controller tuning (expert) |
| `start_boost` | Start: target above outlet | 5 K | yes | Controller tuning (expert) |
| `test_target` | Test mode: water target to send | 30 °C | yes | Test mode (expert) |
| `test_max_min` | Test mode: switch off after | 60 min | yes | Test mode (expert) |
| `test_freq` | Test mode: frequency to steer to (0: send the test water target) | 0 Hz | yes | Test mode (expert) |
| `soft_below` | Hold: target below outlet | 1.5 K | yes | Controller tuning (expert) |
| `step_down` | Step down: max below the outlet (above the minimum frequency) | 3.0 K | yes | Controller tuning (expert) |
| `soft_freq` | Soft start ends at frequency (0 = learned minimum) | 0 Hz | yes | Controller tuning (expert) |
| `minload_margin` | Minimum-load margin | 0.2 kW | yes | Controller tuning (expert) |
| `target_low` | Lowest water target | 20 °C | yes | Water limits |
| `bias_gain` | Bias correction gain (0 = off) | 0.05 | yes | Controller tuning (expert) |
| `bias_max` | Bias correction limit | 1.0 kW | yes | Controller tuning (expert) |
| `bias_window_min` | Bias correction window | 120 min | yes | Controller tuning (expert) |
| `fit_days` | Fit window: the last ... heating days (house and water loop) | 40 d | yes | Fitting (expert) |
| `fit_max_rmse` | Max fit error (24 h simulation) | 0.4 K | yes | Fitting (expert) |
| `emitter_type` | Emitter type (auto: fitted by the Water loop model; a type pins the emitter exponent: radiators 1.3, underfloor 1.1, fancoil 1.0) | auto | yes | Fitting (expert) |
| `step_min` | Step size | 15 | yes | Planning (expert) |
| `heat_source` | Heat measurement for the fit | auto | yes | Fitting (expert) |
| `fit_auto_apply` | Apply fit automatically | true |  | Fitting (expert) |
| `lowload` | Low-load mode (minimum frequency, soft-start target) | true | yes | Controller tuning (expert) |
| `use_alt` | Use the alternative outdoor sensor to boost capacity (expert: risk of late defrosts without the defrost guard, see README) | false | yes | Alternative sensor (expert) |
| `control_alt` | Steer the alternative outdoor sensor (mode on; expert, see README) | false | yes | Alternative sensor (expert) |
| `correct_water_temps` | Correct the water temperatures for the sensors' offset (the models; the steering keeps the heat pump's readings) | true | yes | Fitting (expert) |
| `test_mode` | Test mode: ignore the plan, send the test water target (mode on) | false | yes | Test mode (expert) |

## 4. Learned values: manual override in the panel's Settings tab or the options flow (20)

| Key | Name | Default | Expert now | Group |
|---|---|---|---|---|
| `p_qmax0` | Max heat output at 0 °C | kW |  | Max heat output |
| `p_qmax1` | Max heat output change per K outdoor | kW/K |  | Max heat output |
| `p_heat_loss` | Model heat loss | kW/K |  | House model |
| `p_heat_loss_wind` | Model extra heat loss per km/h wind | kW/K/(km/h) |  | House model |
| `p_thermal_mass` | Model thermal mass (room air and furnishings) | kWh/K |  | House model |
| `p_sun_heat_gain` | Model sun gain | kW/(W/m²) |  | House model |
| `p_sun_heat_gain_slow` | Model delayed sun gain (3 h smoothed) | kW/(W/m²) |  | House model |
| `p_mass_coupling` | Model building-mass coupling | kW/K |  | House model |
| `p_internal_heat_gain_c1` | Model internal heat gains, daily profile (24 h cos) | kW |  | House model |
| `p_internal_heat_gain_s1` | Model internal heat gains, daily profile (24 h sin) | kW |  | House model |
| `p_internal_heat_gain_c2` | Model internal heat gains, daily profile (12 h cos) | kW |  | House model |
| `p_internal_heat_gain_s2` | Model internal heat gains, daily profile (12 h sin) | kW |  | House model |
| `p_water_mass` | Water loop model: water heat capacity | kWh/K |  | Water loop model |
| `p_off_drop` | Water loop model: drop after the heat stops | K |  | Water loop model |
| `p_internal_heat_gain` | Model internal gain | kW |  | House model |
| `p_air_offset` | Air at the outdoor unit: offset to the station | K |  | Outdoor unit air |
| `p_air_sun` | Air at the outdoor unit: change per 100 W/m² sun | K |  | Outdoor unit air |
| `p_air_wind` | Air at the outdoor unit: change per 10 km/h wind | K |  | Outdoor unit air |
| `p_emitter_u` | Water loop model: emitter coefficient | kW/K^n |  | Water loop model |
| `p_emitter_n` | Water loop model: emitter exponent (in use: the Water loop model's fit when certain, else 1.2 or the set emitter type's) |  |  | Water loop model |

## 5. Drop (11)

| Key | Name | Default | Expert now | Group |
|---|---|---|---|---|
| `p_cop_k` | Model COP Carnot fraction |  |  | fit removed in step 7 (check use) |
| `p_cop_defrost` | Model COP change below +1 °C (frost zone) |  |  | fit removed in step 7 (check use) |
| `p_cop_m` | Model COP offset |  |  | fit removed in step 7 (check use) |
| `p_cop_part` | Table COP gain at low output (below the smallest table point) |  |  | fit removed in step 7 (check use) |
| `p_hz_kw0` | Heat per Hz at 0 °C (compressor speed estimate) | kW/Hz |  | fit removed in step 7 (check use) |
| `p_hz_kw1` | Heat per Hz change per K outdoor | kW/Hz/K |  | fit removed in step 7 (check use) |
| `p_hz_c` | Heat offset of the heat-per-Hz line | kW |  | fit removed in step 7 (check use) |
| `p_qmin` | Model min heat output (0 °C outdoor) | kW |  | fit removed in step 7 (check use) |
| `p_qmin_out` | Model min heat output change per K outdoor | kW/K |  | fit removed in step 7 (check use) |
| `forecast_source` | Forecast source (open_meteo: fetched for your home location) | open_meteo |  | Open-Meteo is the only source since step 7 |
| `series_shadow` | Series model (shadow): compare the fitted model with the measured electricity live; steers nothing | true | yes | always on; no switch needed |

Lists added later follow the same logic: *Other heat sources* describe the installation (setup / Reconfigure,
under *More settings*); *Power limit schedules* are expert tuning (Configure → *Power limit schedules*).
