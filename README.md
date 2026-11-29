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

  The tables give capacity at the rated operating point, not the minimum modulation, so *Min heat output* stays a setting. To regenerate the tables, run `tools/extract_capacity_tables.py` (needs xpdf `pdftotext`).
