# HeishaOpt

A Home Assistant integration that plans and steers a Panasonic Aquarea heat pump on a physical model of its refrigerant cycle, fitted on public monitored units and calibrated locally.

## Models

**Cycle model**:
The physical computation of the heat pump's refrigerant cycle: from compressor frequency, water and air conditions to heat and electricity.
_Avoid_: refrigerant model, power model, series model

**Fitted model**:
The one parameter set for the Cycle model, fitted jointly by the model build on all public MID-metered units and shipped with the integration; never fitted locally, only scaled per unit by the unit factors.
_Avoid_: series model, series parameters

**Local fit**:
The fit the integration runs on the user's own data: only the House model and the Water loop model; the Cycle model is never fitted locally, only scaled by the unit factors.
_Avoid_: weekly fit (for the Cycle model), local refrigerant fit

**Ice state**:
How iced the outdoor coil is, 0 (clean, right after a defrost) to about 1 (the defrost is due); it lowers the coil's conductance in the Cycle model. Driven by frost growth or a clock (ADR-0005, decided by test).
_Avoid_: frost level, ice level

**Frost factor** (planned, ADR-0005):
Per unit, the factor on the ice state's growth (siting, airflow, coil fouling); it sets how often the unit defrosts and will replace the Unit defrost factor.
_Avoid_: defrost level

**Defrost trigger**:
The service manual's deice condition of a Series (coil pipe below its line for a time, after a minimum heating time), evaluated on the modelled coil temperature to predict when a defrost starts.
_Avoid_: defrost threshold

**Frost-cycle average**:
The Cycle model's heat and electricity averaged over one simulated cycle of icing, defrost and recovery at fixed conditions; what a table point (Panasonic, Keymark) is compared with.
_Avoid_: integrated value (for the model side)

**House model**:
The thermal model of the house: heat loss, thermal mass, sun and internal heat gains, fitted locally.
_Avoid_: thermal model (alone), building model

**Water loop model**:
The model of the heating water circuit: emitters (U and exponent n), water mass and flow, fitted locally in one fit (`fit_water_loop`) before the House model, which takes its emitter law and water mass from it.
_Avoid_: hydraulics model, hydraulic part, hydraulic model, emitter model (for the whole loop)

**Heat gain**:
Heat entering the house other than from the heating system: sun heat gain and internal heat gain; always written in full, in names too (`sun_heat_gain`, `internal_heat_gain`).
_Avoid_: gain (alone), solar gain, internal gain

**Frequency step ratio**:
The observed compressor frequency step divided by the step the step table expects, learned separately up and down.
_Avoid_: step gain, gain_up, gain_down

**Correction weight**:
The share of the gap between reading and estimate the room observer takes per 15 minutes.
_Avoid_: gain, filter gain

**Meter scale error**:
A meter's proportional deviation from the true value.
_Avoid_: gain, meter gain

## Hardware

**Series**:
A hardware generation that shares compressor and refrigerant circuit, e.g. J, T-CAP J, L, M.
_Avoid_: hardware type, hw, type, generation

**Model**:
One outdoor-unit code, e.g. WH-WDG09LE5, belonging to exactly one Series.
_Avoid_: variant, size, L9 (as a type)

**Support level**:
How well HeishaOpt knows a Model, derived by the model build (docs/support-levels.md): Bronze (table data), Silver (OEM live data beats the tables in the selection gate), Gold (Silver, verified by at least one accepted user report); a Model without a table is Unrated. A *verified by N users* badge shows at every level.
_Avoid_: tier, rating, level 1/2/3, confidence (that is a Frequency limits value's)

**Unit**:
One installed heat pump of one Model: a public monitored system or a user's own.
_Avoid_: system, installation, machine, heat pump (for one specific installed one)

**Frequency limits**:
Per Model, the minimum and maximum compressor frequency at each point of the Series' outdoor-temperature grid (the unit's own outdoor sensor); the maximum never decreases as it gets colder. A value in a Model file has a confidence (high, medium, low); what is learned from the unit's own history overrules it after fewer running hours the lower the confidence.
_Avoid_: maxhz, Hz envelope, speed limits

**Minimum stable frequency**:
The lowest compressor frequency a Unit holds steadily, without stopping or stepping, at a given outdoor temperature.
_Avoid_: min Hz (when the steady floor is meant)

**Backup heater**:
The unit's electric heater in the water circuit, switched in stages (e.g. 3, 6, 9 kW); in metered data a simultaneous step in electricity and heat of about one stage, heat ÷ electricity ≈ 1.
_Avoid_: booster, immersion heater (that heats the hot-water tank), electric heater (alone)

**Second heat source**:
The heat source of a hybrid installation next to the heat pump, one of four kinds: Hybrid boiler, Electric element, Pellet stove, Airco. Wherever the kind is known (the *Hybrid: the second heat source* setting) it is named by its kind; the generic term only where it holds for every kind. Entity IDs and plan fields keep their older *boiler* / *gas* names.
_Avoid_: boiler (for every kind), second source (when the kind is known)

**Hybrid boiler**:
The gas boiler of a hybrid installation, a second heat source next to the heat pump.
_Avoid_: boiler (alone: in English it can mean the hot-water tank or any heat source), second source (for this one)

**Electric element**:
An electric heating element in the heating water circuit, set up as the hybrid's second heat source (COP 1). Not the unit's own Backup heater.
_Avoid_: booster, backup heater (for this one), electric heater (alone)

**Pellet stove**:
A pellet stove that heats the room directly, set up as the hybrid's second heat source (fuel in kg).
_Avoid_: stove (alone), boiler

**Airco**:
An air-to-air heat pump that heats the room directly, set up as the hybrid's second heat source (its own COP at +7 and −7 °C).
_Avoid_: air conditioner (in UI text), second heat pump

**Other load**:
Electricity on the unit's meter that adds no heat to the measured water: an immersion heater, or a heater outside the heat meter.
_Avoid_: parasitic load, heater (when the source is unknown)

**Alternative-sensor boost**:
HeishaOpt switching HeishaMon's alternative outdoor sensor on so the unit reads 4–7 K colder and allows a higher maximum compressor frequency; allowed only while the Defrost guard is in place.
_Avoid_: alt mode, cold trick

**Defrost guard**:
The part of HeishaOpt's HeishaMon rules that evaluates the Model's deice condition (service manual, hardware files) on the real outdoor temperature behind the lowered reading and forces a defrost (`@SetForceDefrost`); generated by HeishaOpt per Model, offset and slope, marked by the version block `heishaopt_r<n>_<hash>`, and checked read-only on HeishaMon. HeishaOpt itself never steers defrosts.
_Avoid_: defrost rule (alone), defrost steering, deice rule (that is the manual's condition)

## Planning

**Power limit schedule**:
A Home Assistant schedule helper linked with a kW limit: while it is on, the heat pump's electricity stays under that limit, live and in the plan steps it overlaps.
_Avoid_: time-of-day limit, cooking limit, schedule (alone)

**Step limit**:
A plan step's power limit: the lowest of *Power limit for the plan* and every Power limit schedule on at any moment of the step (plan field `p_limit`).
_Avoid_: plan limit (for the per-step value)

**Other heat source**:
Heat in the house outside the heat pump's water loop that HeishaOpt observes but does not steer: an electric heater, an airco, a stove (wood, pellets, gas). Its heat is measured (its electricity × COP) or learned by the House model fit (its kW while on).
_Avoid_: uncontrolled source, extra source, second heat source (that is the steered hybrid one)

**Learned heat output**:
An Other heat source's heat while on (kW), fitted as a gain term of the House model when it has no electricity sensor.
_Avoid_: stove gain, gain (alone)

## Calibration

**Unit heat factor**:
Per unit, the ratio of the heat its meter measures (Heat power, house and hot-water tank alike) to the heat the shared physics model calculates at the measured compressor speed, taken as the median over steady periods.
_Avoid_: kf, level, level factor, gain, unit gain, heat gain, power level, flow calibration factor

**Unit defrost factor**:
Per unit, the ratio of the defrosts it actually does to the defrosts the series defrost rate predicts for the same running hours and weather; it scales the number of defrosts, not their energy.
_Avoid_: defrost level, defrost gain

**Unit outdoor offset**:
Per unit and hour of the day, the median of the unit's own outdoor sensor minus the forecast or station temperature, used to look up Frequency limits from a forecast.
_Avoid_: outdoor correction, sensor bias

**Daily value**:
One day's median of a unit factor's ratio over that day's steady 5-minute periods, tagged with the fitted-model version it was computed with.
_Avoid_: daily level, daily ratio

## Measured water side

**Corrected value**:
A flow temperature, return temperature, flow rate or heat reading after the integration's sensor corrections (water-temperature offset, flow zero, flow factor) in force at that moment.
_Avoid_: true value, calibrated reading, net value

**Heat power**:
The corrected flow rate times the corrected temperature difference, in kW, for all water the unit heats, the hot-water tank included; positive when heat goes into the water, negative when it is taken out (cooling, defrost). It is House heat power plus Hot water heat power. The Cycle model and the Unit heat factor use it.
_Avoid_: net heat, heat output (for the signed quantity)

**House heat power**:
The heat power while the valve is on the house, zero while it is on the hot-water tank. The Water loop model's emitter fit, the House model's fallback heat and the heating-day selection use it.
_Avoid_: net heat, space heat, heating power

**Hot water heat power**:
The heat power while the valve is on the hot-water tank, zero otherwise.
_Avoid_: DHW heat, boiler heat, tank power

**Heat delivered**:
The energy of the positive part of the heat power: heating and hot water. It is Heat delivered to house plus Heat delivered to hot water.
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
The heat removed from the water while the unit defrosts its outdoor coil.
_Avoid_: defrost loss, negative heat

## Prices

**Tariff**:
How the user pays for electricity, which gives each plan step its price: *dynamic* (a price sensor's day-ahead list, optionally extended by a price forecast), *fixed* (one price per kWh) or *two-rate* (a normal/peak and an off-peak price by the local clock: one or two off-peak windows a day, optionally weekends and public holidays all day). Fixed and two-rate need no price sensor. Every kind's price becomes the all-in price the same way (markup, energy tax and VAT added unless the price already includes them). Settings `tariff`, `tariff_*` (setup).
_Avoid_: contract, price plan, rate (alone), ToU (in UI text)

**All-in price**:
The price per kWh the plan and the savings use: the tariff's or the price sensor's price plus supplier markup and energy tax, times (1 + VAT); the price itself when *Price already includes tax and VAT* is on.
_Avoid_: effective price (in UI text), net price

## Savings

**Plain-thermostat baseline**:
What a heat pump without HeishaOpt would have done on an actual past day: a weather-compensated heating curve that holds the comfort reference (the soft minimum of the comfort band, night reduction included) in steady state, with the house's typical wind and internal heat gains but without sun, a room influence of 2 K of water per K the room is below the reference, off at the comfort band's soft maximum, within the heat pump's own limits; simulated with the House model on the day's measured weather and all-in prices, from the measured room temperature at midnight; hot water left out.
_Avoid_: thermostat baseline (for the plan's own comparison, which holds the target step by step on the forecast), reference run

**Model factor**:
Per day, the heat pump's measured electricity outside hot water divided by the electricity the model computes for the heat it actually delivered; it scales the Plain-thermostat baseline so a model error does not count as saving.
_Avoid_: correction factor, calibration factor, gain

**Measured saving**:
Per past day, the Plain-thermostat baseline's cost (scaled by the Model factor) minus the measured cost of the heat pump's electricity outside hot water, plus the value of the heat the house holds above the baseline's room at the end of the day; days with too little data, the hybrid's second heat source running, a missing price or a Model factor outside 0.6–1.6 are not compared.
_Avoid_: actual saving, real saving, plan saving (that is the plans' expected saving against their own comparison)

**kWh saved**:
The Measured saving in electricity: the Plain-thermostat baseline's electricity (scaled by the Model factor) minus the measured electricity outside hot water, plus the heat the house holds above the baseline's room at the baseline's electricity per kWh of heat. With a fixed tariff the Measured saving is exactly this times the all-in price.
_Avoid_: energy saving (alone), saved energy

