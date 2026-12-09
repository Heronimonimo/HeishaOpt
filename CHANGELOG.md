# Changelog

All notable changes to HeishaOpt. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [semantic versioning](https://semver.org/).

Development happens on the `dev` branch; changes are listed under *Unreleased* as they are made. A release moves that block into a version, is merged to `main` and published as a GitHub release with this block as its notes. Pre-releases for testing (`vX.Y.Z-beta.N`) are only shown by HACS when beta versions are enabled.

## [Unreleased]

### Added

- **Defrost cost for the clean-coil models** (`defrost_plan.py`, not wired into the plan yet): what defrosts add per running hour for a model that predicts the clean coil (the series / refrigerant model; the COP tables already contain them). Defrosts per running hour by air (2 K bands) and humidity (< 80, 80-90, ≥ 90 %) per series (J, T-CAP J, L, M) from 17 public MID-metered units (1-minute data; J ≈ 1 per hour around 0 °C in humid air, ≈ 0.3 at 2-4 °C), the heat pump's part per defrost (clean-coil cost with the heat taken back, plus the ice penalty before it: J 0.23 kWh), and a backup-heater part only when the heater is enabled, the air is below its switch-on temperature and the service manual's deice-heater condition holds (J: inlet < 27 °C, outlet < 10 °C or outdoor < −10 °C). The unit's own rate level (units of one series differ 2-3×) is learned from its counted defrosts.
- **Refrigerant model for other hardware:** a property set per refrigerant (R32, and R290 fitted with CoolProp for the propane L/M series), chosen per parameter set and restored after each call; the refrigerant-side scales (suction pressure drop, the plate exchanger's refrigerant film) follow the compressor's displacement, so a bigger machine no longer collapses at high speed (the J is unchanged).
- **Series model (shadow):** a refrigerant model fitted once, off this machine, on public MID-metered units of the same hardware (J monoblocs WH-MDC05/07/09J3E5; four heatpumpmonitor.org units, CC BY 4.0, `tools/modelbuild`, `series_data.py`), so a unit needs only ONE local number: its power level (measured ÷ model). The level is the median over the steady 5-minute periods the recorder keeps (~10 days), pulled toward 1 when there are few, refreshed daily. Once a minute while heating steadily the model gives the electricity and the compressor frequency for the measured heat, outlet, flow and outdoor air (the way the plan will use it) and `sensor.wpo_series_model` compares them with the measured ones (last hour, last day; calibration per outdoor band). It steers and plans nothing yet. *Series model* (expert switch, on by default). On held-out data of the public units: 2.4-3.3 % per steady minute with the local level; on the developer's unit (5-minute statistics, 30 Nov-8 Dec): 4.1 %, frequency within about 1-2 Hz. `refrigerant.heating` takes the converged solver per call (`_newton` in the parameters), without changing the module-wide default. The level is calibrated on the integration's net heat (flow × ΔT with the corrected sensors; negative in defrosts) and the zero-corrected flow, like the live comparison.
- **Offline model building** (`tools/modelbuild/`, no Home Assistant needed): series models of the refrigerant cycle, so the integration only fits a small local correction. Stage 1 fits one hardware model per series on the service-manual capacity tables (J: WH-MDC05/07/09J3E5 together; mean power error on the +7 °C table points 2.9 / 1.8 / 3.7 %; `models/J_stage1.json`). Stage 2 refines it on public heat-pump monitoring data with class-2 heat meters (heatpumpmonitor.org, CC BY 4.0; the compressor frequency is inferred from the electricity), pooled and per unit for the unit-to-unit spread. Research parameters in `refrigerant.py` (all off by default, no change to the live model): load-dependent inverter loss, exchanger-sensor coupling, water-side flow exponent, fan airflow offset, per-row heat-measurement uncertainty.

- **What it is busy with:** `sensor.wpo_activity` (*fitting*, *planning*, *calibrating the pump*, *pump calibration requested*, *idle*) changes the moment a fit, a plan or a pump calibration starts; its attributes give per job the start, end, duration and result. A second press of *Fit now* while a fit runs, of *Replan now* while one plan runs and one more is already queued, or of *Calibrate the pump* while a calibration is requested or running is refused with a message in the frontend instead of starting it twice. Dashboard: *Busy with* in the *Learning* and planning settings, a status line under *Learning* (last fit, pump calibration), and the *Calibrate the pump* button ([#6](https://github.com/Heronimonimo/HeishaOpt/issues/6)).
- Docs: the ESPHome OpenTherm example has two estimated boiler-output sensors (space heating and hot water, kW from the modulation level during a burn, split by `ch_active` / `dhw_active`), with a *Monitoring the boiler's output* section in `docs/hybrid.md` ([#1](https://github.com/Heronimonimo/HeishaOpt/issues/1)).
- **Pump calibration records the water temperatures:** per duty step the inlet, outlet, exchanger and outdoor temperatures are averaged, and `sensor.wpo_pump` shows the water's drop over the unit per flow, split into a constant part (a sensor difference) and a part that grows with (water − air) / flow (a heat loss in the outdoor unit, W/K). On the developer's unit the drop with the compressor off is ~0.5 K at the usual flow and the two could not be told apart from normal running.
- **Water sensor calibration** (`watercal.py`, like the flow sensor's zero): the inlet and outlet sensors' absolute offset (an installer's *Sensor setup* in the heat pump's menu, −2…+2 °C, or a sensor's own error) is estimated from circulation with the compressor off (against the exchanger sensor, TOP49) and checked against the condensing temperature (the plate condenser cannot leave the water above it). Every model then takes the corrected water temperatures (*Correct the water temperatures*, expert switch, on by default; nothing changes without an estimate); the steering keeps the heat pump's own readings (the plan's water aim is converted back). With the correction the house fit takes the emitter exponent the hydraulic part fits on the true water (radiators plus a fancoil: about 1.1 instead of 1.3-1.4). Advice on the dashboard: how much to lower both offsets in the menu (keeping ΔT). On the developer's unit (inlet +1.5, outlet +2.0 set in the menu) the readings were 2.2 K high; the outlet then read above the condensing temperature at low output and the emitter exponent came out 1.4.
- **Hydraulic model (shadow), the second part of the three-part setup:** with the daily fit, the water's heat capacity and the emitter law (U and its exponent n, 1.0-1.5: fancoils, underfloor, radiators or a mix; next to the set n of the house fit) are fitted together on the short 5-minute window (the house fit takes U from hourly data over its whole window; both shown), the circuit as flow per 1000 pump rpm (a shift of more than 10 % now: the circuit changed, e.g. a valve, a fancoil or a bypass), and the range it was fitted on (`sensor.wpo_hydraulic_model`). The house fit reports its own range too (`sensor.wpo_fit_status`, `house_envelope`). Nothing steers on them yet.
- **Power limit for the plan** (`number.wpo_power_limit_plan`, W; 0 = none), next to *Power limit now*: it constrains the whole planning horizon. Each step may only plan heat whose expected electricity (the plan's own model, at the warmest room of the comfort band) fits under it; a step where not even the minimum load fits stays off. Live, the lower of the two limits is in force (the frequency limit, going off below the minimum load, the backup heater). Dashboard: the chip shows the limit in force (and the plan's when both are set); the electricity graph shows the plan's limit as an orange dashed line over the whole horizon; the setting under *What it may steer*. The limits also show in the heat and frequency graphs: per plan step the heat and frequency *Power limit for the plan* allows (orange dashed), and the live frequency cap of the limit in force with its heat (red dashed; `sensor.wpo_power_limit_hz`, attribute `heat_kw`). In the heat, electricity and frequency graphs: grey the maximum under the weather and capacity, orange under the plan limit, red the live cap; legends on all three. Two chips at the top, each on its own setting: *Live ≤ … kW* (with the frequency cap now, or *off*; shown while *Power limit now* is set) and *Plan ≤ … kW* (orange with the hours the limit binds the plan, grey when it does not bind).
- **Refrigerant model (experimental, off by default: expert switch *Refrigerant model*; first step of a three-model setup: refrigerant / hydraulics / house).** A physical R32 cycle model of the heat pump itself (`refrigerant.py`): compressor (24 cm³ for the 5/7/9 kW J, efficiency by pressure ratio and speed, inverter and housing losses, a discharge pressure drop), a three-zone counterflow plate condenser, a wet outdoor coil at a fitted share of the latent effect, superheat; R32 properties fitted to the NIST tables, pure Python. Its sensors are mapped as in the service manual's cycle diagram (the high pressure at the compressor discharge, the outside pipe at the coil inlet, main-hex-outlet = the water after the exchanger). It includes the outdoor unit's water side losing heat to the outdoor air (fitted ~12 W/K), with the service table for the model as a light anchor: power for heat 7.6 % mean and 9.1 % worst over five held-out weeks against the table route's 8.8 / 10.3 %, heat at a frequency 6.3 % against 7.4 % (a ±10 % table band scored 8.4 / 9.6 %). Fitted weekly on all valid history (the machine hardly changes; HeishaMon's high pressure in kgf/cm² before ~Feb 2026 is converted) by a projected Levenberg–Marquardt with values pinned from the manual or measured on their own (the fan 103 W at 700 rpm, the electronics 7 W, the pump's law), rows spread over outdoor-temperature bands. On the developer's unit it predicted the electricity for the heat 4.7-6.8 % (hour averages) on held-out weeks, the plan's table route 8.1-14.2 %, best in frost (−3 °C: 6.1 % vs 14.2 %). New optional sources found automatically: *Water after the plate exchanger* (TOP49), *Discharge* (TOP50), *Liquid line* (TOP51), *Coil outlet* (TOP53), *Inverter temperature* (TOP55), *Fan speed* (TOP62). `sensor.wpo_refrigerant_model`: its electricity now, with the fit, the envelope (the range fitted on), the last hour's model vs measured and the flow sensor's zero. It does not plan or steer yet.
- **The flow sensor's zero is measured and corrected.** HeishaMon's flow sensor can drift: on the developer's unit it read 0.13 l/min with the pump off for years, crept to 1.56 l/min over Dec 2023 – Mar 2024 (reset on 13 March) and again from July 2026 (0.85-0.95 l/min now), so flow and heat read 5-8 % high (a test with another pump switched off ruled out real flow). The zero is now measured at every pump stop (pump and compressor off, after a minute), interpolated in time and held after the last stop, and every model uses the corrected flow: the net heat, the water and ΔT tracking, the defrost idle check, the pump steering (its minimum flow is then on the safe side of the heat pump's own check) and the pump calibration; the fits correct the history (HeishaMon's heat, and the net heat recorded before this version). Pump info: `flow_now` (corrected), `flow_raw`, `flow_sensor` (offset, last zero, stale, `check_sensor` above 0.4 l/min: worth checking the sensor's plug and the filter). New `hydraulics.py`, the first piece of the water-side model: the pump's electricity and the heat pump's internal pressure drop from the service manual.

- **Steer the backup heater** (switch, mode on; sources *Backup heater blocked / free*: HeishaMon SET45 `SetRoomHeaterState`, and *Backup heater on*: TOP60, both found automatically). The heater stays `blocked` and is set `free` only when the heat pump cannot keep up (at its step's maximum output with the room 0.1 K below the comfort band), within *Power limit now* (heat pump + heater must fit; blocked at once when not), at most one change per 10 minutes. To make the heat pump really start it: *Heater on outdoor temp* to 20 °C while steered (yours put back after), the water target outlet + 6 K while it is wanted but off, and a warning when it has not started after 45 minutes. The heater's power from *Backup heater power*, HeishaMon TOP147 (installer setting) or the model code (digit before E5/E8). Status in `sensor.wpo_water_target` (`backup_heater`); a dashboard chip while it is free / on. An unavailable heater capacity (TOP147 is in HeishaMon's installer group, off by default) does not degrade health.

- **Hybrid: a second heat source, generalised.** Besides the gas boiler: an electric element in the water circuit (each step's electricity price, COP 1; always alongside the heat pump, so it covers what the heat pump cannot), a pellet stove (fuel per kg) or an airco (electricity ÷ its COP at +7 / −7 °C) in the room (heat straight into the room, no water temperature, always alongside the heat pump). New settings: *Hybrid: the second heat source*, *COP of an electric source at +7 °C / −7 °C*, the source's own *minimum on / off time*, and *Hybrid: second source available now* (a switch for an automation, e.g. a stove only when someone is home: off, the plan leaves it off). The settings' names are generic now; the entity ids stay. `sensor.wpo_boiler` shows `kind`, `in`, `available`, `level` and the cost per kWh of heat. Only sources Home Assistant can control. Dashboard: the *Second heat source* settings (kind, available now, output, own minimum on / off time, fuel, COP, water circuit) and the plan / cost text name the source.

- **Load balancing: *Power limit now*** (`number.wpo_power_limit`, W; 0 = none). A live cap on the heat pump's electricity, for an automation to set from the house's load. It is a frequency limit under the current conditions, next to the heat pump's own: the highest frequency whose expected electricity fits, corrected by measured ÷ expected at the frequency it runs (learned while running steadily). Expected: with the new source *High pressure* (HeishaMon TOP64) a model learned in the daily fit, P = a + Hz × (b + c × high pressure), at the pressure now (here 16 W / 2 % on 1592 steady 5-minute periods, 20 W on days it was not fitted on); without it the plan's model (heat per Hz ÷ table COP, about 8 %). The fit status shows it (`power_model`). The plan is not touched; the wanted frequency is half the controller's dead band (1 Hz) below that limit (live: aimed at the limit itself it settled 1-2 Hz above it, 3-14 % over; a whole band below, 6-18 % under it; the model's expected power was within ~5 % throughout). It keeps running down to the minimum load's electricity (learned at the minimum frequency, about 500-580 W here; until then from the model) and only below that goes off (overriding *Min on time*), restarting as soon as the limit allows the minimum load and *Min off time* has passed; no margin (set the limit lower for one). Status in `sensor.wpo_water_target` (`power_limit`). Dashboard: in *Settings → What it may steer*; a chip at the top while a limit is set (with the frequency limit); in the electricity graph the limit as a red dashed line, its history and the limit now as a horizontal line to the end of the plan.

- Dashboard, *What it learned*: a graph of the warmest room temperature the heat pump can hold as a 24 h average per outdoor temperature (−10…15 °C), as a band from a windy grey day to a calm sunny day with the typical day in the middle, against the comfort target. Fit status `heat_balance` has a new `max_room` list for it.
- The same graph shows, on a second axis, how many days a year each daily mean outdoor temperature occurs at the home location (last 30 winters of Open-Meteo's historical weather, ERA5; fetched once a year with the location rounded like the forecast); the text says how many days a year it cannot hold the setting. `heat_balance` has `climate` ([°C, days per year, share of winters with a day that cold or colder]) and `climate_years`.
- Dashboard, top row: two chips with when the last fit and the last plan were made (today: the time, earlier: the day and time; red when the fit is older than 8 days or the plan older than 30 minutes).

### Changed

- **Refrigerant fit setup without module state (internal, step 1 of the architecture refactor; see `GLOSSARY.md` and `docs/adr/`).** How a fit runs is one `FitOptions` value passed to `refrigerant_fit.fit()` / `residual_vector()` (freed parameters, the heat-gain groups and their prior, the capacity tables, the soft bands, whether the heat residual's noise comes from the measurement, whether cooling rows fit the refrigerant sensors) instead of module globals (`UNPIN`, `KF_*`, `SPEC_BANDS_ON`, `_TABLE`, `Q_SIGMA_MEAS`, `COOL_SENSORS`). The converged cycle solver travels with the parameters (`p["_newton"]`; `SOLVER_NEWTON` is gone) and the Newton step no longer flips a shared flag, so solves in parallel threads cannot disturb each other. The model build supplies only its per-row residuals (`FitOptions.row_residuals`: the direct-heat residuals and the worker pool) instead of replacing the whole residual function, so the tables, priors and bands stay the fit's own and nothing carries over from one fit to the next. Hardware types are registered with `refrigerant.register_hardware()` (keeps the per-parameter-set cache consistent); a type's plate-exchanger area (`hex_area`) gives its plate exchanger as one shared coefficient × the area (`kplate`) without a wrapper around `for_hw`. Results are bit-identical to before on synthetic checks (residuals with both solvers and every option, short fits, stage 2 with and without `--direct` and per-unit gains).

- **Pump steering corrects its curve while the compressor runs.** The calibration runs with the compressor off; running, the same duty gave another speed (8 Dec, compressor on: duty 94 1888 rpm against 1955 calibrated, about −70 rpm over the range) and the speed stopped at a ceiling (duty 130: 3100 rpm where the line said 3276). Per duty the speed measured while it stands 3 minutes with the compressor running is kept (10-minute average, 14 days), unmeasured duties take the calibrated line moved by the median offset, a duty well below that offset marks a ceiling (no more flow above it), and the flow per speed (the circuit: valves, a bypass) follows measured ÷ calibrated (0.8-1.25). The steering, the minimum-flow guard, the plan's pump flow and the ΔT table use that curve. `sensor.wpo_pump`: `live_correction` (offset, ceiling, flow per speed, the duties seen); `flow_at_duty_now` from it. A new calibration resets the flow per speed.

- Dashboard, the top graph: the electricity is drawn in front of the heat, both from zero, in a dark shade of the heat's own colour (grey measured behind *now*; orange at minimum load and blue heating in the plan), so the heat above the electricity is what the outdoor air gave.

- Dashboard, hybrid: the second-source line says what the plan means instead of a bare `on` / `off`: *heat is planned for this interval* (water temperature, output, until when), *no heat is planned for this interval* (marked not available, next planned time or none in the rest of the plan), or *no current recommendation* with the reason (hybrid off, no valid plan); still labelled *recommendation (shadow mode)* in shadow ([#5](https://github.com/Heronimonimo/HeishaOpt/issues/5)).
- ***Control by* removed:** always frequency control. When HeishaMon drops out, the frequency and the water temperatures go together, so water-temperature control was no fallback; only an install without a compressor-frequency source still sends the planned water temperature. The entity `select.wpo_control_by` is removed at start-up.
- **Fit window 40 heating days (was 60)** for new installs: retested walk-forward on four periods with the current house model and complete data, the room forecast 24 h ahead came out 9 % better on average and better in every period; a higher heating-day threshold (6–12 h) did not help once days without data no longer fill the window. Existing installs keep their *Fit window* setting (set it to 40 to follow).
- **The fit uses only days with complete data.** A heating day counts (for the fit window and the house fit) only when every hour has the room, outdoor temperature and heat, and wind, sun and flow where those sources have data. Before, days with heating but missing room data took places in the window and contributed nothing: with the room statistics missing for half a year, a 60-day window at the start of this season held 6 days of data and fitted a heat loss of 1.25 kW/K. Today's unfinished day no longer counts either.

- **Day/night transition: warm by the day start, cooling from the night start.** The rise towards the day now ends at *Day start* and the drop towards the night begins at *Night start*; until now the transition was centred on the start times, so with 07:00 and 120 min the room was only warm at 08:00. Stored times are moved once at the first start (day start later, night start earlier by half the transition), so nothing changes until you set new times; the log line "Day/night start times moved once" shows the conversion. The transition is capped at half the shortest period.

- **The heating water is the loop's mean temperature, not the outlet.** While the heat pump heats, the outlet reads half its ΔT above the water in the loop; when the compressor stops it falls to about the loop's mean within a minute (measured: 2.1 K at a ΔT of 3.2 K), while the radiators notice no step. The water node, the emitter fit (radiator law on the water's mean), the water-capacity fit and the live water state now use the mean of outlet and inlet; the plan's flow is the outlet: the water's mean + half the ΔT at the pump flow the heat pump runs at for that heat (the duty the pump steering chooses, else the user's duty on the calibrated curve, else the pump flow last measured while heating, else *Pump: ΔT to aim for*). Before, the plan put the water 1.6-1.7 K too warm in the minutes after a stop and the outlet 0.3-0.5 K too warm in the first half hour after a start. The water capacity is fitted against the measured mean (so the pump flow of the time counts). The integration's fit on the last 60 heating days and 10 days of 5-minute data here: water capacity 0.11 → 0.175 kWh/K (error 0.70 K on the outlet → 0.48 K on the mean), radiator coefficient 0.109 → 0.130 (the same heat at a lower mean), the house model's room error 24 h ahead 0.140 → 0.139 K and over the last 7 days 0.144 → 0.138 K (bias +0.064 → +0.049 K; the hourly heat into the rooms no longer counts the half ΔT in the minutes the compressor is off), the drop after the heat stops 0.187 → 0.196 K (error after stops 0.090 → 0.092 K). The next fit refits them; without an inlet reading nothing changes.

### Fixed

- **Steering stayed paused after someone else's change:** a value changed by someone else paused that item for 2 h, but at the end of the pause it was compared with HeishaOpt's own last command again and counted as a new change, so the pause re-armed itself every 2 hours and the steering never came back (7-8 Dec: pump duty 80 set after a pump calibration, 83 sent before it; pump steering paused at 23:19, 01:19, 03:19, ...). Their value is now the reference; at the end of the pause HeishaOpt steers again.
- **Frequency hunting under a power limit:** with *Power limit for the plan* at 1200 W the compressor bounced between 33 and 44 Hz at every check for half an hour (8 Dec, the average at the limit, peaks 1365 W). Two causes, both fixed: (1) the heat pump's steps at 33-44 Hz were 2-4x the step table measured at low load (−1.5 K: −8 Hz, +2.0 K: +11 Hz), so every correction overshot; the controller now learns the steps it sees ÷ the table per direction (0.5-3x) and picks targets with it (a simulation with 3x steps: 31-47 Hz and 20 jumps in 20 minutes before, steady at 37-38 Hz after; `step_gain` in the check clock info). (2) The frequency limit took the high pressure now for every frequency, so it moved against the compressor (40.6 Hz while at 33 Hz, 38.9 at 44 Hz); it now moves the pressure with the frequency (+7.3 kPa/Hz, fitted on 2440 5-minute periods), and while the heat pump is off the plan's model is used (the standstill pressure says nothing about running).

- Dashboard: the graphs did not draw on screens wider than 700 px (`e.hasOwnProperty is not a function` in apexcharts-card 2.2.x: its `responsive` option copies the whole chart config on wide screens and fails). The 20 `responsive` blocks are gone; each graph has one height between its old desktop and phone heights. apexcharts-card is archived since 4 Dec 2026 (ApexCharts licence change) and gets no fixes.
- **A stale max pump duty from HeishaMon is no longer a change by someone else.** After a reconnect HeishaMon can republish an old duty (seen: 96 while the pump ran at the 83 sent, pausing the pump steering for 2 h several times on 5–6 Dec). A reading that differs from what HeishaOpt sent is now judged after 90 s by the pump itself: if the measured flow fits the sent duty better on the pump curve, it is stale and HeishaOpt keeps steering; if the flow follows the new duty, it is a real change and the steering pauses as before.
- **No false "changed by someone else" just after a restart.** In the first 5 minutes after Home Assistant or the integration starts, a value that differs from what HeishaOpt last sent may be stale (an MQTT retained state: the max pump duty showed an old value after a restart, 6 Dec) and no longer pauses the steering for 2 hours; HeishaOpt sends its own value again.
- **No false "changed by someone else" after an on/off switch.** In the 5 minutes after the integration switches the heat pump on or off, values the heat pump changes itself (the water target, the pump duty) no longer pause the steering for 2 hours (seen 6 Dec 00:20: the target and the pump paused after a planned off).
- **The early ramp before a quarter hour skipped the guards:** in the last minutes before a step the controller steers toward the next step, which it read straight from the plan, so the power limit (and *Min on / off time*) did not hold there (live test: under an 800 W limit 46 Hz was wanted ahead of 12:30). The next step now goes through the same guards.

- **One-time setting conversions read the restore data again.** Home Assistant (2024 and later; 2026.11 here) no longer has the restore data's `last_states`; reading it failed silently, so the day/night start-time conversion of this release (and the v0.24 comfort conversion) did nothing. They now use `async_get_stored_state()`, with the old dict as a fallback.

## [0.27.0] - 2026-12-04

### Added

- **Dashboard, room graph: the comfort band and hard limits for the past 6 hours too**, as they were then (the history of `sensor.wpo_comfort_target`), joined to the plan's band.
- **Heat into the house** (`sensor.wpo_radiator_heat`): what the radiators give the rooms now, from the radiator law on the heating water's temperature over the room (measured while the pump runs, carried on by the water model when it stands still). It differs from the heat pump's output after a start (the water warms first) and after a stop (the radiators keep giving while the water cools). The dashboard's heat chip shows it.
- **Hybrid docs: the extended ESPHome OpenTherm example** (by vajpeters, #1) as `docs/examples/esphome-opentherm-remeha.yaml` (mode mirror, the CH setpoint actually sent, PID diagnostics, separate hot-water and maximum-CH settings), and a Home Assistant automation that renews the request every minute.
- **Release check** (GitHub Actions): on every version tag and pull request, `manifest.json` must be valid JSON with the tag's version, and all tests must pass (suggested in #4, after 0.26.1 shipped an empty manifest).
- **Heat demand per day against the most the heat pump can give** (dashboard, *Advanced → What it learned*): per outdoor temperature the house model's steady heat to hold the comfort target over a day, as a band from a calm sunny day (80 W/m² daily mean sun) to a windy grey day (30 km/h, no sun), with the typical day (15 km/h, no sun) as a line, the heat pump's maximum without and with the alternative outdoor sensor (the learned capacity at the frequency limit of its expected reading, scaled down by the capacity table's ratio when the radiators need a warmer flow than the hours it was learned from; else the capacity table or the min/max settings), and what the radiators give at the maximum water temperature. A line above it says below which outdoor temperature the heat pump falls short over a day; in the graph three shades of blue mark where it falls short: on any day (darkest), on a typical day, and only on a windy grey day (lightest), on whole degrees. The maximum, the marks and the text follow whether *Use the alternative outdoor sensor* is on; with it on, the maximum without it is shown as a grey reference. New attribute `heat_balance` of `sensor.wpo_fit_status`.
- **Dashboard: fold-outs.** *House* (the room temperature, open by default) comes first; the other graphs are grouped in fold-outs, closed by default: *Weather*, *Price and cost*, *Heat pump*; *Costs & savings* is a fold-out inside *Price and cost*, *What the heat pump does now* one inside *Heat pump*; *Settings* and *Advanced* (what it learned, the model checks) are fold-outs below. All settings, the fine-tuning included, are in one *Settings* fold-out with a fold-out per group (comfort, what it may steer, electricity price, heat pump, second heat source, start and minimum load, planning). Each browser remembers which ones you opened. The tiles at the top became small chips on the right of the titles: room temperature and minimum on *House*, outdoor temperature on *Weather*, cost and saving per day on *Price and cost*, planned heat, water target and COP on *Heat pump*, and one key value on each lower fold-out. At the top, a row of chips (Mushroom) and a timeline instead of a paragraph: what the heat pump does now (frequency, electricity in, heat out, COP, heat into the house, flow, room and outdoor temperature), and a timeline from an hour back to 4 hours ahead (grey: measured heat and price; orange blocks: minimum load, blue: more heat, gaps: off, grey line: the price; kW on the left, ct on the right). The cheapest and dearest hours moved into *Price and cost*. The colour key and the forecast credits sit at the bottom of the fold-out they belong to. The table of the last frequency moves is a graph (*Frequency moves*: each move as a line from its start to its end frequency, blue down, orange up, the wanted frequency as a grey dash). Price axes in round steps (the timeline: three ticks on a 10-20 ct grid for the price and 0, half and a whole even number of kW for the heat; 0.20 €/kWh on the price graphs). Needs **expander-card** and **Mushroom** (HACS → Frontend).
- **Dashboard: pump flow graph** (l/min), below the flow temperature: measured, and what the pump steering is expected to set per quarter (`pump_lpm` in each plan step: the duty it would choose while heating, the lowest duty in an off step, 0 when the heat pump and its pump are stopped in off steps). The pump speed is not drawn separately: on the calibrated curve the flow follows it linearly.

## [0.26.2] - 2026-12-04

### Fixed

- **Hybrid in parallel mode never ran both:** with a boiler alongside, the heat pump was planned at its maximum output, which the warmer water made infeasible, so no step ever had both. The heat pump now gets its best output alongside the source.

- **0.26.1 did not load:** its `manifest.json` was empty (a release-script error), so Home Assistant skipped the integration. Update to 0.26.2 and restart.

### Added

- **A planned return temperature.** Each plan step has `ret`, the expected return over the step: its mean flow minus the heat pump's heat over the expected pump flow (the duty the pump steering would choose, else your duty on the calibrated curve, else the pump flow measured now). For the dashboard only; the plan doesn't use it.

### Changed

- **Dashboard, flow graph: one planned water line and a planned return.** *Flow (plan)* and *Radiator water (plan)* were the same quantity (the model's loop water) at two moments; they are now one line, *Flow (plan)*, the mean over each quarter like the measured 15-minute averages, which goes on through off steps as the water cools. *Return (plan)* is new, next to the measured return.
- **Dashboard: taller graphs on a phone.** Below 700 px wide every graph is 1.4× as tall (ApexCharts `responsive`), so the narrow charts are easier to read; on a wider screen nothing changes. The flow graph's legend no longer lists the running bands (explained in the note above the graphs) and uses a smaller font on a phone, so it no longer squeezes the graph.

## [0.26.1] - 2026-12-04

### Changed

- **Frequency control is the default** (*Control by* = `frequency`) for new installs. With the water target alone the heat pump chose its own power and delivered 5–8 % more than planned above minimum load; frequency control holds the planned frequency. An existing install keeps the choice it has (the setting is restored), so nothing changes on update; switch *Control by* to `frequency` to use it.
- **New defaults from the developer's running setup**, also for new installs only (existing installs keep their values): *Max planning horizon* 48 h (was 24; without a price forecast the plan still ends at the last known price), *Apply fit automatically* on (a fit is applied only when its 24-hour simulation error is at most *Max fit error*), *Min on time* 15 min (was 30; with the start-ramp hold and the live min on/off guard shorter runs no longer cause false starts; *Min off time* stays 15), *Room temperature filter* 0.5 (was 0.25).

## [0.26.0] - 2026-12-04

### Changed

- **The house model: the radiators' heat and a daily profile.** The house fit now gives the room, while heating, the radiators' output from the measured flow (the emitter law) instead of the heat pump's heat, which goes into the water first; this matches the plan's water node. And the internal gains get a daily profile (24 and 12 h harmonics, four new fitted parameters *Model internal gains, daily profile*): here about +0.7 kW around 15:00 and −0.7 kW around 03:00. Walk-forward on five periods (60 heating days, a forecast from every hour of each test day) the room error 3/6/24 h ahead went from 0.114/0.140/0.197 to 0.112/0.130/0.177 K; this season at 24 h from 0.255 to 0.220. Tested and not used: a smoothed outdoor temperature (worse at 24 h), wind² (worse), a fixed running overhead in the electricity (worse).
- **The COP no longer counts the sun at the outdoor unit.** The sun warms the heat pump's own outdoor sensor, not the air through its coil: the frequency limit (which goes by that reading) keeps the sun shift, the COP uses the spot and the wind only. On sunny hours the electricity came out 3-6 % above the model with the sun shift and 1-4 % without; the daily error 2.63 → 2.60 % (winter 24/25) and 3.16 → 3.10 % (this season).
- **Capacity tables for 39 outdoor units** (was 7): besides the J series now the H generation (monobloc MDC, split UD..HE5/HE8, T-CAP UX/UQ, T-CAP monobloc MXC..H), the J T-CAP monobloc (MXC09J3E8, MXC12J9E8), the K split (UDZ03/05/07/09KE5) and the L split with R290 (WDG05/07/09LE5), extracted from the service manuals by `tools/extract_capacity_tables.py` (the 7 J tables came out identical). Models that are physically the same machine share one COP curve over the output: same refrigerant charge and compressor, and tables that agree.
- **No start or stop in a step that has already begun.** A plan made during a step (the first plan after a restart, a catch-up) keeps the heat pump on or off in that step; it starts or stops only on a quarter hour. On 3 December the first plan after a restart arrived at 22:49 with "on" for the step from 22:45: the compressor ran 4 minutes.
- **Split J heat pumps get the series COP curve too:** WH-UD03JE5 and UD05JE5 are one machine (0.9 kg R32), UD07JE5 and UD09JE5 another (1.27 kg), as the monobloc MDC05/07/09 are (1.3 kg each). Per condition their table points now form one COP curve over the output, as for the monoblocs.
- **The COP always comes from the table when the heat pump has one**, with the corrections the fits add (low-output gain, the measured slope above 3 °C, the air at the unit, humidity). The setting *COP source* is removed (the entity is cleaned up): its default was the fitted Carnot model, which predicted the daily electricity worse in every tested period. The fitted model stays as the fallback for heat pumps without a table.
- **Hybrid: the source *Boiler active*** (optional): a sensor that shows when the boiler really heats (OpenTherm flame or modulation, boiler power, or a 0/1 template sensor with a state class). Hours with it above 0 are left out of every fit, and the live bias correction and room filter pause while the boiler heats without a plan for it. In `shadow` mode, or with the boiler on its own thermostat, the house fit could otherwise find no physical solution (issue #2).
- **A rejected house fit says why**: which coefficient failed and its value, the hours used and how many had heat, the ranges of room, outdoor and heat, and a hint when another heat source is likely (also as `house_diag` on `sensor.wpo_fit_status`). New: [docs/troubleshooting.md](docs/troubleshooting.md).
- **Dashboard:** a chart of the flow temperature (measured flow and return, the planned flow and the water in the radiators) below the compressor frequency. With *Hybrid* on (and only then): a chart of the planned heat by source, the boiler's recommendation now with its water temperature, the planned cost per day split into electricity and gas with m³, and the boiler settings (issue #1).
- **The heating water in the model.** The water in the heating loop and the radiators is a node with its own heat capacity (*Model heating water heat capacity*, about 0.2 kWh/K here), learned from all 5-minute data: the water is simulated along the whole series with the measured heat and the capacity chosen that fits the flow temperature best (here 0.115 kWh/K; the flow error over a week of heating 1.28 → 0.67 K, the electricity in the first hour after a start +5.3 → +1.5 %). The heat pump heats the water; the radiators give the room heat by the emitter law; the COP is read at the actual flow temperature. So the cheaper electricity of a warm-up from a cooled loop (measured: 7 % less than the old model in the first hour after a start), the heat the radiators still give after a stop (most of it within about 40 minutes) and the slower flow after a change of output all follow from the physics. The plan carries the water as a state; live it is the measured outlet − room while the pump runs, and carried on by the model while it stands still. The drop after the heat stops is fitted with the water node (here 0.34 K).
- **Continuous heat in the plan.** Per state the plan searches the best heat between minimum load and maximum instead of choosing from fixed levels, so it no longer alternates neighbouring levels and needs no averaging afterwards: the calm step and the setting *Heat output levels* are gone (the entity is cleaned up). On a 48-hour case the plan was faster than with 16 levels.
- **A slow plan starts earlier.** A scheduled replan that took longer than 45 s starts a tick (5 minutes) earlier the next time, so it is ready on the quarter hour; until then the previous plan's step stays in force. On 3 December a plan of about 3 minutes arrived at 20:17:46 for the step from 20:15, which shortened that off step to about 10 minutes.
- **The drop after the heat stops.** The room reading falls faster in the first hour after the heat stops than the house model says (about 0.2-0.3 K here) and comes back over hours. The drop is now a fitted parameter (*Model drop after the heat stops*), learned from all 5-minute data in the fit window: net heat where recorded, HeishaMon × ratio before; every off block of at least *Min off time* after at least *Min on time*, followed for 3 hours past the restart; at least 3 blocks; below 0.05 K it is 0 (a house without the effect: the plan skips the state). The plan carries it as a third state, and the bias correction and the room filter no longer take it for bias. Starts showed no effect of their own. Room forecast from the start of an off block (2-3 December): 0.16 → 0.04 K after 3 h.
- **No more cost per compressor start.** The setting *Cost per compressor start* is removed (its entity is cleaned up); *Min on time* and *Min off time* are what limit the switching.

- **Building mass in the house model.** The room air and furnishings (*thermal mass*, now about 20 kWh/K instead of 33) exchange heat with the structure through a new fitted *building-mass coupling* (`number.wpo_p_mass_coupling`, about 3 kW/K); the structure's temperature is the room temperature smoothed over 12 hours, from the statistics at start-up and the readings after. It replaces the previous hour's heat in the fit. Walk-forward the room error 24 h ahead fell 0.30 → 0.19, 0.34 → 0.17 and 0.28 → 0.23 K (autumn 2024, February–April 2025, this season), and at 3 and 6 h too. The plan simulates the structure exactly along the chosen steps (`t_mass` per plan step); its backward pass reads it along the previous plan's room path. After updating, run *Fit now* and apply it: the thermal mass changes meaning.
- **COP above 3 °C:** the table's 7 and 25 °C rows (rating and summer full-load points) are replaced by the measured 4.6 % per K from the 3 °C row (up to 16 °C). Daily electricity error 3.9 → 3.1 % and 4.6 → 3.9 % in two winters, hour-to-hour 9–15 % better.
- **The air at the outdoor unit:** the COP table is now read at the temperature of the air the unit draws in, not the weather station's: station + offset + a sun shift + a wind shift, learned on the same 60-day window from the heat pump's own outdoor reading against the station, over every hour (about 1100-1300 per window; hours with the alternative sensor fully on and hours with a jump inside them are left out). Measured here: +0.3-0.8 K, +0.2-0.4 K per 100 W/m² sun, −0.5-0.8 K per 10 km/h wind. Walk-forward the daily electricity error was 2.91 / 3.64 / 3.42 % and the hour-to-hour 5.44 / 4.69 / 5.79 % (two winters and this season), as good as or better than a fitted sun / wind COP factor, which needed many sunny running hours and fell back to fixed values at the start of a season. The forecast carries sun and wind. The hours with the alternative sensor on fit its own reading the same way (about −5 K here): the plan predicts the heat pump's reading, and so its frequency limit, from the two, instead of a live 6-hour average. New fitted parameters `number.wpo_p_air_*` and `number.wpo_p_alt_*`; `p_cop_sun` / `p_cop_wind` are gone. The 5-minute research history also records the heat pump's outdoor reading and the alternative sensor's judged state (for later study; the fits use the hourly statistics).
- **Off steps cost the water pump's 28 W** (`off_kw` in `settings.yaml`), so the plan's electricity totals are right.

### Added

- **Forecast log.** Once an hour a snapshot of the weather forecast (48 h ahead: temperature, wind, sun, humidity) next to the measured outdoor weather goes into `wp_optimizer/forecast_log_<entry>.jsonl` in the config folder, kept 90 days. It is the data for a correction of the forecast from the latest measurement that fades with lead time (how fast, and any lasting offset of the forecast against your station, are to be fitted from it). Local only.
- **Dashboard: when it runs, behind the price, outdoor temperature, COP and flow graphs.** Shaded bands: grey where the compressor ran (measured, per 15 min), blue where the plan runs it, orange where at minimum load; the same colours as the heat graph.
- **Dashboard: cost per hour, below the price.** Blue: the plan's cost per step in € per hour (electricity, and gas with a boiler), so you can see where the money goes and why it runs when it does. Grey: the measured electricity cost of the last 6 hours, the electricity meter (*sensor.panasonic_heat_pump_s0_watt_1*) times the all-in price, per 15 minutes.
- **Day/night transition.** A new setting *Day/night transition* (minutes, 0 by default: the old step) lets the night reduction set in and wear off gradually: linearly over that many minutes, centred on the night and day start times. The hard minimum follows; the maximum is unchanged.
- **Hybrid: a gas boiler as a second heat source (test version, [docs/hybrid.md](docs/hybrid.md)).** Switch *Hybrid: a gas boiler as a second heat source* (off by default), with gas price (€/m³), boiler efficiency, minimum and maximum output, highest boiler water temperature, calorific value (expert), *may run at the same time* (off: one at a time) and *takes a water temperature* (off: an on/off boiler at its maximum). The plan chooses per step between heat pump, boiler, both or neither over the whole horizon, with the boiler held to the same minimum on and off times as the heat pump; boiler heat costs gas price / (calorific value × efficiency) per kWh. Outputs to wire to your own boiler controller: `sensor.wpo_boiler` (on/off, unknown without a plan), `sensor.wpo_boiler_water_temperature` (from the emitter model for the planned heat), `sensor.wpo_boiler_heat`; gas m³ and cost per day on `sensor.wpo_plan_cost`. The boiler's heat is not measured: the live bias correction adds its planned heat, and hours with it on are left out of the fits. Requested in issue #1.
- **Stop in off steps** (*Stop the heat pump and its pump in planned off steps*, on by default, mode on): the Panasonic keeps its circulation pump running while it is switched on, also with the compressor stopped, and that water loses heat in the outdoor unit and the outside pipes. In a planned off step, once the compressor has stopped, the heat pump is switched off (new source *Heat pump on/off switch*, HeishaMon SET1, found automatically), and on again 3 minutes before the next heating step or earlier for test mode, a pump calibration or the switch turned off; without a valid plan only after 15 minutes without one (after a restart the first plan takes a few minutes). Only what it switched off itself is switched on again, and never with a hot-water tank (new source *Hot-water tank installed*, TOP100). Off steps are then priced at the idle unit's 7 W instead of 28 W.
- **Pump duty: calibration and steering.** New sources *Max pump duty* (HeishaMon SET15) and *Pump speed* (TOP65), found automatically. The button *Calibrate the pump* measures, during the next planned off block long enough for it (mode on, about 37 minutes), what the max pump duty does on your heat pump: 10 duties around yours, speed, flow and electricity each, then your duty again (it stops and sets yours back when the compressor starts, hot water or a defrost begins, and after a restart in between). The switch *Steer the pump duty* (on by default; nothing happens before a calibration) then sets the lowest duty during planned off steps and, while heating, the duty with the least pump plus compressor electricity for the planned heat (the compressor's extra watts per K warmer water from the COP table); without an electricity meter with watt resolution, the duty for a fixed ΔT (*Pump: ΔT to aim for*, 3.2 K). Never below *Pump: minimum flow while running* (10 l/min); hot water, defrost and test mode keep your duty. On the developer's WH-MDC05J3E5 the pump follows the affinity laws (flow ∝ speed, watts ∝ speed³ + 5 W): 12 W less during off blocks, 1–8 W while heating. New sensor `sensor.wpo_pump` with the curve and the calibration. See [docs/pump-duty.md](docs/pump-duty.md).

- **The alternative outdoor sensor is switched by the wanted frequency** instead of per plan step at 4 kW or more: on only when the wanted frequency (now, or in the plan's next 15 minutes) is above the limit the heat pump applies at its reading without the sensor (judged 1 K warmer near a step), and only when the sensor reaches a higher step; once on, it stays on while needed within the next hour and at least an hour. Before, 23 of 32 on-periods in a week were shorter than 30 minutes; replayed on the last days the new rule gave 6 periods of 61-93 minutes. The setting *Alternative outdoor sensor on above* (`number.wpo_alt_above_kw`) is removed.

- Service **`wp_optimizer.set_pump_curve`**: the pump curve from points measured by hand (duty, rpm, l/min, W), instead of the automatic calibration.

### Fixed

- **The price forecast with *Price already includes tax and VAT* on.** The stroomvoorspeller.nl forecast is a spot price without taxes; it was only shifted to the level of the known prices by the hours both cover, and in the morning (known prices end at midnight, the forecast starts there) there are none: the forecast hours went into the plan without taxes, far too cheap. With that switch on it now gets the markup, energy tax and VAT settings, as the known prices do with the switch off. And it is an absolute forecast: the level shift against the known prices is gone (with the setting `forecast.price_min_overlap`).
- **Dashboard: room, water and comfort band at the end of each step.** They are states at the step's end (the band is checked there), but were drawn from the step's start, so a night start at 21:30 showed at 21:15. Now drawn one step later, by the plan's own step length (the water line had a fixed 15 min).
- **A reconnecting HeishaMon no longer counts as a stop.** At an HA restart the compressor reading was briefly unavailable; that counted as a stop, the min off guard sent *off* for a moment and the Panasonic really stopped (4 Dec 11:00). A missing reading now leaves the running state as it was, and stops seen in the first 2 minutes after the integration starts don't arm the min off time (as starts already didn't arm the min on time).
- **After a restart the last plan keeps steering until the first new plan.** The fit and the first plan take about 10 minutes after a restart (the room average settles first). Until now the heat pump kept its last target that whole time, without control: on 4 December it ran 4 minutes on an old target and stopped itself. Each new plan is now stored, and after a restart it is restored if it is not stale (*Plan counts as stale after*) and covers the current quarter hour. The plan status says so ("restored plan from 08:58 in use; ...").
- **Min on time and min off time are hard limits on the heat pump itself.** A compressor that started less than *Min on time* ago keeps running at minimum load, and one that stopped less than *Min off time* ago stays off, whatever the plan says. The plan respected them already, but from the heat pump's state when it started computing, minutes before it arrived: on 4 December at 08:26 and 08:30 a plan begun with the compressor still off stopped it 46-55 seconds after a start the previous plan had ordered. The target's reason and the attribute `guard` of `sensor.wpo_water_target` say when the limit holds. A compressor already running when the integration starts, and hot-water runs, do not count.
- **During the first plan after a restart the status says it is computing** ("start-up: computing the first plan (2-5 min)"), instead of an old "the room temperature settles (1 min)" for minutes.
- **No more false starts during the heat pump's start ramp.** After a start the Panasonic ramps to about 35 Hz on its own, and the outlet rises about 4 K a minute. The frequency control aimed the target below the outlet to bring the frequency down to minimum load, so the outlet ran 5 K above the target and the heat pump stopped itself after 55 seconds, again after every 3-minute restart delay (4 December from 08:00, with the water still at 26 °C after a short stop). During the ramp the target now stays at the hold of the current outlet, at most *Hold: target below outlet* under it. The ramp counts at least 1.5 minutes, then as long as the outlet rises at least 0.5 K a minute, at most 5 minutes; once over it stays over until the next start (the outlet reads in 0.25-0.5 K steps), and the frequency control takes over.
- **The house fit no longer fails without wind history.** A wind source without hourly statistics (newly set up, or a sensor without `state_class`) made every wind reading 0, so the wind column of the regression was all zero and the fit reported "no unique solution (an input does not vary)". An input with no history is now left out (its coefficient 0) with a note in the fit status. Reported in #2.
- **Replans no longer pile up after a restart.** Until the first plan, every change of the room temperature queued a replan (the room listener meant for a room sensor coming back). A restart (12 minutes without a plan) queued dozens, which then ran back to back for hours, about every 4 minutes; successive plans could contradict each other on the next step (3 December 23:12-23:18 the heat pump was switched on, off and on). Now the listener only replans after a plan failed for want of the room temperature, and while a plan runs at most one more waits.
- The plan status during start-up says what it waits for (the room temperature settling, then the first fit) instead of a minute count that stood still for several minutes.
- **Warm-up after a start.** With the heat pump and its pump stopped in an off step the loop cools (to about 23 °C); after the start the minimum-load / frequency control aimed below the outlet during the compressor's start ramp, and the heat pump stopped after a minute (three times on 3 December). Now, for 15 minutes after a start, the target is at least 25 °C (the higher of 25 °C and the normal target).
- **The plan's maximum output no longer jumps near a frequency step.** The heat pump limits its frequency by its outdoor reading in whole degrees; near a step a forecast 0.1 K warmer or colder swung the plan's limit between 35 and 47 Hz (4.6 and 6.3 kW, seen on 3 December 15:00-16:00 with the alternative sensor's expected reading at 4.5 °C). The plan now counts on a step only half a degree inside it.
- **The fit uses one heat scale for the whole window.** With *Heat measurement for the fit* on `auto` it used HeishaMon's own heat until the integration's net heat (flow × ΔT, what it sees live) had 120 hours, and then only those hours. HeishaMon's heat reads 3-6 % lower here, so the plan expected about 5 % less heat per Hz and at minimum load than measured (2.92 against about 3.1 kW). Now: the net heat where recorded, and before that HeishaMon's heat × the ratio of the two over the hours with both (here about 1.05; at least 24 hours, else × 1).
- **Much less load on the recorder and on open dashboards.** The water target sensor wrote a new state with every heat-pump reading (about 1400 an hour, 1.7 KB each), because its diagnostics (frequency estimate, check clock, minutes since start…) changed every time; the sensor-health and defrost sensors did the same for a minute counter and the deice rule's live values. The 54-hour frequency chart read the wanted frequency from that sensor's history: about 110 MB per page load for one line, and the browser could grow to many GB. Entities now write a changed state at once, but changed attributes only every 30 seconds; the fast diagnostics are no longer recorded; and the charts use two new small sensors, `sensor.wpo_freq_wanted` and `sensor.wpo_freq_estimate` (to 0.5 Hz).

## [0.25.0] - 2026-12-03

### Changed

- **One COP table for the J monobloc series and a low-output gain on heat output.** The WH-MDC05/07/09 J3E5 are one machine with a different maximum frequency, so their three tables are combined into one COP curve over the heat output per outdoor and water temperature (above about 5 kW the 07/09 points: about −3 % per kW in mild weather, flat in the cold). Below the smallest point the fitted gain is now 1 + a·(1 − q / q_ref) on the planned output instead of a bonus on (45 − Hz)/45, fitted with each hour's output from its measured frequency. One model for owners of all three variants; the variant only sets the maximum output. On the developer's data the gain (0.14) gives the same slope below 5 kW as the tables above it. After updating, run *Fit now* and apply it: the gain is fitted anew (its meaning changed).
- All tunable values (thresholds, time limits, windows, fit and control settings) and the definitions of the settings (name, range, step, unit, default, icon) are now in one file, `custom_components/wp_optimizer/settings.yaml`, each with a short explanation. Behaviour is unchanged. The file is replaced on every update, so personal values belong in the setting entities in Home Assistant, not in this file.
- **Humidity in the COP.** The service-manual COP table is now read at an *effective* outdoor temperature: the real one plus the wet-bulb temperature at the actual humidity minus the wet-bulb at the table's rating humidity (85 %). Humid air gives the evaporator latent heat, so the heat pump does better in humid than in dry air at the same temperature (on the developer's heat pump the outdoor pipe ran 1.5–2 K warmer in humid air at the same temperature and frequency). It applies at every temperature, also when the moisture freezes on the coil: a fade-out below a frost line predicted worse in every test. No fitted parameter. Walk-forward on two winters and this season it predicted the hour-to-hour electricity 3–6 % better, at the same daily accuracy. The low-speed bonus is fitted against the table at the same effective temperature.
- `sensor.wpo_defrost_advice` (*Defrost (deice rule)*) now only shows the service manual's deice rule at the real outdoor temperature (`defrosting`, `now`, `not needed`), which *Steer defrosts* enforces. That is what matters with the alternative outdoor sensor: the heat pump judges the rule at its lowered reading and would defrost too late.
- **Defrosts are no longer priced in the plan.** Tested on three winters of daily electricity, the COP model without any defrost cost was within ±1.5 % on days with 3 or more defrost hours; adding the defrost cost made those days 10–11 % too expensive, because the humidity gain while running cancels it. Defrost hours stay out of the COP fit and the start-up profile (now from the hourly statistics only).
- Code split into smaller modules (forecast, planning, fitting, live control, test mode, fit, linear algebra); no change in behaviour.

### Added

- **More price sources:** ENTSO-e (`prices_today`/`prices_tomorrow`), GE-Spot (`today_interval_prices`/`tomorrow_interval_prices`), EPEX Spot (`data`, already worked) and Energi Data Service (`raw_today`/`raw_tomorrow` with `hour`), as in the Tessera electricity price plugin. They are found automatically. A slot in more than one list counts once, and the last slot of a 15-minute list now ends after 15 minutes instead of an hour. Energi Data Service's Carnot forecast is not read as a price.
- New optional source **Outdoor relative humidity** (history and now). Found automatically with a KNMI or Buienradar integration (an enabled sensor is preferred over a disabled one); without it the weather entity's humidity is used live.
- The Open-Meteo forecast includes relative humidity; plan steps carry `rh`.
- Dashboard: a **Humidity** chart (measured and forecast) below the wind chart.
- Entities a newer version no longer provides are removed from the entity registry at start-up (now: `sensor.wpo_next_defrost`, `sensor.wpo_defrost_model`, `sensor.wpo_defrost_rate`, `number.wpo_frost_cop_loss`), instead of staying as "no longer provided".
- The integration's own 5-minute research history also records outdoor humidity, compressor frequency, outdoor pipe temperature and defrosts (kept 180 days). Older rows stay readable.

### Removed

- The defrost model and everything around it: the expected defrosts and their cost in the plan, the planned (early) defrost advice, the defrost recording and replay, `sensor.wpo_defrost_model`, the setting *COP loss per hour since the last defrost* (`number.wpo_frost_cop_loss`), the optional *Separate force-defrost control* source, and the dashboard's defrost tiles, text and defrosts-per-outdoor-temperature bars.
- `sensor.wpo_next_defrost` (the estimated minutes to the next defrost) and its dashboard tile. It extrapolated the outdoor pipe temperature in a straight line, but the pipe stays flat for about 70 % of an interval and drops almost entirely at the end, so the estimate was off by hours.

### Fixed

- Dashboard: the wanted frequency in the 54-hour frequency chart is drawn as it changed, like in the 2-hour chart, instead of as a 15-minute average drawn from the start of each quarter (which showed its steps up to 15 minutes early and smaller, so the two charts did not align).
- Dashboard: the measured lines of the 54-hour charts (outdoor, sun, wind, humidity, heat, electricity, compressor, room) are 15-minute averages drawn as steps, so each quarter's average covers the same 15 minutes as the plan step beside it. Drawn as a sloping line through the start of each quarter, they ran about 7.5 minutes ahead of the plan.
- **Frequency control: no more small bumps before a rise.** (1) An aimed target, or a search for the heat pump's check moment, is kept while the frequency still to go is more than 0.5 Hz: the 1 Hz jitter of the frequency reading made the controller drop and re-send it (after a restart on 3 December the target toggled 32 ↔ 34 six times in 100 s, and the toggle that met a check gave +3.5 Hz instead of +1). A small search push up (under 1.75 K) is held instead of switched on and off. (2) A rise of at most 2 Hz is pushed at most +1.5 K: measured, +1.5 K gave 0 to +2 Hz, while +1.75 K gave anything from 0 to +5 Hz (on 3 December +5 Hz, then a correction of −5 Hz). Without a close enough target the normal choice follows after 3 minutes. (3) The learned check clock is stored and restored after a restart of Home Assistant. (From 0.25.0.dev14 it survives the first seconds after the restart, when the frequency reading is still unknown: that was taken for a stopped compressor and forgot the restored clock.)
- **Frequency control: the check clock is no longer thrown off by the tail of a slow step.** A step comes in one reading at a time over up to 30 s; on 3 December the last reading of a step, 31 s after its start, counted as a new step and moved the clock by half a minute. The next two aims missed their checks, the clock was forgotten, and the search that followed overshot by 3 Hz (26 → 20 Hz, 23.6 wanted). Readings within 45 s of a step's start now belong to it, and an unaimed step far off a known clock only moves it when the next one agrees. An aimed target dropped just after its check (the wanted frequency changed) still counts as a move when its step shows, so it is not chased straight back (that morning 27 → 31 → 27 Hz within a minute).
- While the defrost state is unknown (the HeishaMon switch unavailable), the ΔT sensor offset, the check clock and the heat-per-Hz correction no longer learn, as the water target already held still. Before, they treated an unknown state as "no defrost".

## [0.24.7] - 2026-12-02

- **One fit window** for the house and the heat pump: the last 60 **heating days** (*Fit window*, now counted in heating days). At the start of a season it reaches back to last spring's heating days without the summer; mid-season it is the recent weeks. In walk-forward tests with 30–180 heating days the house model was the same for 30–120, the heat pump best at 60–90; a year predicted this season's electricity 3–7 % high.
- The minimum output must agree with the heat per Hz at the minimum frequency; an implausible fit (it came out 0.5 kW too low, shown as 16 Hz) is replaced by that line. Plan steps at minimum load show the minimum frequency.
- Includes v0.24.6 (defrosts below the coldest recorded temperature).
- After updating: set *Fit window* to 60 if you had changed it (it is now counted in heating days).

## [0.24.6] - 2026-12-02

- Fix: below the coldest recorded outdoor band (here −6 °C) the defrost models predicted no defrosts at all, so the plan counted no defrost costs in real frost. The coldest known rate is now kept; warmer than any recorded band there are still none.

## [0.24.5] - 2026-12-02

- The house model is fitted on a year of **heating days** (days with at least 1 hour of heating; *Fit window* default 365 days). A summer without heating behaves like a different house: plain 28/56-day windows predicted the room more than 1 K off a day ahead at the start of the season. Tested walk-forward over the season start and the last 4 weeks: as good as the best window mid-season, good from the first day of the season, steadiest parameters.
- Applying a fit no longer resets the model bias (in a replay, keeping it cut the 6-hour room forecast error from 0.138 to 0.123 K).
- The defrost history replay uses at most 30 days.

## [0.24.4] - 2026-12-02

- Test mode can now test the frequency control itself: set *Test mode: frequency to steer to* (`number.wpo_test_freq`) above 0 and the integration steers to that frequency, ignoring the plan's heat, with test mode's safety (time limit, room range, stop rule). 0 keeps the old behaviour (send the test water target).

## [0.24.3] - 2026-12-02

- Frequency control: aimed targets are judged by their worst case over the outlet readings of the last minute. At low load the reading jumps by 0.5 K, and an aimed +1.75 K could become +2.25 K at the heat pump's check (+6–8 Hz instead of +2). A target that can end up more than 1 Hz worse than not moving is not sent.
- After a step, a move the other way needs the frequency 4 Hz off for 3 minutes: no more 19 ↔ 27 Hz zigzag every minute.
- The search target (clock unknown) no longer flickers with each outlet reading.
- Simulator scenario with a jumpy outlet sensor.

## [0.24.2] - 2026-12-02

- The live models (bias correction, room filter, heat-per-Hz correction) use the calculated heat (pump flow × ΔT), with HeishaMon's heat sensor only as fallback. HeishaMon's sensor reports a defrost's reversed run as positive heat, about 0.7 kWh of phantom heat per defrost.
- Whether the heat pump is on at the start of a plan comes from the compressor frequency.
- The check clock learns from steps 5 minutes after a compressor start instead of 10 (the start ramp ends within 2–4 minutes). A defrost stops the compressor twice, so its restart counts as a start too.
- Docs: the defrost sequence and the heat sources.

## [0.24.1] - 2026-12-02

- Comfort target, free band and hard limits can be set in steps of 0.01 (e.g. target 21.25 with free band ±0.25 for 21.0–21.5).

## [0.24.0] - 2026-12-02

**Comfort band and room filter** (includes v0.23.0's heat-per-Hz fit)

- Comfort is now a **target** with a **free band** (± 0.3 K, no penalty) and **hard limits** (± 0.5 K). Between them the penalty grows smoothly to its full slope at the hard limit, so small deviations are corrected slowly at a cheap level instead of with a burst at full power. At night only the lower side drops by the **night reduction**, so the free band widens downwards and pre-heating stays possible.
- Settings from before (day/night minimum, maximum) are converted once: the old band becomes the hard limits (21.0–22.0 → target 21.5, free 21.2–21.8, hard 21.0–22.0; night hard minimum 20.5). *Planning margin* and *Comfort cost* are removed.
- The plan starts from a **filtered room temperature**: a model prediction with the delivered heat, moved 25 % of the way to the reading per 15 minutes (*Room filter*, 1 = raw). `sensor.wpo_comfort_target` shows `room_reading` and `room_estimate`.
- Dashboard: free band green, soft zones orange, hard limits as red lines; new settings in the Comfort card.
- Closed-loop simulation on real prices and measured sensor noise: 4 instead of 8–12 jumps of more than 1 kW a day, no 6 kW bursts, about 5 % less electricity.

## [0.23.0] - 2026-12-02

- Heat per Hz fitted with an offset: heat = hz_c + Hz·(hz_kw0 + hz_kw1·T_out). Heat per Hz now falls as the speed rises, which removes most of the speed-dependent error (Hz bias at 19–24 Hz +0.45 → +0.06, above 38 Hz −1.6 → −0.3 on 562 hours). Falls back to a line through zero when the hours span less than 8 Hz.
- New fitted parameter `p_hz_c`; the wanted frequency, the planner's Hz estimate and the low-load COP bonus use the same curve.
- The three heat-per-Hz correction bands are replaced by one slow drift correction, which restarts at 1 when the fitted line changes.
- target.py docstring describes the check-aware controller; unused push-controller settings removed.

## [0.22.1] - 2026-12-02

- With the check moment unknown and the outlet at x.25, the search could find no target below the outlet and held instead of lowering (seen live: 35 Hz while the plan asked for minimum load). The search may now go 2.25 K below the outlet (still well inside the 3-minute stop rule).
- Steps of a compressor that was already running when the integration started now date the check at once, not after 10 minutes.

## [0.22.0] - 2026-12-02

**Frequency control timed to the Panasonic's own controller.** Identified with the test mode: the heat pump looks at water target − outlet once per ~59.9 s and only then changes its frequency (dead band −1.25…+1.0 K; about +3 Hz at +2 K, +6…8 Hz at +2.25…3.5 K, −2…4 Hz at −1.5…−2 K, −6…8 Hz at −2.5 K).

- Between checks the target stays inside the dead band; for a move, one aimed target from 14 s before a check until 12 s after it, chosen from the measured step table. One step per minute, up to ~7 Hz; never the fast route (≥ ~4 K, which restarts the heat pump's clock); a target below the outlet lasts under 30 s, so the stop rule never completes.
- The check moment is learned from the heat pump's own steps (`check_clock` on `sensor.wpo_water_target`); timers fire exactly when the aimed target is due and ends.
- Replaces the continuous-model controller (its learned scales are no longer used).
- Test mode: the more-than-2-K-below safety is latched until the gap is back within 1.5 K (the outlet's 0.25 K steps flipped the target).
- Dashboard: the frequency-control card shows the check clock.

Checked in closed loop against a simulated Panasonic (`tests/test_checkctl.py`).

## [0.21.4] - 2026-12-01

- Test mode now simply sends the water target you set (number.wpo_test_target), at once and without a new plan, so controllers can be tried from outside; the safety limits and automatic switch-off stay in the integration. Replaces the test frequency / gap of v0.21.3.

## [0.21.3] - 2026-12-01

- Test mode for identifying the heat pump's response: steer to a set frequency, or hold a fixed target relative to the outlet as a step input, with safety limits and automatic switch-off.

## [0.21.2] - 2026-12-01

- The heat-per-Hz correction of frequency control is learned per frequency range (around 22, 31 and 42 Hz, interpolated in between), so a correction learned at full power no longer shifts the wanted frequency at low power.

## [0.21.1] - 2026-12-01

- A refinement of the water target while holding is sent at most every 15 seconds instead of every minute, so the hold keeps up with a fast-rising outlet after a climb.

## [0.21.0] - 2026-12-01

- Model-based frequency control. The Panasonic's own frequency controller was identified from a week of 5-second data: a dead band of −1.25…+1.0 K around the outlet, outside it a steady frequency change proportional to the gap, no delay. The integration now estimates the real frequency with a Kalman filter (no averaging lag), plans each move from the model to take about a minute, stops it on time, and learns the model's speed from every move. Tested in closed loop against a simulated heat pump, including one 0.6× and 1.5× as fast as the model.

## [0.20.3] - 2026-12-01

- Frequency control, after a live test: one 30-second frequency mean; the controller keeps its own state (moves and pulses survive a postponed change); the one-change-a-minute limit only for refinements while holding; a push that grows with the distance to go (2–5 K, stronger above 30 Hz) and steps down as it gets closer; stopping on a 30-second-ahead projection; lowering pulses of 2 or 3 K; and a move log (recent_moves) to tune it.

## [0.20.2] - 2026-12-01

- Frequency control lands within about 1 Hz of the wanted frequency: it starts moving on the 1-minute mean (more than 2 Hz off) and stops on the 20-second mean (within 1 Hz). Stopping a move is not delayed by the one-change-a-minute limit.

## [0.20.1] - 2026-12-01

- Frequency control: a change to the next plan step's frequency starts half the ramp time before the step (at most 3 minutes), so the ramp is centred on the quarter hour and each quarter gets about its planned energy.

## [0.20.0] - 2026-12-01

- New setting *Control by*: `water_temperature` (default, as before) or `frequency`. With frequency control the planned heat becomes a wanted compressor frequency (fitted heat per Hz, slowly corrected by measured heat), and the water target steers to it using the Panasonic's dead band: outlet + 2 K to speed up, the 2-minute step-down pulses to slow down, the outlet in whole degrees to hold. At most one target change a minute. Both modes now decide on the one-minute mean frequency, so a reading alternating between two values no longer flips the target.

## [0.19.6] - 2026-12-01

- Learning runs once a day when the next day's prices arrive (and at start-up), or after 36 hours without new prices. The *Fit day* and *Fit time* settings are removed.

## [0.19.5] - 2026-12-01

- Minimum load: from 2 Hz above the learned minimum frequency the water target steps down to 3 K below the outlet in pulses of at most 2 minutes, with 1 minute at the hold in between, so the heat pump reaches its minimum frequency quickly without the 3-minute stop rule completing.

## [0.19.4] - 2026-12-01

- Keeps its own 5-minute history for model research (up to 180 days, ~10 KB a day, in .storage), independent of the recorder's retention. `sensor.wpo_fit_status` shows how many days it holds.

## [0.19.3] - 2026-12-01

- The plan is made 30 s before each quarter hour (xx:14:30, ...) and starts at the next step; its first water target goes out exactly on the quarter hour.
- Open-Meteo and the price forecast are fetched as part of every plan (the price forecast with a conditional request, so it is only downloaded when it changed).

## [0.19.2] - 2026-12-01

- Open-Meteo and the stroomvoorspeller.nl price forecast are fetched once an hour at xx:59, just before the plan at xx:00:30 (24 calls a day each, well within their limits).
- Attribution for both data sources in the README and dashboard.

## [0.19.1] - 2026-12-01

- Comfort is set with three values: *Day minimum*, *Night minimum* and *Maximum* (defaults 21.0 / 20.5 / 22.0 °C). The old *Day target*, *Night target* and *Comfort band* entities become unavailable and can be removed.
- The target-weight setting (*Comfort cost below target*) is now an expert setting.
- Includes 0.18.4 (replans on the quarter hour).

## [0.19.0] - 2026-12-01

- Comfort is now one *Target temperature* and *Comfort band*. At night only the band minimum drops, by the new *Night: lower the band minimum by* (default 0.5 K); the maximum stays. *Night target* is gone (its entity will show as unavailable and can be removed).
- Includes 0.18.4: replans aligned to the quarter hour.

## [0.18.4] - 2026-12-01

- The plan is renewed on the clock, 30 s after each quarter hour (or each multiple of the replan interval), instead of every 15 minutes counted from start-up.

## [0.18.3] - 2026-12-01

- Plan steps within the minimum-load margin of the lowest level are marked `low` (block averaging had hidden them).
- Dashboard: minimum load also shown in the compressor frequency chart.

## [0.18.2] - 2026-12-01

- `sensor.wpo_plan_cost` / `plan_saving` (and their kWh attributes) are now per 24 h, whatever the plan length.
- Dashboard: summary marks forecast prices and says how far the plan looks ahead; per-day tiles; measured COP tile; price forecast and forecast source in the settings.

## [0.18.1] - 2026-12-01

- After a restart the first plan waits 3 minutes, so a room average that reads low while its sensors come back no longer makes the plan run at full power.

## [0.18.0] - 2026-11-30

- New switch *Plan past the last known price with a price forecast*: continues the plan with the hourly NL day-ahead forecast from stroomvoorspeller.nl, shifted to the level of your known prices. Raise *Max planning horizon* (e.g. 36 h) to use it.
- Plan steps carry `price_est`; the dashboard draws forecast prices dashed.

## [0.17.0] - 2026-11-30

- New *Forecast source* setting: `open_meteo` fetches 3 days of hourly temperature (0.1 °C), wind (km/h) and solar radiation from Open-Meteo for your home location (rounded to ~10 km). Falls back to the weather entity if it fails.
- Dashboard: comfort band shaded, target as a solid line; measured COP from 5-minute statistics.
- Includes 0.16.5 (15-minute measured COP, realised price fix).

## [0.16.5] - 2026-11-30

- Measured COP (`sensor.wpo_cop_now`) is now a 15-minute average, to 0.1, instead of a noisy value every few seconds.
- Dashboard: the realised all-in price line was empty (the price was added to the markup as text).

## [0.16.4] - 2026-11-30

- Measured COP sensor (sensor.wpo_cop_now), planned compressor frequency per step; dashboard COP and compressor panels.

## [0.16.3] - 2026-11-30

- Plan steps carry the forecast wind (and since 0.16.2 the irradiance); dashboard shows measured vs forecast outdoor temperature, sun and wind.

## [0.16.2] - 2026-11-30

- Dashboard: planning charts as stacked panels (price, outdoor, sun, heat, room) like the README chart; plan steps carry the forecast irradiance.

## [0.16.1] - 2026-11-30

- Softer penalty inside the planning margin: a room reading just below the planning floor (e.g. after a restart) no longer triggers a burst at full power.
- README: a simulated sunny winter day chart.

## [0.16.0] - 2026-11-30

First public release.

- Plans heating every 15 min against dynamic prices and the weather forecast, with house and heat pump models learned from your Home Assistant history.
- Modes: shadow (advice + dry run) and on (steers the water target, alternative outdoor sensor and defrosts through HeishaMon).
- Panasonic Aquarea J-series: capacity tables for MDC05/07/09J3E5 and UD03-09JE5; compressor frequency steps learned from history.
- Optional alternative outdoor sensor (NTC 3950 trick), off by default.
- Use at your own risk: see the disclaimer in the README.

Versions before 0.16.0 were not published as releases; see the git history.

[Unreleased]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.27.0...dev
[0.27.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.26.2...v0.27.0
[0.26.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.26.1...v0.26.2
[0.26.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.26.0...v0.26.1
[0.26.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.7...v0.25.0
[0.24.7]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.6...v0.24.7
[0.24.6]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.5...v0.24.6
[0.24.5]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.4...v0.24.5
[0.24.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.3...v0.24.4
[0.24.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.2...v0.24.3
[0.24.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.1...v0.24.2
[0.24.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.0...v0.24.1
[0.24.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.22.1...v0.23.0
[0.22.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.22.0...v0.22.1
[0.22.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.4...v0.22.0
[0.21.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.3...v0.21.4
[0.21.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.2...v0.21.3
[0.21.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.1...v0.21.2
[0.21.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.0...v0.21.1
[0.21.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.3...v0.21.0
[0.20.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.2...v0.20.3
[0.20.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.1...v0.20.2
[0.20.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.0...v0.20.1
[0.20.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.6...v0.20.0
[0.19.6]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.5...v0.19.6
[0.19.5]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.4...v0.19.5
[0.19.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.3...v0.19.4
[0.19.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.2...v0.19.3
[0.19.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.1...v0.19.2
[0.19.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.0...v0.19.1
[0.19.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.4...v0.19.0
[0.18.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.3...v0.18.4
[0.18.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.2...v0.18.3
[0.18.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.5...v0.17.0
[0.16.5]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.4...v0.16.5
[0.16.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.3...v0.16.4
[0.16.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.2...v0.16.3
[0.16.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.1...v0.16.2
[0.16.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.0...v0.16.1
[0.16.0]: https://github.com/Heronimonimo/HeishaOpt/releases/tag/v0.16.0
