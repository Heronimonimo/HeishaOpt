# How the Panasonic decides its compressor frequency (direct mode)

What the heat pump's own controller does with the water target we send, identified on a
**WH-MDC05J3E5** (Aquarea J-series, 5 kW monoblock) through HeishaMon. This is the basis of
*Control by frequency* (`heatpump/check_control.py`; [the integration's controller](#the-integrations-controller-in-detail) below).

Other J/K-series models probably behave the same way (same controller generation), but the
numbers were only measured on this one. The [test mode](#the-integrations-controller-in-detail) lets you repeat the
measurements on your own heat pump.

## Summary

<figure class="hd">
--8<-- "images/diagrams/minute-check.svg"
</figure>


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
- Measurements: the integration's test mode (the service `wp_optimizer.test_run`) sends a target as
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
in `check_clock` on `sensor.wpo_water_target`. Details below.

## Repeating the measurements

Use the test mode (service `wp_optimizer.test_run`): it keeps the integration's safety (stop rule, maximum
water temperature, room range, time limit) and switches itself off on any problem. Log the readings every few seconds
and look for the step onsets; the identification scripts used for the numbers above were removed on 12 Dec 2026 (see
the git history).

## The integration's controller in detail

**Control by frequency** (always, with a compressor-frequency source). The rows above set a water temperature and leave the power to the heat pump; measured, it then delivered 5–8 % more than planned above minimum load. With frequency control the planned heat becomes a wanted compressor frequency (planned heat ÷ heat per Hz, between the minimum frequency and the cap from the outdoor reading), and the integration steers the compressor to it, timed to the Panasonic's own controller (`heatpump/check_control.py`).

*How the Panasonic decides* (above), identified with the test mode (11 sessions, night of 1–2 December 2026): it looks at the gap (water target − outlet) **once per ~59.9 seconds**, at a fixed moment (the *check*; it drifts about 0.1 s per minute), and only then changes its frequency. A target that is there at the check counts; a push between two checks does nothing (20 timed pushes). The step per check:

| Gap at the check | Step |
|---|---|
| −1.25 … +1.0 K | none (dead band) |
| +1.25 … +1.5 K | 0 … +2 Hz |
| +2.0 K | +3 Hz |
| +2.25 … +3.5 K | +6 … +9 Hz (about the most per check) |
| −1.5 … −2.0 K | −2 … −4 Hz |
| −2.5 K | −6 … −8 Hz |

The step shows in the readings about 6 seconds after the check. A gap of about +4 K or more takes a fast route (an immediate step) and restarts the check clock at the next target change; the start boost does that, so after a start the clock is found again. The earlier continuous model (Hz per minute ∝ gap, `heatpump/frequency_control.py`) is only the average of this staircase.

*The check clock* is learned from the steps themselves: every step starts at a check, so the first reading that leaves the level (by 2 Hz or more) dates a check 6 s earlier. A new step within 8 s of the predicted check moves the clock half way. A step that follows an aimed target further off replaces it; an unaimed one further off only when the next unaimed step agrees with it (a step comes in one reading at a time over up to 30 s, and on 3 December the tail of one, 31 s after its start, re-dated the clock by half a minute: the next aims missed their checks). Readings within 45 s of a step's start belong to that step. An aim dropped just after its check (the wanted frequency changed) still counts as a move when its step shows, so the 3-minute rule against chasing back applies to it; two clear aimed targets without a step (not at the cap or the minimum) or a fast-route gap make it unknown again. Steps are only learned from 5 minutes after a compressor start (the heat pump's own start ramp is over within 2–4 minutes); a defrost stops the compressor twice, so its restart counts as a start too. `check_clock` on `sensor.wpo_water_target` shows it (next check, steps seen, misses, the aim in progress). The clock is stored and restored after a restart of Home Assistant (if confirmed within the last 3 hours; a wrong one is found by its misses as before), and a reload or Reconfigure hands it straight to the restarted steering (the stored copy can be minutes old), so neither starts with a search.

*Moves*: between checks the target stays inside the dead band (the hold: between 1.0 K below and 0.5 K above the outlet), so nothing changes. When the estimate is more than 1.5 Hz too low or 2 Hz too high, one aimed target is sent from 14 s before a check until 12 s after it: the whole degree whose expected step (table above) comes closest to the frequency still to go, an overshoot counting 1.25×. Each target is judged by its worst case over the outlet readings of the last minute: at low load the reading jumps by 0.5 K (31.75 / 32.25), the heat pump may see either at its check, and the table has cliffs (+2.0 K: +3 Hz, +2.25 K: +6 Hz). A target whose worst case is more than 1 Hz worse than not moving is not sent; the controller waits for a reading that offers a safer one. Until a minute of readings is known (after a restart) a margin of 0.5 K either way is assumed. After a step, a move the other way needs the frequency 4 Hz off for 3 minutes, so a small overshoot is not chased back and forth (live on 2 December: 22 Hz wanted, +1.75 K became +2.25 K at the check, 20 → 27 Hz, then −2.5 K back to 19 Hz, every minute). At most +3.0 K (never the fast route, even when the outlet reads 0.5 K lower) and −3.0 K. That is one step per minute, up to about 7 Hz. A target below the outlet lasts under 30 seconds, so the 3-minute stop rule never completes. With the clock unknown it is learned when a move is needed, with one aimed target kept until a step shows (which finds the clock): up, while it stays clear of the fast route; down, first a target the stop rule allows to stay (at most 2.0 K below the highest outlet), else a deeper one (at most 2.25 K below the outlet) for at most 75 seconds, one check. A down search that shows no step means the heat pump goes no lower now: that frequency is held as its minimum for 30 minutes instead of searching again. Before, the search target went out and back to the hold every 90 seconds as long as no step showed (19 December, a 5H after two reloads: 30/32 °C in and out five times in a minute); simulated with a heat pump that does not step, 40 writes in 30 minutes became 1 (up) and 2 (down). Nothing is written to find the clock while no move is needed. An aimed target (or a search) stays while the frequency still to go is more than 0.5 Hz, not just while it is beyond the band that started it: at a steady speed the reading jitters by 1 Hz (19/20), the estimate by about ±0.5 Hz, and on 3 December after a restart the search target toggled 32 ↔ 34 six times in 100 s until one toggle happened to meet a check. A search push up of less than 1.75 K cannot date a check (its step is 0–2 Hz); it is held while the rise is wanted like any other.

*Small rises:* a rise of at most 2 Hz is pushed at most +1.5 K. Measured over 7 days of aimed moves at a known check, +1.5 K gave 0 to +2 Hz (median +1, 12 moves), but +1.75 K gave 0, 0, 0, +1, +3 and +5 Hz and +2.0 K 0 to +4 Hz: past 1.5 K the step is a gamble, and an overshoot then needs a correction the other way (3 December 04:01: +1.75 K for +1.5 Hz gave +5 Hz, corrected to −5 Hz, then +2 Hz). If no whole-degree target is that close (an outlet reading at a whole degree offers only +1.0 and +2.0 K), the normal choice is used after 3 minutes. One minute slower is cheaper than an overshoot. Minimum load works the same, aiming 1 Hz below the minimum frequency (it stops there), then the minimum-load hold.

*Writes at minimum load.* Every target is stored by the heat pump, so the way down to the minimum keeps writes few; accuracy costs nothing there, because the heat pump cannot overshoot below its minimum. *Edge hold:* the target is the deepest whole degree that may stay between checks (at most 2.0 K below the highest outlet of the last minute, the stop rule), so the same target steps the frequency down by 2–4 Hz at every check without a write. Only when no whole degree fits (an outlet reading of x.25 leaves nothing between −1.25 and −2.0 K) is a deeper one used, kept through at most two checks (100 s), then a rest at the hold. *The minimum-load hold* is kept from 1.75 K below the outlet up to 0.5 K above it (the step up starts at +1.0 K), and a new hold goes 1.75 K below the highest outlet of the last minute: a falling outlet costs one write per ~2 K. *A higher minimum:* the heat pump's own minimum varies with its conditions; when two aims down to the minimum show no step at their checks (or a search stays out through two checks), the frequency it holds is taken as its minimum for 30 minutes. Before, it was aimed lower at every check and the target went out and back each minute (19 December, a 5H at 23 Hz: 63 writes in an hour). Simulated (`tests/test_checkctl.py`, 72 descents to the minimum and 2-hour nights): ~50 writes an hour at night became ~3 with a minimum 4 Hz above the model's, 0 instead of 2 at the model's minimum, and 6.1 instead of 7.0 writes in the 30 minutes of a descent, about a minute slower to the minimum. Timers fire at the moments the aimed target is due and ends; readings come only every ~5 s.

*Estimate*: a Kalman filter on the readings (the reading comes every 5 seconds and alternates between the two whole values around the real frequency). Between checks nothing changes, so it predicts no drift; when a step starts, its uncertainty is raised so it follows the new readings at once. `freq_estimate` and `freq_estimate_sd` on `sensor.wpo_water_target`.

*Wanted frequency*: the planned heat turned into a frequency with the fitted model (the heat at each frequency under the step's conditions). There is no live correction of it; the power-limit trim follows short-term deviations.

*Checked* in closed loop against a simulated Panasonic (`tests/test_checkctl.py`: checks every 59.9 s at an unknown moment, the step table with ±1 Hz spread, the alternating reading, the fast route and the stop rule): 20 → 30 Hz in 80 s with 4 target changes (clock found on the way), 20 → 44 Hz within 2 Hz in 200 s, 44 → 30 Hz in 140 s, 40 Hz → minimum, 45 minutes of plan steps 30/40/25 Hz each held within 1 Hz, never the fast route or the stop rule; a heat pump stepping 0.7× or 1.3× as much, a drifting clock and a clock 30 s wrong at the start still get there.

A refinement of the target while holding is sent at most every 15 seconds; aimed targets, their end and new plan steps always go through. `recent_moves` lists the last 10 moves (start and end frequency, wanted, duration, aimed gaps in K, overshoot in the minute after, observed rate); up to 50 are kept across restarts.

**Test mode** (to identify the heat pump's response and to try controllers from outside; the service `wp_optimizer.test_run` with `target`, `hz` and `minutes`, since 2026.12.0: before it a switch and three numbers): with mode `on`, the plan is ignored and the test water target is sent as set (whole degrees), at once and without a new plan, so a controller running elsewhere (a script calling `wp_optimizer.test_run` every few seconds) can be tried without a new release. Safety stays in the integration: more than 2 K below the outlet at most 2 minutes, then 1 minute at the outlet (the stop rule; once below, it counts as below until the gap is back within 1.5 K, so the 0.25 K steps of the outlet reading cannot flip the target); never above the maximum water temperature; during defrost, planned off and a start the normal rules apply. With `hz` above 0 (and frequency control) it tests the integration's own frequency control instead: it steers to that frequency as if the plan asked for it (the plan's heat is ignored; planned off, a start and defrosts follow the normal rules), so the controller can be tried live on any frequency. It switches itself off after `minutes` (default 60; `minutes: 0` stops it), when the room gets colder than the plan's lowest or warmer than its highest room temperature, when the compressor is not running for 2 minutes, and at every restart. The recorder keeps the 5-second frequency, outlet and target data for the analysis; `sensor.wpo_water_target` shows the test state (`test`).

**Early start of a change:** reaching a new frequency takes a few minutes (up about 3.5 Hz/min, down about 2.7 Hz/min with the pulses). So when the next plan step, usually the next quarter-hour price, needs more than 2 Hz more or less, it starts steering to it half the ramp time before the step begins, at most 3 minutes early. The ramp is then centred on the boundary and each quarter gets about its planned energy. Example: 19 → 30 Hz starts about 1.5 minutes early, 30 → 19 Hz about 2 minutes early. Only while the compressor runs and both steps heat; a start or a planned stop stays on the quarter. The reason then ends with "(early for HH:MM)". The wanted frequency is the planned heat turned into Hz with the fitted model's heat per Hz (above). `sensor.wpo_water_target` shows `freq_estimate`, `freq_30s`, `freq_wanted` and `freq_cap`.
