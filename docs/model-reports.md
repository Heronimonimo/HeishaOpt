# Model reports: how to help

[Supported Models](supported-models.md) lists every Model HeishaMon supports with what is known about it. Two kinds of
report from users fill it in: a **Model report** (how well the unit map matches your heat pump; an accepted report that
does not contradict the map gives the Model its *User validated* checkmark) and a **Frequency report** (the compressor's
frequency limits, which a Model needs before HeishaOpt steers it).

A report *contradicts* the map when its electricity bias is beyond ±`reports.demote_bias_pct` %
(`tools/modelbuild/config/base.yaml`), or the defrost behaviour contradicts the deice rule; it then does not validate
the Model. Reported frequency limits are collected per Model as medians with their count, as proposals for the Model
file.

## Model reports

A report is a GitHub issue from the **Model report** form (label `model-report`). HeishaOpt will fill it in for you
(*Report model accuracy*); you review it and submit it yourself. It holds one YAML block:

```yaml
heishaopt_model_report: 1          # format version
model: "MDC05J3E5"                 # the Model code (outdoor / monobloc unit)
heishaopt_version: "2026.12.0b1"
map_version: "2026.12.11-2"        # the unit map's version (Diagnostics)
electricity_mae_pct: 3.0           # the model's electricity at your measured heat: mean abs error, %
electricity_bias_pct: 0.0          # ... and mean error, %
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
Model, version and the numbers; no author) and [Supported Models](supported-models.md).

## Steering needs frequency limits (ADR-0009)

HeishaOpt steers a heat pump (mode on) only when it is in HeishaOpt's Model catalogue (a unit map ships for it), and that needs its Model file to give the compressor's maximum frequency per outdoor temperature (at least 3 points of the Series grid, or `frequency_max_steps`). Without them it runs in shadow mode and the panel asks for a *Frequency report*: per 1 °C of the unit's own outdoor reading the lowest and highest hourly mean frequency over whole running heating hours, from the recorder's hourly statistics, opened as a prefilled GitHub issue (label `frequency-report`) that the user reviews and submits. Accepted reports that agree become the Model file's limits, with the issues as their source. A heat pump with neither a Panasonic table nor KEYMARK data (no Model file) is unsupported.
