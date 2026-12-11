# Support levels: what they mean and how to help

Every Model in [Supported Models](supported-models.md) has a support level: **Bronze**, **Silver** or **Gold**, or
none (*Unrated*). It says what HeishaOpt's cycle model for that Model is based on and how well it is shown to work.
The level is derived by the model build (`tools/modelbuild/support.py`), never set by hand; the thresholds are under
`levels:` and `gate:` in `tools/modelbuild/config/base.yaml`.

| Level | Means | Needs |
|---|---|---|
| Gold | live data, verified by users | Silver + at least one accepted user report that does not contradict the model |
| Silver | live data beats the tables | OEM live data from public units that beats the table fits on held-out data |
| Bronze | table data | a Panasonic capacity table and/or HP KEYMARK data for the Model |
| Unrated | no table | nothing: Series defaults and local learning only |

(Before 10 December 2026 there were four levels; each moved one down, so a Model without a table, then Bronze, has
no level now. See the [changelog](../CHANGELOG.md).)

## Bronze

**Trained on table data.** The Model's manufacturer tables (the Panasonic service-manual capacity table and/or the
HP KEYMARK EN 14825 / EN 14511 data) are used:

- **Bronze (table fit):** the cycle model is fitted on the tables. It ships in the fitted model when, on table points
  it did not see (every third point per Model and source, Panasonic and HP KEYMARK alike), it predicts the electricity
  better than the raw reference table as HeishaOpt would use it, solves every one of those points and its parameters
  are physically sane (the compressor efficiency not at its bound). Every Model with a table is meant to run on such a
  fit. Defrosts like for like: the table values are integrated over the test, defrosts included (cold, humid points),
  the cycle model is steady, so the fit is fitted and scored as HeishaOpt predicts a point: the steady cycle at the
  rating humidity (wet bulb 1 K below the dry bulb) plus HeishaOpt's own defrost cost there (`defrost_plan.py`); the raw
  table is scored as it is. Results scored this way are decided on all held-out points; earlier ones (round TF2-TF4)
  on the points above 2 °C.
- **Bronze (table, not fitted):** the fit lost to the raw table (or its parameters are not plausible); HeishaOpt uses
  the raw reference table. The Models and the reason are listed in `tools/modelbuild/config/raw_table_only.yaml`.

Either way the table fit's score on held-out table points is shown as information. For Series with public live data,
the docs show how far a table fit is from real measurements (the selection gate's table-data column): that is the
accuracy to expect at Bronze.

*How to help:* if you have a heat pump of this Series with MID-class heat and electricity meters, publish it on
[heatpumpmonitor.org](https://heatpumpmonitor.org): two such units with a full winter can make the Series Silver.

## Silver

**OEM live data beats the tables.** The Series is fitted on public units with a MID class-2 heat meter and a class-1
electricity meter ([units](units.md)), and that fit is shown to beat independent table fits on held-out data (the
*selection gate*, `tools/modelbuild/gate.py`, decision `live`): both are scored on the same test data never used for
fitting (the newest winter and held-out units); the live-data fit must have a lower mean abs error by
`gate.mape_gain_min` points and may be at most `gate.cold_margin` points worse below −2 °C. It also needs at least
`levels.silver_min_units` qualifying units and `levels.silver_min_winters` full heating seasons (mid October to mid
April) of data. Before the gate has run, or while units or a winter are missing, a Model that could become Silver is
shown as *Silver pending*.

*How to help:* send a model report (below): one accepted report that agrees with the model makes it Gold. Until then
a Silver Model shows *Gold pending*.

## Gold

**Silver, verified by users.** At least one accepted user report for this Model that does not contradict the model.

## Unrated

**No level.** There is no capacity table for the Model. HeishaOpt still works: it starts from its Series' defaults
and learns your heat pump locally (unit heat factor, frequency limits, COP).

*How to help:* point us to a service manual with a *Heating Capacity Table* for the Model, or its HP KEYMARK
certificate (the **Hardware data** issue form).

## Verified by N users

At every level, the badge counts the accepted user reports for that Model; a Bronze Model with reports stays Bronze
(Gold needs Silver) but shows the badge. A report *contradicts* the model when its unit heat factor is off 1 by more
than `levels.demote_factor_drift`, its electricity bias is beyond ±`levels.demote_bias_pct` %, or the defrost
behaviour contradicts the deice rule. Then the verification is removed (a Gold Model drops to Silver) and the docs
show a note until the model is fixed. Reported learned values (the unit heat factor, frequency limits) are collected
per Model as medians with their count, as proposals for the Model file.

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

## Steering needs frequency limits (ADR-0009)

HeishaOpt steers a heat pump (mode on) only when its Model file gives the compressor's maximum frequency per outdoor temperature (at least 3 points of the Series grid, or `frequency_max_steps`). Without them it runs in shadow mode and the panel asks for a *Frequency report*: per 1 °C of the unit's own outdoor reading the lowest and highest hourly mean frequency over whole running heating hours, from the recorder's hourly statistics, opened as a prefilled GitHub issue (label `frequency-report`) that the user reviews and submits. Accepted reports that agree become the Model file's limits, with the issues as their source. A heat pump with neither a Panasonic table nor KEYMARK data (no Model file) is unsupported.
