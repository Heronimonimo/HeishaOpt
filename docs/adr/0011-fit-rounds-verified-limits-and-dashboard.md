# Hardware files hold hardware and Verified limits only; every fit is a full Fit round in its own folder; a local dashboard compares rounds

Status: accepted (16 Dec 2026, owner decisions in the review of the map-building process that day); not implemented yet. Supersedes [ADR-0006](0006-table-points-in-the-model-files.md) (table points in the Model files; raw KEYMARK CSVs kept out of the repository). Supersedes in [ADR-0010](0010-map-electricity-and-auxiliary-loads.md): "the Model file is the one source of the frequency limits", "a new parameter set replaces the current one when its KEYMARK error is better" and the Panasonic-inferred maximum "marked inferred in the Model file". The rest of ADR-0010 stands.

The Model files had become the place for everything about a Model: hardware values, about 650 lines of table points, HeishaMon names, and frequency limits from manuals, forums, owner measurements and the fit (the fitted maximum was written back into them with low confidence). Fits were made per Series in rounds that each covered a few Series, so "the current fit" was 13 separate parameter sets, chosen by a `params_set` field in each Series file. Nothing showed how maps changed from one round to the next.

## Decisions

### Data

1. **Model files** (`tools/modelbuild/hw/hardware/models/`) hold only hardware values, the operating range and **Verified limits**. Every frequency-limit row (minimum, maximum, minimum stable, maximum steps) carries `verified: <date>` next to its source; `hardware_config.validate()` refuses a row without it. At the switch only the J monobloc limits (MDC05/07/09J3E5) are verified (owner, 16 Dec 2026); all other limits move to the Frequency logs as Proposals.
2. **KEYMARK** points are kept as the raw CSV per subtype in `tools/modelbuild/hw/data/keymark/`, committed with an attribution README (the data are not under the repository's licence; the scheme owner's rights are unaffected). `subtypes.yaml` there holds the mapping subtype → Models, fetch dates, exclusions and corrections, each with its source. Derived values (elec = Pdh/COPd, the building load, `min_load`) are computed in code, not stored.
3. **Panasonic** points go in one CSV per Model, `tools/modelbuild/hw/data/panasonic/<code>.csv`: `outdoor_c, water_c, heat_kw, elec_kw, mode, document, section`; cooling rows have `mode = cooling`.
4. **HeishaMon identity** (`top92_labels`, `heishamon_codes`) moves from the Model files to `heishamon_models.yaml`.
5. **Frequency logs** (`hw/hardware/frequency_log/<SERIES>.yaml`) hold every reading with its source, and the Proposals made from them. `python -m tools.modelbuild.frequency_log import-issues` imports every Frequency report labelled `accepted` that is not in a log yet, as a research round, with the issue as its source. It finds the Series from the report's HeishaMon model string, since an Unsupported Model has no Model file. The owner decides what becomes a Proposal or a Verified limit.

### Fitting

6. **Recipes**: `tools/modelbuild/config/recipes.yaml` holds one shared recipe and per-Series overrides. An override must name the hardware feature that justifies it in a `hardware:` field (for example a subcooler bypass); `validate()` refuses one without it. The aim is as few per-Series differences as the hardware allows.
7. **Fit round**: a round fits every **Fittable Model** (37 today) and lives in its own folder, `tools/modelbuild/rounds/<ROUND>/`: its config (only what it changes against the recipes), a parameter file per job and the Fitted maxima. Nothing from a round is copied into a Model or Series file. A round may hold variants; one is kept.
8. **Current round**: `tools/modelbuild/config/current_round.yaml` names the current round and its kept variant, with the date and why it was accepted. Accepting a round is the owner's decision and one line in a commit; a newer round is not current until then. The `params_set` field leaves the Series files.
9. **Studies**: partial or experimental fits live in `studies/<NAME>/`. They are never current and never the source of a map. The existing round files and parameter sets move there unchanged.
10. **R0 and R1**: R0 is assembled without refitting from today's 13 current parameter sets (nh1_j, ub1_js, nh1_js5, nh1_k, nh1_k3, nh1_l, nh1_tc, nh1_tc16, tck1_tck, h2_hs12_t, h2_tch_t, h2_tchs_t, h2_tchs16_t) and starts as the current round, so `check_model` and map builds keep working through the switch. R1 compares variant A, one shared recipe that collects the improvements single Series got (fitted maximum; all sources with `kw`, `t0` free and the Panasonic full-load points below the maximum; known maximum steps as upper bounds; defrost heat, already everywhere since NH1), with variant B, today's per-Series recipes. An override survives only where B is clearly better and a hardware feature explains it.

### Limits

11. **Which limit a Unit uses**: a Verified limit always wins. Without one, the maximum is the round's Fitted maximum, or a Proposal where the fit does not identify it (T-CAP K and H today); the minimum is a Proposal, or the fitted one where there is no Proposal. The integration uses these limits as its map and manifest carry them and learns none on site (owner, 16 Dec 2026): the unit's own history feeds only the Frequency report, the way a Model's limits get verified.
12. **The map header carries every limit with its origin** (verified with its date, proposed, or fitted with its round). Publishing checks verified limits against the Model file, proposed ones against the Frequency log and fitted ones against the round.
13. **Model states**: an **Unsupported Model** has no map and cannot use the integration yet. A **Supported Model** has a map and runs in shadow mode. A **Steerable Model** has a map whose minimum and maximum are verified, and may run with mode on. The integration's steering gate reads the map's limit origins, not the manifest's list of Models.
14. **Verifying limits means a new map**: the map's frequency axis is built from the limits, and verified values will almost always differ slightly from fitted ones, so the map is rebuilt and republished; no separate limits channel in the manifest.

### Maps and unit pages

15. **Production maps** are built only on GitHub Actions from the current round, with the owner's OK, and published on the `maps` branch (ADR-0009). **Development maps** may be built locally, one command per round, into the git-ignored `tools/modelbuild/.cache/maps/<ROUND>/`, for comparison only; they are never committed or shipped. AGENTS.md says this.
16. **Unit pages** (amended 16 Dec 2026, see the note below): generated documentation pages per Model in the docs site, and the same generator as a local command for fitting work; charts in Plotly. They read the Model and Series files, the KEYMARK and Panasonic data, the Frequency logs, the round folders and studies, and development maps. Views: scores across rounds (KEYMARK, Panasonic, climate-weighted; change against the previous round); points against model with residuals; frequency limits per outdoor band (verified, proposed, fitted, and every log reading); map slices (solved from the parameters); the fitted parameters; map difference between two rounds or sources. ~~Dashboard: a read-only Streamlit app, `tools/modelbuild/dashboard/app.py`, run locally, its dependencies in `requirements-dashboard.txt`.~~

### Amendment, 16 Dec 2026: unit pages instead of a Streamlit dashboard

Owner decision, the same day: the Streamlit dashboard is replaced by generated documentation pages per Model (`python -m tools.modelbuild.unit_pages`: an overview of the round with the scores and the difference to the previous round, and a page per Model with its state, frequency limits, map slices, points against the model and the fitted values), generated by the Pages and Tests workflows before the site is built and not committed, plus the same generator as a local command (`--set`, `--maps`, `--compare A B`) that writes a small standalone site to the git-ignored `tools/modelbuild/.cache/unit-pages/`. A page describes the model's formulas and parameters (`docs/unit-model.md`). Why: the pages have public value (a user sees what the map of their Model rests on, and how to get it steered) where a local app helps only the developer; static pages need no server; and Streamlit's HTML embedding the app relied on is deprecated. What a static page cannot do, solve an arbitrary slice on demand, the local command covers by regenerating. The data functions (`unit_pages/data.py`) are the dashboard's.

## Considered and rejected

- **Table points in the Model files** (ADR-0006): mixed public data with hardware facts and made a KEYMARK refresh a 37-file diff; the raw CSVs are smaller to review and re-fetch.
- **The newest round is current automatically**: accepting a fit is a decision, not a side effect of fitting.
- **Partial rounds per Series**: they made "the current fit" a patchwork; full rounds are comparable as a whole.
- **Verified limits in the manifest, map unchanged**: the map's frequency axis depends on the limits.
- **Only verified limits in the map header**: shadow units would need a second source of limits.
- **Round maps as CI release assets**: HACS treats releases as integration versions (ADR-0009). **Static HTML report**: cannot solve slices on demand (taken up after all by the amendment above: generated per round, with a local command for other sources). **Dashboard in the integration**: the build's data do not belong in users' installations.

## Consequences

- At the switch the L Models (WDG05/07/09LE5) drop from Steerable to Supported (shadow only) until their limits are verified.
- The Frequency report flow must work for this to scale: today the form is not on the default branch `main` and nothing imports accepted reports (checked 16 Dec 2026). The banner's *Share frequency data* button that never showed and reports from Unsupported Models that named the Model "unknown" are fixed (they now carry HeishaMon's model string and the unit codes in it).
- `table_points.py`, the extractors, `check_model`, `fitted_max.py`, `build_maps.py`, `map_manifest.py`, `publish_maps.py` and the integration's steering gate change; the Model files shrink to their hardware.
