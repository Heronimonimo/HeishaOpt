# Model reports: how to help

[Supported Models](supported-models.md) lists every Model HeishaMon supports with what is known about it. Users fill it in
with a **Heat pump report**: one button, *Share heat pump data* on the panel's *Contribute* tab, and one GitHub issue
with two parts:

1. **How far the model is off** (the *accuracy part*): how well the fitted model matches your heat pump. An accepted report that
   does not contradict it gives the Model its *User validated* checkmark. It needs a day of heating and a supported
   Model.
2. **Frequency limits** (the *frequency part*): the compressor's lowest and highest frequency at each outdoor temperature,
   which a Model needs before HeishaOpt steers it
   ([what is known now](https://heronimonimo.github.io/HeishaOpt/frequency-limits/)). It comes from your history, once that holds 50 running hours.

The report has the parts your install has; the panel says which, and why one is missing. Until 2026.12.0b50 these were two
separate reports, the *Model report* and the *Frequency report*; those are still read.

A report *contradicts* the model when its electricity bias is beyond ±`reports.demote_bias_pct` %
(`tools/modelbuild/config/fitted.yaml`), or the defrost behaviour contradicts the deice rule; it then does not validate
the Model. HeishaOpt learns no frequency limits on site: a Model's limits come only from the table it ships with, and
the way to get them in (and your Model steered) is a Frequency report.

## Model reports

The accuracy part is one YAML block in the GitHub issue (form **Heat pump report**, field *Report*). HeishaOpt fills it in;
you review the issue and submit it yourself:

```yaml
heishaopt_model_report: 1          # format version
model: "MDC05J3E5"                 # the Model code (outdoor / monobloc unit)
heishaopt_version: "2026.12.0b1"
model_version: "2027.1.2-2"      # the fitted model's version (up to 2026.12.0b57: map_version, the unit map's)
connection: "HeishaMon"            # where the readings come from: HeishaMon or PanaProxy (since 2026.12.0)
electricity_mae_pct: 3.0           # the model's electricity at your measured heat: mean abs error, %
electricity_bias_pct: 0.0          # ... and mean error, %
heat_mae_pct: 2.0                  # the model's heat at your measured frequency: mean abs error, % (#67)
heat_bias_pct: 0.0                 # ... and mean error, % (positive: the model expects more heat than you measure)
deice_rule_contradicted: false     # optional
note: "short, no personal data"    # optional
```

Only these fields are kept (a report from an older version may still carry `frequency_limits`, learned on site; they are
read as before, but new reports leave them out). No location, no entity names, no raw data. A maintainer accepts this part with the label
`accepted` (it does not verify the frequency limits: those are verified in the Model file); the workflow *User model reports* then updates `tools/modelbuild/config/user_reports.yaml` (issue number,
Model, version and the numbers; no author) and [Supported Models](supported-models.md).

## Steering needs verified frequency limits (ADR-0009, ADR-0011)

HeishaOpt steers a heat pump (mode on) only when it is *Steerable*: in HeishaOpt's Model catalogue with its minimum and maximum compressor frequency verified at every point of the Series grid. HeishaOpt does not learn the limits from your history; it uses the table it ships with. Otherwise it runs in shadow mode and the panel asks for a *Frequency report*: per 1 °C of the unit's own outdoor reading the lowest and highest hourly mean frequency over whole running heating hours, from the recorder's hourly statistics, in the prefilled Heat pump report (label `frequency-report`; the panel's *Share heat pump data*, once the history holds `frequency_report.min_hours` such hours) that the user reviews and submits. Accepted reports that agree become the Model file's limits, with the issues as their source. A heat pump with neither a Panasonic table nor KEYMARK data (no Model file) is unsupported.

The panel builds the report from your recorder (*Share heat pump data*, in the notice at the top or under *Contribute*, for every Model) and opens the form with it filled in. The frequency part is its own YAML block in the same *Report* field:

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
cooling: {hours: 320, unfiltered_hours: 0}     # cooling, apart from heating: the water leaves colder than it returns
bins:                                          # per 1 °C of the unit's own outdoor reading:
  - [-7, 55, 31, 66.5, 3, 21]                  # [outdoor_c, hours, min_hz, max_hz, near_min_hours, near_max_hours]
cooling_bins:                                  # the same while cooling, only when it cooled
  - [28, 41, 13.5, 44.5, 6, 2]
```
