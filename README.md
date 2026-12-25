# HeishaOpt unit maps

This branch holds only the unit maps (ADR-0009): one file per Model, built in the model build
(`tools/modelbuild/build_maps.py`, steps in `tools/modelbuild/config/maps.yaml`) from the validated
Simple model of the Series. It shares no history with the code branches, so the maps do not grow them.

- `index.json`: per map the HeishaMon name, Model code, map version, path, size, SHA-256, build source and the
  interpolation-error report.
- `<Series>/<code>-<map version>.map.gz`: gzip of one JSON header line, then little-endian float32
  [heat kW, electricity kW] per grid point (axes in the header's `order`); electricity = compressor + outdoor fan
  + the unit's electronics from 2026.12.11-3 on (header `electronics_kw_included`; before: without them), never the pump.

The integration downloads its own Model's map from a URL pinned to a commit of this branch and accepts it only with
the size and SHA-256 listed in its own `maps/manifest.json`.

| Map version | Source | Notes |
|---|---|---|
| 2026.12.11-2 | J monobloc (MDC05/07/09J3E5), SVA19 A (KEYMARK + rated A7, 5J slip corrected), round MAPS2 | heating; air 1 K, return 4 K, 4 Hz, humidity 5 %, flow geometric ×1.2 (7…31 l/min) |
| 2026.12.11-3 | as 2026.12.11-2, round MAPS3 | the electronics (10 W) in the values; the frequency steps in the header |
| 2026.12.13-3 | MDC05J3E5, MDC07J3E5, MDC09J3E5, WDG05LE5, WDG07LE5, WDG09LE5, svp3_j_a.json, run 49164829777 | MAPS6: SVP3 sets for J and L (CoolProp), current limit from the Model files, COP cap 20, at-limit values above the current limit; first L maps |
| 2026.12.16-1 | MDC05J3E5, MDC07J3E5, MDC09J3E5, MXC09H3E8, MXC09J3E5, MXC09J3E8, MXC12H9E8, MXC12J6E5, MXC12J9E8, MXC16J9E8, UD03JE5, UD05JE5, UD07JE5, UD09JE5, UD12HE5, UD12HE8, UD16HE5, UDZ03KE5, UDZ05KE5, UDZ07KE5, UDZ09KE5, UQ09HE8, UQ12HE8, UQ16HE8, UX09HE5, UX09HE8, UX12HE5, UX12HE8, UX16HE8, UXZ09KE5, UXZ09KE8, UXZ12KE5, UXZ12KE8, WDG05LE5, WDG07LE5, WDG09LE5, J.json, run 49900843824 | MAPS9 (16 Dec 2026): unit maps 2026.12.16-1 (format 2) for the 36 ready Models of Fit round R1 variant B; replaces the format-1 maps 2026.12.13-3 |
| 2026.12.17-1 | MDC05H3E5, MDC07H3E5, MDC09H3E5, H5.json, run 50137518320 | 2026.12.17-1: the H generation monobloc 5/7/9 kW (WH-MDC05/07/09H3E5), from Fit round R1/B (tested EN 14511 points, ADR-0010 amendment); shadow mode |
| 2026.12.18-1 | MDC05H3E5, H5.json, run 50298526783 | MDC05H3E5 refit (R1/B2) on the verified frequency limits from report #16 |
| 2026.12.25-1 | MXC16H9E8, UD03HE5, UD05HE5, UD07HE5, UD09HE5, UD09HE8, UD16HE8, TCH16.json, run 51807135768 | H splits 3/5/7/9 kW, 3-phase H splits 9 and 16 kW, T-CAP H monobloc 16 kW (round MAPS12) |
