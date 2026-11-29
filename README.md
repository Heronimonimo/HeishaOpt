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
- **Capacity is not fitted:** set min/max heat output from the spec sheet. The fit status shows the observed heat output for comparison.
