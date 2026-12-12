# How the Panasonic decides its compressor frequency (direct mode)

What the heat pump's own controller does with the water target we send, identified on a
**WH-MDC05J3E5** (Aquarea J-series, 5 kW monoblock) through HeishaMon. This is the basis of
*Control by frequency* (`heatpump/check_control.py`, see [How it works](how-it-works.md)).

Other J/K-series models probably behave the same way (same controller generation), but the
numbers were only measured on this one. The [test mode](how-it-works.md) lets you repeat the
measurements on your own heat pump (scripts in [`tools/identification`](../tools/identification)).

## Summary

| | |
|---|---|
| **When it looks** | once per **~59.9 s**, at a fixed moment (the *check*); the moment drifts about −0.1 s per minute |
| **What it looks at** | gap = water target − outlet temperature (outlet with its 0.25 K resolution) |
| **Dead band** | **−1.25 … +1.0 K**: no change |
| **Outside the band** | one step per check, in bands (table below), shown ~6 s after the check |
| **Fast route** | gap **≥ ~+4 K**: an immediate step (+6 … +11 Hz), and the check clock restarts at the next target change |
| **Between checks** | nothing: a push that comes and goes between two checks is ignored |
| **Limits** | minimum 19 Hz (reads 19/20); maximum from the heat pump's outdoor reading (35 Hz above 4 °C on this unit with the alternative sensor off) |
| **Stop rule** | (service manual 14.1.2.1) the compressor stops when outlet − target > 2 K for 3 minutes |

## Setup

- Direct mode (no heating curve); the target is written with `SetZ1HeatRequestTemperature`
  in **whole °C**. The heat pump reports it back (`Z1_Heat_Request_Temp` / main target
  temperature) about 4 s after sending.
- HeishaMon publishes about every 5 s. The compressor frequency reading **alternates between
  two neighbouring whole values** at any steady level (19/20, 30/31, …): the real value is in
  between. The outlet reads in **0.25 K** steps.
- Measurements: the integration's test mode (then `switch.wpo_test_mode` and
  `number.wpo_test_target`, since 0.29 the service `wp_optimizer.test_run`) sends a target as
  set, with the integration's safety around it; scripts set the target and log the frequency, outlet and reported target every 1–2 s.

## How it was found

1. **History (7.7 days of 5-second data, 41,605 samples).** A continuous model fitted best:
   inside −1.25…+1.0 K no change, outside it a rate of a few Hz/min per K beyond the band.
   It predicted new days reasonably (R² 0.36–0.40) but could not explain why the same gap
   sometimes did nothing for almost a minute and then jumped. The history also showed the
   decimals of the outlet matter (outlet 33.00/33.25 with target 32: nothing; 33.50/33.75:
   down), so the controller does not truncate the outlet to whole degrees.
2. **Step tests (night of 1–2 December 2026, 11 sessions, 23:18–03:24).** A constant gap of
   +2.5 K gave 56 s of nothing followed by a jump; delays at other gaps were 4–56 s with no
   relation to the gap size. The pattern fitted a once-a-minute check, not an integrating or
   continuous controller.
3. **Predictions.** With the check moment estimated, two pushes were timed in advance: one
   just after a check (predicted: no response until the next check, 54 s later; observed:
   onset within 1 s of the predicted check) and one 8 s before a check (onset 2 s after the
   predicted check). 20 short pushes (12 s) at shifting seconds of the minute only responded
   when they covered the check.
4. **Step table.** Aimed pushes, one per check, from 14 s before the check until 12 s after it,
   at gaps from −3 to +4 K, from 19 to 34 Hz.
5. **Clock jumps.** The check moment held for 30–60 minutes and drifted slowly, except right
   after a push of +4 K or more: then it moved to a new second, set by the next target change.
   Seen three times; a push timed to the old moment afterwards was missed.

## The check

- One check per **59.9 s** (fitted from the drift: :28 → :25 in 37 minutes, :46 → :40 in an
  hour). Only the gap at that moment counts. A target must be **reported back before the
  check**: sending 10–14 s before it is safe.
- The step shows in the readings **about 6 s after the check** (first changed reading), and is
  complete 6–15 s after it. Keeping the target until ~12 s after the check is what was tested;
  whether withdrawing it earlier cuts the step short is not known.
- A target changed back inside the dead band just before the check: no step. A target outside
  the band for 10 s between two checks: no step.

## Step per check

From the aimed pushes (sessions 5, 10, 11; outlet with its 0.25 K resolution; ±1–2 Hz spread):

| Gap at the check | Step | Measurements |
|---|---|---|
| −1.25 … +1.0 K | none | many |
| +1.25 K | 0 … +2 Hz | 3 |
| +1.5 K | +1 … +2 Hz | 2 |
| +2.0 K | +3 Hz | 3 |
| +2.25 … +2.5 K | +6 … +8 Hz | 6 |
| +3.0 … +3.5 K | +6 … +9 Hz | 3 |
| ≥ ~+4.0 K | fast route: +6 … +11 Hz at once | 3 |
| −1.5 K | −2 … −4 Hz | 3 |
| −1.75 … −2.0 K | −3 … −4 Hz | 5 |
| −2.5 K | −6 … −8 Hz | 6 |

It works in bands of gap rather than a smooth formula, and about 8 Hz is the most per check.
Near 33–35 Hz the cap cuts the step short; at 19 Hz it cannot go lower. Example sequence
(session 11, check at :09): −1.5 K from 33 Hz → 31; −1.5 K from 31 → 27; −1.75 K from 34 → 31;
−2.5 K from 30 → 24 (twice); −2.0 K from 23 → 20.

## The fast route

- At a gap of about **+4 K or more** the heat pump does not wait for the check: it steps at
  once (+6 … +11 Hz). The start boost (outlet + 5 K) is such a gap.
- At the **next target change** after it, the check clock restarts: the check moment jumps to a
  new second. Pushes timed to the old moment then miss.
- So a controller that tracks the check must avoid +4 K, or treat it as a clock reset. The
  integration never aims above +3 K (+3.5 K would become +3.75 K when the outlet reads 0.25 K
  lower).

## Not explained yet

- A few clear pushes did nothing (e.g. +3.5 K from 21 Hz, +2.25 K from 21 Hz at 02:45); possibly
  a clock jump not seen, or a dwell time after a recent step.
- Whether the step size depends on the frequency or the outdoor temperature (measured 19–34 Hz,
  outdoor about 4–6 °C only).
- The exact rule of the clock reset (which change restarts it, and the new moment's offset).
- Behaviour during and right after defrost, tank heating and the first minutes after a start
  (the controller then follows its own start ramp).

## What the integration does with it

`heatpump/check_control.py`: between checks the target stays inside the dead band; for a move one aimed
target is sent from 14 s before a check until 12 s after it, with the gap whose expected step
(the table) comes closest to the frequency still to go; never +4 K; a target below the outlet
lasts under 30 s, so the stop rule never completes. The check moment is learned from the
heat pump's own steps (every step starts at a check: the first changed reading − 6 s) and shown
in `check_clock` on `sensor.wpo_water_target`. Details in [How it works](how-it-works.md).

## Repeating the measurements

The scripts in [`tools/identification`](../tools/identification) run against Home
Assistant's REST API (they need a long-lived token in `SUPERVISOR_TOKEN`, or run them in an
add-on with API access) and only call the service `wp_optimizer.test_run`.
The test mode keeps the integration's safety (stop rule, maximum water temperature, room
range, time limit) and switches itself off on any problem; a `STOP` file next to the scripts
ends a run.

- `run.py`: a list of segments (fixed offset, tracked gap, hold, settle to a frequency), logged
  every 2 s to CSV.
- `aimed_steps.py`: finds the check moment (hold +2.25 K until the first step), then one aimed
  push per check from a list of gaps, re-finding the moment after a miss.
- `onsets.py`: finds the step onsets in the logs, with the gap at the time and the best-fitting
  period.
