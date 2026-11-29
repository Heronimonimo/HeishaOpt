# Heat pump optimiser (shadow mode)

This integration fits models of the house and the heat pump to the recorder's long-term statistics. It then plans the heating against prices and the KNMI forecast, every 15 minutes, 36 hours ahead.
**It controls nothing.** It only writes sensors.

## Install
1. Copy `custom_components/wp_optimizer` to `/config/custom_components/` and restart HA. This is a private repo, so HACS can't install it. Either download the repo as a ZIP from GitHub (Code → Download ZIP) and copy the folder in with the Samba or File editor add-on, or `git clone` it in the Terminal add-on and copy the folder.
2. Go to Settings → Devices & services → Add integration → "Heat pump optimiser", and pick the sensors:
   - **Room:** the comfort reference, e.g. `sensor.average_indoor_temperature`.
   - **Outdoor (history):** must have long-term statistics.
   - **Wind / irradiance (history):** optional.
   - **Weather:** `weather.knmi_home`, for the hourly forecast.
   - **Price:** a sensor with today/tomorrow prices in its attributes (Nord Pool HACS `raw_today`/`raw_tomorrow`, or plain `today`/`tomorrow` lists).
   - **HeishaMon:** heat output, power consumption and DHW output for space heating (W or kW), and the outlet temperature.
3. Install **apexcharts-card** (HACS → Frontend).
4. Create a dashboard and paste `dashboards/wp_optimizer_dashboard.yaml` into its raw configuration editor.

## How it works
- **Fit:** runs at start-up and weekly at the fit weekday and time, or on demand with *Fit now*. Results appear as `sensor.wpo_fit_*`. *Apply fitted parameters* copies them into the `number.wpo_p_*` model parameters. They are only applied automatically when *Apply fit automatically* is on and the 24 h simulation error is at most *Max fit error*.
- **Plan:** `sensor.wpo_plan_heat` holds the full plan in its `plan` attribute, which is not recorded. Cost, saving against a plain thermostat, and the value of 1 K lower per day are separate sensors.
- **Settings:** everything is a `number`/`time`/`select`/`switch` entity named `*.wpo_*`, and settings are restored after a restart. The sources can be changed later under *Configure*.
- **Capacity:** this is not fitted. For the Panasonic J series, the maximum heat output comes from the service-manual capacity tables, by outdoor and water-out temperature (`hp_tables_data.py`). The tables cover:
  - Monobloc WH-MDC05/07/09J3E5
  - split outdoor units WH-UD03/05/07/09JE5

  *Heat pump model* = `auto` picks the table from the HeishaMon model sensor, if you set one in the sources. For split systems it matches on the outdoor unit. You can also select a model by hand, or choose `none` to use the min/max heat output settings. *COP source* = `table` uses the manual's COP instead of the fitted COP model.

  To regenerate the tables, run `tools/extract_capacity_tables.py` (needs xpdf `pdftotext`).
  The manual's "Operation Characteristics" graphs are drawn through the same table points, so they add nothing.
- **Minimum output:** this is learned when you add the compressor frequency as a source. The fit takes the lowest frequency the compressor held for a whole hour. From the hours that ran steadily at it (hourly min > 0 and max ≤ lowest + 2 Hz), it fits `Q_min = qmin + qmin_out·T_out + qmin_flow·(T_flow − 35)`.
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
  | Then | ramps at *Target ramp* K/min to the planned flow |
  | Defrost | unchanged |

  Each plan step also carries its expected `water_target`. This is the soft start from the Node-RED flow (outlet + 5 / outlet − 1.5).
- **Manual facts already built in as defaults or limits:**
  - **Restart:** the compressor restarts no sooner than 3 minutes after stopping, and runs at least 30 seconds.
  - **Cycling:** it stops when the outlet is more than 2 K above target for 3 minutes. That is why it cycles below Q_min.
  - **Water out:** 20–55 °C below −15 °C outdoor, and 20–60 °C above −10 °C outdoor.
