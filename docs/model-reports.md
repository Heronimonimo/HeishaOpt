# Model reports: how to help

[Supported Models](supported-models.md) lists every Model HeishaMon supports with what is known about it. Two kinds of
report from users fill it in: a **Model report** (how well the unit map matches your heat pump; an accepted report that
does not contradict the map gives the Model its *User validated* checkmark) and a **Frequency report** (the compressor's
frequency limits, which a Model needs before HeishaOpt steers it).

A report *contradicts* the map when its electricity bias is beyond ±`reports.demote_bias_pct` %
(`tools/modelbuild/config/base.yaml`), or the defrost behaviour contradicts the deice rule; it then does not validate
the Model. HeishaOpt learns no frequency limits on site: a Model's limits come only from the table it ships with, and
the way to get them in (and your Model steered) is a Frequency report.

## Model reports

A report is a GitHub issue from the **Model report** form (label `model-report`). HeishaOpt will fill it in for you
(*Report model accuracy*); you review it and submit it yourself. It holds one YAML block:

```yaml
heishaopt_model_report: 1          # format version
model: "MDC05J3E5"                 # the Model code (outdoor / monobloc unit)
heishaopt_version: "2026.12.0b1"
map_version: "2026.12.11-2"        # the unit map's version (Diagnostics)
connection: "HeishaMon"            # where the readings come from: HeishaMon or PanaProxy (since 2026.12.0)
electricity_mae_pct: 3.0           # the model's electricity at your measured heat: mean abs error, %
electricity_bias_pct: 0.0          # ... and mean error, %
heat_mae_pct: 2.0                  # the model's heat at your measured frequency: mean abs error, % (#67)
heat_bias_pct: 0.0                 # ... and mean error, % (positive: the map expects more heat than you measure)
deice_rule_contradicted: false     # optional
note: "short, no personal data"    # optional
```

Only these fields are kept (a report from an older version may still carry `frequency_limits`, learned on site; they are
read as before, but new reports leave them out). No location, no entity names, no raw data. A maintainer accepts a report with the label
`accepted`; the workflow *User model reports* then updates `tools/modelbuild/config/user_reports.yaml` (issue number,
Model, version and the numbers; no author) and [Supported Models](supported-models.md).

## Steering needs verified frequency limits (ADR-0009, ADR-0011)

HeishaOpt steers a heat pump (mode on) only when it is *Steerable*: in HeishaOpt's Model catalogue (a unit map ships for it) with its minimum and maximum compressor frequency verified at every point of the Series grid. HeishaOpt does not learn the limits from your history; it uses the table it ships with. Otherwise it runs in shadow mode and the panel asks for a *Frequency report*: per 1 °C of the unit's own outdoor reading the lowest and highest hourly mean frequency over whole running heating hours, from the recorder's hourly statistics, opened as a prefilled GitHub issue (label `frequency-report`; the panel's *Share frequency data*, once the history holds `frequency_report.min_hours` such hours) that the user reviews and submits. Accepted reports that agree become the Model file's limits, with the issues as their source. A heat pump with neither a Panasonic table nor KEYMARK data (no Model file) is unsupported.

The panel builds the report from your recorder (*Share frequency data*, in the notice at the top or under *Contribute*, for every Model) and opens the form with it filled in. A Frequency report holds one YAML block (form *Frequency report*, field *Report*):

```yaml
heishaopt_frequency_report: 1                  # format version
model: null                                    # the Model code; null for a Model HeishaOpt does not support yet
top92: "WH-SXC09H3E5 9 1ph T-CAP"              # HeishaMon's model string (its label or the 10 bytes): names the unit
unit_codes: ["WH-SXC09H3E5"]                   # the Panasonic unit codes in it
hp_model_setting: "MDC05H3E5"                  # only when a Model was chosen by hand in the setup
heishaopt_version: "2026.12.1"
connection: "HeishaMon"
period: ["2022-10-03", "2026-12-15"]           # first and last hour used
running_hours: 412
tank: true                                     # HeishaMon's DHW installed (TOP100), when known
hot_water: {by: ["heat_power", "tank_temp"], left_out_hours: 230, unfiltered_hours: 0}   # how hot-water hours were left out
bins:                                          # per 1 °C of the unit's own outdoor reading:
  - [-7, 55, 31, 66.5, 3, 21]                  # [outdoor_c, hours, min_hz, max_hz, near_min_hours, near_max_hours]
```
