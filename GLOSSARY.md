# HeishaOpt

A Home Assistant integration that plans and steers a Panasonic Aquarea heat pump through HeishaMon. The heat pump's side comes from a Unit map per Model, built from public data in the model build; the house and the water loop are fitted locally.

Lower-case *model* means a computation (House model, Cycle model); capitalised **Model** is always the hardware (one outdoor-unit code).

## Steering

**Mode**:
What HeishaOpt does with its plan: *off* (nothing), *shadow* (plans and shows what it would send, writes nothing to the heat pump) or *on* (steers the heat pump).
_Avoid_: dry run, read-only mode, advice mode, live switch

**Direct mode**:
The heat pump's own setting in which it takes a water target instead of following its heating curve; HeishaOpt steers only in direct mode.
_Avoid_: manual mode, fixed mode

**Water target**:
The water temperature HeishaOpt asks the heat pump for, in whole degrees; the heat pump's controller turns the gap between outlet and water target into compressor frequency steps.
_Avoid_: planned flow temperature (for the value sent), Z1 request, setpoint (alone)

**Check clock**:
The heat pump's own rhythm of about one minute at which it compares outlet and water target and decides a frequency step.
_Avoid_: controller tick, sample time

**Fallback rules**:
HeishaOpt's HeishaMon rules that return the heat pump to a heating curve when HeishaOpt stops changing the water target for too long.
_Avoid_: dead-man rules (in UI text), backup rules, defrost rules

**Heating curve**:
A water temperature per outdoor temperature (weather compensation); the heat pump's own, which HeishaOpt sets from the House model for the fallback rules.
_Avoid_: weather curve, stooklijn (in English text)

**Pump duty**:
The circulation pump's speed setting (HeishaMon's max pump duty); HeishaOpt can set it per plan step.
_Avoid_: pump speed (for the setting), PWM

**Pump calibration**:
A measured run of the circulation pump over its duties that gives the flow and the pump's electricity per duty.
_Avoid_: pump test, pump scan

**Test mode**:
A temporary state in which the plan is ignored and a fixed water target or frequency is sent, to identify how the heat pump responds.
_Avoid_: identification mode, manual override

## Planning

**Plan**:
HeishaOpt's schedule for the coming hours: per plan step the heat, the water temperature and the expected room temperature at the lowest cost that keeps the comfort band.
_Avoid_: schedule (alone), forecast

**Plan step**:
One interval of the plan (15 minutes), with its price, weather, heat and water temperature.
_Avoid_: slot, period, step (alone, when a frequency step could be meant)

**Replan**:
Making a new plan from the latest prices, forecast and room temperature.
_Avoid_: re-optimise, refresh

**Comfort target**:
The room temperature the plan aims at by day.
_Avoid_: setpoint, thermostat setting, comfort minimum

**Night reduction**:
How far the comfort target may drop at night.
_Avoid_: setback, night offset

**Free band**:
The range around the comfort target in which the room may move at no cost; outside it the plan pays a penalty that grows to the hard limits.
_Avoid_: soft band (in UI text), dead band, tolerance

**Hard limits**:
The room temperatures the plan never plans past.
_Avoid_: hard band (in UI text), comfort limits

**Tank run**:
A stretch of plan steps in which the heat pump heats the hot-water tank instead of the house (the 3-way valve on the tank); planned by the optimiser (ADR-0012) and started by the heat pump when the Tank target goes up.
_Avoid_: DHW run, boiler run, hot water cycle

**Tank target**:
The tank temperature HeishaOpt gives the heat pump (HeishaMon SET11): the Tank floor (at least 40 °C, the lowest it takes) outside a planned Tank run, the Normal tank target during one, or with Tank preloading the run's planned end up to the Maximum tank target.
_Avoid_: DHW setpoint, boiler setpoint

**Tank floor**:
The lowest tank temperature the plan allows; a hard limit for the tank.
_Avoid_: tank minimum (alone), DHW low

**Normal tank target**:
The temperature a Tank run heats the tank to.
_Avoid_: DHW high, tank setpoint

**Maximum tank target**:
The highest temperature a planned Tank run may heat the tank to, for Tank preloading; equal to the Normal tank target, there is no preloading.
_Avoid_: tank maximum, DHW max

**Tank preloading**:
A planned Tank run that heats the tank above the Normal tank target, to carry hot water past expensive hours; not a rule of its own but what the plan does with the tank as a store up to the Maximum tank target (ADR-0012, decision 11).
_Avoid_: tank boost, DHW boost (boost suggests the booster heater)

**Minimum run time**:
The shortest Tank run the plan makes (default 30 min); only the room's Hard limits stop a run earlier.
_Avoid_: minimum on time (that is a Heating run's)

**Heating run**:
The time the heat pump heats the house, from its start to its stop. A Tank run in between only interrupts it. *Min on time* is its shortest length, *Min off time* the shortest time between two of them.
_Avoid_: compressor run (that includes the hot water)

**Tank model**:
The tank temperature's fall per hour (standing loss and use per hour of the day) and rise during a Tank run, learned from the unit's own history.
_Avoid_: boiler model, DHW model

**Comfort reference**:
The lower edge of the free band (night reduction included): the room temperature the Plain-thermostat baseline holds.
_Avoid_: comfort minimum, room sensor (that is the measurement)

**Power limit schedule**:
A Home Assistant schedule helper linked with a kW limit: while it is on, the heat pump's electricity stays under that limit, live and in the plan steps it overlaps.
_Avoid_: time-of-day limit, cooking limit, schedule (alone)

**Step limit**:
A plan step's power limit: the lowest of the power limit for the plan and every Power limit schedule on during the step.
_Avoid_: plan limit (for the per-step value)

**Other heat source**:
Heat in the house outside the heat pump's water loop that HeishaOpt observes but does not steer: a room heater, an airco used on its own, a stove.
_Avoid_: uncontrolled source, extra source, second heat source (that is the steered hybrid one)

**Learned heat output**:
An Other heat source's heat while on (kW), fitted by the Local fit when the source has no electricity sensor.
_Avoid_: stove gain, gain (alone)

## Models

**House model**:
The thermal model of the house: heat loss, thermal mass, sun and internal heat gains, fitted locally.
_Avoid_: thermal model (alone), building model, "Model …" (in setting names)

**Water loop model**:
The model of the heating water circuit: the emitter law (U and exponent n), the water mass and the flow, fitted locally before the House model, which takes its emitter law and water mass from it.
_Avoid_: hydraulics model, hydraulic model, emitter model (for the whole loop)

**Stored heat**:
The heat the house takes up (or gives back) in its room air and in its walls and floors: the House model's heat in minus heat out over a period; as an amount, compared with the house at the comfort target throughout. Shown in the panel's *Energy flows* card.
_Avoid_: buffer, battery (for the house)

**Emitter**:
What gives the water's heat to the house: radiators, a fancoil, underfloor heating.
_Avoid_: radiator (for every kind), heat exchanger

**Heat gain**:
Heat entering the house other than from the heating system: sun heat gain and internal heat gain; always written in full.
_Avoid_: gain (alone), solar gain, internal gain

**Local fit**:
The fit the integration runs on the user's own history, about once a day when new prices arrive: the House model, the Water loop model, the start-up profile and the local corrections (outdoor air offset, frequency limits, the alternative sensor's offset); the Unit map is never fitted or scaled locally.
_Avoid_: weekly fit, nightly fit, daily fit, local refrigerant fit

**Heating day**:
A past day on which the heat pump heated the house enough to fit the House model on it; the Local fit uses the last ones within its window.
_Avoid_: heating-season day, fit day

**Start-up profile**:
How the heat and electricity of a compressor start rise to steady running, per minute; the plan uses it for steps with a start.
_Avoid_: start ramp, start-up curve

**Model bias**:
The heat (kW) the House model misses right now, learned live from the room estimate and added to the plan.
_Avoid_: live correction, bias correction, unmodelled heat (alone)

**Room estimate**:
The room temperature HeishaOpt works with: the room sensor's reading filtered by the House model with the heat actually delivered.
_Avoid_: filtered room, room observer

**Room estimate weight**:
The share of the gap between room sensor and room estimate the room estimate takes per 15 minutes.
_Avoid_: gain, filter gain, correction weight

**Room sensor**:
The user's room temperature sensor that the comfort band is measured on.
_Avoid_: comfort reference (that is a temperature of the band), thermostat

**Frequency step ratio**:
The observed compressor frequency step divided by the step the step table expects, learned separately up and down.
_Avoid_: step gain, gain_up, gain_down

## Hardware

**Series**:
A hardware generation that shares compressor and refrigerant circuit, e.g. J, T-CAP J, L.
_Avoid_: hardware type, hw, type, generation

**Model**:
One outdoor-unit code, e.g. MDC05J3E5 (shown as WH-MDC05J3E5), belonging to exactly one Series.
_Avoid_: variant, size, heat pump model (in UI text), L9 (as a type)

**Unsupported Model**:
A Model without a Unit map: HeishaOpt cannot plan or steer it yet; it can still send a Frequency report.
_Avoid_: unknown Model, tier 0

**Supported Model**:
A Model for which a Unit map ships; HeishaOpt plans for it and runs in shadow mode until the Model is Steerable.
_Avoid_: support level, tier, Bronze / Silver / Gold

**Steerable Model**:
A Supported Model whose Unit map carries a Verified limit for both the minimum and the maximum frequency; only a Steerable Model may run with mode on.
_Avoid_: fully supported, verified Model, live Model

**Fittable Model**:
A Model with enough public data (its own KEYMARK points or Panasonic points, or a Series that shares them) to be fitted in a Fit round; a round fits every Fittable Model.
_Avoid_: fitted Model (for the set), modelled Model

**Unit**:
One installed heat pump of one Model: a public monitored system or a user's own.
_Avoid_: system, installation, machine, heat pump (for one specific installed one)

**Frequency limits**:
Per Model, the minimum and maximum compressor frequency at each outdoor temperature of the Unit's own outdoor sensor; on an R410A or R32 unit the maximum never decreases as it gets colder; on an R290 unit (the L) it may dip in the cold (owner, 15 Dec 2026). Each limit has one origin: verified, proposed or fitted; none is learned on site (the Unit's own history goes into the Frequency report).
_Avoid_: maxhz, Hz envelope, speed limits

**Verified limit**:
A frequency limit the owner has signed off, with the date, in the Model file; it always wins over a proposed or fitted one.
_Avoid_: known limit, confirmed limit, manual limit

**Proposal**:
A frequency limit proposed in a Series' Frequency log from owner reports, manuals and forum readings, not yet verified.
_Avoid_: suggested limit, estimate (alone)

**Fitted maximum**:
The maximum frequency per outdoor band that a Fit round infers from the Panasonic full-load heat; used where there is no Verified limit, except where the fit does not identify the maximum (then the Proposal).
_Avoid_: inferred maximum, implied Hz, estimated maximum

**Frequency log**:
Per Series, every frequency reading found (owner reports, manuals, forums, Frequency reports) with its source, and the Proposals made from them.
_Avoid_: Hz log, research notes

**Frequency report**:
A user's GitHub issue, prepared by the integration, with the lowest and highest hourly compressor frequency per 1 °C of the Unit's outdoor reading; once labelled accepted it is imported into the Frequency log.
_Avoid_: Hz report, limits report, hardware data (that is another form)

**Minimum stable frequency**:
The lowest compressor frequency a Unit holds steadily, without stopping or stepping, at a given outdoor temperature.
_Avoid_: min Hz (when the steady floor is meant), lowest steady frequency, min_freq

**Backup heater**:
The Unit's electric heater in the water circuit, switched in stages (e.g. 3, 6, 9 kW).
_Avoid_: booster, immersion heater (that heats the hot-water tank), electric heater (alone)

**Other load**:
Electricity on the Unit's meter that adds no heat to the measured water: an immersion heater, or a heater outside the heat meter.
_Avoid_: parasitic load, heater (when the source is unknown)

**Alternative-sensor boost**:
HeishaOpt switching HeishaMon's alternative outdoor sensor on so the Unit reads 4–7 K colder and allows a higher maximum frequency; allowed only while the Defrost guard is in place.
_Avoid_: alt mode, cold trick

**Defrost guard**:
The part of HeishaOpt's HeishaMon rules that evaluates the Model's deice condition on the real outdoor temperature behind the lowered reading and forces a defrost; HeishaOpt itself never steers defrosts.
_Avoid_: defrost rule (alone), defrost steering, fallback rules (those take over the heating), deice rule (that is the manual's condition)

**Deice condition**:
The service manual's rule of a Series for when the Unit starts a defrost (coil pipe below its line for a time, after a minimum heating time).
_Avoid_: defrost trigger, defrost threshold

## Second heat source

**Second heat source**:
The heat source of a hybrid installation next to the heat pump, one of four kinds: Hybrid boiler, Electric element, Pellet stove, Airco; named by its kind wherever the kind is known.
_Avoid_: boiler (for every kind), second source

**Hybrid boiler**:
The gas boiler of a hybrid installation.
_Avoid_: boiler (alone: it can mean the hot-water tank or any heat source)

**Electric element**:
An electric heating element in the heating water circuit, set up as the second heat source (COP 1); not the Unit's own Backup heater.
_Avoid_: booster, backup heater (for this one), electric heater (alone)

**Pellet stove**:
A pellet stove that heats the room directly, set up as the second heat source.
_Avoid_: stove (alone), boiler

**Airco**:
An air-to-air heat pump that heats the room directly: set up as the second heat source, or observed as an Other heat source.
_Avoid_: air conditioner (in UI text), second heat pump

## Model build

**Model build**:
The offline pipeline, on public data only, that fits the Cycle model in Fit rounds and builds the Unit maps; maps that ship are built on GitHub Actions only.
_Avoid_: training, model pipeline

**Fit round**:
One fit of every Fittable Model with the Recipes of its time, kept in its own folder with its parameter sets and Fitted maxima; it may hold variants, of which one is kept.
_Avoid_: run, job (that is one Series' part of a round), iteration

**Variant**:
One way a Fit round was fitted, named `<ROUND>/<VARIANT>` (R1/A: the shared Recipe; R1/B: the per-Series Recipes): its own parameter sets, each naming its Recipe, and its own Fitted maxima. A full variant covers every Series and may be kept; a partial one (a study of one Series' options inside the round) never is.
_Avoid_: option set, flavour, alternative round

**Current round**:
The Fit round the owner has accepted; its parameter sets are the ones maps are built from.
_Avoid_: latest round, live set, current set

**Study**:
A partial or experimental fit kept for the record; never current and never the source of a map.
_Avoid_: round (for a partial fit), experiment (alone)

**Recipe**:
How a Series is fitted (sources, free parameters, bounds): one shared recipe, and per-Series overrides only where a hardware feature backs them.
_Avoid_: flags, fit settings, config (alone)

**Tilt**:
The drift of a model's COP error over the table: the error fitted as a plane over the outdoor and the flow temperature, per source (KEYMARK, Panasonic), given as its two slopes in % per K and its value at four corners (−15/55, −7/35, 7/55, 12/35 °C); shown next to the MAPE scores.
_Avoid_: bias (that is the mean error), skew, trend error (alone)

**Model file**:
The hardware file of one Model: its hardware values, operating range and Verified limits only; no table points, fitted values or HeishaMon identity.
_Avoid_: unit file, hardware config (for one Model)

**Series file**:
The hardware file of one Series: the values its Models share (compressor, refrigerant, deice condition).
_Avoid_: hardware type file

**Table point**:
One published operating point of a Model (heat and electricity at given air, water and frequency or capacity), from Panasonic's tables (one points file per Model), a KEYMARK test (the raw KEYMARK CSV per subtype) or a Tested point.
_Avoid_: datasheet point, rating (alone)

**Tested point**:
An EN 14511 declaration of a Model no KEYMARK certificate lists, backed by a test report (EHPA quality label, BAFA list), from `hw/data/tested/`; fitted on its electricity like a KEYMARK rated point (ADR-0010 amendment). A catalogue value equal to the factory capacity table is not one.
_Avoid_: catalogue point, certified point

**Cycle model**:
The physical model of the heat pump the model build fits per Series and solves on a grid into the Unit maps: compressor, condenser, outdoor coil and the frost term (`tools/modelbuild/cycle_model/`). Formerly called the **Simple model** (until 16 Dec 2026). The earlier, never released model fitted on live data (retired per ADR-0008) is *the first cycle model (v9)*; older ADRs call it the cycle model.
_Avoid_: Simple model (the old name), v9, SVA (in docs), series model, refrigerant model

**Frost term**:
The Cycle model's average cost of frost and defrosts on the outdoor coil, as a function of the outdoor air and humidity.
_Avoid_: defrost factor, ice factor

**Unit map**:
A grid of heat and Map electricity per compressor frequency, outdoor air, return water, outdoor humidity and pump flow for one Model, built by the model build and downloaded by the integration, which interpolates in it and adds the Auxiliary loads. Its header carries the Frequency limits, each with its origin.
_Avoid_: capacity table, unit model, fitted model (for the map)

**Production map**:
A Unit map built on GitHub Actions from the Current round and published on the maps branch; the only kind the integration downloads.
_Avoid_: release map, shipped map (in docs)

**Development map**:
A Unit map built locally into a cache to compare Fit rounds; never committed or shipped.
_Avoid_: test map, local map (alone), draft map

**Map electricity**:
The electricity of the refrigerant cycle alone: compressor with its inverter, outdoor fan and defrosts on average. It never includes an Auxiliary load.
_Avoid_: unit electricity, cycle power (alone), electricity without the pump

**Auxiliary load**:
An electrical load of the heat pump outside the refrigerant cycle: the Electronics, the circulation pump and each Unit heater. Declared per Model with the Unit map, not inside it, and added by the integration where it runs.
_Avoid_: aux power, extras, standby (for all of them)

**Electronics**:
The controls of the heat pump while it is on, a fixed level per Model (the KEYMARK standby power; for a Model no certificate lists, a low-confidence stand-in from its generation's certificates, ADR-0010 amendment).
_Avoid_: control power, PCB power, standby (while running)

**Unit heater**:
An electric heater of the heat pump that protects it rather than heating the house (crankcase, base-pan, expansion vessel): its power and the outdoor temperature at which it switches on. Not the Backup heater.
_Avoid_: anti-freeze heater (alone), aux heater

**Internal pump share**:
The part of the circulation pump's electricity that a Table point includes under EN 14511: the work against the heat pump's own water-side pressure drop. The model build takes it off a Table point before fitting, so the pump is counted once.
_Avoid_: pump correction, pump fraction

**Parameter set**:
The Cycle model's fitted parameters for one Series in one Fit round or Study; the integration ships only the Unit maps built from it.
_Avoid_: fitted model, series model, series parameters, params

**Meter scale error**:
A meter's proportional deviation from the true value.
_Avoid_: gain, meter gain

## Measured water side

**Corrected value**:
A flow temperature, return temperature, flow rate or heat reading after the integration's sensor corrections in force at that moment.
_Avoid_: true value, calibrated reading, net value

**Heat power**:
The corrected flow rate times the corrected temperature difference, in kW, for all water the Unit heats, the hot-water tank included; negative when heat is taken out (cooling, defrost).
_Avoid_: net heat, heat output (for the signed quantity)

**House heat power**:
The heat power while the valve is on the house, zero while it is on the hot-water tank.
_Avoid_: net heat, space heat, heating power, heat output for space heating

**Hot water heat power**:
The heat power while the valve is on the hot-water tank, zero otherwise.
_Avoid_: DHW heat, boiler heat, tank power

**Heat delivered**:
The energy of the positive part of the heat power: Heat delivered to house plus Heat delivered to hot water.
_Avoid_: heat produced, net heat energy

**Heat delivered to house**:
The energy of the positive part of the house heat power.
_Avoid_: space heating energy, net heat energy

**Heat delivered to hot water**:
The energy of the positive part of the hot water heat power.
_Avoid_: DHW energy, boiler energy

**Heat removed**:
The energy of the negative part of the heat power, split into cooling heat and defrost heat.
_Avoid_: negative heat, cooling energy (for the total)

**Defrost heat**:
The heat removed from the water while the Unit defrosts its outdoor coil.
_Avoid_: defrost loss, negative heat

## Prices

**Tariff**:
How the user pays for electricity, which gives each plan step its price: dynamic (a price sensor's day-ahead list), fixed, or two-rate (an off-peak price in set windows).
_Avoid_: contract, price plan, rate (alone), ToU (in UI text)

**All-in price**:
The price per kWh the plan and the savings use: the tariff's price with supplier markup, energy tax and VAT.
_Avoid_: effective price (in UI text), net price

## Savings

**Plan saving**:
The plan's expected saving against its own comparison: the same forecast steered by a thermostat that holds the comfort target step by step.
_Avoid_: saving vs thermostat, plain thermostat (for this comparison)

**Plain-thermostat baseline**:
What a heat pump without HeishaOpt would have done on an actual past day: a heating curve holding the comfort reference, simulated with the House model on the day's measured weather and prices.
_Avoid_: thermostat baseline (for the plan's own comparison), reference run

**Model factor**:
Per day, the measured electricity outside hot water divided by the electricity the model computes for the heat actually delivered; it scales the Plain-thermostat baseline so a model error does not count as saving.
_Avoid_: correction factor, calibration factor, gain

**Measured saving**:
Per past day, the Plain-thermostat baseline's cost (scaled by the Model factor) minus the measured cost of the heat pump's electricity outside hot water. With a learned Tank model hot water counts on both sides: the measured Tank runs, and in the baseline the heat pump's own reheat (ADR-0012).
_Avoid_: actual saving, real saving, plan saving (that is the plan's expected one)

**kWh saved**:
The Measured saving in electricity instead of money.
_Avoid_: energy saving (alone), saved energy
