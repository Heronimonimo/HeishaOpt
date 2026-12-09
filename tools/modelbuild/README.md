# Offline model building

Builds HeishaOpt's **fitted model**: one parameter set of the cycle model (`custom_components/wp_optimizer/cycle_model.py`)
for all supported hardware, shipped as `custom_components/wp_optimizer/hardware/fitted_model.yaml`, so the integration
only fits the house and water loop locally. Pure Python ≥ 3.10, no Home Assistant; run from the repository root.

The hardware (refrigerant, displacement, fans, plate exchanger, frequency limits, reference points) comes from the
integration's Series and Model files (`custom_components/wp_optimizer/hardware/`); `units.py` only says which public
monitored units belong to which build label (J, TC, L, and L9 = the WDG09LE5 Model).

- **Start values** — fitted on the Panasonic service-manual capacity tables (all Models of the Series together), with
  generic building blocks (part load, humidity, frost/defrost) from `<label>_prior.json`:
  `python -m tools.modelbuild.start_values J` → `models/J_stage1.json`
- **Joint fit** — on public heat-pump monitoring data with class-2 heat meters (heatpumpmonitor.org). There is no
  compressor frequency in that data: it is inferred from the measured electricity with the model, alternating with the
  fit. `--multi TC,L,L9` fits the other hardware jointly (`--hw-free`: sizes per hardware, "name@hardware"):
  `python -m tools.modelbuild.joint_fit J [--units 15,159] [--name J_stage2] [--rows 600] [--outer 3] [--workers 8]`
- **Refrigerant properties** — `python -m tools.modelbuild.refrigerant_props --yaml` (needs CoolProp) rewrites
  `hardware/refrigerants/<name>.yaml`.
- **Studies** — one-off investigations in `studies/` (`python -m tools.modelbuild.studies.<name>`).
- **GitHub Actions** — *Model build*: start values, then the joint fit (or a study, `"module"` in `ci_run.json`) in
  parallel jobs; results as artifacts to review.

The old module names (`stage1`, `stage2`, `oem`, and in `ci_run.json` `props` and the study names) still work. Older
result files with the short parameter names (`uaw`, `eta`, ...) are converted on reading (`cycle_model.from_legacy`).

## Data cache

`python -m tools.modelbuild.oem_data --cache tools/modelbuild/cache --units 607,159 --interval 60` fetches what is missing:
one gzip file per system, resolution and month (`oem_<id>_<interval>_<YYYY-MM>.json.gz`). A month that ended more than
two days ago is complete and never fetched again; the current month is refreshed. In CI a single `data` job restores the
previous cache, fetches the missing days and saves it once; the fit jobs only restore it (`joint_fit --offline`). The
system list is refreshed monthly.

## Data and attribution

Monitoring data: **HeatpumpMonitor.org / OpenEnergyMonitor community, CC BY 4.0**
(https://creativecommons.org/licenses/by/4.0/). The model files list the system ids and period used, and what was
done with the data (5-minute averages, steady space-heating rows, frequency inferred). The raw data is cached in
`tools/modelbuild/cache/` and not committed: it describes people's homes.
