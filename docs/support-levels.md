# Support levels: what they mean and how to help

Every Model in [Supported Models](supported-models.md) has a support level. It says what HeishaOpt's cycle model for
that Model is based on and how well it is shown to work. The level is derived by the model build
(`tools/modelbuild/support.py`), never set by hand; the thresholds are under `levels:` and `gate:` in
`tools/modelbuild/config/base.yaml`.

## Bronze

**Basic.** There is no capacity table for the Model. HeishaOpt starts from its Series' defaults and learns your heat
pump locally (unit heat factor, frequency limits, COP).

*How to help:* point us to a service manual with a *Heating Capacity Table* for the Model, or its HP KEYMARK
certificate (the **Hardware data** issue form).

## Silver

**Trained on table data.** The Model's manufacturer tables (the Panasonic service-manual capacity table and/or the
HP KEYMARK EN 14825 / EN 14511 data) are used:

- **Silver (table fit):** the cycle model is fitted on the tables, and it reproduces table points it did not see
  within `levels.silver_holdout_max_pct` (mean abs error of the electricity). Its parameters ship in the fitted model.
- **Silver (table, not fitted):** the fit does not meet that bar (or is not done yet); HeishaOpt uses the raw
  reference table.

For Series with public live data, the docs show how far a table fit is from real measurements (the selection gate's
Silver column): that is the accuracy to expect at Silver.

*How to help:* if you have a heat pump of this Series with MID-class heat and electricity meters, publish it on
[heatpumpmonitor.org](https://heatpumpmonitor.org): two such units with a full winter can make the Series Gold.

## Gold

**Trained on live data.** The Series is fitted on public units with a MID class-2 heat meter and a class-1
electricity meter ([units](units.md)), and that fit is shown to beat the Silver fit on held-out data (the
*selection gate*, `tools/modelbuild/gate.py`): both are scored on the same test data never used for fitting (the
newest winter and held-out units); Gold must have a lower mean abs error by `gate.mape_gain_min` points and may be at
most `gate.cold_margin` points worse below −2 °C. It also needs at least `levels.gold_min_units` qualifying units
and `levels.gold_min_winters` full heating seasons (mid October to mid April) of data. Before the gate has run, a
Model that could become Gold is shown as *Gold pending*.

*How to help:* send a model report (below): one accepted report that agrees with the model makes it Platinum.

## Platinum

**Gold, verified by users.** At least one accepted user report for this Model that does not contradict the model.

## Verified by N users

At every level, the badge counts the accepted user reports for that Model. A report *contradicts* the model when its
unit heat factor is off 1 by more than `levels.demote_factor_drift`, its electricity bias is beyond
±`levels.demote_bias_pct` %, or the defrost behaviour contradicts the deice rule. Then the verification (and
Platinum) is removed and the docs show a note until the model is fixed. Reported learned values (the unit heat
factor, frequency limits) are collected per Model as medians with their count, as proposals for the Model file.

## Model reports

A report is a GitHub issue from the **Model report** form (label `model-report`). HeishaOpt will fill it in for you
(*Report model accuracy*); you review it and submit it yourself. It holds one YAML block:

```yaml
heishaopt_model_report: 1          # format version
model: "MDC05J3E5"                 # the Model code (outdoor / monobloc unit)
heishaopt_version: "0.29.0"
fitted_model_round: "Y"            # the fitted model's round (Diagnostics)
heating_days: 30                   # days of heating behind the numbers
electricity_mae_pct: 3.0           # the model's electricity at your measured heat: mean abs error, %
electricity_bias_pct: 0.0          # ... and mean error, %
heat_mae_pct: 5.0                  # the model's heat: mean abs error, %
heat_bias_pct: 0.0
unit_heat_factor: 1.0              # optional: your learned unit heat factor
frequency_limits:                  # optional: learned limits per outdoor range (°C)
  - outdoor_c: [-2, 2]
    min_hz: 19.5
    min_stable_hz: 19.5
    max_hz: 46.5
  - outdoor_c: 7
    max_hz_at_least: 32.6          # only a lower bound seen
deice_rule_contradicted: false     # optional
note: "short, no personal data"    # optional
```

Only these fields are kept. No location, no entity names, no raw data. A maintainer accepts a report with the label
`accepted`; the workflow *User model reports* then updates `tools/modelbuild/config/user_reports.yaml` (issue number,
Model, version and the numbers; no author) and the generated docs.
