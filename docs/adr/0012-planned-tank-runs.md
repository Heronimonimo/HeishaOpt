# The plan schedules the hot-water tank's runs and steers them with the tank target

Status: accepted (17 Dec 2026, owner decisions in the hot-water design review that day; decision 3 revised and decisions 9 and 10 added the same evening after the forum research below); implemented in stages 1–4 (Dec 2026); decisions 3 (Force DHW reset, early end) to be confirmed on a unit.

Until now HeishaOpt measured hot water but neither planned nor steered it: a Tank run came whenever the heat pump's own reheat logic started one (the tank more than *DHW heat delta*, TOP22, below the tank target), took the heat away from the house for 30–90 minutes at whatever price that hour had, and was left out of the fits and the savings. The plan did not know it was coming, so the room cooled during the run with nothing done beforehand.

Prior art (researched 17 Dec 2026): the Node-RED flow HeishaMoNR (edterbak) and HeishaMon rules shift *when* the heat pump's own reheat happens, by a schedule or by solar surplus, either by raising the tank target (`SetDHWTemp`) or by forcing a run (`SetOperationMode` 3 + `SetForceDHW`) and restoring the mode afterwards; room control steps aside while the 3-way valve is on the tank. None of them warms the house before a run. Owners mostly run the tank once a day at the warmest hours (COP), keep it at 45–48 °C (an Aquarea alone struggles above 50–53 °C), and let it cool first for a better COP.

## Decisions

1. **HeishaOpt plans the Tank runs** (not only predicts the heat pump's own): the optimiser decides per plan step whether the heat pump heats the house or the tank, on price, COP and the comfort band, and warms the house before a run where that is cheaper. There is no separate preheat rule: a step that heats the tank gives the house no heat, and the plan prepares for it the way it prepares for expensive hours.
2. **How many runs and when is the optimiser's**: no fixed number per day and no maximum run time from HeishaOpt. It may pause a run and finish it later when that is cheaper; each piece costs a compressor start and a valve switch, weighed like any other start.
3. **Steering by the Tank target, a run started by *Force DHW***: outside a planned run the Tank target (`SetDHWTemp`, SET11) is the **Tank floor**; at a planned run HeishaOpt sets the **Normal tank target** and starts the run with `SetForceDHW` (SET10), sent once per run (no repeats while it runs: a setup that re-sent it every 15 minutes started a new tank cycle each time), and reset afterwards if the unit keeps it set. Raising the target alone does not start a run while the tank is above the target plus the reheat delta (TOP22, at least 2 K): with a 48 °C target and −5 K a tank at 44 °C would wait. The heat pump ends the run when the tank reaches the target, and keeps the 3-way valve, its own run logic and its sterilization. HeishaOpt ends a run early by setting the Tank floor; whether that stops it at once, and how *Force DHW* behaves (whether it resets itself), are the first things to confirm on a tester's unit. HeishaOpt never changes the operating mode: *Plan hot water* is offered only when the mode already includes hot water (Heat+DHW and the like). The HeishaMon fallback rules restore the Normal tank target when HeishaOpt is gone.
   The tank target is no frequency lever: in a run the unit chooses its own water temperature (a J log: water target 57 °C with a 52 °C tank target) and runs at its own speed, on J monoblocks with *Smart DHW* "variable" at about 34–35 Hz and quiet mode not lowering it, with "standard" up to about 78 Hz. A run is a block of known power per outdoor temperature, learned from the unit's own runs.
4. **Limits**:
   - **Tank floor** (default 40 °C): the tank is never planned below it; a hard limit like the room's.
   - **Normal tank target** (default 48 °C): what a run heats to; below 50 °C for the COP.
   - **Minimum run time** (default 30 min, settable from 15 min): a planned run is not stopped earlier.
   - **The room's Hard limits come first**: when the room falls below its hard minimum the run stops at once, also within the minimum run time.
   - The heat pump's own maximum heat-up time (TOP159) is left as the owner set it; HeishaOpt sets none.
5. **Sterilization** stays the heat pump's own weekly program; HeishaOpt does not plan it (the owner sets it, preferably on an afternoon).
6. **Tank model**: learned from the unit's own history: the tank temperature (TOP10) falls by a standing loss and by use per hour of the day; a run heats it at the heat the unit map gives at the tank's water temperature. The run's heat and length are checked against the measured hot-water heat (TOP40).
7. **Opt-in**: in mode `on`, the tank target is steered only with the switch *Plan hot water* on (off by default). Without it, and in shadow mode, the plan and the panel show the planned runs and nothing is sent.
8. **New sources**: the tank temperature (TOP10), the tank target (TOP9, SET11), the reheat delta (TOP22) and *Force DHW* (SET10) from HeishaMon.
9. **Power limits**: a run's electricity cannot be capped (no frequency lever; demand control had no effect on a J 7 kW, HeishaMon issue #1157, and SG Ready is unmeasured in tank runs), so a run is all or nothing per step:
   - **In the plan** a step may hold a tank run only when the run's learned electricity fits under that step's limit (*Power limit for the plan* and the *Power limit schedules*). House heat and a run never share a step (one compressor), so only the run's own electricity counts. No margin: whoever wants one sets the limit lower.
   - **Live** (with *Plan hot water* on): when the limit in force (*Power limit now* included) falls below the run's electricity, HeishaOpt sets the Tank floor: the planned run ends or waits, and the next plan picks another time. Like the existing limit this overrides the Minimum run time: a load limit protects the supply.
   - **Runs HeishaOpt did not plan** (the tank at the floor, sterilization, *Plan hot water* off) are not blocked: the tank target cannot go below 40 °C, and blocking would mean switching hot water off through the operating mode. They can exceed the limit, as defrosts and the start ramp already can. The tank's booster heater (SET44) is not steered either.
10. **The run mode and the night block are read, not steered**:
   - **Run mode**, "variable" or "standard" (*DHW capacity* TOP145 on J; *Smart DHW* TOP140/SET40 on K and L): it decides what a run is. A J log: variable about 1.5 kW at 34 Hz for about 2 h to 43–45 °C, standard about 4 kW at 78 Hz for about 1 h to 49 °C. Every learned run is tagged with the mode it ran in; the tank model learns power, heat and length per mode and outdoor temperature, and the plan uses the mode that is set. HeishaOpt does not write it: writing SetSmartDHW did not change the mode on a K all-in-one (HeishaMon #1122), and the J's TOP145 has no known write. If a tester confirms a working write, the plan may later choose the mode per run (a separate decision). The panel shows the mode that is set and its trade-off (variable: lower power, fits under a power limit, the house waits about twice as long; standard: a short run for a short cheap window).
   - **Night block** (*Smart DHW* in the L all-in-one's customer menu: no tank heating 20:00–05:00 unless the tank is below 20 °C): where it can be read, no run is planned in its window; where it cannot, the panel warns when planned runs in that window do not start. Whether *Force DHW* overrides it is unknown.

## Consequences

- Real runs take 50–120 minutes (forum logs); the Minimum run time (30 min) is a floor, not a length.
- Settings that undo planned runs are checked and shown: *Smart DHW* on L all-in-ones blocks tank heating 20:00–05:00, *DHW defrost* causes extra reheats, and the unit's own weekly timer competes with the plan.

- The plan's state grows by the tank temperature (a coarse grid, about 1 K between the floor and the normal target); a plan must still finish in a few seconds.
- Hot water enters the cost and the savings: the measured side counts the tank's electricity, and the baseline gets the heat pump's own reheat behaviour.
- The fits keep leaving tank hours out of the house and water-loop fits.

## Considered Options

- **Predict the heat pump's own runs only**: no steering, but its timing (whenever the tank drops below the reheat delta) is hard to prepare for. Rejected.
- **Start runs by the Tank target alone** (the first version of decision 3): no *Force DHW*, but a run does not start while the tank is within the reheat delta of the target (forum research, 17 Dec 2026), so planned runs would silently not happen. Replaced (owner).
- **Force runs by switching the operating mode** (`SetOperationMode` 3 + `SetForceDHW`, as HeishaMoNR can): HeishaOpt would have to store and restore the mode and handle the read-only mode values; more ways to leave the heat pump in a wrong state. Rejected: *Force DHW* is used only where the mode already includes hot water.
- **Set the reheat delta to its minimum** (−2 K, SET20) so raising the target starts runs: changes an owner's setting, also for the unit's own runs, and still misses the last 2 K. Rejected.
- **Choose the run mode per run** (write SetSmartDHW before *Force DHW*): a real trade-off for the plan, but the write did not take effect on a K (HeishaMon #1122) and has no known command on J. Deferred until a tester confirms it.
- **Limit a run's power** (demand control, SG Ready, pump duty, the heat-up time TOP159): none shown to work in tank runs on J/K/L. Rejected for now; revisit with measurements.
- **A fixed number of runs per day, or a fixed window**: simpler, but the optimiser already weighs price, COP and starts. Rejected (owner).
- **A preheat rule** (raise the water target for an hour before a run): no prior art, and the plan does it where it pays. Rejected.
