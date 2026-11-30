# Heat pump optimiser

This integration fits models of the house and the heat pump to the recorder's long-term statistics. It then plans the heating against prices and the KNMI forecast, every 15 minutes, up to the end of the hourly forecast (about 24 hours).

**Mode** decides what it does with the plan:
- `off`: nothing.
- `shadow` (the default): only sensors and advice, plus what it *would* send to the heat pump (`sensor.wpo_steering`, a dry run).
- `on`: it steers the heat pump through HeishaMon: the water target, the alternative outdoor sensor and defrosts (see *Steering*).

## Install
1. Install the integration:
   - **HACS:** HACS → ⋮ → *Custom repositories* → add `https://github.com/Heronimonimo/ha-wp-optimizer`, type *Integration*. Then download *Heat pump optimiser* and restart HA.
   - **By hand:** copy `custom_components/wp_optimizer` to `/config/custom_components/` (e.g. from the release ZIP, with the Samba or File editor add-on) and restart HA.
2. Go to Settings → Devices & services → Add integration → "Heat pump optimiser". The sources are found automatically, and the form shows what was found:
   - **Heat pump:** every HeishaMon (`aquarea` platform) sensor. Both the older `sensor.aquarea_*` IDs and the newer `sensor.panasonic_heat_pump_main_*` IDs work.
   - **Weather:** the KNMI weather entity, plus the KNMI temperature, wind and irradiance sensors.
   - **Price:** a price sensor that carries a price list (Nord Pool).
   - **Room:** an average indoor temperature, if there's an obvious one.

   **S0 meters (electricity only):** *power consumption* can be a HeishaMon S0 pulse counter on a real kWh meter, either its power (W) or its kWh total. Heat output stays the HeishaMon sensor or the net-heat meter. That is far more precise than the heat pump's own estimate, which comes in steps of about 200 W.
   - **How an energy meter is used:** the fit uses its hourly change, and live power is computed from successive readings.
   - **Which sensor to pick:** the setup form lists the S0 sensors it finds, but doesn't choose one. Use the *Watt* sensor or the cumulative *WattHourTotal*.
   - **Hot water:** an S0 meter measures everything behind it, hot water included. Hot-water hours are already left out of the fits.
   Leave a field empty to keep the automatic choice. Auto choices are refreshed every 5 minutes, and `sensor.wpo_sources` shows which entity each source uses and how it was found. Disabled entities are named there so you can enable them. The fields, if you set them by hand:
   - **Room:** the comfort reference, e.g. `sensor.average_indoor_temperature`.
   - **Outdoor (history):** must have long-term statistics.
   - **Wind / irradiance (history):** optional.
   - **Weather:** `weather.knmi_home`, for the hourly forecast.
   - **Price:** a sensor with today/tomorrow prices in its attributes (Nord Pool HACS `raw_today`/`raw_tomorrow`, or plain `today`/`tomorrow` lists).
   - **HeishaMon:** heat output, power consumption and DHW output for space heating (W or kW), and the outlet temperature.
   - **Heat pump's own outdoor reading and the alternative outdoor sensor switch** (optional, auto-found in HeishaMon): for the compressor's frequency limit and the advice when to switch to the alternative sensor.
3. Install **apexcharts-card** (HACS → Frontend).
4. Create a dashboard and paste `dashboards/wp_optimizer_dashboard.yaml` into its raw configuration editor. Replace the three house-specific sensors named at its top (room temperature, electricity, outlet temperature) with yours.

## How it works
- **Fit:** runs at start-up and weekly at the fit weekday and time, or on demand with *Fit now*. With *Fit day* set to `prices` it runs daily instead, as soon as the next day's prices arrive (the price list reaches 3 h or more further than before), and the new plan for those prices uses it straight away when it is applied. Results appear as `sensor.wpo_fit_*`. *Apply fitted parameters* copies them into the `number.wpo_p_*` model parameters. They are only applied automatically when *Apply fit automatically* is on and the 24 h simulation error is at most *Max fit error*.
- **Sun:** the house model has two sun terms: *sun gain* on the current irradiance, and *delayed sun gain* on the irradiance smoothed with a 3 h time constant. Sun warms the room quickly, but part of that heat goes into the building mass, so the room cools back more slowly than the sun fades. The two gains can come out large and of opposite sign. Their sum is the long-term effect, and a large difference means the room reacts quickly, for example because a room sensor gets direct sun. The delayed gain is 0 until a fit is applied, so nothing changes before that. After a restart the smoothed irradiance starts at the current value and settles within a few hours. Without an irradiance source, both sun terms are left out of the fit.
- **Plan:** `sensor.wpo_plan_heat` holds the full plan in its `plan` attribute, which is not recorded. The plan picks from fixed heat levels (off, Q_min and *Levels* steps up to Q_max). To deliver an output between two levels it would alternate them step by step, which means a new water target every 15 minutes. So it averages the heat over blocks of up to 2 h where all steps are on and prices differ by less than 3 ct/kWh, and keeps that calmer plan when it costs at most €0.005 more over the horizon. On the house this was built on, that cut the target changes in a 24 h plan from 7 to 3, and in a cold-day test from 37 to 6, for €0.002. Cost, saving against a plain thermostat, and the value of 1 K lower per day are separate sensors.
- **Settings:** everything is a `number`/`time`/`select`/`switch` entity named `*.wpo_*`, and settings are restored after a restart. The sources can be changed later under *Configure*.
- **Capacity:** the compressor's frequency limit is set by the heat pump's *own* outdoor reading, in steps. For the WH-MDC05J3E5 they are known (`capacity.py`): reading below −10 °C → 69 Hz, −10…−4 → 59 Hz, −3…+4 → 47 Hz, +5 and up → 35 Hz (whole degrees; a defrost itself runs above it). Other models, such as the 7 and 9 kW J monoblocks, have different steps, so these are learned from up to 3 years of hourly history. For each whole-degree reading up to 15 °C the learner takes the highest frequency the compressor held for at least 2 hours. The limit never rises with a warmer reading, and a step seen at only one reading is ignored, because that is usually just the demand. On the 5 kW this gives 59 Hz up to −4, 48 Hz up to +5 and 34 Hz above; 69 Hz needs a reading below −10 °C, which never occurred. The steps in use are in `sensor.wpo_capacity_table` (`frequency_steps`). The learner needs the compressor frequency and the heat pump's outdoor reading as sources. The output at each limit is learned from the heating hours where the compressor sat at it the whole hour, from all statistics (such hours are rare): `Q_max = A[limit] + b·T_out`, with T_out the real outdoor temperature; levels without data are interpolated in Hz. On the house it was built on: 35 Hz 3.3 kW, 47 Hz 5.0 kW, 59 Hz 6.1 kW at 0 °C, +0.16 kW/K. It is used once a fit with it is applied (`sensor.wpo_capacity_table`, attribute `capacity_in_use`).
  - **Alternative outdoor sensor (optional, off by default):** the heat pump has an input for an alternative outdoor sensor, chosen with HeishaMon's *Alt external sensor* switch (`SetAltExternalSensor`). A known trick: connect an **NTC 3950 thermistor** there, a cheap common type, placed outside next to the heat pump's own sensor. Its resistance curve differs from Panasonic's sensor, so the heat pump reads it about 4–5 K colder than the real temperature. The colder reading puts the compressor in a higher frequency step, which unlocks more heat when it is needed, at a somewhat lower COP and with faster frosting. Everything the heat pump decides from its outdoor reading then sees the colder value, including its own heating curve if you don't use direct mode, and the defrost rule. Use it at your own risk.
    - **Turning it on:** switch on *Use the alternative outdoor sensor*. With it off, the integration ignores the switch completely.
    - **Offsets:** the offset of the heat pump's reading from the real temperature is learned live for both switch states, typically about +1 K off and −4 to −5 K on. The exact thermistor therefore doesn't matter.
    - **Actual state:** judged from that reading, not from the state HeishaMon reports, which can stick after a HeishaMon reboot while every switch still takes effect. Below the midpoint of the two offsets − 1 K it counts as on, above it + 1 K as off. `sensor.wpo_alt_sensor` shows both (`actual_state`, `reported_state`).
    - **Advice:** per plan step, the capacity without and with the alternative sensor follows from the forecast plus that offset, and the plan may use the higher one. `sensor.wpo_alt_sensor` says `on` when the planned output needs it or is at or above *Alternative outdoor sensor on above* (default 4 kW, so that a reading moving around a threshold does not matter), else `off`, with the next change in its attributes. In mode `on` the integration switches it itself (*Steer the alternative outdoor sensor*), at most once per 15 minutes.
- **Defrost timing (advice):** ice on the coil lowers the COP. The ice is tracked as a fraction, from 0 after a defrost to 1 when the deice rule triggers, growing with the frost model's defrost rate (fast in wet cold, slow in mild weather). The COP loss at full ice is *COP loss per hour since the last defrost* × 1.5 h: on the house this was built on the COP fell by about 0.09 per hour since a defrost (after correcting for outdoor temperature, frequency and flow), measured where defrosts came about every 1.5 h. So a long time since the last defrost with little ice (pipe far above the line) does not count as a lot of frost. After each plan, the moments before the heat pump's own next defrost (predicted by the frost model, so never later than its rule) are compared with leaving it to the heat pump: the cost of a defrost (its electricity plus the heat it takes from the circuit, at that step's price and COP) against the COP gained by resetting the frost. If forcing one saves at least €0.01, `sensor.wpo_defrost_advice` is `planned` and then `now` at that moment (attributes: time, saving, the predicted natural defrost); plan steps carry `defrost: forced / natural`. An automation or Node-RED flow turns the heat pump's *Defrost routine* on when it says `now`. It pays most in mild frost (around 0…+4 °C), where the heat pump itself waits long between defrosts, and with the alternative outdoor sensor (higher frequency, faster frost).
  - **Fallback:** without the reading source, a step table for the model, or enough hours at the limit, the maximum heat output comes from the service-manual capacity tables, by outdoor and water-out temperature (`hp_tables_data.py`). The tables cover:
  - Monobloc WH-MDC05/07/09J3E5
  - split outdoor units WH-UD03/05/07/09JE5

  *Heat pump model* = `auto` picks the table from the HeishaMon model sensor, if you set one in the sources. For split systems it matches on the outdoor unit. You can also select a model by hand, or choose `none` to use the min/max heat output settings. *COP source* = `table` uses the manual's COP times a learned low-load factor instead of the fitted COP model. The manual's COP is rated near full speed. Measured in hours the compressor ran the whole hour, the heat pump did about 7–8 % better at 10–30 Hz and matched the table at 40+ Hz. The fit learns the heat per Hz (to estimate the compressor speed from the planned output) and the bonus *a* in COP = table × (1 + a·max(0, (45 − Hz)/45)). On the house this was built on, the table alone over-predicted electricity by 6 %; with the factor it was within 0.5 %, against −3…+7 % for the fitted Carnot model, which was too optimistic in cold weather and at high speed.

  To regenerate the tables, run `tools/extract_capacity_tables.py` (needs xpdf `pdftotext`).
  The manual's "Operation Characteristics" graphs are drawn through the same table points, so they add nothing.
- **Minimum output:** this is learned when you add the compressor frequency as a source. The fit takes the lowest frequency the compressor held for a whole hour. From the hours that ran steadily at it (hourly min > 0 and max ≤ lowest + 2 Hz), it fits `Q_min = qmin + qmin_out·T_out`. There is no flow-temperature term: in those hours the flow temperature follows from the heat delivered, so it would fit cause and effect the wrong way round.
- **Start-up:** after a compressor start the heat output ramps up, so a short run at minimum load delivers less than planned. Two pieces handle this:
  - **Profile:** the fit learns the heat and electricity per 5 minutes after a start, relative to steady state 45–60 minutes later. It uses the 5-minute statistics (about 10 days) and only clean starts: 5 minutes off before, then an hour on without DHW.
  - **Planning:** the plan applies that ramp to the first steps after every start. That way it prefers fewer, longer runs.

  *Start-up profile* can be `learned` (with a fallback to `linear`), `linear` (using *Start-up ramp* minutes) or `off`.
- **Output:** `sensor.wpo_water_target`, the **direct water target temperature**. It is meant for `SetZ1HeatRequestTemperature`, with the heat pump in direct mode. The integration does not send it (read-only).

  It works around the Panasonic thermostat, which stops the compressor when the outlet is more than 2 K above target for 3 minutes:

  | Situation | Target |
  |---|---|
  | Planned off | lowest target (20 °C) |
  | Planned on, compressor off | outlet + *Start* (5 K): it starts |
  | Minimum-load step | just below the outlet (*Hold*, 1.5 K): it stays at minimum frequency without stopping. The value is rounded up so the gap stays under 2 K. |
  | After a start | the same hold, until the frequency is back near the learned minimum (or the *Soft start maximum*) |
  | At the minimum frequency, normal load | ramps at *Target ramp* K/min to the planned flow |
  | Above the minimum frequency, normal load | the planned flow straight away |
  | Above the minimum frequency, stepping down (to a lower output or to minimum load) | the planned flow, but at most *Step down: max below the outlet* (3 K) below the outlet: the heat pump turns down and follows; the 2 K stop rule only bites at the minimum frequency |
  | Defrost | unchanged |

  Each plan step also carries its expected `water_target`. This is the soft start from the Node-RED flow (outlet + 5 / outlet − 1.5).
- **Low-load mode:** this is an explicit plan mode (`mode: low`). The heat pump runs at Q_min at minimum frequency, held there by the soft-start water target. It uses the same COP model as any other output: on a measured house the steady minimum-frequency hours came out at 1.02 × the COP model, so a separate low-load COP factor added nothing and was removed. You can turn the mode off with *Low-load mode*.
- **Defrost:** during a defrost the cycle reverses and takes heat from the water circuit (and the house). Higher load frosts the coil faster, so defrosts come more often.
  - **Net heat:** `sensor.wpo_net_heat_power` measures it as pump flow × 4.18 × (outlet − inlet), which goes negative during a defrost. With *Heat measurement for the fit* = `auto`, the fit switches to it once it has 5 days of statistics. The HeishaMon heat sensor drops negative values.
  - **Recording:** every defrost is recorded and kept across restarts: duration, net heat taken, electricity, outdoor temperature, and the running hours and mean load since the previous defrost. Running hours per outdoor bin are also kept, including hours without a defrost.
  - **Learning from history:** at every fit the model learns from past data as well as live recordings:
    - **State history:** the recorder's state history is replayed (kept `purge_keep_days`, default 10), giving exact past defrosts with heat, duration and load.
    - **Hourly statistics:** months of long-term hourly statistics are scanned for defrost hours. A defrost hour is one where the compressor ran all hour and the lowest outlet fell more than 3 K below the inlet. They give rates per outdoor band and the load exponent.
    - **Combining:** with 20 or more exact defrosts the exact model is used. Otherwise the hourly rates are used, with the per-defrost heat and electricity from whatever defrosts were recorded. If none were recorded yet, assumed values are used and marked as such.
  - **Model:** `sensor.wpo_defrost_model` holds defrosts per running hour = r(T_out) · (Q/Q_ref)^γ, plus the heat and electricity per defrost. It needs 6 defrosts.
  - **Plan:** every running step includes the expected defrosts at its load. They cost lost heating time, heat taken from the room and electricity. With γ > 0, high power in frost weather costs more than proportionally, so the plan spreads its output.
  - **Defrost state:** this is the HeishaMon switch *Aquarea Defrost routine* (SET12). Its state is `main/Defrosting_State`, so it is on during every defrost, and its command is `SetForceDefrost`.
  - **Forced defrosts:** a defrost counts as forced when `turn_on`/`toggle` was *called* on that switch (by you, Node-RED or an automation) in the 5 minutes before it started. A separate force control can still be set as a source.
  - **Hot water and the backup heater:** while the 3-way valve is on *Tank*, flow × ΔT goes into the tank. So the house net heat is 0 then, and defrosts during hot water don't count as house cost. Hours in which the room backup heater ran (its operating hours went up) are left out of the COP and Q_min fits.
    - **Rate:** forced defrosts don't set the defrost rate. Frost builds up and every defrost resets it, so the rate per outdoor band is 1 / mean running time of the intervals ending in a natural defrost, normalised to Q_ref. Intervals cut short by a forced defrost are left out.
    - **Cost:** forced defrosts do count for the cost per defrost.
    - **Hourly statistics:** they can't tell forced from natural.
  - **Pipe frost model (physics, from the manual):** the service manual's deice rule (15.2.2, read from its graph) is a defrost after more than 35 min of heating, once the outdoor pipe has been below `clamp(−10 + 0.8·T_out, −26, −6)` for 3 min.
    - **What it learns:** per running interval, the clean-coil pipe temperature (outdoor + c0 + c1·Q) and how fast frost pulls it down (drift per outdoor band × (Q/Q_ref)^δ). It learns from live data and from replayed history, using the outdoor pipe and the *real* outdoor temperature: on a house that lowers the heat pump's reading with an alternative sensor, the defrost moments matched the line at the real temperature, not at the lowered reading.
    - **Predicted interval:** max(35 min, time to reach the line) + 3 min. Once at least 5 frosting intervals exist, the plan's defrost rate comes from this model. Heat and electricity per defrost still come from the recorded defrosts.
    - **Live estimate:** `sensor.wpo_next_defrost` gives the minutes to the next defrost from the current pipe temperature.
  - **Stops around a defrost:** the compressor stops before a defrost and again after it, so a defrost shows as 2 starts.
    - **Cost:** the heat missed in the stop before and the slow restart after (15 minutes, measured against the pre-defrost level) are counted per defrost as `recovery_kwh`, and the plan includes them.
    - **Hourly detection:** uses "ran most of the hour" (mean frequency), not "all hour".
    - **Start-up profile:** restarts within 30 minutes after a defrost are left out of it.
    - **Water target:** *Soft start after a defrost restart* controls whether such a restart gets the soft-start hold.
  - **COP fit:** hours with a defrost are left out of it, so the cost isn't counted twice.
  - **Emitter exponent:** *Model emitter exponent* is a setting, not fitted: about 1.3 for radiators (the default), 1.1 for underfloor heating and 1.0 for fancoils. Only the emitter coefficient U is fitted. A heat pump runs in a narrow flow-temperature range, so a free exponent wanders; on a radiator house it ranged from 0.94 to 1.49 between fits, and a fixed 1.3 predicted the flow temperature needed in the following week about 20 % better.
  - **Frost zone:** the COP model's frost term (*Model COP change below +1 °C*) has full weight at and below +1 °C and fades to 0 at +7 °C. It used to fade out below −5 °C as well, which made the modelled COP rise again in frost, while the measured COP keeps falling, also in hours without a defrost.
- **Unavailable sensors:** `sensor.wpo_health` is `ok`, `degraded` or `no plan`. It lists which sources are unavailable since when, and which parts run in a reduced mode.
  - **Weather unavailable:** the plan uses the heat pump's outdoor sensor (or the KNMI sensor), held flat. With no outdoor temperature at all there is no new plan, rather than an assumed 0 °C.
  - **Stale plan:** a plan older than *Plan counts as stale after* (60 min) no longer drives the water target. This happens when the room temperature or prices are missing.
  - **Defrost state unknown:** the water target is left unchanged.
  - **Gaps:** a missing heat value spoils that bias-correction window, which is skipped rather than counting zero heat. A defrost with a missing heat value is marked partial and left out of the cost per defrost. An unavailable S0 meter gives no value rather than its last one.
- **Model mismatch:** the integration handles this in four layers:
  1. **Replanning:** every 15 minutes it plans again from the measured room temperature, so errors don't build up.
  2. **Margin:** the planning margin and the soft min/max cover short-term error.
  3. **Online bias correction:** each *window* it compares the measured room temperature with a model prediction. That prediction uses the heat actually delivered and the actual weather, not the plan, because in read-only mode the heat pump doesn't follow it. The persistent error is integrated into `sensor.wpo_model_bias` (kW of unmodelled heat), and the next plans include it. It is limited to ±*limit*, and set the gain to 0 to switch it off. It is stored, so a restart within 12 h keeps it. The defaults (gain 0.05, 2 h window) are deliberately gentle: on a week of 5-minute data, gain 0.2 with a 1 h window swung the bias by about 0.4 kW per hour, following sensor noise and short events, and made the 3-hour room forecast worse than no correction at all.
  4. **Weekly refit:** the refit catches structural changes. It is applied only when you press the button, or automatically within the error limit. Applying a fit resets the bias.
- **Steering (mode `on`):** each item has its own switch: *Steer the water target*, *Steer the alternative outdoor sensor*, *Steer defrosts*.
  - **Water target:** the live water target is written to the *Water target the heat pump is given* source (HeishaMon `SET5`, Z1 heat request temperature, direct mode). It is sent in whole degrees, between the lowest target and *Max flow temperature*. A new value must hold for 60 s, and there is at most one change per 3 minutes, so it does not flap; big steps (start / stop, ≥ 3 K) go at once. With no valid plan (stale, or the room temperature missing) it sends *Fallback water target* once and then waits.
  - **Alternative outdoor sensor:** it follows `sensor.wpo_alt_sensor`, with at most one change per 15 minutes.
  - **Defrost:** the *Defrost routine* is turned on when `sensor.wpo_defrost_advice` says `now`, not during a defrost, and at most once per 45 minutes.
  - **Someone else changes a value:** a change the integration did not send (after a 5 minute echo window) pauses that item for 2 hours. `sensor.wpo_steering` shows `paused`, and its log shows why.
  - **Before switching to `on`:** turn off any other controller of these values, such as a Node-RED flow that publishes them to HeishaMon over MQTT. The integration cannot see such commands, so they would fight. In `shadow` both can run side by side, and the steering log shows what would be sent.
- **Manual facts already built in as defaults or limits:**
  - **Restart:** the compressor restarts no sooner than 3 minutes after stopping, and runs at least 30 seconds.
  - **Cycling:** it stops when the outlet is more than 2 K above target for 3 minutes. That is why it cycles below Q_min.
  - **Water out:** 20–55 °C below −15 °C outdoor, and 20–60 °C above −10 °C outdoor.
