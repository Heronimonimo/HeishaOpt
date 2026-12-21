# Offline model building

Builds HeishaOpt's **unit maps** (ADR-0009): per Model, the heat to the water and the electricity on a grid of outdoor
air, humidity, return water, pump flow and compressor frequency, shipped in `custom_components/wp_optimizer/maps/` with
`manifest.json`. The integration only looks up the map and fits the house and water loop locally. Pure Python ≥ 3.10,
no Home Assistant; run from the repository root. Builds run on GitHub Actions, not on the Home Assistant machine.

The hardware (refrigerant, displacement, fans, plate exchanger, Verified limits, KEYMARK aux powers) comes from the
Series and Model files (`tools/modelbuild/hw/hardware/`), the limits not verified yet from the Frequency logs
("Frequency limits" below), the table points from `hw/data/`; `units.py` / `config/units.yaml` say
which public monitored units belong to which build label.

Layout: `cycle_model/` is the Cycle model (`model.py` with `cycle.py` and `fan_curve.py` under it, fitted parameter sets
in `studies/params/`; the current ones in `rounds/<ROUND>/params/`, ADR-0011); `build_maps.py` solves it into the maps; `validate_oem.py` checks a parameter set on public
units; `check_model.py`, `publish_maps.py`, `map_manifest.py` and `support_table.py` take a Model from its files to
the integration.

- **Fit** — `cycle_model/model.py`: the Cycle model fitted on the Panasonic table points and the HP KEYMARK points of the
  Model files (no live data); the parameter sets go to `studies/params/` (round SVA19).
- **Validate** — `validate_oem.py`: the electricity a parameter set predicts on public OEM units, no fitting on them
  (round SVA19V); the result goes into `config/map_validation.yaml`.
- **Maps** — `build_maps.py`: the validated parameter set solved on the grid, one file per Model (round MAPS3).
- **Check a Model** — `python -m tools.modelbuild.check_model <code>` (or `--series J`): what is still missing.
- **Publish** — `publish_maps.py` (the workflow's publish mode) and `map_manifest.py` (the integration's manifest).
- **Supported Models** — `python -m tools.modelbuild.support_table --write` rewrites `docs/supported-models.md`;
  `user_reports.py` adds accepted user model reports (workflow *User reports*).
- **Table points** — `table_points.py` / `keymark.py` (re)write the `table_points` of the Model files.
- **Refrigerant states** — the build computes every refrigerant state with CoolProp's equation of state
  (`cycle_model/props.py`; `pip install CoolProp`, the build and test jobs install it). A round that computes states says
  `props: "coolprop"`; rounds from before 13 Dec 2026 ran on polynomial fits and stop with a message.
- **Refrigerant saturation temperature** — `python -m tools.modelbuild.refrigerant_props --yaml` (needs CoolProp)
  rewrites `hw/hardware/refrigerants/<name>.yaml`: only the saturation temperature by pressure, which the integration
  needs at runtime (the maps manifest carries it to the water-sensor check).

## How to update the maps

1. **Round.** Add `studies/rounds/<NAME>.yaml` with `props: "coolprop"` and a `maps:` block (see `rounds.py`; MAPS3 is an example) and a new
   `maps.version` (CalVer `YYYY.M.D-n`). `models: "supported"` rebuilds every shipped Model, `"ready"` every Model
   `check_model.py` calls ready, or list the codes. Check it: `python -m tools.modelbuild.rounds <NAME>`.
2. **Build.** Either set `config/run.yaml` to the round and push that to `dev` (the run uses that commit's code), or
   run the workflow *Model build* by hand with `round: <NAME>` (`gh workflow run modelbuild.yml --ref dev -f
   round=<NAME>`). Each Model's artifact holds its map and the interpolation-error report.
3. **Review** the run: the build reports in the artifacts (`*_units.md`), and if wanted compare the values with the published
   maps.
4. **Publish.** Run the workflow by hand with `publish_run: <run id>` (and a `note`): it puts the maps on the branch
   `maps` (`publish_maps.py`, with the branch's own list of its maps, `index.json`; a version already published with
   other bytes is refused), writes the integration's
   `maps/manifest.json` pinned to that commit and `docs/supported-models.md` on a branch `maps-<version>`, and opens a
   pull request into `dev` (or prints the compare link). A pull request opened by the workflow does not start the
   Tests by itself: push to it or re-run them, then merge.
5. Installs download the new maps once a release carries the new manifest.

By hand instead of step 4: download the artifacts, `python -m tools.modelbuild.publish_maps --artifacts <dir> --maps
<maps checkout>`, commit and push the maps branch, then `python -m tools.modelbuild.map_manifest --maps <maps checkout>
--commit <its sha>` and `python -m tools.modelbuild.support_table --write` on `dev`.

A change to a Model file that needs no new map (its frequency limits, pump floor, HeishaMon names, operating range,
...) reaches the integration with `python -m tools.modelbuild.map_manifest --refresh [CODE ...]`: it rewrites every
field but `map` for the Models already in the manifest and then `docs/supported-models.md`. `tests/test_supported_models.py`
fails while the manifest differs from the hardware files, and names that command.

## How to add a Model

1. **Model file**: `hw/hardware/models/<code>.yaml` (copy a Model of the same Series; every value with its source) and
   its code in the Series file's `models`. Table points: its Panasonic table in `hw/data/panasonic/` (`tools/extract_*_tables.py`) and its KEYMARK subtype in `hw/data/keymark/subtypes.yaml` with the CSV (`python -m tools.modelbuild.keymark --refresh --subtypes <id>`); never in the Model file (ADR-0011).
2. **HeishaMon name**: an entry in `hw/hardware/heishamon_models.yaml` (`outdoor_code` or `same_as`).
3. **Check**: `python -m tools.modelbuild.check_model <code>` lists what is still missing, each with what to do:
   operating range (Series file), frequency range and maximum, table points, a fitted parameter set, the HeishaMon name.
4. **Fit**, when no parameter set includes the Model yet. `check_model <code>` says which case applies, and
   `python -m tools.modelbuild.check_model <code> --round <NAME>` prints the round to save as
   `studies/rounds/<NAME>.yaml`:
   - *Add Model* — its Series has a set in the current Fit round. The round runs `cycle_model.model --base <that set>
     --models <its Models>,<code>` with the set's own flags: every shared Series parameter and the base Models' own
     stay fixed; only the new Model's fan scale (`--model-fan`; start: its rated fan speed / the reference Model's)
     is fitted, on its own table points. The output covers the base Models and the new one: save it as
     `studies/params/<name>_km*.json`; it becomes current through the next Fit round.
   - *New Series* — see "How to add a Series" below.

   Then validate (`validate_oem.py`, a round like SVA19V: `--params <set> --model <code> --air wx --start-opts S0
   --full-slots` on the Model's public units) and record the outcome in `config/map_validation.yaml`.
5. **Maps**: as above, with the Model in the round's `maps.models` (or `models: "ready"`). After the publish pull
   request is merged the Model is supported: `docs/supported-models.md` shows it.

## How to add a Series

The current fit is one Fit round (ADR-0011): `config/current_round.yaml` names it (round, variant, date, why) and
`rounds/<ROUND>/round.yaml` lists its parameter set per Series (`rounds/<ROUND>/params/<SERIES>.json`, each with the
study it came from) and its fitted maxima. `check_model` reports a Model as fitted, and scores it, with that round's
set of its Series (a Model the round does not include is not fitted yet). Accepting a round is the owner's decision:
one commit that changes `current_round.yaml`. `python -m tools.modelbuild.current [--check | --fitted-max R]` shows the
current round, checks every round, writes a round's fitted maxima. Partial or experimental fits are studies
(`studies/rounds/`, `studies/params/`): never current. R0 is the baseline, assembled from the 13 sets current before.

1. **Series file** `hw/hardware/series/<S>.yaml` with, for the fit: `refrigerant` (one of `hw/hardware/refrigerants`),
   `constants.compressor_displacement_m3`, `frequency_grid_outdoor_c` and `operating_range.heating`. Optional:
   - `constants.compressor_rps_per_hz` — compressor revolutions per HeishaMon Hz (without: 1.0; never fitted: the fitted `hzs` was removed, owner 15 Dec 2026);
   - `compressor_datasheet` (evaporating, condensing, superheat, liquid, rps, cooling and input kW) — the anchor
     `--w-datasheet` weighs (without: no datasheet anchor; the fit prints a note);
   - `fan_curve: {value: [[Hz, rpm], [Hz, rpm], [Hz, rpm]], source}` — the fan speed over the frequency (without:
     the J curve of `cycle_model/fan_curve.py`). With a Series curve every fan scale starts at 1.0.
2. **Model files** as in "How to add a Model" (steps 1–3), each with `fan_rated_rpm`: the fan-scale start of every
   Model but the reference (the first in `--models`) is its rated fan speed / the reference's.
3. **Fit round**: `python -m tools.modelbuild.check_model <code> --round <NAME>` fills
   `config/round_templates/new_series.yaml` (A: defrost level free; B: plus the EN 14511 A2/W35 declarations,
   `--cert --cert-nofrost`). The fit evaluates with the Series' refrigerant, displacement and fan curve; one fit covers
   one Series (`--models` of two Series is refused). J-only options stay opt-in: `--km-fix`, `--pin-max-models`,
   `--fan-tie R --fan-tie-models A,B` (B's fan scale = A's × R; without `--fan-tie-models` the 7J/9J pair, as the
   SVA rounds), `--pin-max 5j-low` (acts on the reference Model). `--model-airflow`: where the Models' coil air flow
   per rpm differs (Model files `constants.coil_airflow_520rpm_m3_per_s`), the coil air flow of each relative to the
   reference Model (`air_<code>` in the set).
   The minimum frequency is a hard floor for every Series: the min-load (kmin) points run at the Model's `min_hz`,
   and any other point that solves below it is computed at `min_hz` too (heat and electricity compared;
   `at_min_floor` in the output counts them per Model). `--no-min-floor` is the old rule (SVA19).
   The maximum is a hard ceiling likewise (`at_max_ceiling`; the Model's maximum as the fit reads it: verified, else
   proposed, `limits.inputs`; or the fitted one with `--fit-max-models`; none for a low-confidence maximum with
   `--skip-low-maxhz`); `--no-max-ceiling`: the old rule.
   `--fit-max-models M,M`: those Models' maximum frequency is fitted (`fm_<code>_c/m/w` for outdoor ≤ −7 / −7..5 /
   ≥ 5 °C) instead of read from the limits; their cells are pinned at it where `--pin-max` pins them. A round keeps
   its Fitted maxima in its `round.yaml` (`python -m tools.modelbuild.current --fitted-max <ROUND>`: to 0.5 Hz, never
   rising with the outdoor temperature, under a known colder step; `fitted_max.py`); nothing is written into the Model
   files (ADR-0011).
   A known step in `frequency_max_steps` (an owner's or a manual's) is an upper bound, never a target: the fit
   always caps a point's frequency at it (whatever `--no-max-ceiling`, `--skip-low-maxhz` or `--max-steps`) and never
   pins a cell at it; a `--fit-max-models` Model keeps its known colder steps and fits its bands above them.
4. **Plausible?** No parameter at a bound (`fs_` 0.7–1.8, `pfac` 0.7–1.3, `cv` at its `--cv-range`
   ends, `fm_` 25–120) and the table electricity MAPE near the J's (SVA19: all points 7.0 % A, 7.7 % B). Then save the
   two sets as `studies/params/<name>_kmA.json` / `_kmB.json` and validate on the Series' public units (one
   `validate_oem` job per Model and set, as SVA19V). After that the Models join a map round.

## Recipes and Fit-round variants (ADR-0011)

- **Recipes** (`config/recipes.yaml`, `recipes.py`): named recipes, each the sources, free and fixed parameters,
  bounds, fitted maxima (`fit_max`), options, weights and search of a fit; per-Series `overrides` must name their
  `hardware` feature. `shared` is the one recipe for every Series (R1 variant A), `shared2` its revision after R1/A
  (kw and t0 only with a fitted maximum, the T-CAPs without one); `r0_j`, `r0_l`, `r0_fitmax`, `r0_keymark` are the
  recipes the R0 sets were made with (variant B); `tilt_*` are study options composed with `+` (`r0_l+tilt_bsplit`).
  The `models:` block lists each Series' Fittable Models (the reference first).
  `python -m tools.modelbuild.recipes <spec> <SERIES>` prints the flag line for
  `python -m tools.modelbuild.cycle_model.model <SERIES> --name <set> <flags>`; `--check` validates the file.
- **Variants**: a round's `round.yaml` may hold `variants:` (each with its `sets`, every set naming its `recipe` and
  `flags`, and its `fitted_max`; `partial: true` for a study of some Series), stored as
  `rounds/<ROUND>/params/<VARIANT>/<SERIES>.json`. A variant is named `R1/A`; `current.py`, `limits.py`, the map
  build's `--round` and the unit pages take that spec (`--compare R0 R1/B`). `python -m tools.modelbuild.current
  --fitted-max R1/A` writes a variant's fitted maxima; `--check` checks every round and variant.
- **Tilt** (`unit_pages/data.py` `tilt`, `set_tilt`): the COP error % fitted as a plane over the outdoor and the flow
  temperature per source, its slopes in % per K and its value at −15/55, −7/35, 7/55 and 12/35 °C; on the unit pages
  (Points vs model, and per Series in the overview).

## Frequency limits: verified, proposed, fitted (ADR-0011)

- **Verified limits** live in the Model file only: `frequency_limits` rows on the Series grid and
  `frequency_max_steps`, every row with `verified: <YYYY-MM-DD>` (the day the owner signed it off) next to its source;
  `hardware_config.validate()` refuses a row or step without it. Verifying is the owner's decision. Today: the J
  monobloc (MDC05/07/09J3E5) and the L (WDG05/07/09LE5), 16 Dec 2026.
- **Proposals** live in the Series' **Frequency log** (`hw/hardware/frequency_log/<SERIES>.yaml`, `frequency_log.py`):
  `proposals`, at most one per Model, with its date, a note and the same rows and steps, every value with its source
  and confidence. The limits not verified at the switch moved there unchanged (date: the last change of those rows).
  The log also keeps every reading behind them, one entry per source (kind cap / step / run / min / dhw / quiet /
  defrost / start; status verified / snippet / unverified / manual), the weak and the contradicting included. A
  research round imports its readings (`python -m tools.modelbuild.frequency_log import FILE.json --round FRn --date
  ... --note ...`), `summary` shows them per Model and outdoor band. `tests/test_frequency_log.py` validates every file.
- **Fitted maxima** live in the Fit round (`rounds/<ROUND>/round.yaml`, `fitted_max`).
- **Which value a Unit uses** (`limits.py`, one call for the build, the manifest, `check_model` and the unit pages;
  `python -m tools.modelbuild.limits <code>` shows it): the maximum is verified, else the current round's Fitted
  maximum (except under a Proposal's known colder step, which the fit keeps), else the Proposal; the minimum (and the
  minimum stable frequency) verified, else the Proposal. Every value carries its origin: verified with its date,
  proposal with its date and log, fitted with its round. The fit itself reads only verified and proposed values
  (`limits.inputs`), never its own output.
- **The map header** carries every limit with its origin (`frequency_limits[].origin`, `frequency_max_steps[].origin`);
  `publish_maps` refuses a map whose header differs from what `limits.header` gives now (the verified values against
  the Model file, the proposed against the log, the fitted against the round the header names): verifying a limit
  means a new map.
- **Model states** (the manifest's `state`, `docs/supported-models.md`): *Unsupported* (no map), *Supported* (a map:
  shadow mode only), *Steerable* (the minimum and maximum verified at every grid point: mode on allowed). The
  integration steers only a Steerable Model; mode on for a Supported one runs as shadow with a repair issue.

## Rounds

What a run on GitHub Actions does is a **round**, in YAML (`rounds.py`):

- `config/base.yaml`: the defaults (module, Python, rows, 1-minute data, data months, unit sets).
- `studies/rounds/<name>.yaml`: one CI round, only what differs: its `jobs` (each a `name`, `module`, `units`, `flags`, …)
  or, for maps, a `maps:` block that becomes one `build_maps` job per Model. Units are unit ids, build labels of
  `units.py` (`"J"`, …) or unit sets of `base.yaml`.
- `config/run.yaml`: `round: "<name>"`, the round a push to `dev` that changes this file runs.

`python -m tools.modelbuild.rounds <name>` shows the jobs a round resolves to; `--list` lists the rounds. Older rounds
and the retired pipeline of the first cycle model (v9) are in the git history. Files stay in the integration's strict YAML subset.

**One data cache:** GitHub Actions caches are branch-scoped, so every run is on `dev`. The data job saves the cache only
when it fetched something new, and deletes the branch's older data caches, so the repository keeps one copy.

## Unit pages

Generated documentation pages per Model (ADR-0011 decision 16, amended 16 Dec 2026), from `unit_pages/`:

    pip install -r requirements-docs.txt              # mkdocs, CoolProp (the model), plotly (its plotly.min.js)
    python -m tools.modelbuild.unit_pages             # the current round -> docs/models/ (git-ignored)
    mkdocs serve                                      # Supported heat pumps > Unit maps per Model

- **Overview** (`docs/models/index.md`): per Model its Series, state, and scores (the table-electricity MAPE % on the
  KEYMARK points, on the Panasonic points and weighted by the EN 14825 average climate), scored as
  `cycle_model.model --score-only` scores a set (`residuals`, `climate_scores`), with the change against the previous round
  when there is one, and then a page `round-diff.md`: per Model the largest and mean |ΔCOP| and |Δheat| of the two
  rounds' maps and the change of the climate-weighted score.
- **A page per Model file** (51, fitted or not): the state (Unsupported / Supported / Steerable) in plain words and,
  when not Steerable, how to get it steered (a Frequency report); the Series and hardware basics; the frequency limits
  per outdoor grid point and the maximum steps with each value's origin (`limits.resolve`) and the Frequency log's
  readings; map slices (COP and heat at the maximum and the minimum frequency against the outdoor temperature at 35,
  45 and 55 °C flow, solved from the round's parameter set as `build_maps` solves a cell: COP cap and current limit
  included, water ΔT 5 K, no less than the minimum flow); every public heating point against the model, as the score
  sees it, with the ten worst ringed; the fitted parameter values in a fold-out, each linked to its entry on
  [The unit model and its fit](../../docs/unit-model.md). A Model the round does not fit shows its points without a
  prediction.
- Charts are Plotly (hover, zoom), drawn by `docs/javascripts/unit-charts.js` from JSON in the page, with
  `plotly.min.js` copied from the plotly package into `docs/models/assets/` (no CDN), in the site's light or dark
  palette. The math of `docs/unit-model.md` becomes MathML at build time (`tools/docs_hooks.py`).
- The Pages and Tests workflows run the generator before `mkdocs build --strict`; the pages are not committed.
  Without them, `tools/docs_hooks.py` adds placeholder pages, so a plain local `mkdocs build --strict` passes.

**Fitting work:** the same generator for a study set, development maps or two sources, as a small standalone site in
the git-ignored `tools/modelbuild/.cache/unit-pages/` (open `site/models/index.html` in a browser, no server needed):

    python -m tools.modelbuild.unit_pages --set <study set stem>              # studies/params/<stem>.json
    python -m tools.modelbuild.unit_pages --maps tools/modelbuild/.cache/maps/<dir>
    python -m tools.modelbuild.unit_pages --compare R0 study:<stem>           # B − A; sources: a round name,
                                                                              # round:R, study:stem, devmap:dir
    (--models a,b limits the Models; --jobs N the worker processes)

With `--compare`, each Model both cover also gets a page of ΔCOP and Δheat heatmaps over outdoor × flow temperature
at the maximum and the minimum frequency.

Development maps for these: `python -m tools.modelbuild.build_maps <SERIES> --name dev --params
tools/modelbuild/rounds/R0/params/<SERIES>.json --models <code> --map-version dev --out
tools/modelbuild/.cache/maps/R0` (about ten minutes per Model; a coarser `--maps-config` for a quick look). Never
commit or ship them (ADR-0011 decision 15).

The data layer, `unit_pages/data.py`, is plain Python (`tests/test_unit_pages_data.py`,
`tests/test_unit_pages_views.py`; the generator: `tests/test_unit_pages.py`); scores, points and map grids are cached
in `tools/modelbuild/.cache/unit-pages/data/` by the set's or map's hash. Delete that folder after a change to the
model code or the table points.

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
