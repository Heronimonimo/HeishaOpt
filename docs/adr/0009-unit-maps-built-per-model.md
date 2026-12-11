# Unit maps built per Model in the model build; Home Assistant only interpolates

Status: proposed (11 Dec 2026, owner decisions in the conversation of that day; to be built step by step, J first).

Home Assistant always runs on a **unit map**: a grid of heat and electricity per frequency, outdoor air, water temperature, outdoor humidity and pump flow, built per Model **in the model build** (GitHub Actions) and shipped as data. The integration interpolates in it and applies only the unit's own level factors (Unit heat factor, live heat-per-Hz correction, pump flow); it no longer solves a heat-pump model at runtime. **The models themselves (the Simple model, the Cycle model and their fitted parameters) live only in the repository's model build**, to build and validate the maps; the integration ships no model code and no fitted parameters, only maps (and their manifest). **The hardware files** (Model and Series files, the tables, KEYMARK points, frequency limits, the fitted parameters) **also move out of the integration into the main repository** (`hardware/` at the top); the build turns them into what the integration needs at runtime: the maps. The frequency limits and the minimum and maximum output are not separate values: they follow from the map itself (its frequency axis ends at the limit per outdoor temperature; minimum and maximum output are the map's heat at those ends). **Each map is named with the exact model name the HeishaMon integration (`aquarea`) reports** (e.g. `WH-MDC05J3E5 5 1ph HP`), so the integration finds its map by that name with no lookup table of its own; the manifest keys on the same names (a file name may be a slug of it). The error-code map stays in the integration (codes and meanings are the same across the Series, one list for every Series, `custom_components/wp_optimizer/error_codes.yaml`).

Two kinds of map per Model:

- **Table map** (the default, every supported Model): built from the Model's public data only: the Panasonic capacity tables and, where available, the Heat Pump KEYMARK EN 14825 points. Heat against frequency between two anchors per outdoor temperature: the minimum output at the Model file's minimum frequency and the maximum output at its maximum frequency (the x.5 steps and the current limit), with the Series' normalised curve shape in between (not proportional through zero). COP from the tables.
- **Extended map** (where the Series has a validated physics fit): the Series' Simple model (ADR-0008) on a fine grid, **anchored** on the Model's table points by a smooth correction field on the electricity (model discrepancy / residual kriging: a Gaussian process through the log residuals with a noise term of about 2 %, so within the measurement uncertainty, not exactly through each point; away from the points it returns to the model). Humidity, flow and fine temperature steps come from the physics; the level from the tables.

## Rules

1. **What is validated is what is shipped.** Table scores (incl. leave-one-out), the public-unit validation (full 5-minute slots only) and the own-unit checks run on the map file itself.
2. **Frequency limits belong to the map, not to the fit.** The fit places the table points at frequencies (KEYMARK minimum-load points at the minimum frequency, maximum-capacity points at the maximum frequency of the Model file); the map ends each column at the Model file's maximum frequency for the unit's own outdoor reading and at the current limit. Where the map's maximum and the table's maximum disagree, the build reports it.
3. **Resolution from measured interpolation error**, not by eye: a fine reference map (1 K air, 1 K water, 1 Hz, 10 flows, 5 % RH) is built only as a yardstick; the shipped map is the coarsest whose interpolation error stays within ~0.5 % of heat and electricity, with finer air steps where the model bends (the frost zone around −5…+5 °C) and **flow as an axis** (COP changes ~1.5–2 % per l/min around 15 l/min).
4. **Distribution: per Model, verified.** The codebase holds a small manifest (Model, map version, size, SHA-256) and every Model's table map (small). Extended maps are release assets, one file per Model and version; the integration downloads only its own Model's file once per version, accepts it only with the manifest's hash, and caches it locally. No download, a failed one or a wrong hash: the table map.
5. **Support Series by Series.** A Series is added when its Models have the prerequisites: a Panasonic table or KEYMARK points, the minimum and maximum frequency per outdoor temperature (sourced, with a confidence), and the current limit where the manual gives it. A unit with **neither KEYMARK nor Panasonic data is unsupported**.
6. **Mode on exists only for a Model with a map that has its frequency limits.** For every other Model the mode offers off and shadow only. **Models without frequency data run in shadow mode** (the plan is shown, nothing is sent) with a box at the top of the panel that explains why: steering needs reliable compressor frequency limits for the Model (the lowest and highest frequency per outdoor temperature), and those are not known yet for this Model. It asks for diagnostic data: one click builds a prefilled GitHub issue (the Hardware data form) with the minimum and maximum frequency per 1 °C of the unit's own outdoor reading, from the recorder's hourly long-term statistics (the lowest and highest hourly mean frequency over whole running hours, hot water excluded) and the hours behind each value. Only aggregates, the Model and the HeishaOpt version; the user reviews and submits it on GitHub; nothing is sent automatically.

## Order

0. The map pipeline on the J monobloc (Simple model SVA14 ramp3 + anchor per Model; SVA15A/SVA15AV: leave-one-out 6.08 → 5.2–5.3 %, public 7J day error 6.67 → 6.23 %).
1. T-CAP J, 2. L, 3. K / T-CAP K, 4. M, then H / T-CAP H and the splits (sharing outdoor units with monoblocs where they do).

## Why

- A plan with the model called directly took more than 25 minutes for 24 hours on the developer's Home Assistant (about 32,000 COP questions per 48-hour plan, each a frequency search of ~10 model solves); with a map it takes 16–18 s, independent of the map's size.
- The coarse runtime grid hid a jump in the frost term (+67 % to 0 within 0.5 K of air) and cost ~2 % in plan cost in the frost zone; a map checked in the build would have shown it.
- One runtime for every Series and support level; no port of study code to keep identical; no unsolved points at runtime.

## Considered Options

- Keep fitted parameters in the codebase and build the grid in Home Assistant (the state on 11 Dec 2026): rejected for the reasons above.
- Maps at 1 K / 1 Hz / 10 flows / 5 % RH everywhere: ~8 million points (~65–110 MB) per Model: too heavy to ship or hold in memory; used only as the yardstick.
- A correction field exactly through the table points: leave-one-out showed it chases noise (the sources disagree by a few % at neighbouring conditions); a field within ~2 % generalises.
- All maps in the codebase: acceptable at ~1–10 MB in total, but per-Model download scales to more Series and finer maps.
