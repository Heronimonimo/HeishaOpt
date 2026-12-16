# The fit formulation of the cycle model and how defrosts enter it

> Note (16 Dec 2026): "cycle model" / "Cycle model" here means the first cycle model (v9), retired; since 16 Dec 2026 the name Cycle model belongs to the model formerly called the Simple model (`tools/modelbuild/cycle_model/`).

Status: superseded by [ADR-0009](0009-unit-maps-built-per-model.md) (11 Dec 2026). The integration runs no model any more, and the Cycle-model fit pipeline (joint fit, start values, selection gate) left the model build; the maps are built from the Simple model fitted on KEYMARK points, with the defrosts on average. Kept as a record.

Original status: accepted (grilling session with the user, 10 Dec 2026); not implemented yet. Supersedes the steady-rows-only fit and
the defrost cost table on top of it (defrost_plan.RATE / HP_KWH) once the acceptance below is met.

## Context

- The cycle model is a steady-state refrigerant cycle (compressor, 3-zone plate exchanger, outdoor coil). It is fitted on 1-minute
  "steady" rows of public MID-metered units: residuals on electricity, heat (× unit heat factor, − start-up deficit) and outlet
  temperature. Rows 15 min before to 10 min after a defrost are dropped; the icing minutes before that are kept as "steady".
- An ice state exists in the model (`ice_conductance_loss`, coil UA ÷ (1 + k·ice)) but the fit rows carry no ice state, so it is
  inert (the shipped J value 0.27 is a leftover).
- The plan adds defrosts on top: rate(Series, air, RH) · unit level · kWh per defrost (incl. the icing penalty before it), so part
  of the icing loss is counted twice.
- Manufacturer and Keymark tables are integrated values (defrosts included); the table fits compared them with the steady model.
- Quick test DFQ (unit 159, 10 Dec): per hour, split (A 9.1 %, B 8.7 %) ≈ lumped (C60 8.6 %); a defrost term is needed (−10 % at
  < 5 °C without); lumping per 15 min fails; averaged inputs bias −9 % (−15 % near 0 °C).

- DFQ ice profile (unit 159, air ≤ 5 °C, model residual / same-condition COP): electricity +14..+16 % and COP −18..−20 % in
  the last 10 min before a defrost, +4 % / −11 % at 10-15 min, ≈ 0 from 15-20 min (a gentle 2-5 % COP slide from ~45 min in
  the same-condition measure only); after a defrost 0-5 min very poor, clean again from 5-10 min (L: 15-20 min). Today's
  steady rows: 32 % have a defrost within 60 min. Split A vs clean-coil B differ only ~1 % in level (kA 0.971, kB 0.959).
  Since a start: electricity −8..−11 % for 5-45 min at all air temperatures (a start/high-load offset, not ice).

## Decisions

1. **Three parts, one formulation** (user, 10 Dec): the model is the clean coil at an instant, plus two explicit time-dependent
   parts on top, all fitted together:
   - **clean coil**: the steady cycle (compressor, plate exchanger, dry/wet coil without ice);
   - **icing + defrosts**: the loss while the coil ices and the defrost events themselves;
   - **start-up + shut-down**: the transients of a start (heat deficit) and a stop.
   Live 1-minute rows are fitted with all three (each row gets its own state: ice, minutes since start, ...). **Table points**
   (Panasonic, Keymark: integrated values measured with defrosts) are fitted with clean coil + the time-average of icing +
   defrosts at the table's air and humidity, **without** start-up/shut-down. So one parameter set serves both sources.
2. **Icing is a physical ice state in the cycle** (user, 10 Dec): each row carries an ice state 0..1 and the outdoor coil's
   conductance drops as UA/(1 + k_ice·ice) (the existing `ice_conductance_loss`, made live). The COP loss then follows from the
   cycle (a lower evaporating temperature), so the refrigerant sensors see it too.
3. **The ice state's driver is decided by test** (user, 10 Dec): two candidates, both reset at a defrost — (a) frost mass from
   moisture: ∫ airflow × (air humidity ratio − saturated humidity ratio at the coil surface) dt while the coil is below 0 °C,
   ÷ a fitted capacity; (b) a clock: running minutes since the last defrost ÷ the expected interval 1/rate(Series, air, RH).
   The one that fits held-out data best AND is most robust (stable across units, Series and weather; works from the forecast in
   the plan) is chosen.
4. **A defrost is triggered by the service manual's own rule, evaluated on the model** (user, 10 Dec): per Series the deice
   condition from the hardware files (J: coil pipe below the line −26 °C at −20 °C air → −6 °C at +5 °C, for ≥ 3 min, after
   ≥ 35 min heating) applied to the modelled coil temperature, which the ice state lowers. The measured rate table
   (defrost_plan.RATE, DFR3) becomes a check of the model, not an input.
5. **The defrost event is physical and scales with the ice** (user, 10 Dec): during the defrost the reversed cycle takes heat
   from the water to melt the frost: heat taken back = frost mass (from the ice state at the trigger) × latent heat of fusion
   + the coil's warm-up; electricity = the compressor at its defrost frequency for the defrost's duration. Fitted per Series on
   the defrost minutes themselves (no longer dropped). The recovery after it is the start-up part.
6. **Start-up and shut-down: heat, electricity and the stop** (user, 10 Dec): after a start and after a defrost, a heat deficit
   and an electricity deviation, each a·e^(−t/τ) per Series (DFQ: electricity 8-11 % below the steady model for 5-45 min
   after a start at every air temperature); after a stop, the heat the plate exchanger and pipes still release while the pump
   runs on. Fitted on the start and stop minutes, which are no longer dropped.
7. **A table point is one simulated frost cycle** (user, 10 Dec): at the table's air, humidity, water and frequency the model
   runs in time from a clean coil (ice builds, the service-manual trigger fires, the defrost event, the recovery) and heat and
   electricity are averaged over that cycle, as EN 14511 measures it. The same parts as the live fit, no extra parameters;
   no start-up/shut-down of the unit itself (decision 1).
8. **Live rows use the observed defrosts; the trigger is fitted separately** (user, 10 Dec): in the live fit each row's ice
   state and event timing come from the defrosts actually seen, so a mistimed trigger cannot spoil the cycle parameters. The
   trigger rule and the ice growth are fitted on a second residual: predicted vs observed time between defrosts (per unit,
   per air/RH band). The plan and the table cycles use the model's own trigger.
9. **Weights: by uncertainty, the sources balanced** (user, 10 Dec): each residual ÷ its measurement uncertainty (meter class,
   table tolerance), a robust (Huber) loss against transients, then each source per Series scaled to a fixed share of the
   total weight (a setting, e.g. live 70 % / tables 30 %, tested on held-out data), so the tables still pin the high-load and
   cold corners the live data rarely visit.
10. **Per unit: the heat factor and a frost factor** (user, 10 Dec): per public unit in the build, and learned locally in HA
    for each user, only (a) the Unit heat factor (meter and installation, as now) and (b) a frost factor scaling the ice
    growth (siting, airflow, coil fouling: how often it defrosts; replaces today's defrost level). Everything else (the
    cycle, the defrost event, start/stop, the trigger rule) is per Series.

11. **Acceptance: hourly energy and defrost timing on held-out data** (user, 10 Dec): held out by time (from 1 Oct) and by unit
    (one unit per Series left out): (1) hourly electricity and heat error per Series, overall and at −2..+2 °C, must beat
    today's split model (A in DFQ) and not get worse above 5 °C; (2) the defrost interval predicted vs observed; (3) held-out
    table points with the frost-cycle average; (4) no parameter at a bound without a reason. Then the usual gate. The same
    test picks the ice-state driver (decision 3).
12. **Inert parameters are removed or made live** (coordinator, following 2 and 6): `ice_conductance_loss` becomes live with the
    ice state; values that no row can move (e.g. the J's leftover 0.27 from a run on the developer's unit) are not shipped.
13. **Table-only Series (Bronze) use the same formulation, with the unidentifiable parts transferred** (user, 10 Dec): the
    clean coil is fitted on the Series' own tables (frost-cycle average, so the cold points count); the defrost trigger comes
    from its own service manual where the hardware file has the rule (otherwise the clock driver with the measured or a related
    Series' rate); icing, the defrost event and start/stop are taken from a related Series with live data, scaled physically
    (coil size, airflow, fan, displacement) — e.g. J → JS, JS5, K; TC → TCK, TCH, TCHS; L → L9. The per-unit heat factor and
    frost factor are learned locally in HA as for every unit. Validated by fitting J as if it were Bronze (tables only, donor
    Series for the transferred parts) and scoring on J's live data.

## The formulation in one place
Per 1-minute live row (heat pump heating):

    P_el = P_clean(Hz, T_ret, flow, T_air, RH, fan; UA_coil / (1 + k_ice·ice)) + ΔP_start·e^(−t_start/τ_p)
    Q    = (Q_clean(…; same) − a_start·e^(−t_start/τ_q)) × heat_factor_unit
    ice  = frost driver (decision 3) × frost_factor_unit, reset at each observed defrost
    defrost minutes: reversed cycle at the defrost Hz; heat taken back = m_frost(ice at trigger)·L_fusion + coil warm-up
    after a stop: the plate exchanger's and pipes' heat released while the pump runs on
Per table point: the average of P_el and Q over one simulated frost cycle at the point's conditions (no start/stop).
Second residual: the interval between defrosts, predicted by the service-manual trigger on the modelled coil temperature
vs observed.
In the plan: the same model run forward on the forecast (ice state, trigger, events), so defrosts are planned, not averaged.

## Consequences

- The model build needs per-row states (ice, minutes since start/defrost/stop) in oem_data, the defrost and stop minutes kept,
  a time-stepping table average, and the interval residual.
- The integration's plan steps the ice state forward; defrost_plan's rate table and HP_KWH become checks; the Unit defrost
  factor becomes the frost factor.
- Fit time grows (time-stepping per table point, more rows): the unified fit keeps `--max-unit-rows`.
