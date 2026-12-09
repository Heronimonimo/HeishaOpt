# Supported Models and their accuracy

<!-- generated from the hardware files, tools/modelbuild/config/units.yaml, config/gate.yaml and hardware/heishamon_models.yaml by `python -m tools.modelbuild.support --write`; do not edit (the Tests workflow fails when this file is stale) -->

HeishaOpt's cycle model is fitted per Series. A Model has one of two support levels:

- **Trained on live data** (level 1): its Series is fitted on public units with MID-metered heat and electricity ([units](units.md)).
- **Trained on table data** (level 2): fitted on the manufacturer's tables only (Panasonic service-manual capacity tables, HP KEYMARK EN 14825 / EN 14511 points).

Level 1 is used only where it beats level 2 on held-out data (the selection gate, `tools/modelbuild/gate.py`, thresholds under `gate:` in `tools/modelbuild/config/base.yaml`): both are scored on the same public test data never used for fitting (the newest winter and held-out units), and the level-2 fit never saw that Series' live data. A Model moves to level 1 only through this gate.

**Out-of-sample accuracy**: the electricity at the measured heat on that test data, mean abs error (MAPE) and mean bias, and the MAPE below −2 °C outdoor.

Not gated yet: every Model ships table data until the gate has run.

## Models

Coverage: **M** Model file, **S** Series file, **T** reference table, **C** cycle model fitted.

| Model | Series | Type | Refrigerant | HeishaMon | Coverage | Support level | Sources | Out-of-sample accuracy (shipped level) | Deice rule | Frequency limits source |
|---|---|---|---|---|---|---|---|---|---|---|
| MDC07H3E5 | H | monobloc | R410A | — | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-MDC07H3E5 (Monobloc H, 7 kW)) | — | yes | — |
| MDC09H3E5 | H | monobloc | R410A | — | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-MDC09H3E5 (Monobloc H, 9 kW)) | — | yes | — |
| MDC05H3E5 | H5 | monobloc | R410A | — | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-MDC05H3E5 (Monobloc H, 5 kW)) | — | yes | — |
| MDC05J3E5 | J | monobloc | R32 | — | M S T C | trained on table data (live data not gated yet) | 4 public units (0 of this Model); service manual capacity table (WH-MDC05J3E5 (Monobloc J, 5 kW)); HP KEYMARK certificate 011-1W0398 (2020-08-06), subtype 4130 | — | yes | capacity.py FREQ_STEPS (WH-MDC05J3E5: confirmed on the developer's history; reading <= -11 C: 69 Hz… |
| MDC07J3E5 | J | monobloc | R32 | — | M S T C | trained on table data (live data not gated yet) | 4 public units (4 of this Model); service manual capacity table (WH-MDC07J3E5 (Monobloc J, 7 kW)); HP KEYMARK certificate 011-1W0399 (2020-08-06), subtype 7170 | — | yes | minimum: the J minimum compressor frequency 19-20 Hz on all three J models (the owner's HeishaMon e… |
| MDC09J3E5 | J | monobloc | R32 | — | M S T C | trained on table data (live data not gated yet) | 4 public units (0 of this Model); service manual capacity table (WH-MDC09J3E5 (Monobloc J, 9 kW)); HP KEYMARK certificate 011-1W0400 (2020-08-06), subtype 6889 | — | yes | minimum: the J minimum compressor frequency 19-20 Hz on all three J models (the owner's HeishaMon e… |
| WDG05LE5 | L | hydraulic split | R290 | — | M S T | trained on table data (live data not gated yet) | 6 public units (2 of this Model); service manual capacity table (WH-WDG05LE5 (split L outdoor unit, R290, 5 kW)); HP KEYMARK certificate 011-1W0631 (2023-05-22), subtype 3812 | — | no | — |
| WDG07LE5 | L | hydraulic split | R290 | — | M S T | trained on table data (live data not gated yet) | 6 public units (1 of this Model); service manual capacity table (WH-WDG07LE5 (split L outdoor unit, R290, 7 kW)); HP KEYMARK certificate 011-1W0631 (2023-05-22), subtype 3812 | — | no | — |
| WDG09LE5 | L | hydraulic split | R290 | — | M S T | trained on table data (live data not gated yet) | 6 public units (3 of this Model); service manual capacity table (WH-WDG09LE5 (split L outdoor unit, R290, 9 kW)); HP KEYMARK certificate 011-1W0632 (2023-05-22), subtype 3813 | — | no | — |
| WXG09ME5 | M | hydraulic split | R290 | — | M S T | trained on table data (no qualifying public units) | Panasonic service manual PCZ2503004CE p.299 (heating capacity table, rating frequency; read from the manualslib text view, columns by position: medium confidence); HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | — |
| WXG09ME8 | M | hydraulic split | R290 | — | M S T | trained on table data (no qualifying public units) | Panasonic service manual PCZ2503004CE p.299 (heating capacity table, rating frequency; read from the manualslib text view, columns by position: medium confidence); the ME8 as the ME5 (catalogue: same performance); HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | — |
| WXG12ME5 | M | hydraulic split | R290 | — | M S T | trained on table data (no qualifying public units) | Panasonic T-CAP M product sheet (French), EN 14511: A7/W35 12.00 kW COP 5.06, A7/W55 3.23, A2/W35 3.54, A2/W55 2.42, A-7/W35 3.00, A-7/W55 2.17; the ME5 as the ME8 (same performance); HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | — |
| WXG12ME8 | M | hydraulic split | R290 | — | M S T | trained on table data (no qualifying public units) | Panasonic T-CAP M product sheet (French), EN 14511: A7/W35 12.00 kW COP 5.06, A7/W55 3.23, A2/W35 3.54, A2/W55 2.42, A-7/W35 3.00, A-7/W55 2.17; HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | — |
| WXG16ME8 | M | hydraulic split | R290 | — | M S T | trained on table data (no qualifying public units) | Panasonic T-CAP M product sheet (French), EN 14511: A7/W35 16.00 kW COP 4.89, A7/W55 3.20, A2/W35 3.30, A2/W55 2.37, A-7/W35 2.53, A-7/W55 1.97; HP KEYMARK certificate 011-1W0924 (2024-11-27), subtype 5982 | — | no | — |
| MXC09J3E8 | TC | monobloc | R32 | — | M S T | trained on table data (live data not gated yet) | 5 public units (1 of this Model); service manual capacity table (WH-MXC09J3E8 (T-CAP monobloc J, 9 kW)); HP KEYMARK certificate 011-1W0463 (2021-11-10), subtype 7523 | — | no | — |
| MXC12J9E8 | TC | monobloc | R32 | — | M S T | trained on table data (live data not gated yet) | 5 public units (4 of this Model); service manual capacity table (WH-MXC12J9E8 (T-CAP monobloc J, 12 kW)); HP KEYMARK certificate 011-1W0463 (2021-11-10), subtype 7523 | — | no | — |
| MXC09H3E8 | TCH | monobloc | R410A | — | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-MXC09H3E8 (T-CAP monobloc H, 9 kW)); HP KEYMARK certificate 011-1W0206 (2020-01-08), subtype 4133 | — | yes | — |
| MXC12H9E8 | TCH | monobloc | R410A | — | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-MXC12H9E8 (T-CAP monobloc H, 12 kW)); HP KEYMARK certificate 011-1W0206 (2020-01-08), subtype 4133 | — | yes | — |
| MXC16H9E8 | TCH16 | monobloc | R410A | — | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-MXC16H9E8 (T-CAP monobloc H, 16 kW)) | — | yes | — |

## Units

Every public Panasonic system looked at ([units](units.md) has the meters and decisions). Test scores: out of sample (from the gate run), level 1 / level 2.

| Unit | Series | Model | Status | Reason | Level 1 (live data) | Level 2 (table data) |
|---:|---|---|---|---|---|---|
| 15 | J | MDC05J3E5 | out | non-MID metering; a metering step around Dec 2025 (about -25 %) | — | — |
| 159 | J | MDC07J3E5 | in | MID heat and class-1 electricity meters; the longest J history (from Feb 2024) | — | — |
| 548 | J | MDC07J3E5 | in | MID heat and class-1 electricity meters | — | — |
| 607 | J | MDC07J3E5 | in | MID heat and class-1 electricity meters (from Feb 2024) | — | — |
| 731 | J | MDC07J3E5 | in | MID heat and class-1 electricity meters | — | — |
| 1501 | J | unknown | out | no meters: the heat pump's own readings | — | — |
| 1511 | J | unknown | out | no meters: the heat pump's own readings | — | — |
| 1554 | J | MDC05J3E5 | out | non-MID heat meter (pulse electricity, 'other' heat meter) | — | — |
| 375 | L | WDG05LE5 | out | COP drop from 2026-01-04 (daily COP 2.6-3.0 before, 1.8-2.3 after at the same outdoor temperatures, then gaps), and October 2025 already low (COP 2.9 at 3-8 C against 3.7 a year before): its earlier data is not trusted either | — | — |
| 405 | L | WDG07LE5 | in | MID heat and class-1 electricity meters | — | — |
| 429 | L | WDG09LE5 | in | MID heat and class-1 electricity meters | — | — |
| 644 | L | WDG05LE5 | in | MID heat and class-1 electricity meters | — | — |
| 648 | L | WDG05LE5 | in | MID heat and class-1 electricity meters; only about 25 % data coverage | — | — |
| 672 | L | WDG09LE5 | in | MID heat and class-1 electricity meters | — | — |
| 936 | L | WDG09LE5 | in | MID heat and class-1 electricity meters | — | — |
| 441 | M | WXG09ME8 | out | M Series not modelled yet (R290 scroll with vapour injection) | — | — |
| 605 | M | WXG09ME5 | out | M Series not modelled yet (R290 scroll with vapour injection) | — | — |
| 1461 | M | WXG12ME8 | out | M Series not modelled yet (R290 scroll with vapour injection) (also only about 31 % data coverage) | — | — |
| 229 | TC | MXC12J9E8 | in | MID heat and class-1 electricity meters; listed as MXC12J6E5 | — | — |
| 241 | TC | MXC12J9E8 | holdout | another load on the electricity meter (an immersion heater per the owner's metadata): test about +15 %; scored, not fitted | — | — |
| 354 | TC | MXC09J3E8 | in | MID heat and class-1 electricity meters; listed as MXC09J3E5 (its tables taken as the E8's) | — | — |
| 440 | TC | MXC12J9E8 | in | MID heat and class-1 electricity meters ('Aquarea T-Cap' 12 kW R32: the J generation) | — | — |
| 622 | TC | unknown | out | 25 kW T-CAP (a cascade?): not a modelled size | — | — |
| 682 | TC | MXC12J9E8 | in | MID heat and class-1 electricity meters ('J series TCAP' 12 kW); test data October 2026 only | — | — |
| 407 | unidentified | unknown | out | unidentified: 'Aquarea' 9 kW R32, J monobloc or T-CAP (K)? Not added until identified | — | — |
