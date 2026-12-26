# Pump duty: measuring and steering the heat pump's own pump

The Panasonic keeps its circulation pump running whenever it is switched on, also when the compressor is stopped
(the plan's *off* steps): it needs flow to see the real water temperature. HeishaMon's **Max pump duty** (SET15) is
the speed command of that pump. HeishaOpt can measure what the duty does on your heat pump (the *pump
calibration*) and then choose the duty per plan step (*Steer the pump duty*).

## What was measured (WH-MDC05J3E5, 3 December 2026)

The compressor was off and the duty was stepped from 64 to 120, holding each value for 4–6 minutes. The S0 meter
measures the whole outdoor unit, which draws about 7 W when idle.

| Max pump duty | Pump speed | Flow | Electricity (S0) |
|---|---|---|---|
| 64, 72, 80 | 1400 rpm | 11.3 l/min | 17 W |
| 84 | 1550 rpm | 13.1 l/min | 21 W |
| 88 | 1750 rpm | 15.0 l/min | 22 W |
| 92 | 1850 rpm | 16.3 l/min | 25 W |
| **96** (installer setting) | 2050 rpm | 18.0 l/min | 29 W |
| 100 | 2200 rpm | 19.5 l/min | 33 W |
| 104 | 2350 rpm | 21.1 l/min | 38 W |
| 108 | 2500 rpm | 22.6 l/min | 44 W |
| 112 | 2640 rpm | 23.9 l/min | 49 W |
| 116 | 2750 rpm | 25.2 l/min | 54 W |
| 120 | 2870 rpm | 26.2 l/min | 59 W |

These follow the textbook laws for a speed-controlled circulation pump in a closed loop:

- **Speed follows the duty in a straight line**, above a floor. Here that is about 37 rpm per step from 1400 rpm at
  duty 80. Lower duties are accepted but change nothing.
- **Flow is proportional to speed**: flow ≈ 0.0101 × (rpm − 263) l/min. In a closed loop the resistance grows with
  flow squared, so the flow scales with the speed.
- **Power grows with speed cubed**: pump ≈ 5 W + 16 W × (rpm/2000)³. This is the affinity law: hydraulic power is
  flow × pressure, which goes as speed × speed². Every point fits within 1 W.

## Which duty is best

- **Compressor off:** only the pump uses power, so the lowest duty is best. Here that saves 12 W against duty 96,
  for every hour of a planned off block.
- **Compressor running:** a lower flow saves pump power but makes the ΔT over the radiators larger. For the same
  heat, the radiators need the same mean water temperature, so the outlet rises by half the extra ΔT. The compressor
  then works against a warmer outlet: 2.2–2.6 % more electricity per K according to the service-manual COP
  tables. That is about 12 W/K at 10 °C outside and 2.9 kW, and 48 W/K at −5 °C and 5.5 kW.
- **The trade-off:** the best duty minimises

      pump watts(duty) + compressor W/K × ½ × heat / (flow(duty) × 4.186 kJ/(l·K))

  The pump watts grow with flow³ and the penalty falls with 1/flow, so the result is close to a **fixed ΔT of
  about 3.2 K** at every load:

| Situation | Best duty | Flow | ΔT | Against duty 96 |
|---|---|---|---|---|
| 10 °C outside, 2.9 kW | 84 | 13.3 l/min | 3.1 K | −4 W |
| 5 °C, 3.5 kW | 90 | 15.5 l/min | 3.2 K | −1 W |
| 0 °C, 4.5 kW | 102 | 20.0 l/min | 3.2 K | −1 W |
| −5 °C, 5.5 kW | 109 | 22.7 l/min | 3.5 K | −8 W |
| Compressor off | 80 (floor) | 11.3 l/min | – | −12 W |

While the compressor runs the optimum is flat: duties 84–104 are all within a few watts of it. The clear gain is
during the off blocks.

The compressor's watts per K come from the COP tables. They have not been measured on this machine yet. The
pump curve was measured with the compressor off; the pipes and water are the same while it runs.

## Doing it on your heat pump

1. **Check the sources** (the panel's Settings → Sources and sensors; changed under *Reconfigure*): *Max pump duty* and *Pump speed* are found automatically in HeishaMon
   (topics SET15 and TOP65), and *Pump flow* (TOP1) is already used. *Pump flow rate mode* (J series: the select
   SET42, its state TOP106) is found too: it must be *Maximum flow*, because in *DeltaT* the unit runs the pump
   itself and the max pump duty only caps it (#72: with the compressor off the pump stayed at 1550 rpm at every
   duty). In *DeltaT* the panel offers **Switch the pump to maximum duty mode** (Settings → Advanced → Pump): one
   press, after a confirmation, sends SET42 once and writes it to the write log. The pump then always runs at the
   max pump duty, also when HeishaOpt is off or paused; set it back on the heat pump or with HeishaMon's
   *SetPumpFlowrateMode*. The H series has no such mode: the heat pump sets the pump speed itself and the max pump
   duty is probably only an upper limit (#103), so the calibration may stop without a result.
2. **Press *Calibrate the pump*** (the panel's Settings → Advanced → Pump; mode `on`; the panel asks first). It
   starts at once: the steering holds the compressor off, whatever the plan, and the calibration begins as soon as
   it has stopped (at most 4 minutes; else it is not started, for example during a defrost or hot water). It then
   steps the max pump duty through 10 values around your own (from 20 below to 16 above, in steps of 4). Where the
   Model's duty floor is known (J and L: 80; a lower duty runs as 80: the J measured above, the L from the owners'
   Leisha User Sheet) the 10 values start at the floor instead (around 96: 80..116). Each value is held 24 s to
   settle and 42 s to measure, 11 minutes, so all of it takes about 15 minutes; then your own duty is set back and
   the plan steers again. A chip at the top of the panel shows the progress and the minutes left.
   - A minute per value is too short for an electricity meter to show the pump's few watts. The power curve (watts
     per speed, the pump's own) therefore stays the one an earlier calibration measured; without one the pump's
     electricity comes from the history fit (hours with the pump running alone, *What it learned*).
   - The calibration stops and sets your duty back when the compressor starts, hot water or a defrost begins, a
     pump reading goes missing, the mode leaves `on`, or the pump does not follow the duty (then check the pump
     flow rate mode above).
   - The speed does not change over the first 4 values when your own duty is above the pump's top speed (#145: 42
     l/min at every duty from 180). The calibration then looks lower in steps of 16 until the speed falls, and
     measures about 10 values below the top speed; this takes up to about 10 minutes longer. A duty above the top speed
     found counts as the top speed.
   - Your duty is stored first, so a restart of Home Assistant in between sets it back too.
   - The result is in `sensor.wpo_pump`: the fitted curve (also as `curve_line`, flow and power pairs), the measured
     points (`points`: duty, speed, flow, power) and the calibration status. The panel draws it on *What it learned* →
     **Pump: flow against power**: the points coloured by duty and the fitted curve.
3. ***Steer the pump duty*** (off by default; it can be turned on only after a calibration). In mode `on` it sets:
   - planned off and the compressor off: the lowest duty, but not below *Pump: minimum flow while running*
     (default 10 l/min, in case the heat pump starts by itself);
   - heating planned: the best duty for the planned heat, not below that minimum flow and not above the highest
     calibrated duty, nor above *Pump: maximum flow while heating* when that is set (0, the default: no limit; the
     minimum flow wins if the two clash). It is sent at the start of the heating step, before the compressor starts. While heating, it
     is changed only when the best duty moves by 2 or more, at most every 5 minutes;
   - hot water, defrost, test mode or no plan: your own duty.

   Switched off, it sets your own duty back once. If you change the max pump duty by hand, that becomes your duty,
   and steering of the pump pauses for 2 hours, like the other steered items.

4. **Shadow mode** shows what would be sent in the steering log without sending anything. The calibration only
   runs in mode `on`, because it does send commands (each duty is in the write log).

**Measured by hand, into HeishaOpt:** the service `wp_optimizer.set_pump_curve` takes your points
(`points: [[duty, rpm, l/min, W or null], ...]`, at least 4, compressor off) and fits and stores the curve as a
calibration would; *Steer the pump duty* then uses it at once.

**By hand, without HeishaOpt:** step the max pump duty in HeishaMon while the compressor is off, wait about
2 minutes per value for an S0 meter to settle, and note the pump speed, flow and watts. Fit them as above. Then use
the smallest duty during long off periods, and while heating the duty that gives a ΔT of about 3–3.5 K at your
usual load.

## While the compressor runs: the curve corrects itself

The calibration runs with the compressor off. Running, the same duty can give another speed: on 8 December 2026
(flow steps at 20 and 35 Hz) duty 94 gave 1888 rpm against 1955 calibrated, about −70 rpm over the whole range,
and duty 130 stopped at 3100 rpm where the line said 3276 (a ceiling while running). The flow per speed (the
circuit) stayed the same as in the calibrations of 3 and 7 December within 1-2 %.

So the steering keeps, per duty, the speed it measures while that duty stands for 3 minutes with the compressor
running (a 10-minute average, kept 14 days). Duties it has not seen take the calibrated line moved by the median
offset of the ones it has; a duty that runs clearly slower than that offset (80 rpm) marks a ceiling, and no duty
above it is expected to give more flow. The flow per speed follows measured ÷ calibrated (0.8-1.25: a closed
valve or an opened bypass). `sensor.wpo_pump` shows it under `live_correction`.

Measured at the same time: more flow at the minimum load (20 Hz) bought about 4 % heat for about 6 % more
electricity (pump +40 W, compressor −5 to −10 W from the lower condensing pressure), so no gain there; at 35 Hz
the high pressure fell by 200 kPa from 11 to 29 l/min, where more flow does pay. The steering's own choice
(the least pump + compressor) covers both.

## Caveats

- A plate heat exchanger transfers heat a little worse at low flow, which would favour a higher flow than the
  simple trade-off above.
- Some radiators and fancoils need a minimum flow to deliver their heat. Set *Pump: minimum flow while running*
  accordingly.
- A high flow can make radiators or pipes noisy. Set *Pump: maximum flow while heating* to the highest flow that
  stays quiet (Panasonic's installation manual gives a flow per kW for the unit); the steering then never goes
  above it. Hot water and defrost keep your own duty.
- The installer may have chosen the duty for a reason, such as a buffer vessel. Switch *Steer the pump duty* off if
  so.

## Stopping the pump in off steps

With the compressor stopped, the Panasonic keeps its pump running as long as it is switched on. That costs the
pump's 10–22 W, and the circulating water loses heat in the outdoor unit and the outside pipes. Measured here, that
loss was 0–40 W at 25 °C water and 8 °C outside, at the limit of what the sensors resolve, and it grows in the cold.
*Stop the heat pump and its pump in planned off steps* (on by default) does what the developer's earlier Node-RED
flow did:

- In a planned off step, once the compressor has stopped, it switches the heat pump off (HeishaMon SET1).
- It switches the heat pump on again 3 minutes before the next heating step, or earlier for test mode, a pump
  calibration or the switch turned off. A missing plan (after a restart the first plan takes a few minutes) switches
  it on only after 15 minutes without one; an unknown defrost state does not (a stopped heat pump cannot defrost).
- It only switches on what it switched off itself. If you switch the heat pump on or off by hand, that is respected
  and this item pauses for 2 hours.
- It never stops a heat pump with a hot-water tank (HeishaMon TOP100), because switched off it would not heat the
  tank.

The plan then prices off steps at the idle unit's 7 W instead of 28 W. The Panasonic's own frost protection works
while it is switched off.
