# The unit map holds the refrigerant cycle only; every Auxiliary load is declared in its header

> Note (16 Dec 2026): since 16 Dec 2026 the Simple model is called the **Cycle model** (code: `tools/modelbuild/cycle_model/`, formerly `tools/modelbuild/simple/`); the text below keeps the old name.

Status: accepted (14 Dec 2026, owner decisions in the conversation of that day); not implemented yet. Supersedes ADR-0009's electricity split ("Electricity", the anchor paragraph under its Rules) and its rule that the build "takes the study's 10 W controls term off"; the rest of ADR-0009 stands. Its rules on where frequency limits and the current parameter set come from are superseded by [ADR-0011](0011-fit-rounds-verified-limits-and-dashboard.md) (16 Dec 2026).

The unit map's values are **Map electricity**: compressor with its inverter, outdoor fan and defrosts on average, nothing else. Every **Auxiliary load** (the Electronics, the circulation pump and each Unit heater) is declared per Model in the map header and added by the integration where it runs. The model build cleans every KEYMARK point of the Auxiliary loads it contains before fitting, so each load is counted once.

Why: the maps counted the pump twice. EN 14511-3 (4.1.4.4) keeps the pump's work against the unit's own water-side pressure drop in the effective power input (only the external head share is taken off), so every KEYMARK point holds an **Internal pump share**; the build fitted on those points as printed (ADR-0009 said the share was taken off, no code did), and the integration then added the whole pump at runtime. The fixed running loss the L fit wanted (about 60 W, `wl`) was largely that share plus the Electronics.

## Scope

J monobloc (WH-MDC05/07/09J3E5), L (WH-WDG05/07/09LE5, the certified SDC + WDG combination) and T-CAP J 9/12 (Series TC: WH-MXC09J3E8, MXC12J9E8, MXC09J3E5, MXC12J6E5). They switch in **one release**: the T-CAP gates the J and L (owner's choice over shipping J and L first). T-CAP J 16 and the J split are out of scope.

## Cleaning a KEYMARK point (before the fit)

- **Electronics**: the Model's KEYMARK standby power P_SB, the same number in the fit, the map solve and the header. A Model without a declared P_SB is refused, not defaulted (the fit's fixed 10 W goes).
- **Internal pump share**: q · Δp_int(q) / η at the Model's **rated flow** for every point of its certificate (a fixed-flow reading of EN 14825; owner's choice over the per-point ΔT flow). Δp_int from the service manual's internal pressure differential at rated flow; η from EN 14511-3:2022 Annex F, F.3.1 (glandless circulators): η = 0.35844 · P_hyd · C20 / ((1.7 · P_hyd + 17 · (1 − e^(−0.3 · P_hyd))) · EEI), C20 = 0.49, EEI = 0.23. This gives about 19 / 36 / 52 W (J 5/7/9), 56 / 92 W (TC 9/12), 26 / 39 / 45 W (L 5/7/9). Check: the J certificates' thermostat-off pump (P_TO − P_SB = 34 W) and the owner's measured 5J pump curve (docs/pump-duty.md) both fall in that range.
- **Expansion vessel heater** (J and T-CAP monoblocs only): 30 W off every point below 3 °C outdoor. Assumed on during the tests by the owner's decision: a paired J fit with and without it could not tell (KEYMARK 6.08 % without, 6.27 % with; the frost term absorbs a fixed load at the cold points).
- **9J**: its own 55 °C rows stay out of the fit (27–28 % more heat than the 7J at a higher COP on the same compressor, a flat Cdh 0.98, all colder and warmer rows copied from the 7J); its 35 °C rows are back in (more heat at a lower COP, as physics expects). The certificate (011-1W0400) matches the Model file; re-check when a 9J owner's data is available.

**Panasonic table points** state no basis for their electricity (pump, controls, flow, defrost), so they cannot be cleaned reliably: their electricity is **never fitted**, only reported as a check, cleaned and as printed. Their heat column infers the **maximum frequency** per outdoor temperature (solve the fitted model for the printed full-load heat) for every Model in scope except the 5J, whose limits are the owner's measurements; marked "inferred" in the Model file and compared with any value already there.

## The fit

- No fixed running loss: `wl` stays 0 (revisit once the anchors are clean).
- T-CAP: the Simple model as it is is the baseline; a subcooler bypass (share and effectiveness fitted, the Series file's `subcooler_present`) is a challenger, kept only if it beats the baseline.
- A new parameter set replaces the current one when its KEYMARK error is better, with no implausible results on OEM validation of the built map.
- Research fits may run locally; every parameter set and map that ships comes from a CI round.

## The map file (format 2)

- The header declares the Auxiliary loads: `electronics_kw`, each Unit heater (power or null with a note, the switching rule, the HeishaMon topic that enables it) and, for the record, the Internal pump share the build took off.
- One module owns the column-end rules (a NaN ends a column; at-limit values held flat above the current limit), for the build and the integration both; the header names the rule.
- The Model file is the one source of the frequency limits: publish refuses a map whose header limits differ from it.
- Every Model is rebuilt; the integration refuses format 1.

## The integration

- **Electronics**: from the header whenever the unit is on.
- **Pump**: steering only after a pump calibration sweep. Without one, the pump's electricity is counted from a passive fit on the unit's own 5-minute history (pump running, compressor off; standby and the vessel heater taken out first). Before that fit exists the plan counts no pump and says so.
- **Expansion vessel heater** (J, T-CAP): 30 W below 3 °C, off above 4 °C, compressor on or off, while HeishaMon TOP109 `Anti_Freeze_Mode` is on.
- **Base-pan heater**: follows TOP114 `External_Pad_Heater` (type A: around defrosts below 3 °C; type B: heating below 5 °C, off above 7 °C); its power is null until sourced.
- **T-CAP crankcase heater**: compressor off, below 4 °C (off above 6 °C); its power is null until sourced.
- A heater with a null power is never counted as zero: the plan says it is missing.

## Where the numbers live

Hardware facts (rated flow, internal Δp, the heaters, their switching and power, P_SB) in the Model and Series files, each with its source. Method constants (C20, EEI) and assumptions (rated flow for the pump share; the vessel heater on during KEYMARK), each with its reason and date, in `tools/modelbuild/config/aux_loads.yaml`. The integration reads only the map header.

## Order

1. Code structure: a testable `build_map(axes, limits, solve)`; `unit_map` split into format + lookup (shared with the build) and catalogue + identification (integration only); distinct names for the three manifests; the CLI leftovers.
2. Hardware data: rated flows, internal Δp, heaters, the TC operating range (service manuals PAPAMY2110029CE / PAPAMY2101001CE).
3. Cleaning and format 2 in the build; the integration's Auxiliary loads.
4. Refit rounds (J, L, TC baseline and subcooler challenger); the inferred maximum frequencies.
5. One release.

## Amendment (17 Dec 2026): Models without a KEYMARK certificate

Owner's decision of 17 Dec 2026, for the H generation monobloc 5/7/9 kW (WH-MDC05/07/09H3E5): no HP KEYMARK certificate ever listed them (the live holder list, its earliest archived copy of Nov 2020, hplib's KEYMARK database, the EHPA quality-label list and EPREL searched that day), so the rules above refused them twice: no P_SB, and no point whose electricity could be fitted. Two exceptions, for a Model no certificate lists only:

- **Tested points**: EN 14511 declarations backed by a test report (an EHPA quality-label test, or values the BAFA list carries, which admits only tested Models) are a source of their own, `hw/data/tested/` (one CSV per Model and `sources.yaml` with the evidence). Their electricity is fitted like a KEYMARK rated point, cleaned of the Auxiliary loads the same way, at the fixed flow of the A7/W35 rating. A catalogue value equal to the service manual's factory capacity table is a factory value, not a test result, and stays out. Panasonic table points stay unfitted on their electricity.
- **Electronics stand-in**: the Model file's `standby_power_w` (with `confidence: low` and its source) where no certificate gives P_SB: the P_SB its generation's certificates declare (12 W for every H-generation unit with a certificate). A Model with a certificate always takes the certificate's value; a Model with neither is still refused.

Such a map rests on a handful of tested points and the tables: lower confidence than a KEYMARK one, and its Model stays *Supported* (shadow mode) until its frequency limits are verified (ADR-0011). Rejected: fitting the Panasonic tables' electricity (their basis is not stated, the reason above), and leaving these Models unsupported until an owner's measurements arrive.

*25 Dec 2026:* the H generation splits 3/5/7/9 kW (WH-UD03/05/07/09HE5), the 3-phase split 9 kW (WH-UD09HE8) and the T-CAP monobloc 16 kW (WH-MXC16H9E8) follow the same rule: no certificate lists them and the BAFA list (14 Dec 2020) carries their W35 values. The T-CAP monobloc has only two such points; its cycle parameters are those of its KEYMARK-listed split sister with the same compressor.

## Considered Options

- **Keep the internal pump share in the map and add only the external part at runtime**: needs the unit's pressure drop at runtime and couples the pump steering to the map.
- **The whole pump in the map at a nominal flow**: loses the flow axis the pump steering uses.
- **Fit the pump share as a constant**: indistinguishable from `wl`, it would hide the effect being separated.
- **η = 0.3 (the fan convention)**: not what the standard prescribes for pumps; Annex F gives 0.15–0.34 at these hydraulic powers.
- **A default pump curve per Series in the header** (the owner's 5J curve, scaled for TC and L): rejected for steering and for counting; the unit's own calibration or history decides.
