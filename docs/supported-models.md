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
| MDC05J3E5 | J | monobloc | R32 | yes | M S T C | trained on table data (live data not gated yet) | 4 public units (0 of this Model); service manual capacity table (WH-MDC05J3E5 (Monobloc J, 5 kW)); HP KEYMARK certificate 011-1W0398 (2020-08-06), subtype 4130 | — | yes | minimum: owner reports (HeishaMon / Service Cloud readings; photovoltaikforum.com thread 164577, ak… |
| MDC07J3E5 | J | monobloc | R32 | yes | M S T C | trained on table data (live data not gated yet) | 4 public units (4 of this Model); service manual capacity table (WH-MDC07J3E5 (Monobloc J, 7 kW)); HP KEYMARK certificate 011-1W0399 (2020-08-06), subtype 7170 | — | yes | minimum: owner reports (HeishaMon / Service Cloud readings; photovoltaikforum.com thread 164577, ak… |
| MDC09J3E5 | J | monobloc | R32 | yes | M S T C | trained on table data (live data not gated yet) | 4 public units (0 of this Model); service manual capacity table (WH-MDC09J3E5 (Monobloc J, 9 kW)); HP KEYMARK certificate 011-1W0400 (2020-08-06), subtype 6889 | — | yes | minimum: owner reports (HeishaMon / Service Cloud readings; photovoltaikforum.com thread 164577, ak… |
| UD07JE5 | JS | split | R32 | yes | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UD07JE5 (split J outdoor unit, 7 kW)); HP KEYMARK certificate 011-1W0208 (2020-01-08), subtype 4137 | — | no | minimum: owner reports, 2 independent (photovoltaikforum.com thread 164577 p.298, p.396, p.419): 19… |
| UD09JE5 | JS | split | R32 | yes | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UD09JE5 (split J outdoor unit, 9 kW)); HP KEYMARK certificate 011-1W0209 (2020-01-08), subtype 4138 | — | no | minimum: owner reports, 2 independent (photovoltaikforum.com thread 164577 p.298, p.396, p.419): 19… |
| UD03JE5 | JS5 | split | R32 | yes | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UD03JE5 (split J outdoor unit, 3.2 kW)); HP KEYMARK certificate 011-1W0207 (2020-01-08), subtype 4136 | — | no | minimum: owner reports, 2 independent (photovoltaikforum.com thread 164577 p.179, p.298, p.301): 15… |
| UD05JE5 | JS5 | split | R32 | yes | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UD05JE5 (split J outdoor unit, 5 kW)); HP KEYMARK certificate 011-1W0207 (2020-01-08), subtype 4136 | — | no | minimum: owner reports, 2 independent (photovoltaikforum.com thread 164577 p.179, p.298, p.301): 15… |
| UDZ03KE5 | K | split | R32 | no | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UDZ03KE5 (split K outdoor unit, 3.2 kW)); HP KEYMARK certificate 011-1W0604 (2023-04-28), subtype 3802 | — | no | minimum: conflicting owner reports (photovoltaikforum.com thread 219455 p.7: 15 Hz measured at 164… |
| UDZ05KE5 | K | split | R32 | yes | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UDZ05KE5 (split K outdoor unit, 5 kW)); HP KEYMARK certificate 011-1W0605 (2023-04-28), subtype 4685 | — | no | minimum: owner reports, 3 independent (photovoltaikforum.com threads 189605 #32.505 and 219455 p.15… |
| UDZ07KE5 | K | split | R32 | yes | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UDZ07KE5 (split K outdoor unit, 7 kW)); HP KEYMARK certificate 011-1W0605 (2023-04-28), subtype 4685 | — | no | minimum: one measured owner report and one unconfirmed (github.com/heishamon/HeishaMon issue 718; h… |
| UDZ09KE5 | K | split | R32 | yes | M S T | trained on table data (no qualifying public units) | service manual capacity table (WH-UDZ09KE5 (split K outdoor unit, 9 kW)); HP KEYMARK certificate 011-1W0605 (2023-04-28), subtype 4685 | — | no | minimum: one measured owner report (photovoltaikforum.com thread 245049 p.6-10): 19-20 Hz, held for… |
| WDG05LE5 | L | hydraulic split | R290 | yes | M S T | trained on table data (live data not gated yet) | 6 public units (2 of this Model); service manual capacity table (WH-WDG05LE5 (split L outdoor unit, R290, 5 kW)); HP KEYMARK certificate 011-1W0631 (2023-05-22), subtype 3812 | — | no | minimum: owner reports, 5+ independent (photovoltaikforum.com threads 219455 p.7-10 and 189605 #33.… |
| WDG07LE5 | L | hydraulic split | R290 | yes | M S T | trained on table data (live data not gated yet) | 6 public units (1 of this Model); service manual capacity table (WH-WDG07LE5 (split L outdoor unit, R290, 7 kW)); HP KEYMARK certificate 011-1W0631 (2023-05-22), subtype 3812 | — | no | minimum: owner reports, 6+ independent (photovoltaikforum.com threads 219455 p.7, p.10, p.12, p.16… |
| WDG09LE5 | L | hydraulic split | R290 | yes | M S T | trained on table data (live data not gated yet) | 6 public units (3 of this Model); service manual capacity table (WH-WDG09LE5 (split L outdoor unit, R290, 9 kW)); HP KEYMARK certificate 011-1W0632 (2023-05-22), subtype 3813 | — | no | minimum: owner reports, 3 measured (photovoltaikforum.com threads 219455 p.3-4, 256526 and 189605 #… |
| WXG09ME5 | M | hydraulic split | R290 | no | M S T | trained on table data (no qualifying public units) | Panasonic service manual PCZ2503004CE p.299 (heating capacity table, rating frequency; read from the manualslib text view, columns by position: medium confidence); HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | — |
| WXG09ME8 | M | hydraulic split | R290 | yes | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.122; HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | minimum: owner reports, 3 (one second-hand; photovoltaikforum.com thread 253868 p.1, p.2, p.27, p.3… |
| WXG12ME5 | M | hydraulic split | R290 | no | M S T | trained on table data (no qualifying public units) | Panasonic T-CAP M product sheet (French), EN 14511: A7/W35 12.00 kW COP 5.06, A7/W55 3.23, A2/W35 3.54, A2/W55 2.42, A-7/W35 3.00, A-7/W55 2.17; the ME5 as the ME8 (same performance); HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | — |
| WXG12ME8 | M | hydraulic split | R290 | yes | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.122; HP KEYMARK certificate 011-1W0850 (2024-07-22), subtype 7184 | — | no | minimum: assumed as the 9 kW (same compressor family, unconfirmed; photovoltaikforum.com threads 25… |
| WXG16ME8 | M | hydraulic split | R290 | no | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.122; HP KEYMARK certificate 011-1W0924 (2024-11-27), subtype 5982 | — | no | minimum: assumed as the 9 kW (same compressor family, unconfirmed; photovoltaikforum.com threads 25… |
| MXC09J3E5 | TC | monobloc | R32 | yes | M S T | trained on table data (live data not gated yet) | 5 public units (0 of this Model); Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.124; HP KEYMARK certificate 011-1W0463 (2021-11-10), subtype 7523 | — | no | minimum: owner reports, 6+ independent on 9 and 12 kW (photovoltaikforum.com threads 254523, 164577… |
| MXC09J3E8 | TC | monobloc | R32 | yes | M S T | trained on table data (live data not gated yet) | 5 public units (1 of this Model); service manual capacity table (WH-MXC09J3E8 (T-CAP monobloc J, 9 kW)); HP KEYMARK certificate 011-1W0463 (2021-11-10), subtype 7523 | — | no | minimum: owner reports, 6+ independent on 9 and 12 kW (photovoltaikforum.com threads 254523, 164577… |
| MXC12J6E5 | TC | monobloc | R32 | yes | M S T | trained on table data (live data not gated yet) | 5 public units (0 of this Model); Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.124; HP KEYMARK certificate 011-1W0463 (2021-11-10), subtype 7523 | — | no | minimum: owner reports, 6+ independent on 9 and 12 kW (photovoltaikforum.com threads 254523, 164577… |
| MXC12J9E8 | TC | monobloc | R32 | yes | M S T | trained on table data (live data not gated yet) | 5 public units (4 of this Model); service manual capacity table (WH-MXC12J9E8 (T-CAP monobloc J, 12 kW)); HP KEYMARK certificate 011-1W0463 (2021-11-10), subtype 7523 | — | no | minimum: owner reports, 6+ independent on 9 and 12 kW (photovoltaikforum.com threads 254523, 164577… |
| MXC16J9E8 | TC16 | monobloc | R32 | yes | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.124; the same table in service manual PAPAMY2112029CE p.201 (19.2 Heating Capacity Table); HP KEYMARK certificate 011-1W0562 (2022-12-22), subtype 3378 | — | no | minimum: owner reports, 6+ independent on 9 and 12 kW (photovoltaikforum.com threads 254523, 164577… |
| UXZ09KE5 | TCK | split | R32 | no | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.127; HP KEYMARK certificate 011-1W0606 (2023-04-28), subtype 7236 | — | no | — |
| UXZ09KE8 | TCK | split | R32 | yes | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.127; HP KEYMARK certificate 011-1W0606 (2023-04-28), subtype 7236 | — | no | — |
| UXZ12KE5 | TCK | split | R32 | yes | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.127; HP KEYMARK certificate 011-1W0606 (2023-04-28), subtype 7236 | — | no | — |
| UXZ12KE8 | TCK | split | R32 | yes | M S T | trained on table data (no qualifying public units) | Panasonic Aquarea range 2025/2026 catalogue, heating capacity tables p.127; HP KEYMARK certificate 011-1W0606 (2023-04-28), subtype 7236 | — | no | — |
| MDC05H3E5 | H | monobloc | R410A | yes | T | not supported (no KEYMARK certificate) | Panasonic table PAPAMY1709003CE Heating Capacity Table | — | — | — |
| MDC07H3E5 | H | monobloc | R410A | yes | T | not supported (no KEYMARK certificate) | Panasonic table PAPAMY1709003CE Heating Capacity Table | — | — | — |
| UX09HE5 | H (T-CAP) | split | R410A | yes | T | not supported | Panasonic table PAPAMY2104016CE Heating Capacity Table; HP KEYMARK certificate 011-1W0511 | — | — | — |
| UD09HE8 | H | split | R410A | yes | T | not supported (no KEYMARK certificate) | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table | — | — | — |
| UX09HE8 | H (T-CAP) | split | R410A | yes | T | not supported | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table; HP KEYMARK certificate 011-1W0511 | — | — | — |
| UX12HE8 | H (T-CAP) | split | R410A | yes | T | not supported | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table; HP KEYMARK certificate 011-1W0511 | — | — | — |
| UX16HE8 | H (T-CAP) | split | R410A | yes | T | not supported | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table; HP KEYMARK certificate 011-1W0510 | — | — | — |
| UD05HE5 | H | split | R410A | yes | T | not supported (no KEYMARK certificate) | Panasonic table PAPAMY1703036CE Heating Capacity Table | — | — | — |
| MDC09H3E5 | H | monobloc | R410A | yes | T | not supported (no KEYMARK certificate) | Panasonic table PAPAMY1709003CE Heating Capacity Table | — | — | — |
| MXC09H3E5 | H (T-CAP) | monobloc | R410A | yes | — | not supported | Panasonic table none for the E5 (PAPAMY1803051CE has the 3-phase WH-MXC09H3E8); HP KEYMARK certificate 011-1W0206 | — | — | — |
| UQ09HE8 | H (T-CAP Super Quiet) | split | R410A | yes | T | not supported | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table; Panasonic Aquarea range 2025/2026 catalogue p.128; HP KEYMARK certificate 011-1W0511 | — | — | — |
| UD09HE5 | H | split | R410A | yes | T | not supported (no KEYMARK certificate) | Panasonic table PAPAMY1703036CE Heating Capacity Table | — | — | — |
| UD07HE5 | H | split | R410A | yes | T | not supported (no KEYMARK certificate) | Panasonic table PAPAMY1703036CE Heating Capacity Table | — | — | — |
| UD12HE5 | H | split (all-in-one indoor) | R410A | yes | T | not supported | Panasonic table PAPAMY2104016CE Heating Capacity Table; HP KEYMARK certificate 011-1W0515 | — | — | — |
| UQ12HE8 | H (T-CAP Super Quiet) | split | R410A | yes | T | not supported | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table; Panasonic Aquarea range 2025/2026 catalogue p.128; HP KEYMARK certificate 011-1W0511 | — | — | — |
| UX12HE5 | H (T-CAP) | split | R410A | yes | T | not supported | Panasonic table PAPAMY2104016CE Heating Capacity Table; HP KEYMARK certificate 011-1W0511 | — | — | — |
| UD12HE8 | H | split | R410A | yes | T | not supported | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table; HP KEYMARK certificate 011-1W0515 | — | — | — |
| MXC12H9E8 | H (T-CAP) | monobloc | R410A | yes | T | not supported | Panasonic table PAPAMY1803051CE Heating Capacity Table; HP KEYMARK certificate 011-1W0206 | — | — | — |
| UDZ09KE8 | K | split | R32 | yes | — | not supported (no Panasonic capacity table found (the 2025/26 catalogue tables have only the KE5; no KE8 service manual found)) | HP KEYMARK certificate 011-1W1108; HP KEYMARK certificate 011-1W1261 | — | — | — |
| UQ16HE8 | H (T-CAP Super Quiet) | split | R410A | yes | T | not supported | Panasonic table PAPAMY1611081CE / PAPAMY1711064CE Heating Capacity Table; Panasonic Aquarea range 2025/2026 catalogue p.128; HP KEYMARK certificate 011-1W0510 | — | — | — |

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
