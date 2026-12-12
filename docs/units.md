# Units of the model build

<!-- generated from tools/modelbuild/config/units.yaml by `python -m tools.modelbuild.registry --docs`; do not edit -->

Every public Panasonic system on [heatpumpmonitor.org](https://heatpumpmonitor.org) that was looked at for the joint fit of the Simple model (data CC BY 4.0), whether it is used and why. Status: **in** fitted and scored, **partial** fitted on a data window only, **holdout** scored but never fitted, **out** not used. The joint fit uses only units with a MID class-2 heat meter and a class-1 electricity meter.

| Unit | Series | Model | Heat meter | Electricity meter | Status | Window | Reason | Decided |
|---:|---|---|---|---|---|---|---|---|
| 159 | J | MDC07J3E5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters; the longest J history (from Feb 2024) | 2026-12-08 |
| 548 | J | MDC07J3E5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters | 2026-12-08 |
| 607 | J | MDC07J3E5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters (from Feb 2024) | 2026-12-08 |
| 731 | J | MDC07J3E5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters | 2026-12-08 |
| 15 | J | MDC05J3E5 | not MID | EmonTx (not class 1) | out |  | non-MID metering; a metering step around Dec 2025 (about -25 %) | 2026-12-08 |
| 1501 | J | unknown | heat-pump integration readings | heat-pump integration readings | out |  | no meters: the heat pump's own readings | 2026-12-08 |
| 1511 | J | unknown | heat-pump integration readings | heat-pump integration readings | out |  | no meters: the heat pump's own readings | 2026-12-08 |
| 1554 | J | MDC05J3E5 | other (not MID) | pulse | out |  | non-MID heat meter (pulse electricity, 'other' heat meter) | 2026-12-08 |
| 229 | TC | MXC12J9E8 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters; listed as MXC12J6E5 | 2026-12-09 |
| 354 | TC | MXC09J3E8 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters; listed as MXC09J3E5 (its tables taken as the E8's) | 2026-12-09 |
| 440 | TC | MXC12J9E8 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters ('Aquarea T-Cap' 12 kW R32: the J generation) | 2026-12-09 |
| 682 | TC | MXC12J9E8 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters ('J series TCAP' 12 kW); test data October 2026 only | 2026-12-09 |
| 241 | TC | MXC12J9E8 | MID class 2 | class 1 | holdout |  | another load on the electricity meter (an immersion heater per the owner's metadata): test about +15 %; scored, not fitted | 2026-12-09 |
| 622 | TC | unknown | MID class 2 | class 1 | out |  | 25 kW T-CAP (a cascade?): not a modelled size | 2026-12-09 |
| 405 | L | WDG07LE5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters | 2026-12-09 |
| 429 | L | WDG09LE5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters (data_flag 1 on heatpumpmonitor.org) | 2026-12-09 |
| 644 | L | WDG05LE5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters | 2026-12-09 |
| 648 | L | WDG05LE5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters; only about 25 % data coverage | 2026-12-09 |
| 672 | L | WDG09LE5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters | 2026-12-09 |
| 936 | L | WDG09LE5 | MID class 2 | class 1 | in |  | MID heat and class-1 electricity meters | 2026-12-09 |
| 375 | L | WDG05LE5 | MID class 2 | class 1 | out |  | COP drop from 2026-01-04 (daily COP 2.6-3.0 before, 1.8-2.3 after at the same outdoor temperatures, then gaps), and October 2025 already low (COP 2.9 at 3-8 C against 3.7 a year before): its earlier data is not trusted either | 2026-12-09 |
| 441 | M | WXG09ME8 | MID class 2 | class 1 | out |  | M Series not modelled yet (R290 scroll with vapour injection) | 2026-12-09 |
| 605 | M | WXG09ME5 | MID class 2 | class 1 | out |  | M Series not modelled yet (R290 scroll with vapour injection) | 2026-12-09 |
| 1461 | M | WXG12ME8 | MID class 2 | class 1 | out |  | M Series not modelled yet (R290 scroll with vapour injection) (also only about 31 % data coverage) | 2026-12-09 |
| 407 | unidentified | unknown | MID class 2 | class 1 | out |  | unidentified: 'Aquarea' 9 kW R32, J monobloc or T-CAP (K)? Not added until identified | 2026-12-08 |

## To revisit

- **441** (M, out): when the Simple model supports the M Series (scroll + injection): then back in
- **605** (M, out): when the Simple model supports the M Series (scroll + injection): then back in
- **1461** (M, out): when the Simple model supports the M Series (scroll + injection): then back in
