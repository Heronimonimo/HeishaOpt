# Unit factors are medians of daily values from 5-minute data; the flow calibration factor is dropped

Each unit factor (Unit heat factor, Unit defrost factor) is the median of the last 30 Daily values, each the median over one day's steady 5-minute periods, with at least 7 days needed and a guard range (0.75–1.30 for the heat factor) outside which it is reported but not used. Daily values carry the fitted-model version; after a model update the integration discards them and recomputes the last 7 days from the recorder's 5-minute statistics (kept 7 days by default), so the factor is usable at once. Tests on the developer's unit showed a rolling factor absorbs the flow sensor's slow drift (daily error 2.7 %, bias −0.7 %) as well as the per-half-year flow calibration factor did, so that factor and its machinery are removed. The factors sit on the heat side (measured heat ÷ model heat at the measured compressor speed), the same definition in the integration, the model build and the walk-forward.

## Considered Options

- Electricity-side level with a prior toward 1 (the previous rule): rejected, it absorbed meter, installation and model-shape errors at once (spread 0.92–1.07 against 0.98–1.02 heat side) and differed from the build's per-unit factor.
- Hourly statistics over 30 days, or raising `purge_keep_days` to 30: equally accurate, but hourly data blurs starts and defrosts and a longer recorder retention would roughly double a typical database.
- Storing model-independent samples of steady periods: deferred; recomputing 7 days after an update is simpler and costs only a slightly wider uncertainty for three weeks.
