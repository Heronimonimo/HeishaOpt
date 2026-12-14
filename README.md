# HeishaOpt unit maps

This branch holds only the unit maps (ADR-0009): one file per Model, built in the model build
(`tools/modelbuild/studies/build_maps.py`, steps in `tools/modelbuild/config/maps.yaml`) from the validated
Simple model of the Series. It shares no history with the code branches, so the maps do not grow them.

- `manifest.json`: per map the HeishaMon name, Model code, map version, path, size, SHA-256, build source and the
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
