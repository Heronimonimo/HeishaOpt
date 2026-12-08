# Offline model building

Builds HeishaOpt's refrigerant (cycle) models per heat-pump series, so the integration only has to fit a small local
correction. Pure Python ≥ 3.10, no Home Assistant; run from the repository root.

- **Stage 1** — the series' hardware model fitted on the Panasonic service-manual capacity tables (all variants of the
  series together), with generic building blocks (part load, humidity, frost/defrost) from `<series>_prior.json`:
  `python -m tools.modelbuild.stage1 J` → `models/J_stage1.json`
- **Stage 2** — refined on public heat-pump monitoring data with class-2 heat meters (heatpumpmonitor.org). There is no
  compressor frequency in that data: it is inferred from the measured electricity with the model, alternating with the
  fit. `--per-unit` (or one unit per job) gives the unit-to-unit spread:
  `python -m tools.modelbuild.stage2 J [--units 15,159] [--name J_stage2] [--rows 600] [--outer 3] [--workers 8]`
- **GitHub Actions** — *Model build* (manual trigger): stage 1, then stage 2 pooled and per unit in parallel jobs;
  results as artifacts to review.

## Data cache

`python -m tools.modelbuild.oem --cache tools/modelbuild/cache --units 607,159 --interval 60` fetches what is missing:
one gzip file per system, resolution and month (`oem_<id>_<interval>_<YYYY-MM>.json.gz`). A month that ended more than
two days ago is complete and never fetched again; the current month is refreshed. In CI a single `data` job restores the
previous cache, fetches the missing days and saves it once; the fit jobs only restore it (`stage2 --offline`). The
system list is refreshed monthly.

## Data and attribution

Monitoring data: **HeatpumpMonitor.org / OpenEnergyMonitor community, CC BY 4.0**
(https://creativecommons.org/licenses/by/4.0/). The model files list the system ids and period used, and what was
done with the data (5-minute averages, steady space-heating rows, frequency inferred). The raw data is cached in
`tools/modelbuild/cache/` and not committed: it describes people's homes.
