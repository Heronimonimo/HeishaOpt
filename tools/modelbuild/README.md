# Offline model building

Builds HeishaOpt's **unit maps** (ADR-0009): per Model, the heat to the water and the electricity on a grid of outdoor
air, humidity, return water, pump flow and compressor frequency, shipped in `custom_components/wp_optimizer/maps/` with
`manifest.json`. The integration only looks up the map and fits the house and water loop locally. Pure Python ≥ 3.10,
no Home Assistant; run from the repository root. Builds run on GitHub Actions, not on the Home Assistant machine.

The hardware (refrigerant, displacement, fans, plate exchanger, frequency limits, table points, KEYMARK aux powers)
comes from the Series and Model files (`custom_components/wp_optimizer/hardware/`); `units.py` / `config/units.yaml` say
which public monitored units belong to which build label.

- **Fit** — `studies/simple_v9d.py`: the Simple model fitted on the Panasonic table points and the HP KEYMARK points of
  the Model files (no live data); the parameter sets go to `studies/simple_params/` (round SVA19).
- **Validate** — `studies/validate_oem.py`: the electricity a parameter set predicts on public OEM units, no fitting on
  them (round SVA19V); the result goes into `config/map_validation.yaml`.
- **Maps** — `studies/build_maps.py`: the validated parameter set solved on the grid, one file per Model, and the
  manifest (round MAPS3).
- **Supported Models** — `python -m tools.modelbuild.support_table --write` rewrites `docs/supported-models.md`;
  `user_reports.py` adds accepted user model reports (workflow *User reports*).
- **Table points** — `table_points.py` / `keymark.py` (re)write the `table_points` of the Model files.
- **Refrigerant properties** — `python -m tools.modelbuild.refrigerant_props --yaml` (needs CoolProp) rewrites
  `hardware/refrigerants/<name>.yaml`.

## Rounds

What a run on GitHub Actions does is a **round**, in YAML (`rounds.py`):

- `config/base.yaml`: the defaults (module, Python, rows, 1-minute data, data months, unit sets).
- `config/rounds/<name>.yaml`: one round, only what differs: its `jobs` (each a `name`, `module`, `units`, `flags`, …).
  Units are unit ids, build labels of `units.py` (`"J"`, …) or unit sets of `base.yaml`.
- `config/run.yaml`: `round: "<name>"`, the round a push to the branch `modelbuild` runs, and `code: "<branch>"`: run
  that branch's code instead of modelbuild's own; empty for modelbuild's code. A manual run of the workflow takes a
  `round` input.

To launch a round: add `config/rounds/<name>.yaml`, set `config/run.yaml` to it, commit on `dev`, then
`git push origin dev && git push origin dev:modelbuild`. `python -m tools.modelbuild.rounds <name>` shows the jobs it
resolves to; `--list` lists the rounds. Older rounds and the retired Cycle-model pipeline (start values, joint fit,
ship_fit, gate) are in the git history. Files stay in the integration's strict YAML subset.

**One data cache:** GitHub Actions caches are branch-scoped, so every run is on `modelbuild`, also side runs: their code
comes from the branch named in `code:`. The data job saves the cache only when it fetched something new, and deletes the
branch's older data caches, so the repository keeps one copy instead of one per run.

## Data cache

`python -m tools.modelbuild.oem_data --cache tools/modelbuild/cache --units 607,159 --interval 60` fetches what is missing:
one gzip file per system, resolution and month (`oem_<id>_<interval>_<YYYY-MM>.json.gz`). A month that ended more than
two days ago is complete and never fetched again; the current month is refreshed. In CI a single `data` job restores the
previous cache, fetches the missing days and saves it once; the build jobs only restore it (`--offline`). The
system list is refreshed monthly.

## Data and attribution

Monitoring data: **HeatpumpMonitor.org / OpenEnergyMonitor community, CC BY 4.0**
(https://creativecommons.org/licenses/by/4.0/). The model files list the system ids and period used, and what was
done with the data (5-minute averages, steady space-heating rows, frequency inferred). The raw data is cached in
`tools/modelbuild/cache/` and not committed: it describes people's homes.
