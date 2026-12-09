# The integration ships one fitted model plus hardware files; the model build owns everything else

The Home Assistant integration holds only what it needs at runtime: Series and Model YAML files (manual specs and estimates, each with a source), one YAML file per refrigerant, and one generated `hardware/fitted_model.yaml` (the shared physics model fitted jointly across all public MID-metered units, with a header naming fit round, date, code version, units and data months; never edited by hand). Data selection, fit-round settings (a base YAML plus one YAML per round under `tools/modelbuild/config/`), per-unit results of the public units and fits only run in the model build on GitHub Actions on public data; a user's own data is used only for local calibration inside their integration. A Model overrides its Series one level deep (replacing `HW_BASE`); the integration refuses a fitted model that does not match its files or code version, falls back to the reference tables, and offers a prefilled GitHub issue.

## Considered Options

- Constants and fitted values in Python modules (`series_data.py`, `HW_BASE`): rejected, hard for users to contribute to and mixes hand-entered facts with generated values.
- Per-unit fitted models in the integration: rejected, a new user's unit is never among the fitted ones; one shared model plus Unit factors generalises.
