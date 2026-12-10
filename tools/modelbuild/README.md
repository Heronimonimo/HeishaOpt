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
- **Ship a live-data fit** — `python -m tools.modelbuild.ship_fit <result.json> --round <name> --run <id> --series J,TC,L --hw-group JD:TC+L:eta+e1+es+kinv --write` rewrites `hardware/fitted_model.yaml` from a joint-fit result (groups written out per Series, the plate exchanger per Series, the table-fitted Models kept as they were; `--series`: the Gold Series the integration uses it for). Run the gate first (`gate.py`).
- **Refrigerant properties** — `python -m tools.modelbuild.refrigerant_props --yaml` (needs CoolProp) rewrites
  `hardware/refrigerants/<name>.yaml`.
- **Studies** — one-off investigations in `studies/` (`python -m tools.modelbuild.studies.<name>`).
- **GitHub Actions** — *Model build*: start values, then the joint fit (or a study: a job's `module`) in parallel jobs
  of one fit round; results as artifacts to review.

## Fit rounds

What a run on GitHub Actions does is a **fit round**, in YAML (`rounds.py`):

- `config/base.yaml`: the defaults (rows, outer rounds, seed, 1-minute data, data months, test start, start values, the
  standard flags, unit sets).
- `config/rounds/<name>.yaml`: one round, only what differs: its `jobs` (each a `name` and optionally `units`, `rows`,
  `seed`, `module`, `add_flags`, `drop_flags`, `bounds`, …), round-wide `units`, `add_flags`, `bounds`
  (`- name: "compressor_efficiency"` / `range: [0.7, 0.98]`; equal ends pin) and `data_from`. Units are unit ids, build
  labels of `units.py` (`"J"`, `"TC"`, `"L"`, `"L9"`) or unit sets of `base.yaml` (`"joint"`).
- `config/run.yaml`: `round: "<name>"`, the round a push to the branch `modelbuild` runs, and `code: "<branch>"`: run
  that branch's code (a study, a smoke round) instead of modelbuild's own; empty for modelbuild's code. A manual run of
  the workflow takes a `round` input.

To launch a round: add `config/rounds/<name>.yaml`, set `config/run.yaml` to it, commit on `dev`, then
`git push origin dev && git push origin dev:modelbuild`. `python -m tools.modelbuild.rounds <name>` shows the jobs it
resolves to; `--list` lists the rounds. Rounds marked `historical: true` (G1 … P1, converted from the old
`ci_run.json` with `--from-json`) record a past run in full, with the short parameter names of their time, and ignore
`base.yaml`. Files stay in the integration's strict YAML subset (identifier keys, double-quoted strings).

**One data cache:** GitHub Actions caches are branch-scoped (a run restores only its own branch's caches or `main`'s),
so every run is on `modelbuild`, also side runs: their code comes from the branch named in `code:`. The data job saves
the cache only when it fetched something new, and deletes the branch's older data caches, so the repository keeps one
copy (about 450 MB) instead of one per run (the 10 GB cache limit evicted older caches). A side branch
`modelbuild-*` no longer runs the workflow; it had a cold cache and fetched everything again (15-20 s per unit and
month at 1 minute).

The old module names (`stage1`, `stage2`, `oem`, and as a job module `props` and the study names) still work. Older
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
