# Settings placement: the approved record

The design record behind [Where each setting lives](settings-placement.md): the list approved on 9 Dec 2026, with the
settings that became internal constants or were dropped. For users the current page is enough. Since 30 Dec 2026 the
comfort style replaces the free band, the hard limits, the night reduction and its times.

Approved by the maintainer on 9 Dec 2026 and implemented in refactor step 8 (2026.12.0). Before, every setting was an
entity. Now:

1. **Setup flow** (Settings → Devices & services → Add integration, and later **Reconfigure**): the questions that
   describe the installation. The first screen asks only the HeishaMon device, the Model (supported or not),
   the room sensor and the tariff kind (dynamic: price sensor, tax switch, price forecast; fixed: one price; two-rate:
   two prices and the off-peak hours); price parts, sources and the second heat source follow when needed or under
   *More settings*.
2. **Advanced settings** (settings.yaml `place: options`; before December 2026 under **Configure → Expert settings**):
   settings most installs never change, edited on the panel's **Settings** tab → *Advanced*.
3. **Entities**: the settings of daily use and for automations (mode, comfort, power limits, steering, the hybrid's
   availability and fuel price).
4. **Learned values**: fitted every night; a manual override on the panel's **Settings** tab → *Learned values*.

**Where each setting is edited** (column *Edited* in the tables below): what the setup sets (1, the sources, the
HeishaMon device and address, the Other heat sources) only in the setup, **Settings → Devices & services → HeishaOpt →
Reconfigure**; the panel's Settings tab shows those read-only, with that pointer once per fold-out. Everything else (2,
3, 4, the Power limit schedules) is edited on the panel's **Settings** tab, as are the two HeishaMon actions (the
HeishaMon setup and installing HeishaOpt's rules: *Advanced* → *HeishaMon*). **Configure** (the options flow) holds
only *Hide the HeishaOpt panel in the sidebar*, so a hidden panel can be brought back; the panel has the same switch.
The panel writes through the websocket commands `wp_optimizer/set_setting`, `wp_optimizer/set_list` and
`wp_optimizer/heishamon` (admin only, checked against settings.yaml's ranges and options as the options flow was); a
change to an advanced setting, a schedule or the panel switch reloads HeishaOpt (once, about 10 s after the last change; the panel says so), a
learned value is set at once. Options stored by the earlier Configure steps keep working as they are.

**In the panel** (since the panel-comfort change, December 2026) every setting, entities included, is on the
**Settings** tab only (the setup's values read-only); the other tabs show graphs and status, no setting inputs. The tab is a column of fold-outs, each
setting's explanation behind its (i):

| Fold-out (order) | Settings |
|---|---|
| Mode (open) | `mode` (also in the top bar); the action *Plan again now* |
| Comfort (open) | `target_temp`, `soft_band`, `hard_band`, `night_reduction`, `day_start`, `night_start`, `night_transition_min` |
| Costs and tariff | read-only (setup): `tariff` and its `tariff_*` values, `price_incl`, `markup`, `energy_tax`, `vat`, `price_forecast`, `price_zone` |
| Power limits | `power_limit`, `power_limit_plan`, the Power limit schedules (edited here) |
| Steering (mode on) | `control_target`, `control_curve`, `control_hp_off`, `control_pump`, `control_heater` |
| Second heat source | `hybrid_available`, `hybrid_gas_price`; read-only (setup): `hybrid` and the other `hybrid_*` values |
| Sources and sensors | read-only (setup): the sources, the HeishaMon device and address, `hp_model`, the Other heat sources |
| Learned values | the actions *Busy with* (status), *Learn now*, *Use the learned values*; the `p_*` values (a manual override) |
| Advanced | `flow_min`, `flow_max`, `target_low`, `fallback_target`, `min_on`, `min_off`, `pump_min_flow`, `pump_max_flow`, `pump_dt_k`, the action *Calibrate the pump* (after a confirmation: it turns the compressor off for about 15 minutes), the action *Switch the pump to maximum duty mode* (only when HeishaMon's pump flow rate mode is ΔT; after a confirmation), `heater_kw`, `use_alt`, `control_alt`, `alt_offset_k`, `alt_slope` (with the defrost guard), `fit_days`, `fit_auto_apply`, `correct_water_temps`; *HeishaMon*: check and turn on HeishaMon's setup, install HeishaOpt's rules (each after a confirmation); the panel's own *Hide the panel* |

There were no hot-water settings in the approved list; ADR-0012 stage 2 (18 Dec 2026) added `tank_floor`, `tank_target_normal` and `tank_min_run` under Advanced, stage 4 the switch `plan_hot_water` and decision 11 `tank_target_max` next to them, shown only with a tank (see [Where each setting lives](settings-placement.md)). The Group column in the tables below is the approved grouping of the flows and entities.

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

| Key | Name | Default | Expert now | Group | Edited |
|---|---|---|---|---|---|
| `hybrid_gas_kwh_m3` | Hybrid: kWh per unit of fuel (gas 9.77 per m³, pellets about 4.8 per kg) | 9.77 kWh | yes | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_boiler_eff` | Hybrid: efficiency of a fuel source (boiler, pellet stove) | 90 % |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_boiler_min_kw` | Hybrid: second heat source minimum output | 4.0 kW |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_boiler_max_kw` | Hybrid: second heat source maximum output | 20.0 kW |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_boiler_flow_max` | Hybrid: highest water temperature (a source in the water circuit) | 60 °C |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_cop_7` | Hybrid: COP of an electric source at +7 °C (element 1, airco e.g. 4) | 1.0 |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_cop_m7` | Hybrid: COP of an electric source at −7 °C (element 1, airco e.g. 2.5) | 1.0 |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_min_on` | Hybrid: second heat source minimum on time (0: as the heat pump) | 0 min |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_min_off` | Hybrid: second heat source minimum off time (0: as the heat pump) | 0 min |  | Second heat source | Setup (Reconfigure); shown read-only |
| `markup` | Supplier markup | 0.02 €/kWh |  | Prices | Setup (Reconfigure); shown read-only |
| `energy_tax` | Energy tax | 0.0916 €/kWh |  | Prices | Setup (Reconfigure); shown read-only |
| `vat` | VAT | 21 % |  | Prices | Setup (Reconfigure); shown read-only |
| `hp_model` | Heat pump model | auto | yes | Heat pump (Model from HeishaMon, confirm) | Setup (Reconfigure); shown read-only |
| `hybrid_source` | Hybrid: the second heat source | gas_boiler |  | Second heat source | Setup (Reconfigure); shown read-only |
| `price_incl` | Price already includes tax and VAT | false |  | Prices | Setup (Reconfigure); shown read-only |
| `price_forecast` | Plan past the last known price with a price forecast (EpexPredictor) | false |  | Prices | Setup (Reconfigure); shown read-only |
| `price_source` | Dynamic prices from (market: the day-ahead prices from EpexPredictor; sensor: your own price sensor) | sensor |  | Prices | Setup (Reconfigure); shown read-only |
| `price_hourly` | Billed per hour (the average of its four quarter hours) | false |  | Prices | Setup (Reconfigure); shown read-only |
| `price_zone` | Price zone (auto: from Home Assistant's country) | auto |  | Prices | Setup (Reconfigure); shown read-only |
| `hybrid` | Hybrid: a second heat source (gas boiler, electric element, pellet stove, airco) | false |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_parallel` | Hybrid: heat pump and a water-circuit source may run at the same time (a room source always may) | false |  | Second heat source | Setup (Reconfigure); shown read-only |
| `hybrid_modulating` | Hybrid: the second heat source takes a level or water temperature (off: on/off only, at its maximum) | true |  | Second heat source | Setup (Reconfigure); shown read-only |

## 3. Entities: daily use and automations (17)

| Key | Name | Default | Expert now | Group | Edited |
|---|---|---|---|---|---|
| `target_temp` | Comfort target | 21.5 °C |  | Comfort | Settings tab → Comfort |
| `night_reduction` | Night reduction (lower side) | 0.5 K |  | Comfort | Settings tab → Comfort |
| `night_transition_min` | Day/night transition (warm by the day start, cooling from the night start) | 0 min |  | Comfort | Settings tab → Comfort |
| `soft_band` | Free band around the target (±) | 0.3 K |  | Comfort | Settings tab → Comfort |
| `hard_band` | Hard limits around the target (±) | 0.5 K |  | Comfort | Settings tab → Comfort |
| `hybrid_gas_price` | Hybrid: fuel price (gas per m³, pellets per kg) | 1.40 € |  | Second heat source | Settings tab → Second heat source |
| `power_limit` | Power limit now (0: none) | 0 W |  | Power limits | Settings tab → Power limits |
| `power_limit_plan` | Power limit for the plan (0: none) | 0 W |  | Power limits | Settings tab → Power limits |
| `mode` | Mode (shadow: advice and what it would send; on: steers the heat pump) | shadow |  | Mode (and the top bar) | Settings tab → Mode |
| `control_curve` | Set the heat pump's heating curve from the House model after each fit (mode on) | true |  | Steering | Settings tab → Steering (mode on) |
| `control_target` | Steer the water target (mode on) | true |  | Steering | Settings tab → Steering (mode on) |
| `control_heater` | Steer the backup heater (mode on): the plan uses it when that is worth its cost, within the power limit | false |  | Steering | Settings tab → Steering (mode on) |
| `hybrid_available` | Hybrid: second heat source available now (off: the plan leaves it off; for an automation, e.g. home or away) | true |  | Second heat source | Settings tab → Second heat source |
| `control_hp_off` | Stop the heat pump and its pump in planned off steps (mode on; not with a hot-water tank) | true |  | Steering | Settings tab → Steering (mode on) |
| `control_pump` | Steer the pump duty (mode on; needs a pump calibration) | true |  | Steering | Settings tab → Steering (mode on) |
| `night_start` | Night start | 22:00 |  | Comfort | Settings tab → Comfort |
| `day_start` | Day start | 06:00 |  | Comfort | Settings tab → Comfort |

## 2. Options flow (now the panel's Settings tab → Advanced), not an entity (40)

| Key | Name | Default | Expert now | Group | Edited |
|---|---|---|---|---|---|
| `horizon_h` | Max planning horizon (the plan also ends at the forecast) | 48 h | yes | Planning (expert) | – (no longer a setting) |
| `replan_min` | Replan interval | 15 min | yes | Planning (expert) | – (no longer a setting) |
| `plan_stale_min` | Plan counts as stale after | 60 min | yes | Planning (expert) | – (no longer a setting) |
| `below_min_penalty` | Penalty slope at and beyond the hard limits | 5 €/K·h | yes | Planning (expert) | – (no longer a setting) |
| `room_filter` | Room temperature filter (share of the reading per 15 min; 1 = raw) | 0.5 | yes | Planning (expert) | – (no longer a setting) |
| `terminal_below` | End of horizon allowed below target | 0.0 K | yes | Planning (expert) | – (no longer a setting) |
| `flow_min` | Min flow temperature | 22 °C | yes | Water limits | Settings tab → Advanced |
| `flow_max` | Max flow temperature | 45 °C |  | Water limits | Settings tab → Advanced |
| `pump_min_flow` | Pump: minimum flow while running (steer pump duty) | 10 L/min | yes | Pump | Settings tab → Advanced |
| `pump_max_flow` | Pump: maximum flow while heating (0: no limit; steer pump duty) | 0 (no limit) | yes | Pump | Settings tab → Advanced |
| `pump_dt_k` | Pump: ΔT to aim for without a usable power curve (steer pump duty) | 3.2 K | yes | Pump | Settings tab → Advanced |
| `heater_kw` | Backup heater power (0: from HeishaMon TOP147 or the model code, e.g. WH-MDC05J3E5: 3 kW) | 0 kW | yes | Backup heater | Settings tab → Advanced |
| `fallback_target` | Fallback water target (mode on, no valid plan) | 35 °C |  | Water limits | Settings tab → Advanced |
| `alt_offset_k` | Alternative sensor: reading offset at 0 °C (reading = T + offset + slope × T) | -6.0 K | yes | Alternative sensor (expert) | Settings tab → Advanced |
| `alt_slope` | Alternative sensor: slope of the offset per K outdoor | -0.16 K/K | yes | Alternative sensor (expert) | Settings tab → Advanced |
| `min_on` | Min on time | 15 min | yes | Controller tuning (expert) | Settings tab → Advanced |
| `min_off` | Min off time | 15 min | yes | Controller tuning (expert) | Settings tab → Advanced |
| `start_ramp_min` | Start-up ramp (linear profile) | 10 min | yes | Controller tuning (expert) | – (no longer a setting) |
| `start_boost` | Start: target above outlet | 5 K | yes | Controller tuning (expert) | – (no longer a setting) |
| `test_target` | Test mode: water target to send | 30 °C | yes | Test mode (expert) | – (no longer a setting) |
| `test_max_min` | Test mode: switch off after | 60 min | yes | Test mode (expert) | – (no longer a setting) |
| `test_freq` | Test mode: frequency to steer to (0: send the test water target) | 0 Hz | yes | Test mode (expert) | – (no longer a setting) |
| `soft_below` | Hold: target below outlet | 1.5 K | yes | Controller tuning (expert) | – (no longer a setting) |
| `step_down` | Step down: max below the outlet (above the minimum frequency) | 3.0 K | yes | Controller tuning (expert) | – (no longer a setting) |
| `soft_freq` | Soft start ends at frequency (0 = learned minimum) | 0 Hz | yes | Controller tuning (expert) | – (no longer a setting) |
| `minload_margin` | Minimum-load margin | 0.2 kW | yes | Controller tuning (expert) | – (no longer a setting) |
| `target_low` | Lowest water target | 20 °C | yes | Water limits | Settings tab → Advanced |
| `bias_gain` | Bias correction gain (0 = off) | 0.05 | yes | Controller tuning (expert) | – (no longer a setting) |
| `bias_max` | Bias correction limit | 1.0 kW | yes | Controller tuning (expert) | – (no longer a setting) |
| `bias_window_min` | Bias correction window | 120 min | yes | Controller tuning (expert) | – (no longer a setting) |
| `fit_days` | Fit window: the last ... heating days (house and water loop) | 40 d | yes | Fitting (expert) | Settings tab → Advanced |
| `fit_max_rmse` | Max fit error (24 h simulation) | 0.4 K | yes | Fitting (expert) | – (no longer a setting) |
| `emitter_type` | Emitter type (auto: fitted by the Water loop model; a type pins the emitter exponent: radiators 1.3, underfloor 1.1, fancoil 1.0) | auto | yes | Fitting (expert) | – (no longer a setting) |
| `step_min` | Step size | 15 | yes | Planning (expert) | – (no longer a setting) |
| `heat_source` | Heat measurement for the fit | auto | yes | Fitting (expert) | – (no longer a setting) |
| `fit_auto_apply` | Apply fit automatically | true |  | Fitting (expert) | Settings tab → Advanced |
| `lowload` | Low-load mode (minimum frequency, soft-start target) | true | yes | Controller tuning (expert) | – (no longer a setting) |
| `use_alt` | Use the alternative outdoor sensor to boost capacity (expert: risk of late defrosts without the defrost guard, see README) | false | yes | Alternative sensor (expert) | Settings tab → Advanced |
| `control_alt` | Steer the alternative outdoor sensor (mode on; expert, see README) | false | yes | Alternative sensor (expert) | Settings tab → Advanced |
| `correct_water_temps` | Correct the water temperatures for the sensors' offset (the models; the steering keeps the heat pump's readings) | true | yes | Fitting (expert) | Settings tab → Advanced |
| `test_mode` | Test mode: ignore the plan, send the test water target (mode on) | false | yes | Test mode (expert) | – (no longer a setting) |

## 4. Learned values: manual override on the panel's Settings tab (20)

| Key | Name | Default | Expert now | Group | Edited |
|---|---|---|---|---|---|
| `p_qmax0` | Max heat output at 0 °C | kW |  | Max heat output | – (no longer a setting) |
| `p_qmax1` | Max heat output change per K outdoor | kW/K |  | Max heat output | – (no longer a setting) |
| `p_heat_loss` | Model heat loss | kW/K |  | House model | Settings tab → Learned values |
| `p_heat_loss_wind` | Model extra heat loss per km/h wind | kW/K/(km/h) |  | House model | Settings tab → Learned values |
| `p_thermal_mass` | Model thermal mass (room air and furnishings) | kWh/K |  | House model | Settings tab → Learned values |
| `p_sun_heat_gain` | Model sun gain | kW/(W/m²) |  | House model | Settings tab → Learned values |
| `p_sun_heat_gain_slow` | Model delayed sun gain (3 h smoothed) | kW/(W/m²) |  | House model | Settings tab → Learned values |
| `p_mass_coupling` | Model building-mass coupling | kW/K |  | House model | Settings tab → Learned values |
| `p_internal_heat_gain_c1` | Model internal heat gains, daily profile (24 h cos) | kW |  | House model | Settings tab → Learned values |
| `p_internal_heat_gain_s1` | Model internal heat gains, daily profile (24 h sin) | kW |  | House model | Settings tab → Learned values |
| `p_internal_heat_gain_c2` | Model internal heat gains, daily profile (12 h cos) | kW |  | House model | Settings tab → Learned values |
| `p_internal_heat_gain_s2` | Model internal heat gains, daily profile (12 h sin) | kW |  | House model | Settings tab → Learned values |
| `p_water_mass` | Water loop model: water heat capacity | kWh/K |  | Water loop model | Settings tab → Learned values |
| `p_water_resistance` | Water loop model: resistance between the water and its store | K/kW |  | Water loop model | Settings tab → Learned values |
| `p_off_drop` | Water loop model: drop after the heat stops | K |  | Water loop model | Settings tab → Learned values |
| `p_internal_heat_gain` | Model internal gain | kW |  | House model | Settings tab → Learned values |
| `p_air_offset` | Air at the outdoor unit: offset to the station | K |  | Outdoor unit air | Settings tab → Learned values |
| `p_air_sun` | Air at the outdoor unit: change per 100 W/m² sun | K |  | Outdoor unit air | Settings tab → Learned values |
| `p_air_wind` | Air at the outdoor unit: change per 10 km/h wind | K |  | Outdoor unit air | Settings tab → Learned values |
| `p_emitter_u` | Water loop model: emitter coefficient | kW/K^n |  | Water loop model | Settings tab → Learned values |
| `p_emitter_n` | Water loop model: emitter exponent (in use: the Water loop model's fit when certain, else 1.2 or the set emitter type's) |  |  | Water loop model | Settings tab → Learned values |

## 5. Drop (11)

| Key | Name | Default | Expert now | Group | Edited |
|---|---|---|---|---|---|
| `p_cop_k` | Model COP Carnot fraction |  |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_cop_defrost` | Model COP change below +1 °C (frost zone) |  |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_cop_m` | Model COP offset |  |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_cop_part` | Table COP gain at low output (below the smallest table point) |  |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_hz_kw0` | Heat per Hz at 0 °C (compressor speed estimate) | kW/Hz |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_hz_kw1` | Heat per Hz change per K outdoor | kW/Hz/K |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_hz_c` | Heat offset of the heat-per-Hz line | kW |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_qmin` | Model min heat output (0 °C outdoor) | kW |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `p_qmin_out` | Model min heat output change per K outdoor | kW/K |  | fit removed in step 7 (check use) | – (no longer a setting) |
| `forecast_source` | Forecast source (open_meteo: fetched for your home location) | open_meteo |  | Open-Meteo is the only source since step 7 | – (no longer a setting) |
| `series_shadow` | Series model (shadow): compare the fitted model with the measured electricity live; steers nothing | true | yes | always on; no switch needed | – (no longer a setting) |

Lists added later follow the same logic: *Other heat sources* describe the installation (setup / Reconfigure,
under *More settings*; read-only on the panel); *Power limit schedules* are expert tuning (the panel's Settings tab →
*Power limits*).
