# Unit maps built per Model in the model build; Home Assistant only interpolates

> Note (16 Dec 2026): since 16 Dec 2026 the Simple model is called the **Cycle model** (code: `tools/modelbuild/cycle_model/`, formerly `tools/modelbuild/simple/`); the text below keeps the old name.

Status: accepted (11 Dec 2026, owner decisions in the conversation of that day); implemented for the J monobloc (see the updates below). Supersedes ADR-0001, ADR-0005 and ADR-0008. Its electricity split (what the map and the anchors include) is superseded by [ADR-0010](0010-map-electricity-and-auxiliary-loads.md) (14 Dec 2026).

Home Assistant always runs on a **unit map**: a grid of heat and electricity per frequency, outdoor air, water temperature, outdoor humidity and pump flow, built per Model **in the model build** (GitHub Actions) and shipped as data. The integration interpolates in it, with no unit level factor on top (dropped for now), and adds the pump from its flow; it no longer solves a heat-pump model at runtime. **The models themselves (the Simple model, the Cycle model and their fitted parameters) live only in the repository's model build**, to build and validate the maps; the integration ships no model code and no fitted parameters, only maps (and their manifest). **The hardware files** (Model and Series files, the tables, KEYMARK points, frequency limits, the fitted parameters) **also move out of the integration into the main repository** (planned as `hardware/` at the top; built as `tools/modelbuild/hw/hardware/`); the build turns them into what the integration needs at runtime: the maps. The frequency limits and the minimum and maximum output are not separate values: they follow from the map itself (its frequency axis ends at the limit per outdoor temperature; minimum and maximum output are the map's heat at those ends). **Each map is named with the exact model name the HeishaMon integration (`aquarea`) reports** (e.g. `WH-MDC05J3E5 5 1ph HP`), so the integration finds its map by that name with no lookup table of its own; the manifest keys on the same names (a file name may be a slug of it). **The map's electricity is the outdoor unit's refrigerant cycle only: compressor (with its inverter) and outdoor fan.** The water pump and the electronics (controls, indoor PCB, HeishaMon-side standby, crankcase heater) are not in the map; the integration adds them per slot: the pump from its own flow and head (`measured_history.pump_kw`, as today) and the electronics as a level from the Model file (running and standby). In the build the same split is applied to every anchor before the map is fitted to it: KEYMARK points have the EN 14511 pump share and the control power taken off, Panasonic table points their pump and control power, and measured OEM electricity the modelled pump and electronics. The error-code map stays in the integration (codes and meanings are the same across the Series, one list for every Series, `custom_components/wp_optimizer/heatpump/error_codes.yaml`).

Two kinds of map per Model:

- **Table map** (the default, every supported Model): built from the Model's public data only: the Panasonic capacity tables and, where available, the Heat Pump KEYMARK EN 14825 points. Heat against frequency between two anchors per outdoor temperature: the minimum output at the Model file's minimum frequency and the maximum output at its maximum frequency (the x.5 steps and the current limit), with the Series' normalised curve shape in between (not proportional through zero). COP from the tables.
- **Extended map** (where the Series has a validated physics fit): the Series' Simple model (ADR-0008) on a fine grid, **anchored** on the Model's table points by a smooth correction field on the electricity (model discrepancy / residual kriging: a Gaussian process through the log residuals with a noise term of about 2 %, so within the measurement uncertainty, not exactly through each point; away from the points it returns to the model). Humidity, flow and fine temperature steps come from the physics; the level from the tables.

## Rules

1. **What is validated is what is shipped.** Table scores (incl. leave-one-out), the public-unit validation (full 5-minute slots only) and the own-unit checks run on the map file itself.
2. **Frequency limits belong to the map, not to the fit.** The fit places the table points at frequencies (KEYMARK minimum-load points at the minimum frequency, maximum-capacity points at the maximum frequency of the Model file); the map ends each column at the Model file's maximum frequency for the unit's own outdoor reading and at the current limit. Where the map's maximum and the table's maximum disagree, the build reports it.
3. **Resolution from measured interpolation error**, not by eye: a fine reference map (1 K air, 1 K water, 1 Hz, 10 flows, 5 % RH) is built only as a yardstick; the shipped map is the coarsest whose interpolation error stays within ~0.5 % of heat and electricity, with finer air steps where the model bends (the frost zone around −5…+5 °C) and **flow as an axis** (COP changes ~1.5–2 % per l/min around 15 l/min).
4. **Distribution: per Model, verified.** The codebase holds a small manifest (Model, map version, size, SHA-256) and every Model's table map (small). Extended maps are release assets, one file per Model and version; the integration downloads only its own Model's file once per version, accepts it only with the manifest's hash, and caches it locally. No download, a failed one or a wrong hash: the table map.
5. **Support Series by Series.** A Series is added when its Models have the prerequisites: a Panasonic table or KEYMARK points, the minimum and maximum frequency per outdoor temperature (sourced, with a confidence), and the current limit where the manual gives it. A unit with **neither KEYMARK nor Panasonic data is unsupported**.
6. **Mode on exists only for a Model with a map that has its frequency limits.** For every other Model the mode offers off and shadow only. **Models without frequency data run in shadow mode** (the plan is shown, nothing is sent) with a box at the top of the panel that explains why: steering needs reliable compressor frequency limits for the Model (the lowest and highest frequency per outdoor temperature), and those are not known yet for this Model. It asks for diagnostic data: one click builds a prefilled GitHub issue (the Frequency report form) with the minimum and maximum frequency per 1 °C of the unit's own outdoor reading, from the recorder's hourly long-term statistics (the lowest and highest hourly mean frequency over whole running hours, hot water excluded) and the hours behind each value. Only aggregates, the Model (for a Model HeishaOpt does not know: HeishaMon's model string and the unit codes in it) and the HeishaOpt version; the user reviews and submits it on GitHub; nothing is sent automatically.

## Order

0. The map pipeline on the J monobloc (Simple model SVA14 ramp3 + anchor per Model; SVA15A/SVA15AV: leave-one-out 6.08 → 5.2–5.3 %, public 7J day error 6.67 → 6.23 %).
1. T-CAP J, 2. L, 3. K / T-CAP K, 4. M, then H / T-CAP H and the splits (sharing outdoor units with monoblocs where they do).

## Why

- A plan with the model called directly took more than 25 minutes for 24 hours on the developer's Home Assistant (about 32,000 COP questions per 48-hour plan, each a frequency search of ~10 model solves); with a map it takes 16–18 s, independent of the map's size.
- The coarse runtime grid hid a jump in the frost term (+67 % to 0 within 0.5 K of air) and cost ~2 % in plan cost in the frost zone; a map checked in the build would have shown it.
- One runtime for every Series; no port of study code to keep identical; no unsolved points at runtime.

## Considered Options

- Keep fitted parameters in the codebase and build the grid in Home Assistant (the state on 11 Dec 2026): rejected for the reasons above.
- Maps at 1 K / 1 Hz / 10 flows / 5 % RH everywhere: ~8 million points (~65–110 MB) per Model: too heavy to ship or hold in memory; used only as the yardstick.
- A correction field exactly through the table points: leave-one-out showed it chases noise (the sources disagree by a few % at neighbouring conditions); a field within ~2 % generalises.
- All maps in the codebase: acceptable at ~1–10 MB in total, but per-Model download scales to more Series and finer maps.

## Update 11 Dec 2026: KEYMARK only, for now

The maps are anchored on **Heat Pump KEYMARK points only**; the Panasonic capacity tables are not used. The manuals state no conditions for them (flow, humidity, defrost), part of each table is held at the nominal output rather than at the maximum, and some values are implausible (WH-MDC09J3E5 at −20 °C: 5330 W at W25, 6430 W at W35). Round SVA16 confirmed it: fitted on the J tables alone, the model misses the KEYMARK points by 11.7 % (minimum-load points +17 %), and neither flow assumption (ΔT 5 K per point, or one rated flow) helps. A Model without KEYMARK points has no map for now (unsupported).

## Update 11 Dec 2026 (afternoon): the J map is built from SVA19 A

The J build uses **SVA19 A**: KEYMARK EN 14825 points plus the EN 14511 rated A7/W35 and A7/W55 points, with the 5J warmer-climate data-entry slip corrected (KEYMARK lists two values for the same +2 °C test; W35 COP 3.05 and W55 COP 2.46 kept), defrost level fitted freely (ramp form). Public 7J units: day error 8.63 % (bias +4.1 %), 6.25 % with a unit factor; the owner's 5J 2.5 %/day.

Rejected the same day:

- Panasonic's EN 14511 A2/W35 declarations (15–21 % above KEYMARK at the same load and flow; only A7 is lab-tested by KEYMARK, A2/W35 is never certified). As clean-coil points (SVA19 B) they improve the OEM check but do not pin the defrost term.
- The whole Panasonic table as clean-coil figures (SVA20): good on the OEM units (6.90 %) but 7.8 % too optimistic on KEYMARK's −7..+2 °C points, and the table's own drop from +7 to +2 °C needs a defrost loss, so the table is not clean coil.
- A refrigerant-side coil gap Te = Ts − ue·qe instead of the fixed 2 K (SVA21): worse (day error 10.4–10.6 %, the owner's 5J 7.8–8.6 %).

Known weakness: without the tables the model overestimates power at high load (+33 % at 55–90 Hz on the OEM units) and underestimates it at −15/−20 °C; the frequency reports and later rounds are to fill that corner.

## Update 11 Dec 2026 (afternoon): the map grid and its distribution (step 0 built)

- **Ranges from the hardware files, steps from the build's config.** The Series file holds the manual's operating ranges, split into `operating_range.heating` and `.cooling` (outdoor air, water outlet, pump flow, each sourced); the Model file the frequency limits. They set the map's ends. The steps live in `tools/modelbuild/config/maps.yaml`. The map is the heating map.
- **Steps** (chosen from the measured mid-point interpolation error of the J model, SVA19 A, against the ~0.5 % target):

  | Axis | Step | Range (J) | Why |
  |---|---|---|---|
  | Outdoor air | 1 K everywhere (owner) | −20…35 °C | the frost term bends sharply between −8 and +6 °C (1 K: ≤ 0.2 % at 25 Hz, ≤ 1.1 % at 60 Hz; 2 K up to 4.7 %); elsewhere 1 K is far below the target |
  | Return water | 4 K | 15…60 °C (outlet minimum − 5 K … outlet maximum) | 4 K: 0.13 % |
  | Frequency | 4 Hz | the Model's lowest minimum … highest maximum | 4 Hz: 0.28 % |
  | Outdoor humidity | 5 % | 50…100 % | near 0 °C humidity drives the frost (5 %: ≤ 0.5 %, 10 %: 2 %); below 50 % is clamped |
  | Pump flow | 3 l/min | 7…31 l/min | a lookup axis, not folded to one flow: the pump steering varies it (3 l/min: ~0.45 %; COP +0.55 % per l/min at fixed return) |

  About 1 million points per Model. The build reports the interpolation error on random off-grid points against the model itself.

- **Electricity**: the refrigerant cycle only (compressor + outdoor fan); the build takes the study's 10 W controls term off, the integration adds the pump (from its flow) and the electronics (the manifest's `electronics_kw`).
- **Download per Model** (owner): the files live on the orphan branch `maps` (no shared history with the code branches, so they do not grow them; owner, 11 Dec: for now, instead of release assets, which HACS would take for integration versions); the integration's `maps/manifest.json` lists name, code, version, a raw URL pinned to a commit of that branch, size and SHA-256. A separate maps repository (own release cycle) was considered and deferred. Rule 4's "table map in the codebase" is dropped for now: a Model without a downloaded map keeps today's sources (the fitted model's grid, the table, the defaults).
- **File format**: gzip of a JSON header line and little-endian float32 [heat, electricity] per point; NaN ends a column (no solve, heat no longer rising, the current limit). In Home Assistant the values stay a compact array (~10 MB per Model).

## Update 11 Dec 2026 (evening): maps only, the manifest is the catalogue

- The integration has no model code of its own any more: no reference tables, no table COP, no capacity learning, no
  fitted model and no default unit at runtime. A Model without a unit map is **not supported** (no plan, no steering).
- `maps/manifest.json` (format 2, generated by `tools/modelbuild/map_manifest.py` from the `maps` branch and the
  hardware files) is the Model catalogue: HeishaMon names → Model, the map (version, pinned URL, size, sha256), the
  frequency limits and steps, the operating range, the deice condition, the hottest tank it reaches by itself, the refrigerant's saturation curve and two
  labels, `oem_validated` and `user_validated` (plain booleans; the evidence stays in
  `tools/modelbuild/config/map_validation.yaml`). Support levels and the OEM validation gate are dropped.
- Frequency limits: the build cuts only reading-independent limits out of the map; the steps per outdoor reading stay
  in the manifest/header and are applied at runtime, so the alternative sensor's offset reading keeps working.
- The map's values include the unit's electronics from 2026.12.11-3 on (header `electronics_kw_included`); the pump is
  added at runtime from the flow. The plan chooses the pump flow per step from the map's flow axis.
- No unit level factor or other local scaling of the map (unchanged).
- Rule 6 in its built form: Mode on is offered for every Model in the manifest (`frequency_report.steering_support`),
  and the manifest build refuses a Model without its frequency limits. A Model not in the manifest is not supported;
  the panel box asks for its frequency data.
