# The integration ships the fitted heat pump model itself, not unit maps

Status: proposed (27 Dec 2026, on the branch `fitted-model`). Supersedes the distribution part of [ADR-0009](0009-unit-maps-built-per-model.md) (a unit map per Model, downloaded) and, for the running compressor, the adding of the Electronics in [ADR-0010](0010-map-electricity-and-auxiliary-loads.md).

Until now the model build solved the Cycle model on a grid per Model (about 5 MB each), the integration downloaded that map once and interpolated in it. The owner's fitted heat pump model (a refrigerant cycle with 21 shared parameters and a few numbers per Model, fitted on 1092 KEYMARK and catalogue points) needs heat, outdoor air, humidity, return water and flow, and gives electricity and compressor frequency: what the plan asks for.

## Decisions

1. **The model ships in the integration** (`models/fitted_unit.py`, with `fitted_model.json` and `refrigerants.npz`, 135 kB for all Models): no download, no cache, no version per Model. NumPy only, so it runs wherever Home Assistant does; SciPy is needed only to write the refrigerant tables (`tools/modelbuild/fitted/build.py`).
2. **It is the model as fitted**, not a new fit: `tests/test_fitted_unit.py` holds it to the original's own answers (the electricity within 1 %, on average 0.02 %).
3. **What the model does not know stays in the manifest**: which Model it is, whether it may be steered, the frequency limits, and, new there, the current limit (`current_limit_kw`) and the Auxiliary loads (`aux_loads`), which were in the map's header.
4. **As with the maps**: less heat than the lowest frequency gives costs that frequency's electricity (#67); the heat stops where the current limit is reached; the pump's electricity comes from the user's calibration (the model's own pump share is left out). The Electronics are in the model's electricity while the compressor runs, so they are not added again.
5. **The model build's unit maps stay in the model build** for now (`tools/modelbuild/hw/map_file.py`, the manifest's `map`): nothing in the integration reads them.

## Consequences

- One formula for every Model: a new Model needs its displacement, rated flow, pressure drop and air flow, no map build.
- For the 5 kW J monobloc: closer to Panasonic's tables than its unit map (4.3 against 5.2 % off), a little further from the KEYMARK points (6.6 against 6.1 %); the frequency is an estimate, as no measured frequencies were in the fit. Nothing is corrected per house yet.
- A single value costs about 0.5 ms on a PC (a map: 0.05 ms), many at once under 1 µs each: code that needs many values asks for them in one call (the plan's COP tables, the heat balance).
