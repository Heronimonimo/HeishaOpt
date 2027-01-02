# The integration ships the fitted heat pump model itself, not unit maps

Status: proposed (27 Dec 2026, on the branch `fitted-model`). Supersedes [ADR-0009](0009-unit-maps-built-per-model.md) (a unit map per Model, downloaded), the Fit rounds, Recipes, Fitted maxima and unit pages of [ADR-0011](0011-fit-rounds-verified-limits-and-dashboard.md) and, for the running compressor, the adding of the Electronics in [ADR-0010](0010-map-electricity-and-auxiliary-loads.md). The hardware files, Verified limits and Proposals of ADR-0011 stay.

Until now the model build fitted a Cycle model per Series, solved it on a grid per Model (about 5 MB each), and the integration downloaded that map once and interpolated in it. The owner made one heat pump model for all of them: a refrigerant cycle with 20 shared parameters and a few numbers per Model. It needs heat, outdoor air, humidity, return water and flow, and gives electricity and compressor frequency: what the plan asks for.

## Decisions

1. **The model ships in the integration** (`models/fitted_unit.py`, with `fitted_model.json` and `refrigerants.npz`, 135 kB for all Models): no download, no cache, no version per Model. NumPy only, so it runs wherever Home Assistant does.
2. **It is fitted on our own files** (`tools/modelbuild/fitted/`): the KEYMARK and tested points, the values of the Model and Series files, and as boundaries the frequency limits of the Steerable Models (until 27 Dec 2026: every limit marked as high or medium confidence; the owner dropped those marks). The formula in the fit is the integration's own. Panasonic's tables are compared, not fitted.
3. **No number in the code**: the assumptions, the parameters' bounds and the choice of points are in `config/fitted.yaml`, physical constants in `physics.yaml`, the solver's settings in `tuning.yaml`.
4. **The flow of the medium temperature points** is the one that gives 8 K at the rated heat, as EN 14511 tests them; with 5 K everywhere the Series the fit did not see came out worse.
5. **What the model does not know is in the manifest**: which Model it is, whether it may be steered, the frequency limits, the current limit and the Auxiliary loads.
6. **As with the maps**: less heat than the lowest frequency gives costs that frequency's electricity (#67); the heat stops where the current limit is reached; the pump's electricity comes from the user's calibration.
7. **The old model build is removed**: rounds, recipes, studies, map builds and their workflow, unit pages. It is in the git history up to 2026.12.0b57. The branch `maps` stays, as installs up to b57 download from it. The Model catalogue moved from `maps/manifest.json` to `models/catalogue.json` and no longer repeats where each limit comes from. The entity `sensor.wpo_unit_map` and the `unit_map` part of the diagnostics keep their names, so dashboards and older reports keep working. The maxima that only the last round's fit gave (nine Models, none of them Steerable) are now Proposals, with the same values.
8. **A higher frequency never gives a higher COP** (owner, 27 Dec 2026), a boundary in the fit. Without it the COP was best at about 25 to 32 Hz, which the certificates do not confirm. The price is 0.1 % on the fitted points and 0.3 % on Panasonic's; the parameter for the Electronics ends near 0 and is not to be read as a measurement.
9. **The tests' humidity from one rule** (owner, 2 Jan 2027): the wet bulb 1 K below the outdoor temperature, as EN 14511-2 and EN 14825 define it at -7 °C and warmer and Regulation (EU) 813/2013 at -10 °C. Before, the 91 points at -10 °C had 84 % (the rule: 66 %), which kept the heat a defrost takes (`kdef`) at half of what it is now (#193); a fit without any point below -7 °C finds the same. **Warmer air outside never gives a lower COP** is now a boundary in the fit too: without it ten Models lost up to 2 % from -4 to 0 °C at 100 % humidity.

## Consequences

- A new Model needs its displacement, rated flow, pressure drop and air flow, and a fit of about 40 seconds.
- Off by 5.6 % on average on the 1087 fitted points and 5.2 % on Panasonic's 1309; 6.1 % on the fitted points of a Series the fit did not see. In ten houses it is as close as the maps were (12.0 % against 12.4 %).
- The frequency is a result, held to the known limits only softly, and never a source for a limit.
- A single value costs about 0.5 ms on a PC (a map: 0.05 ms), many at once under 1 µs each: code that needs many values asks for them in one call (the plan's COP tables, the heat balance).
