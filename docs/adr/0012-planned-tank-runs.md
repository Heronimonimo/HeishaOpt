# The plan schedules the hot-water tank's runs and steers them with the tank target

Status: accepted (17 Dec 2026, owner decisions in the hot-water design review that day); not implemented yet.

Until now HeishaOpt measured hot water but neither planned nor steered it: a Tank run came whenever the heat pump's own reheat logic started one (the tank more than *DHW heat delta*, TOP22, below the tank target), took the heat away from the house for 30–90 minutes at whatever price that hour had, and was left out of the fits and the savings. The plan did not know it was coming, so the room cooled during the run with nothing done beforehand.

Prior art (researched 17 Dec 2026): the Node-RED flow HeishaMoNR (edterbak) and HeishaMon rules shift *when* the heat pump's own reheat happens, by a schedule or by solar surplus, either by raising the tank target (`SetDHWTemp`) or by forcing a run (`SetOperationMode` 3 + `SetForceDHW`) and restoring the mode afterwards; room control steps aside while the 3-way valve is on the tank. None of them warms the house before a run. Owners mostly run the tank once a day at the warmest hours (COP), keep it at 45–48 °C (an Aquarea alone struggles above 50–53 °C), and let it cool first for a better COP.

## Decisions

1. **HeishaOpt plans the Tank runs** (not only predicts the heat pump's own): the optimiser decides per plan step whether the heat pump heats the house or the tank, on price, COP and the comfort band, and warms the house before a run where that is cheaper. There is no separate preheat rule: a step that heats the tank gives the house no heat, and the plan prepares for it the way it prepares for expensive hours.
2. **How many runs and when is the optimiser's**: no fixed number per day and no maximum run time from HeishaOpt. It may pause a run and finish it later when that is cheaper; each piece costs a compressor start and a valve switch, weighed like any other start.
3. **Steering by the Tank target** (`SetDHWTemp`, SET11), not by forcing runs: outside a planned run the target is the **Tank floor**, at a planned run the **Normal tank target**. The heat pump then starts the run itself (the tank is below the target minus its reheat delta) and ends it when the tank reaches the target, and keeps the 3-way valve, its own run logic and its sterilization. Lowering the target during a run ends the run almost at once (to be confirmed on a unit). The HeishaMon fallback rules restore the Normal tank target when HeishaOpt is gone.
4. **Limits**:
   - **Tank floor** (default 40 °C): the tank is never planned below it; a hard limit like the room's.
   - **Normal tank target** (default 48 °C): what a run heats to; below 50 °C for the COP.
   - **Minimum run time** (default 30 min, settable from 15 min): a planned run is not stopped earlier.
   - **The room's Hard limits come first**: when the room falls below its hard minimum the run stops at once, also within the minimum run time.
   - The heat pump's own maximum heat-up time (TOP159) is left as the owner set it; HeishaOpt sets none.
5. **Sterilization** stays the heat pump's own weekly program; HeishaOpt does not plan it (the owner sets it, preferably on an afternoon).
6. **Tank model**: learned from the unit's own history: the tank temperature (TOP10) falls by a standing loss and by use per hour of the day; a run heats it at the heat the unit map gives at the tank's water temperature. The run's heat and length are checked against the measured hot-water heat (TOP40).
7. **Opt-in**: in mode `on`, the tank target is steered only with the switch *Plan hot water* on (off by default). Without it, and in shadow mode, the plan and the panel show the planned runs and nothing is sent.
8. **New sources**: the tank temperature (TOP10), the tank target (TOP9, SET11) and the reheat delta (TOP22) from HeishaMon.

## Consequences

- The plan's state grows by the tank temperature (a coarse grid, about 1 K between the floor and the normal target); a plan must still finish in a few seconds.
- Hot water enters the cost and the savings: the measured side counts the tank's electricity, and the baseline gets the heat pump's own reheat behaviour.
- The fits keep leaving tank hours out of the house and water-loop fits.

## Considered Options

- **Predict the heat pump's own runs only**: no steering, but its timing (whenever the tank drops below the reheat delta) is hard to prepare for. Rejected.
- **Force runs** (`SetForceDHW` with a hot-water operating mode): exact timing, but HeishaOpt has to store and restore the operating mode, abort runs that do not start and handle the read-only mode values; more ways to leave the heat pump in a wrong state. Rejected.
- **A fixed number of runs per day, or a fixed window**: simpler, but the optimiser already weighs price, COP and starts. Rejected (owner).
- **A preheat rule** (raise the water target for an hour before a run): no prior art, and the plan does it where it pays. Rejected.
