# Changelog

All notable changes to HeishaOpt. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses calendar versioning like Home Assistant (`YYYY.M.P`) from December 2026; earlier versions (up to 0.28.0-beta.2) used [semantic versioning](https://semver.org/).

Development happens on the `dev` branch; changes are listed under *Unreleased* as they are made. A release moves that block into a version, is merged to `main` and published as a GitHub release with this block as its notes. Pre-releases for testing (`vYYYY.M.PbN`) are only shown by HACS when beta versions are enabled.

## [Unreleased]

### Changed

- **Hot water:** the *Minimum run time* now counts from when the tank really starts heating, no longer from the planned start (#186). Waiting for the heat pump to start took up to 12 minutes off it, so a run could end with a tank that was hardly warmer.
- **Why this plan, *House as heat store*:** it now says in words how much heat the house needs to reach the comfort target, or how much more it holds: "42 kWh of heat needed to reach the comfort target" instead of "−42 kWh".
- **Plan:** in a house whose air and walls affect each other strongly, the plan could keep heating a room that was already too warm, or miss another cheaper plan (#203). HeishaOpt now also works out the plan with the other first step (stop instead of go on, or the other way round) and takes the cheapest. Other houses keep the same plans and calculation time.
- **Frequency data:** a new report of a 7 kW J monobloc (WH-MDC07J3E5, #201) is in the frequency log, the first one with cooling hours. Its heating hours fit the limits, so they stay the same.
- **Frequency data:** a new report of a 5 kW K Series (WH-UDZ05KE5, #33) is in the frequency log, with some cooling hours. Its heating hours fit the limits, so they stay the same.
- **Frequency data:** a new report of a 5 kW J monobloc (WH-MDC05J3E5, #203) is in the frequency log. It fits the limits, so they stay the same.
- **Frequency data:** a new report of a 7 kW J monobloc (WH-MDC07J3E5, #207) is in the frequency log. It fits the limits, so they stay the same.

## [2027.1.0b3] - 2027-01-02

This beta steers two more heat pumps, and its heat pump model counts on more heat lost to defrosts.

**Can now be steered: the 7 kW H Series monobloc (WH-MDC07H3E5) and the 5 kW J Series split (WH-UD05JE5).** Nobody has steered them with HeishaOpt yet. Do you have one? Please run mode `shadow` first and check that the calculated heat and electricity match your own measurements. After switching on, watch the first days, and tell us on GitHub how it goes.

**For every heat pump**, the plan can change a little, most of all in damp weather below about 2 °C.

**Did your heat pump cool last summer?** Please share its data with *Share heat pump data*: cooling is now reported separately, and we need it for the cooling mode planned for spring (#33).

### Added

- **HeishaOpt can now steer the 7 kW H Series monobloc** (WH-MDC07H3E5), thanks to an owner's report of more than 3000 hours (#167). Its limits below -6 °C are an estimate. Nobody has steered one with HeishaOpt yet, so please watch the first days.
- **HeishaOpt can now steer the 5 kW J Series split** (WH-UD05JE5), thanks to the frequency reports of four owners (#58, #62, #110, #197). Nobody has steered one with HeishaOpt yet, so please watch the first days. In the cold its real minimum may be higher than HeishaOpt expects; it then holds the heat pump at the frequency it does reach.
- **Planned electricity for other planners:** the new sensor `sensor.wpo_plan_power` shows the electric power HeishaOpt plans to use now, and per quarter hour for the rest of the plan (#190). A battery planner can use it to take the heat pump into account.

### Changed

- **Heat pump model:** fitted again with the frequency limits of the two heat pumps that HeishaOpt can now steer (WH-UD05JE5 and WH-MDC07H3E5). It is as accurate as before; for every heat pump the calculated heat and electricity at a given frequency are about 1 % lower.
- **Heat pump model:** it counts on more heat lost to defrosts (#193). The laboratory tests at -10 °C were fitted with too humid air, which made defrosts look cheaper than they are; the humidity of every test now follows one rule from the test standards (wet bulb 1 K below the air). In damp air below about 2 °C the plan expects less heat and a lower COP, most of all at 90 % humidity and more; at 4 °C and warmer hardly anything changes. The fit also holds a new rule: warmer air outside never gives a lower COP.
- **Frequency data:** a second owner's report of a 9 kW T-CAP H Super Quiet (WH-UQ09HE8, #189) is in the frequency log. Its estimated limits (shadow mode) now follow both reports: the minimum is 19.5 Hz above -11 °C instead of from -2 °C up, and the maximum is 50.5 Hz up to +4 °C and 40.5 Hz above instead of 51 and 34.5 Hz.
- **Frequency data:** a second owner's report of a 9 kW 3-phase M Series (WH-WXG09ME8, #191) is in the frequency log. It also goes down to 16.5 Hz, so the minimum stays the same. The estimated maximum of this Model and of the 1-phase WH-WXG09ME5 (shadow mode) now follows the heat pump model more closely: 56.5 Hz at -11 °C and colder, 44.5 Hz up to -4 °C, 34.5 Hz up to +4 °C and 29.5 Hz above (was 58.5, 47, 39 and 30 Hz).
- **Frequency data:** another owner's report of a 9 kW L Series (WH-WDG09LE5, #194) is in the frequency log. It also goes down to 19.5 Hz, so the limits stay the same.
- **Frequency data:** a second owner's report of a 12 kW 3-phase M Series (WH-WXG12ME8, #195) is in the frequency log. It also goes down to 16.5 Hz, so the limits stay the same.
- **Frequency data:** a fourth owner's report of a 5 kW J Series split (WH-UD05JE5, #197) is in the frequency log, the first below 0 °C. It runs at 74.5 Hz for hours between -2 and +2 °C and reaches 86.5 Hz at -4 °C, so the maximum is now 74.5 Hz up to +4 °C and 86.5 Hz at -4 °C and colder (was 74 and 80 Hz). The minimum is now 15.5 Hz above -4 °C and 24.5 Hz at -4 °C and colder (was 13.5 Hz above +4 °C and 24.5 Hz below).
- **Frequency data:** the first owner's report of a 16 kW T-CAP H (WH-UX16HE8, #198) is in the frequency log. It goes down to 19.5 Hz in the cold too, so the minimum (shadow mode) is now 19.5 Hz at every temperature (was 35 Hz up to +4 °C). The estimated maximum now follows the heat pump model: 78.5 Hz at -4 °C and colder, 61.5 Hz up to +4 °C and 46.5 Hz above (was 70.5, 58.5 and 39.5 Hz).
- **Frequency data:** a second report of the same 7 kW K Series (WH-UDZ07KE5, #196) is in the frequency log. It repeats the first one, so the limits stay the same.
- **Frequency data:** another owner's report of a 9 kW L Series (WH-WDG09LE5, #200) is in the frequency log. It fits the limits, so they stay the same.
- **Frequency limit charts:** they now also show which frequencies each Model needs for its KEYMARK points and for Panasonic's own points, as calculated by the heat pump model.
- **Diagnostics for an issue:** with a buffer tank switched on in the heat pump, the file now also holds the buffer tank's temperature, its delta, when it was switched on or off, the heat pump's own water target and the zone 1 water temperature (#186). It also says which of these sensors are switched off in the HeishaMon integration.

### Fixed

- **The frequency report now keeps cooling apart from heating** (#62). In cooling, the compressor can run slower than in heating, so those hours could make the minimum frequency look too low. Cooling now has its own part in the report and its own frequency charts.
- **A water target the heat pump never got is now sent again**, for example when the MQTT server restarts just then. The HeishaMon integration keeps showing such a target, so HeishaOpt thought it had arrived, steered on with it for up to two hours, and could be paused by its own fallback rules. HeishaOpt now looks at whether the heat pump confirmed the target. It sends a lost one again after 5 minutes, and then less and less often, at least every half hour. When the fallback rules do take over after a long time without a change, that no longer counts as a change by someone else.
- **Your own price sensor:** prices above 5 per kWh are now read correctly, such as in Hungarian forint or in Czech koruna with taxes (#192). HeishaOpt took them for prices per MWh and made them 1000 times too low. It now looks at the sensor's unit, and converts prices in cents too.
- **The advice about the water sensors' offsets now has the right direction** (#89). When the sensors read too low, it said to lower the offsets by a negative number, for example "lower by -1.0 K". It now says to raise them by 1.0 K. The correction HeishaOpt itself uses was right.

## [2027.1.0b2] - 2027-01-02

This beta makes the frequency control calmer and quicker. The compressor no longer swings around the wanted frequency, makes fewer small corrections, and rises faster when the house needs much more heat. Was your heat pump swinging or too slow? Please tell us on GitHub how it goes now.

New to the 2027 betas? Please read the notes of 2027.1.0b1 first: the comfort settings changed there.

**With a buffer tank** switched on in the heat pump (TOP99), this beta should fix the late starts (#186). That is only tested in simulations so far. Please watch the first starts, and use mode `shadow` if the heat pump still starts late.

### Changed

- **Fewer corrections at higher frequencies.** HeishaOpt now corrects the compressor when it is more than 10 % off the wanted frequency, instead of 2.5 Hz, and then continues until it is within 2.5 Hz. In simulations this halves the writes above 35 Hz. Minimum load, full power and the power limit keep the 2.5 Hz.

### Fixed

- **The compressor no longer swings around the wanted frequency** (#188). HeishaOpt learned the size of the heat pump's frequency steps too small, so at high frequencies each correction was too big: 70 to 84 Hz and back, every two minutes, with more than 60 writes an hour. It now learns the real size. When even the smallest step is too big, it stays a few Hz off.
- **The frequency rises faster when much more heat is needed** (#187). While the water warmed up quickly, HeishaOpt kept its target too close to the water temperature, so the heat pump hardly sped up. More than 10 Hz below the wanted frequency the target now rises along with the water.
- The water target no longer flips back and forth within seconds when no target fits (#188).
- **With a buffer tank, the heat pump no longer stays off while the plan heats** (#186). It waits until the tank has cooled a few degrees, which took up to three hours. When it hasn't started after 6 minutes, HeishaOpt now raises the water target in steps until it does. Only with a buffer tank switched on in the heat pump (TOP99).

## [2027.1.0b1] - 2027-01-01

The first beta of 2027, and a big one. You now set comfort with a target and one style, the backup heater is planned by cost, and a new setup can get its prices without a price sensor. Please make a Home Assistant backup before you update, and watch the first days.

**After you update**

- **Check your comfort target.** HeishaOpt now heats to the target itself and picks the style closest to your old free band. Was your room usually a little below the target? Then lower the target by the same amount.
- **Check your automations** if they use the removed comfort or night reduction entities.
- **In the Netherlands:** change *Energy tax* to the rate of 2027, 0.088 per kWh without VAT.
- **The expected saving is usually lower.** The comparison is now fairer; your plan didn't get worse.

**Known problem:** with a buffer tank switched on in the heat pump (TOP99), the heat pump may not start when the plan heats, or stop at minimum load (#186). This was already so in earlier betas. Use mode `shadow` with such a setup until it is fixed.

### Added

- **HeishaOpt can now steer the 9 kW 3-phase K split** (WH-UDZ09KE8, #168), thanks to an owner's nine months of data. In steady heating between 0 and 9 °C the calculated heat matches the owner's measurements, and the electricity is about 7 % lower. Nobody has tried the steering on this Model yet, so start in `shadow` and check the plan first.

### Changed

- **The backup heater is now part of the plan.** With *Steer the backup heater* on, the plan treats it as a second heat source with its own cost: 1 kWh of heat per kWh of electricity. It uses the heater when the heat pump can't keep the house at its target, in the cheapest hours and before the room gets too cold, or when the price is below zero. Until now it was freed only once the room was 0.4 °C too cold, whatever the price. The graphs and *Energy flows* show when it is planned.
- **Simpler comfort settings: a *Comfort target* and a *Comfort style*.** They replace the free band, the hard limits, the night reduction and its times. *Comfort* stays as close to the target as it can, *Balanced* (the default) shifts a little heating to cheaper hours, *Flexible* uses your house more as storage. The plan aims to stay within ± 0.2, 0.3 or 0.5 °C of the target for 90 % of the time, and corrects itself a little with every plan, so a style means about the same in every house and in all weather. The setup now asks both, with the target filled in from your room sensor.
    - After the update your target stays the same and HeishaOpt picks the style closest to your old free band. A notice under Repairs tells you which settings are gone. Hard limits you changed yourself become the *lowest room temperature* (under Advanced, 1 °C below the target by default).
    - **HeishaOpt now heats to the target itself.** If your room was usually a little below it, lower the target by the same amount.
    - *Settings → Comfort* shows the band the plan aims for and the band your room really stayed within.
    - The room graph and the room and *Stored heat* bars in *Energy flows* show that band shaded in green. The stored heat now counts from the target: 0 kWh is the house at the target, instead of at the lowest room temperature.
    - With *Own value* you choose the range yourself, under Advanced. The lowest room temperature is always at least 0.5 °C further from the target than the range.
    - The night reduction is gone: in calculations with 10 real houses it saved 0.2 to 0.5 % on average, because the heat pump has to run harder in the morning.
    - **Automations** that use the removed entities (such as `number.wpo_soft_band`, `number.wpo_night_reduction` and `time.wpo_day_start`) need a change; use `number.wpo_target_temp` and `select.wpo_comfort_style`.
- **New, optional: *Comfort hours*** (Settings → Advanced). The target then counts only in part of the day, for example 17:00 to 23:00. Outside those hours the room may cool down to the lowest room temperature, and the plan chooses the best moment to warm it up again. In calculations for six real houses this saved about 4 % compared with *Balanced* all day; houses that cool down quickly gain the most, others nothing. It is off by default.
- **The heat pump runs more calmly.** Changing the heat now costs a little in the plan, so it no longer jumps up and down for tiny savings.
- **Dynamic prices without a price sensor.** In the Netherlands, Germany, Luxembourg, Austria, Belgium, France, Spain, Portugal, Denmark and Sweden a new setup gets the market prices from [EpexPredictor](https://github.com/b3nn0/EpexPredictor). You only fill in the supplier markup, energy tax and VAT, and whether you pay per hour or per quarter hour.
    - The plan always looks 48 hours ahead: the published prices first, then EpexPredictor's forecast.
    - If EpexPredictor can't be reached or gives old prices, HeishaOpt warns you after a day and goes on with the last prices and forecast. They reach about a week ahead; after that it estimates the prices from them, so there is always a plan.
    - **Your existing setup keeps its price sensor.** To switch, open *Reconfigure* and untick *Use my own price sensor instead*.
    - With your own price sensor in a new setup, the price forecast is now on by default in these countries.
- *Stored warmth* on *What it learned* now counts the whole house, walls and floors included, and its explanation shows both parts. It used to count only the room air and furnishings, so it didn't match the *Stored heat* bar.
- The *Reconfigure* link under the panel's setup values works again; it showed as plain text.
- **The default energy tax is now the Dutch rate of 2027:** 0.088 per kWh, without VAT (it was 0.0916). This only counts for new setups. **Do you live in the Netherlands and use HeishaOpt already? Then change *Energy tax* yourself.**
- **The planned heat of your second heat source is now in the graph *Heat, electricity and price*** (#177), in dark orange. Until now it was only on the *Heat pump* tab, so with the boiler planned it looked as if nothing would heat the house.
- **A short outage of the weather service no longer leaves the plan without a forecast** (#179). HeishaOpt now fetches four days from Open-Meteo instead of three, so its last forecast still covers the next 48 hours for about a day.
- **Frequency data:** another owner's report of a 9 kW K (WH-UDZ09KE5, #174) is in the frequency log. It fits the limits in use, so they stay the same.
- **Frequency data:** a second report of a 9 kW 3-phase M Series (WH-WXG09ME8, #182) is in the frequency log. It adds 21 hours to the first and again goes down to 16.5 Hz, so the limits stay the same.
- **Frequency data:** a new report of a 7 kW K split (WH-UDZ07KE5, #181) is in the frequency log. One hour averaged 71.6 Hz at +6 °C, but it mostly stays at the 54.5 Hz in use there, so the limits stay the same.
- **Frequency data:** nine months of hourly history of a 9 kW 3-phase K split (WH-UDZ09KE8, #168) are in the frequency log. Its estimated maximum (shadow mode) is now 86 Hz up to -11 °C, 60.5 Hz up to -4 °C, 49 Hz up to +4 °C and 35 Hz above, instead of 67, 59.5, 46.5 and 37 Hz. Its minimum is 34.5 Hz up to +4 °C and 19.5 Hz above.
- **The plan is calculated about 17 % faster**, with practically the same result: in 54 plans of real houses the costs differed by 0.03 % on average and 0.4 % at most.
- **The plan now counts on the right minimum frequency between Panasonic's steps.** Just below a step it used the lower minimum of warmer weather, which the heat pump can't reach there. With an L series monobloc the minimum is now 25 Hz from -10 to -4 °C, and with the 7 and 9 kW 40 Hz from -11 °C and colder, as owners measured. Several Models in shadow mode have the same correction, and the frequency plots now show the minimum as the plan uses it.
- **Six more models have a higher minimum frequency in the cold**, as their owners' logs show: 24.5 Hz at -4 °C and colder for the 7 kW H split (WH-UD07HE5), 7 kW J split (WH-UD07JE5), 5 kW K split (WH-UDZ05KE5) and 7 kW H monobloc (WH-MDC07H3E5), and at +4 °C and colder for the 5 kW H monobloc (WH-MDC05H3E5) and 5 kW J split (WH-UD05JE5). The plan no longer counts on a frequency these heat pumps can't reach.
- **HeishaOpt recognises another indoor and outdoor unit pair of the 9 kW K split by itself** (WH-UDZ09KE5, #174). It isn't in HeishaMon's list yet.
- **HeishaOpt recognises a third code of the 9 kW 3-phase K split by itself** (WH-SDC09K3E8 with WH-UDZ09KE8, #168). It isn't in HeishaMon's list yet.

### Fixed

- **A cold house no longer waits for hot water** (#184). With the room below its lowest temperature HeishaOpt holds a planned hot-water run back, but the plan kept that time reserved, so nothing was heated. Now the plan heats the house first and starts the hot water once the room is warm enough.
- **A defrost or a short HeishaMon dropout no longer counts as a compressor stop** (#183). Before, the *Min on time* could start again after a defrost, so the heat pump went to minimum load for some minutes, and a dropout could start the *Min off time*.
- **A defrost takes heat out of the heating water,** and HeishaOpt now counts that at once. Before, a plan made just after a defrost started from water that was a few degrees too warm.
- **A defrost in the panel:** *Energy flows* shows the heat coming out of the water and melting the ice, and turns the refrigerant round only while that happens. The line between the heat exchanger and the expansion valve is now drawn warm while heating. The graphs no longer show a negative COP.
- **A plan made while HeishaMon or the three-way valve drops out** starts from the heat pump as it was. Before, the compressor counted as off and the plan could start the heat pump again, and during a hot-water run the tank's heat could count as the house's for a moment.
- **A stove or other heat source whose switch drops out** stays on or off as it was for an hour, instead of counting as off at once.
- **Comfort hours follow Home Assistant's time zone,** also when Home Assistant runs in Docker without a time zone of its own.
- **Costs in the graph *Cost and saving*:** a day without a known price (after the switch to EpexPredictor's prices) shows no cost instead of about €0.
- **Setting HeishaOpt up again** uses the target and comfort style you choose in the setup. Before, those of the removed HeishaOpt came back.
- **Another price zone:** the prices of the old zone are no longer used while the price server can't be reached. The notice that there are no prices goes away when HeishaOpt is reloaded or removed.
- **Texts:** the question about the tariff explains when a price sensor is needed, and "hard minimum" is now *lowest room temperature* everywhere.
- **A fair *Plan saving*** (#176). The thermostat the plan is compared with now has the same heating water, start-up and minimum times as the plan, and heat left in the house at the end counts for both. Before, its water was always at its full temperature at once, which made it look too expensive, most of all in houses where the heat pump starts and stops a lot. **You will usually see a lower expected saving:** in calculations with nine real houses and dynamic prices about 5 % instead of 15 % for *Balanced*. The plan itself doesn't change.
- **The plan counts the heat in walls and floors.** It took heat that comes out of them for free and heat that goes into them for lost. So it let the room cool at night where that costs more, and it ran shorter and harder than needed. Heat kept in the house, also at the end of the plan, now counts at what it costs to make. In simulations of ten houses the room stays a little warmer for the same money, with fewer starts.
- **The comparison of the heat pump model with the measurements now uses the real outdoor temperature** (`now`, `last_hour` and `last_day` of `sensor.wpo_unit_map`). With the alternative outdoor sensor on it used the heat pump's own reading, which is then several degrees too low, so the model seemed to need too much electricity and give too little heat. The heaters shown under `auxiliary_loads` had the same error. Plans and steering don't use these numbers and stay the same.
- **A short loss of HeishaMon's readings no longer upsets the plan.** When they dropped out for a second, or came in one by one after a restart, HeishaOpt could take the heating water for several degrees warmer than it was. *Heat into the house (radiators)* then jumped to about twice its value, and plans counted on heat that wasn't there for an hour or more.

## [2026.12.0b61] - 2026-12-29

A small beta: the heating no longer stays off after something else sets the heat pump to *DHW only*, and you get a notice when the house is too cold and isn't heated.

### Added

- **A notice when the house is too cold and isn't heated.** In mode `on`, HeishaOpt now shows a notice under Settings → System → Repairs when the room has been below its hard minimum for an hour without heating, with the reason if it can find it. `sensor.wpo_health` is then *degraded*; in #170 it still said `ok`. The docs have an example automation that sends it to your phone.

### Fixed

- **The heating no longer stays off when something else sets the heat pump to *DHW only*** (#170). With *Stop the water pump between runs (DHW only)* on, HeishaOpt took that for your own choice and left it, even when the house got too cold. It now turns the heating back on when the plan needs it, after the pause for a manual change (1 hour by default), or at once when the room is below its hard minimum. Without heat in the plan, as in summer, *DHW only* stays.
- **The fit message no longer shows two or three different emitter exponents.** It now gives only the one the plan uses: 1.5 in every house since b60. The 1.2 to 1.6 that could also be in it came from an intermediate step. The docs explained it the old way, and are corrected.
- **The *Water loop model* graph now draws the line the plan uses**, with the same U, n and resistance. It showed the one from that intermediate step. The *Needed* line in the *Heating curve* graph also uses the plan's values now.

### Changed

- **Frequency data:** another owner's report of a 9 kW L monobloc (#171) and the first of a 12 kW 3-phase T-CAP H Super Quiet (WH-UQ12HE8, #172) are in the frequency log. The estimated minimum of every 9 and 12 kW T-CAP H from -2 °C and up is now 19.5 Hz instead of 35 Hz. They have the same compressor. The estimated maximum of the 7 kW H monobloc (WH-MDC07H3E5, #167) is now 71.5 Hz up to +4 °C, 54.5 Hz up to +9 °C and 46.5 Hz above, instead of 58 Hz.
- **HeishaOpt recognises a WH-UQ12HE8 with a WH-ADC0916H9E8 indoor unit by itself** (#172), a pair that isn't in HeishaMon's list yet.
- **Frequency charts:** shaded bands now show where Panasonic usually changes the maximum frequency: at -11, -4, +4 and +9 °C.

## [2026.12.0b60] - 2026-12-29

Better plans for large underfloor heating, a better estimate of the water temperature, and two fixes for hot-water runs. HeishaOpt can now also steer through a PanaProxy. That is experimental and has not run on a real heat pump yet: if you try it, please watch it closely and tell us in #95 how it goes.

### Added

- **Steering through a PanaProxy** (#95), experimental and not yet tried on a real heat pump. Until now HeishaOpt only planned with a PanaProxy. In mode `on` it now also sets the water target, the heat pump on and off, the pump duty, the hot-water tank and the heating curve, for the same Models as with HeishaMon. There is no safety net when Home Assistant stops, so it starts steering only after you confirm that risk under Settings → System → Repairs. If mode `on` was chosen earlier, it stays in shadow until you do. [How it works](https://heronimonimo.github.io/HeishaOpt/panaproxy/).

### Changed

- **Better plans for large underfloor heating.** The plan calculated the water in steps of 1 K while it is less than 3 K above the room, where a large floor usually is. The steps are now a quarter to half a degree there, and wider above 8 K. On 76 plans of real houses, plans for a house with such a floor became up to 10 % cheaper and one 40 %; most others stayed the same, and the worst became 2 % dearer. A plan takes up to about 5 % more processor time and about 1 MB more memory.
- **The water temperature a plan expects is nearer to the real one, with a simpler fit.** The nightly fit now learns only two things about your floor or radiators: how much heat they give and how much they store. The exponent of the emitter curve (1.5) and the resistance between the water and the floor (0.6 K per kW) are now the same for everyone, because the readings could not show them reliably.
- **Water correction:** HeishaOpt now also learns from about the last day of heating how much warmer or cooler the water was than its model says, for example because a room was opened, and plans with that (at most 2 K). On the diagnostics files of ten houses, the two together make the error of the water temperature 4-40 % smaller in every house.
- **Frequency data:** the first owner's reports of a 7 kW H monobloc (#167) and a 9 kW 3-phase K split (#168) are in the frequency log. The 7 kW H monobloc's minimum is now 19.5 Hz instead of 17 Hz.

### Fixed

- **A hot-water run now always gets its *Minimum run time*** (#165). Until now it stopped at once when the room fell below its hard minimum. The tank could then end up colder than before the run, because the first minutes cool it. A room that is too cold now waits until the *Minimum run time* is over. A power limit still stops a run at once.
- **A long hot-water run no longer lets the fallback rules on HeishaMon take over** (#126). HeishaOpt changes the water target a little at least every 2 hours, so the rules know it is still there. It skipped that during a hot-water run. When the last change was 3 hours ago, the rules set their own water target, and HeishaOpt saw that as a change by someone else and paused steering for an hour.

## [2026.12.0b59] - 2026-12-28

A small beta: an optional guard for frost valves, and a better estimate of the electricity in stops. The guard has not run on a real heat pump yet. If you switch it on, please check the first cold nights whether the pump rounds come, and tell us in #143.

### Added

- **Frost valve guard** (#143), optional, for frost valves on pipes outside: when the water in the heat pump stands still and cools down to 10 °C, HeishaMon runs the water pump for 2 to 5 minutes, with the compressor off. Warm water from the house then keeps the valves closed. It is part of HeishaOpt's rules on HeishaMon, so it also works when Home Assistant is down. Switch it on under Settings → Advanced → *HeishaMon* and install the rules again. It does not replace frost valves or glycol: it can't help in a power cut.

### Changed

- **We now recommend *Stop the water pump between runs (DHW only)*** if you have a hot-water tank (Settings → Advanced → *Hot-water tank*). It saves the electricity of a water pump that otherwise runs on in every stop. It stays off until you switch it on, and it needs HeishaOpt's rules on HeishaMon. With frost valves and long pipes outside, switch on the new *Frost valve guard* too.

### Fixed

- **The plan no longer counts too much electricity for the hours the compressor is off** (#164). When the water pump runs on, many heat pumps slow it down, but HeishaOpt counted its full flow. In one house that was 190 W instead of 32 W, which made stops look dearer than they are. HeishaOpt now learns this flow from your own history, with the daily fit.

## [2026.12.0b58] - 2026-12-28

HeishaOpt now has its own model of the heat pump built in, so it no longer downloads a map. It can steer four more heat pumps, and plan for nine more. After the update, please check that HeishaOpt still makes a plan, and tell us if something looks odd.

### Added

- **HeishaOpt can steer four more heat pumps:** the 9 kW J split (WH-UD09JE5), the 7 kW H split (WH-UD07HE5) and the 7 and 9 kW K split (WH-UDZ07KE5, WH-UDZ09KE5). Their frequency limits are now verified from owners' reports (#104; #123, #159; #20, #22, #106, #137, #155; #154, #157). Until someone has tried it, HeishaOpt asks for a confirmation before it starts steering.
- **HeishaOpt can plan for nine more heat pumps**, in `shadow` only: the M series (WH-WXG09/12ME5, WH-WXG09/12/16ME8), the three-phase K split (WH-UDZ09/12/16KE8) and the 16 kW T-CAP K split (WH-UXZ16KE8). Nobody has published their highest compressor frequency, so HeishaOpt uses an estimate. If you have one of these, please send a *Heat pump report*: with the real limits, HeishaOpt can steer it too.
- **Six more heat pump types are recognised by themselves**, now that HeishaMon has them in its list: a revised version of the 5 kW L split (WH-WDG05LE5), and other versions of the 12 kW K T-CAP (WH-UXZ12KE8), the 12 kW H split on one phase (WH-UD12HE5), the 9 kW H split on three phases (WH-UD09HE8) and the 9 kW H T-CAP Super Quiet (WH-UQ09HE8, two types).

### Changed

- **HeishaOpt no longer downloads a map of your heat pump:** one [model of the heat pump](https://heronimonimo.github.io/HeishaOpt/heat-pump-model/) ships with it, for all supported types at once. It is a formula of the refrigerant cycle, fitted on certified points (KEYMARK and EN 14511 tests). Plans, steering and what HeishaOpt learns use it, so planned electricity and frequency can differ a few percent from before. The old map in `.storage/wp_optimizer_maps` is removed.
- **The documentation shows the frequency limits of every type in one place**, with every reading behind them: [Frequency limits per Model](https://heronimonimo.github.io/HeishaOpt/frequency-limits/). It replaces the page per type.
- **A few attributes of the sensors have a new name or are gone**, which matters only if you use them in your own templates. `sensor.wpo_unit_map`: `map_version` is now `model_version`, `map_file` is `note` and `heat_map_kw` is `heat_model_kw`. `frequency_limits_interpolated_c` and `frequency_limits_note` are gone; they were always empty.
- **A large clean-up of the code**, with the same plans and the same steering as before.

### Fixed

- **The house fit no longer stops with an error** when its result is rejected while HeishaOpt is still learning how much heat an airco with its own power meter gives.

## [2026.12.0b57] - 2026-12-27

Plans are ready much sooner and need less memory, there are fewer settings to fill in, and a list of bugs you reported is fixed. Thank you for all the reports and diagnostics files!

### Changed

- **Plans are ready much sooner and need less memory** (#109, #141): in our tests with the houses from the diagnostics you shared, at least three times as fast as in b56. You notice that most on a small machine, such as a Home Assistant Green. A plan with hot water needs about 90 to 115 MB in all instead of 150 to 210 MB, and only for heating 50 instead of 60 MB. HeishaOpt looks only at the room temperatures the plan can be expected to use, no longer works anything out twice, and loads only the part of your heat pump's map it needs. What a plan costs stays the same to within a cent.
- **New maximum frequencies for the 7 kW H split (WH-UD07HE5), from two owners' measurements** (#159 by chodki, #123 by hemertje): 63.5 Hz at −11 °C and colder, 61.5 Hz up to −4 °C, 56.5 Hz up to +4 °C, 50.5 Hz up to +9 °C and 45.5 Hz above that, instead of 55 Hz everywhere. This model stays in shadow mode for now.
- **New frequency limits for the 9 kW J split (WH-UD09JE5), from an owner's measurements** (#104 by kristo2301): at most 98.5 Hz at −11 °C and colder, 73.5 Hz up to −4 °C, 69.5 Hz up to +4 °C, 63.5 Hz up to +9 °C and 57.5 Hz above that, instead of 95 Hz in the coldest weather and about 72 Hz in all other. The minimum is 19.5 Hz instead of 19 Hz. This model stays in shadow mode for now.
- **Fewer settings:** a review of every setting against the diagnostics you shared. Thank you for those! What is gone, and what happens instead:
  - *Hide the HeishaOpt panel in the sidebar*, and the *Configure* button that only held it. If you had hidden the panel, it shows again after the update; you can hide it for yourself in Home Assistant's own sidebar settings.
  - *Heating liquid*: HeishaOpt always uses what HeishaMon reports (*Liquid type*, TOP107). *Glycol share* is shown when that is glycol. If you had set water or glycol yourself, check the liquid type set on the heat pump.
  - *ΔT to aim for without a pump curve*: HeishaOpt uses the flow it has measured instead.
  - *Backup heater power*: the capacity HeishaMon reports (TOP147), else the one known for your model.
  - *Internal heat gains, daily profile (12 h cos / sin)*: the daily fit always set these to zero.
  - The outdoor temperature below which a stove *Heats only its own room*: with the box ticked it now always does while it burns.
  - *Delayed sun heat gain* under *Learned values*: it was always equal to *Sun heat gain*, so that one now stands for both.
  - The *Hardware data* form for new issues, and its card on *Contribute*: nobody used it. If you find a wrong value, open a normal issue.
- **HeishaOpt's actions stay available while it reloads or is switched off:** *Test run* and *Set the pump curve* then say that HeishaOpt is not running. Before, Home Assistant could call an automation that uses them invalid.
- **When memory runs out while a plan starts, Linux stops the plan and not Home Assistant** (#141): the plan's process now says so before it loads anything. Before, it did that a moment too late.
- **The settings of a second heat source are only shown when you have one** (Reconfigure → *Hybrid: a second heat source*).
- **The *Tank floor* can be set lower, down to 30 °C** (#146, asked by tonny147): it was 40 °C at least, and the default stays 40 °C. With a lower floor HeishaOpt starts fewer hot-water runs outside your hours, with more chance of lukewarm water. The heat pump still starts by itself when the tank is its reheat delta below 40 °C, so at 32 °C with a delta of 8. You can't set the floor lower than that.
- **The tank targets go up to what your heat pump reaches by itself, at most 60 °C:** 51 °C for the H, 52 °C for the J, K and T-CAP J (from the service manuals), 60 °C for the L and for heat pumps whose maximum isn't known. The *Maximum tank target* was 55 °C at most. A higher target you had set, or the default of 53 °C, becomes that maximum.
- **A planned hot-water run ends when the heat pump is at its maximum:** when the compressor has been off for 5 minutes with the three-way valve still on the tank. Before, an electric heater could go on heating the tank. Drawing hot water doesn't end a run: the compressor then keeps running.
- **The lowest water temperature is a fixed 20 °C:** the settings *Lowest flow temperature* and *Lowest water target* are gone. The first (22 °C by default) was only used to calculate the plan, not for the target sent, unless HeishaOpt cannot read the compressor frequency. A higher value for the second could keep the heat pump running in a planned stop. 20 °C is the lowest target the heat pump accepts. Values you filled in are no longer used.
- **No threshold any more for a power sensor on an *Other heat source*:** HeishaOpt learns from the sensor's history how much the device uses on standby and when it is on. The old default of 50 W could be wrong for a device with a high standby, or for a pellet stove that burns on less. A new sensor needs two days of history. The threshold setting is gone.
- **No threshold any more for a temperature sensor on a stove** (#118): HeishaOpt already learned a stove's heat from how much warmer its sensor is than the room, but still needed a threshold in °C to call it on, 30 °C by default. A sensor a bit further away may never reach that. Now the stove counts as on when its sensor is 3 °C above its usual level next to the room sensor. In fbloemhof's house that gives nearly the same hours as the 27 °C they had chosen themselves. A threshold you filled in for a temperature sensor is no longer used.

### Fixed

- **Reconfigure works again with an *Other heat source* without a power sensor**, such as a stove: with *More settings* open, Home Assistant refused the form with "Entity None is neither a valid entity ID nor a valid UUID".
- **Fewer commands when the heat pump starts** (#161, reported by Coehinator): until the compressor runs, the water target follows the outlet temperature. That swings while the water starts to flow, so HeishaOpt could change the target eight times in little more than a minute. Coehinator's heat pump then showed error H76, a communication problem with its control panel. We don't know if the commands caused it, but now the target changes at most once every 30 seconds until the compressor runs.
- **The heating curve and the fallback rules were too low for some houses, mostly with floor heating** (#153, found by jackschlimm): they left out how much warmer the water must be than the floor it heats, which the plan does count. In jackschlimm's house the water was about 4 °C too low at −7 °C. If you have HeishaOpt's rules on HeishaMon and your curve changes, HeishaOpt tells you that the rules are out of date: install them again. The *Needed* line in the *Heating curve* graph is corrected too.
- **A better plan after a sudden change:** when you ask for another room temperature, or the room suddenly gets much warmer or colder, HeishaOpt now calculates the plan again if the first try turns out not to fit. Before, such a plan could be clearly dearer than needed until the next one, in our tests up to €1.40 a day.
- **Better plans with a low *Max flow temperature* and a long *Min on time*:** when the water gets too warm, the heat pump stops by itself before that time is over. The plan did not count on that and could leave the house too cold.
- **Sources stay automatic after Reconfigure** (#148, reported by sjdjong): saving the *Sources* step stored every sensor HeishaOpt had found, as if you had chosen them all. A sensor that was renamed or replaced later was then not found again. Now only a sensor you change yourself is stored; the room and price sensors always are. Did you save *Sources* before? Open it once more (*Reconfigure* → *More settings*) and save it, and the others are automatic again.
- **The heat could read too low or too high after a pump stop** (#124, reported by jackschlimm): HeishaOpt learns the small difference between the outlet and inlet sensors while the water circulates without heating. On some heat pumps the flow keeps its last value after the pump stops, so it also learned from standing water. Now the pump must really be turning, for at least two minutes. Without a pump speed sensor the flow still decides. What was learned before is dropped once and learned again.
- **Calibrating the pump with a high *Max pump duty*** (#145, reported by thebundy): with a duty of 200 the pump ran at its top speed at every duty tested, and the calibration stopped as if the pump did not follow. It now measures below the top speed instead, in the same 15 minutes. HeishaOpt also learns the pump's top speed, so it no longer counts on more flow from a higher duty.
- **The drop after the heat stops, in a house with a stove** (#118, reported by fbloemhof): HeishaOpt learns how much faster the room cools right after the heating stops. It did not count the heat of a stove or another *Other heat source* there, so a burning stove could hide that drop. It counts it now. In fbloemhof's house the error of that calculation went from 1.7 to 0.5 °C; the drop itself stays 0 there. Without another heat source nothing changes.

## [2026.12.0b56] - 2026-12-26

Plans are ready sooner, the water in your heating system is learned better, and hot water no longer counts for the minimum on and off times.

### Changed

- **Hot water no longer counts for *Min on time* and *Min off time*** (#142): these times are there to avoid short heating runs. Until now they counted for hot water too: after a hot-water run the heating had to wait for the *Min off time*, and the plan could not start a hot-water run within that time after heating. Both can now start straight away. The *Min off time* counts from the end of the last heating run, also with a hot-water run in between.
- **Plans are ready sooner and need less memory** (#141): a plan now works out only the situations it can really get to from where your house is now, and tries only the heats that can be the best ones. In our tests a 48-hour plan with hot water took about a sixth less time than in b55 and a quarter less memory; with long minimum times more than half less time, for about the same memory. That includes the change for hot water above, which makes a plan somewhat heavier. Without that change the plans came out the same, apart from cost differences of less than 0.1 cent.
- **Learning your house takes less memory** (#141): the history of your sensors is now read a few sensors at a time instead of all at once. In our test with 400 days of 25 sensors that took less than half the extra memory, for exactly the same data.
- **The water in your heating system is learned better and faster**: with a lot of water (a buffer tank, for example) the daily fit stopped too early and could find too little water. It now looks for the water and the radiators together, from several starting points, and still needs less time. On the 35 shared diagnostics files with enough data it fitted as well as before or better; for most houses the values hardly change.
- **Less work for Home Assistant after each plan:** the *What it learned* page compares what your house needs with what your heat pump can give, at every outdoor temperature. That calculation now takes about a fifteenth of the time. The warmest room it shows can differ by a few tenths of a degree in rare cases; everything else is the same.

## [2026.12.0b55] - 2026-12-25

A small update after b54: calculating a plan with hot water is quicker again, and very long minimum times can no longer make a plan too large.

### Changed

- **A limit on how large a plan can get** (#141): long minimum times for the heat pump, hot water and a second heat source multiply each other. If a plan gets too large for that reason, HeishaOpt makes no plan and asks you to choose shorter minimum times. A new test runs through the most extreme settings with every change.
- **Plans need less memory and are ready sooner:** a plan now stores equal values only once and uses numbers with half the precision (about seven digits). With hot water in the plan, calculating took about a third less time than in b54 in our tests, and the cost of the plan differed by less than 0.1 cent.

## [2026.12.0b54] - 2026-12-25

Please update if you run b51, b52 or b53: on a system with little free memory, those versions could make Home Assistant restart over and over. They are no longer available. Does Home Assistant keep restarting, so you can't update? Run `ha core restart --safe-mode` in the console: Home Assistant then starts without HeishaOpt, and you can install this version. With a hot-water tank, calculating a plan can take up to twice as long as in b53.

### Added

- **Seven more H Series (R410A) heat pumps in shadow mode:** the splits of 3, 5, 7 and 9 kW (WH-UD03/05/07/09HE5), the three-phase splits of 9 and 16 kW (WH-UD09HE8, WH-UD16HE8) and the T-CAP monobloc of 16 kW (WH-MXC16H9E8). Their maps rest on test values from the BAFA list and Panasonic's catalogue, and for the WH-UD16HE8 on its KEYMARK certificate. HeishaOpt shows its plan but does not control these heat pumps yet. The T-CAP 16 kW map is the least certain: its maximum heat is about a quarter too low.

- **A clear warning without a safety net:** you can let HeishaOpt steer without its fallback rules on HeishaMon, but only at your own risk. If Home Assistant or HeishaOpt stops, nothing takes over: the heat pump keeps its last water target, or stays off, and your house can get cold. A repair notice now says so, and you confirm it once. Some HeishaMon boards can't run rules at all, because they have too little memory (#126, reported by kozik132).

- **Hardware data for four more K Series heat pumps** (model build only, no maps yet): the three-phase splits of 9, 12 and 16 kW (WH-UDZ09/12/16KE8) and the T-CAP of 16 kW (WH-UXZ16KE8), from Panasonic's service manuals. The three-phase T-CAP K of 9 and 12 kW now have their own fan, water flow, pressure drop and current limit instead of values taken from the single-phase version; their maps are unchanged.

### Changed

- **Lower maximum in mild weather for the 5 kW H monobloc (WH-MDC05H3E5):** above +9 °C outside the plan now counts on at most 54.5 Hz instead of 63.5 Hz, about 4.8 kW of heat. ErikVers' heat pump never ran faster than that from +12 to +17 °C, and Panasonic's other heat pumps change their maximum at +9 °C too.

- **A stove counts as on sooner:** a temperature sensor on a stove now counts as on above 30 °C instead of 40 °C, because a heavy stove's outside may never get warmer than about 40 °C (reported by Kempenaer on Tweakers). Did you fill in your own threshold? Then that one stays.

### Fixed

- **Home Assistant restarting over and over** (reported by Coehinator, #141): since beta b51 a plan could need far more memory, up to about 1.8 GB with *Plan hot water* and longer minimum times. On a system with little free memory, Linux then stopped the plan, HeishaOpt calculated it again inside Home Assistant, and Home Assistant itself was stopped. A plan now keeps only part of its values and works out the rest again, with exactly the same result. If there still is too little memory, there is no new plan and Home Assistant keeps running.

## [2026.12.0b53] - 2026-12-25

A beta mostly for houses with a stove or an alternative outdoor sensor. HeishaOpt also uses what it learned about your house sooner. The changes for stoves and outdoor sensors haven't been tried on a real heat pump yet, so keep an eye on them for the first few days. Do you have an alternative outdoor sensor and HeishaOpt's rules on HeishaMon? Then install the rules again after updating: Settings → Advanced → HeishaMon in the panel.

### Changed

- **Learned values are used sooner:** HeishaOpt no longer waits until the *Model error* is 0.4 °C or less. Every nightly fit that could learn your house is now used, also a rough one: on the shared data, that predicted the room better than the default house every time. Rather decide yourself? Turn off *Apply a fit automatically* (Settings → Advanced).
- **A stove with a temperature sensor** (#118): choose a temperature sensor on the stove as *On when*, and the stove's heat follows how warm it is. HeishaOpt then also sees the heat that still comes out after the fire is out, and the plan lets it fade as fast as your stove really cools. It uses the sensor's older history too. Already chosen such a sensor? Then this works by itself after the next fit is applied.
- **One reload for several settings:** a change on the *Settings* tab is still saved at once, but HeishaOpt now reloads once, about 10 seconds after your last change, instead of after every change. Each reload also handed control of the heat pump back for a moment (asked by Coehinator on Tweakers).

### Fixed

- **A normal alternative outdoor sensor** (#118): HeishaOpt took every alternative sensor for one that reads 6 °C too cold. It now counts as a normal outdoor sensor, without a defrost guard, until HeishaOpt measures an offset or you fill one in. The fallback on HeishaMon then leaves it on too: if you have such a sensor, install HeishaOpt's rules again (Settings → Advanced → *HeishaMon*).
- **Stoves in the house model** (#118): hours in which HeishaOpt didn't know whether a stove was on counted as off, and a stove that had just gone out counted as cold. The house model then got the stove's heat wrong, sometimes so much that the fit was never applied. Those hours are now left out, and the heat after the fire is out counts.
- **Pump calibration** (#118): when it finds no pump curve in ΔT mode, the message now says to switch to maximum duty first.
- **Explanations behind the (i)** (#120): a tooltip could disappear after a few seconds, also after a click, because the panel took a small shift of the page for scrolling. It now stays open until you click elsewhere or really scroll away.
- **Diagnostics file:** it now holds the hours that your other heat sources were on.
- **Frequency data:** a third report of a K 7 kW split (#137) and one of an L 9 kW (#139) are in the frequency log.

## [2026.12.0b52] - 2026-12-25

A small beta with a safety improvement: every heat pump that HeishaOpt can steer can now have the fallback on HeishaMon, also the 5 kW K. If you steer a heat pump and don't have HeishaOpt's rules on HeishaMon yet, please install them: Settings → Advanced → HeishaMon in the panel. The plans don't change.

### Changed

- **Fallback rules for every heat pump** (#126): HeishaOpt's rules on HeishaMon now hold only the fallback, which takes over with your heating curve when Home Assistant is gone for 3 hours. The defrost guard is added only when you want to use the alternative outdoor sensor boost. Until now a heat pump without known defrost values, such as the 5 kW K, got no rules at all, and so no fallback. If you already have the rules installed, they stay good and you don't need to do anything.

### Fixed

- **Starts in *Plan cost*** (#64): the attribute `starts` counted the whole plan of 48 hours, while the kWh next to it are per day. It is per day now, and so is `comfort_kh_below_target`; `starts_in_plan` has the number for the whole plan.
- **English texts in the panel:** with the panel in Dutch, German, French, Polish or Danish, these were still in English: why the water temperature changes, the list of what was sent, why a day was not compared, the details of the last fit, and texts with a link in them, such as the explanation of the price graph. With a heat meter, the flow temperature was also labelled as the flow rate in Dutch, German and French. Thanks to Dylantje2 for the list!

## [2026.12.0b51] - 2026-12-25

Better plans for short runs and for heavy floors, plus fixes for heat meters and for heat pumps that don't tell whether there is a hot-water tank. The first start after this update does one full fit, and a new plan takes about twice as long to compute as in b50. Merry Christmas!

### Changed

- **One report about your heat pump instead of two:** *Report model accuracy* and *Share frequency data* on the *Contribute* tab are now one button, *Share heat pump data*. It opens one GitHub issue with how far HeishaOpt's map is off for your unit and your compressor's frequency limits. The panel shows which of the two are ready, and why one is missing. The button entity *Report model accuracy* is now called *Share heat pump data* and does the same.
- **Short runs start close to minimum power again:** the plan reckoned with a few water temperatures only, and aimed the first quarter of an hour of a run at one of them. It now uses a finer grid, the same for every house, also with a heavy floor. In tests most plans became a little cheaper or more comfortable, with fewer starts in mild weather. A plan takes about twice as long to compute as in b50.
- **COP in mild weather:** HeishaOpt cut the COP off at 8, so in mild weather more power looked free to the plan. The limit is now 12, for every model.
- **A hot-water tank without *DHW installed* (TOP100)** (#120): not every heat pump gives that value. HeishaOpt now also sees a tank when the tank temperature is a real one. *Not installed*, or the entity disabled in Home Assistant, still means no tank.
- **Live control with the heat your house really gets:** for the room temperature it starts from, HeishaOpt now counts the heat that the water and the floor give off, instead of what the heat pump puts in. It already did that for heavy floors; now it does so for every house. On the data of five houses the room was predicted about as well or better over the next hours, clearly better in one of them.
- **Frequency data:** the first reports of a 12 kW M series (#122) and a 7 kW H split (#123) are in the frequency log, and a third one of a 7 kW L (#125).

### Fixed

- **Heat meter added later** (#118): HeishaOpt kept using the heat it had recorded itself before the meter was added, which came from HeishaMon and was 26 % too low in one house. It now uses the meter's own history there. You don't need to do anything.

## [2026.12.0b50] - 2026-12-24

HeishaOpt learns your house in a new way, and it now recognises a heavy underfloor heating. The first start after this update does one full fit. After that the learned values, the plans and the heating curve that HeishaOpt sets can change, so keep an eye on your room temperature for the first days. Please report it when it gets too warm or too cold, preferably with a new diagnostics file in #118.

### Changed

- **New way of learning your house** (#117, #118): HeishaOpt now starts from a normal house and moves away from it only as far as your own data shows, on predictions of a whole day instead of the change per hour. It learns 8 values instead of 11. Wind can only add heat loss and sun can only give heat, and there is a usable result after three complete days with heating. Tested on the diagnostics files of five houses, on days it had not seen: compared with b49 the predictions are clearly better for three of them and about the same overall for the other two. One of those two came out slightly worse on its coldest days, so reports from cold weather are extra welcome. Thanks to everyone who shared a file.
- **Underfloor heating is learned better:** a heavy floor passes on its heat hours later, which HeishaOpt could not see from the water temperature. It now learns the water and the house together, so it finds how much heat the floor holds and how slowly it gives it off, and the plan takes that into account. In a test with a house with low-temperature underfloor heating, the room was predicted about 13 % better. For radiators little changes. A plan for a house with a heavy floor takes about 1.3 times as long to calculate.
- **Heat meter in the diagnostics file:** with a heat meter set up, the hourly history in *Download diagnostics for an issue* now also holds the meter's heat, water temperatures and flow. Until now it only had HeishaMon's.
- **Weather temperature in the diagnostics file:** the hourly history in *Download diagnostics for an issue* now also holds the outdoor temperature from Open-Meteo, in whole degrees. That is what HeishaOpt learns your house from; until now the file only had the heat pump's own reading, which is about 6 °C too low while the alternative outdoor sensor is on. The text on the *Contribute* tab now says first that the file covers 60 days.

## [2026.12.0b49] - 2026-12-24

A small beta that helps to find out why HeishaOpt learns some houses wrongly. It warns you when your room sensor is not suitable, and the diagnostics file now holds more history. The plans and the steering don't change.

### Added

- **Warning about an unsuitable room sensor:** HeishaOpt learns your house from small changes in the room temperature. If the sensor changes in steps larger than 0.2 °C, or hardly ever updates within 45 minutes and then skips values, a message under Settings → Repairs says so and what to do. It checks this after a start and every night.

### Changed

- **Longer history in the diagnostics file** (#117): *Download diagnostics for an issue* now also holds the last 60 days per hour of what HeishaOpt learns your house from: room and outdoor temperature, heat, electricity, and the sun and wind. It also says how many hours the House model could use. The sun and wind are rounded, so they don't give away where you live.

## [2026.12.0b48] - 2026-12-24

The price forecast now covers 13 price zones in 9 countries instead of only the Netherlands. This beta also has several fixes from your reports. If you use the price forecast with prices that already include tax, check your energy tax under Reconfigure before 1 January.

### Changed

- **Price forecast for 13 price zones** instead of only the Netherlands: *Plan past the last known price with a price forecast* now uses [EpexPredictor](https://github.com/b3nn0/EpexPredictor), an open-source project with a free server. It covers the Netherlands, Germany (with Luxembourg), Austria, Belgium, France, Spain, Portugal, Denmark (DK1, DK2) and Sweden (SE1 to SE4). The new setting *Price zone of the price forecast* follows your country in Home Assistant; in Denmark and Sweden, choose your zone under Reconfigure. Danish and Swedish kroner are converted with the European Central Bank's daily rate. It replaces stroomvoorspeller.nl: with the forecast already on in the Netherlands, you don't have to do anything.
- **Frequency logs:** two more days of the T-CAP H 9 kW from #93 (WH-UX09HE5) as round FR8 of the TCHS log: 45 runs at 6 to 11 °C, with the same stable minimum of 22 Hz. Readings only: the limits are not changed.
- **Emitter exponent with a heat meter** (#103, suggested by Dylantje): the nightly fit now also learns how your radiators or floor give off heat from the heat meter's temperatures, also with *Correct the water temperatures* off.
- **Heat meter under Sources** (#103): Settings → Sources now shows the heat meter's sensors.

### Fixed

- **"Keeps up to −8 °C" above a graph that said otherwise** (seen by KweNi on Tweakers): on *What it learned*, the text about how cold it may get only looked at the heat pump, while the graph of the warmest room also counted your *Max flow temperature*. Both now count it. When that maximum is what falls short first, the text says so, and up to which outdoor temperature the heat pump itself could keep up.
- **Energy tax could not be changed** (#103, reported by Dylantje): with *Price already includes tax and VAT* and the price forecast both on, the forecast still used the markup, energy tax and VAT, but Reconfigure skipped them. It now asks them. Check your energy tax there when the rates change on 1 January.
- **Wrong entity for the operating mode or the backup heater's capacity** (#103, reported by Dylantje): HeishaOpt could pick the *bivalent* operating mode, or the heat pump's own capacity.

## [2026.12.0b47] - 2026-12-24

An important fix: with a longer *Min on time*, HeishaOpt could plan no heating at all, even when the house was too cold. If you use a *Min on time* above 15 minutes with a *Max flow temperature* of 40 °C or lower, please update.

### Changed

- ***Max flow temperature* is 45 °C by default** in new installations (was 40 °C), so there is room for more heat on cold days. An existing installation keeps its own value. If your floor needs cooler water, set your own maximum on the panel under Settings → Advanced.

### Fixed

- **No heating planned in a house that is too cold** (reported by PimButton, #101): with a longer *Min on time* (60 minutes in the report) and *Max flow temperature* at 40 °C (the default until now), the plan could rule out every start and leave the heat pump off for two days, even with the room below its minimum. The plan works out the best choice at a few water temperatures, and the hottest of them was above that maximum. That counted against every run, although the water would have stayed well below it. The hottest one now follows your *Max flow temperature*.

## [2026.12.0b46] - 2026-12-23

A small beta with two fixes. The heat pump now slows down sooner after a start: until now HeishaOpt could leave it at a high frequency for half an hour. This matters most in mild weather, when the runs are short.

### Fixed

- **Too fast for half an hour after a start** (found with PimButton's data, #101): in the first minutes after a start the heat pump does not react to a lower water target. HeishaOpt took that for its lowest frequency and only asked again after 30 minutes, so a J 5 kW ran at 33 Hz for half an hour, where 21 Hz was possible within 10 minutes. Shortly after a start it now asks again after 5 minutes.
- **Water loop model graph out of proportion** (seen by TheAlBundy on Tweakers): the line always ran to 30 K, so with floor heating every reading sat in the bottom left corner. The graph now ends just past your own highest reading (10 K at least).

## [2026.12.0b45] - 2026-12-23

This beta is mostly about hot water, for testing with *Plan hot water*: hours in which the tank may be heated, calmer runs without *Force DHW*, and, as a new option, the water pump stopped between runs. The last two are new and not tested on a heat pump yet, so please keep an eye on them and report what you see. Without a hot-water tank little changes.

### Added

- **Stop the water pump between runs, also with a hot-water tank** (asked by ErikVers, Coehinator and tonny147): with *Stop the water pump between runs (DHW only)* on, HeishaOpt sets the heat pump to *DHW only* in every planned stop (as short as your *Min off time* allows), and puts your own mode back before the next heating. Off by default, only in mode `on`, and only with HeishaOpt's rules on HeishaMon: they put the mode back when Home Assistant stops. HeishaOpt has no rules yet for the split J, the K and M, and the T-CAP splits, so it does not work there. **New and not tested on a heat pump yet:** please watch the first days whether the heating comes back, and report what you see.
- **Hours for hot water** (#87): with *Plan hot water* on, *Hot water from* and *Hot water until* (Settings → Advanced → *Hot-water tank*) let you choose when planned runs may happen, for example 12:00 to 16:00. HeishaOpt picks the best moment within those hours. Outside them it plans a run only when the tank would fall below the *Tank floor*, and the hot-water card says when. Off by default: the same time in both means any hour.

### Fixed

- **Plan hot water unavailable after a start, and switched off after an update** (reported by wouxy in #109 and by Coehinator on Tweakers): the switch showed its state once at the start, often before HeishaMon had said that there is a tank, and then stayed *unavailable* until someone touched it. A restart in that state brought it back as off. It now follows HeishaMon, and HeishaOpt remembers the choice itself. The choice is remembered from the first restart after this update, so check the switch once after installing it.
- **No plan at all in a house with small radiators:** when the radiators can barely give off the heat pump's lowest output, the water can reach *Max flow temperature* before the minimum run time is over. The plan could then neither go on nor stop, and failed with *no feasible action*. It now stops the run there, as the heat pump itself does.

### Changed

- **Calmer hot-water runs** (#96, suggested by ErikVers): with *Plan hot water* on, HeishaOpt starts a planned run by raising the tank target for a moment instead of with *Force DHW*, which makes some heat pumps run at full speed (109 Hz instead of 35–45 Hz on ErikVers' H 5 kW). *Force DHW* stays as the fallback, when the tank is too warm to start by itself or the run hasn't started after 10 minutes. Not tested on a heat pump yet: please report how your runs start.
- **Min on time up to 240 minutes** (asked by TheAlBundy on Tweakers): it was 120 at most. A longer time gives fewer compressor starts in mild weather, for a slightly higher cost. With *Plan hot water* on, a plan then takes longer to calculate. The default stays 15 minutes.
- **Pump calibration in `shadow`** (asked by Binifada, #112): the message now says why it doesn't start there, and that you only need the calibration to steer the pump in mode `on`.
- **Reports say where the readings come from:** the frequency report, the model report and the diagnostics file now name HeishaMon or PanaProxy (`connection`). Nothing else in them changes.
- **Frequency logs:** the first frequency report of the split H 12 kW (#111, WH-UD12HE5) as round FR3 of the HS12 log: 1,865 hours, with a minimum of about 22 Hz and up to 68.6 Hz at −3 °C. Readings only: the limits are not changed.

## [2026.12.0b44] - 2026-12-23

Corrects the water target with a buffer tank, and adds experimental support for PanaProxy, in shadow mode only. With HeishaMon and without a buffer tank nothing changes. This is meant to be the last beta before the stable release. If you see anything odd, please report it.

### Added

- **Experimental: PanaProxy instead of HeishaMon, in shadow mode only** (#95): HeishaOpt finds a PanaProxy (IoTLabs, through ESPHome), learns from it and plans. It sends nothing to the heat pump, because there is no fallback yet for when Home Assistant stops. Nothing changes with HeishaMon.

### Fixed

- **Water still 2 K too hot with a buffer tank:** on top of the *buffer tank delta*, the heat pump adds a fixed 2 K to its water target, as Panasonic's service manuals say (pointed out in the HeishaMon discussions). 2026.12.0b42 only took the delta off; HeishaOpt now takes off both. Without a buffer tank nothing changes.
- **Buffer tank delta not known, also shown in shadow** (seen by eriktheuns-debug, #89): when the HeishaMon integration has the *Buffer tank delta* entity disabled, HeishaOpt silently reckoned with 0 in mode `shadow`, so the suggested heating curve was too high. The repair message that says which entity to enable now appears in `shadow` too.

### Changed

- **Frequency logs:** the first frequency report of a T-CAP H Super Quiet 9 kW (#107, WH-UQ09HE8) as round FR7 of the TCHS log: 5,285 hours, down to about 19.5 Hz from +2 °C. Readings only: the limits are not changed.
- **Frequency logs:** a third owner's frequency report of the split J 5 kW (#110, WH-UD05JE5) as round FR4 of the JS5 log: 376 hours, with the first readings from 0 to +3 °C. All within the limits in use, which are not changed.

## [2026.12.0b43] - 2026-12-23

Plans are calculated much faster, above all with a hot-water tank, and now in a process of their own. This is meant to be the last beta before the stable release. If you see anything odd, please report it.

### Fixed

- **Plans calculated much faster** (reported by wouxy, #109: 19 minutes a plan on a Home Assistant Green): on a PC a plan is now about 15 times faster with a hot-water tank and 2 to 3 times without. The plans stay practically the same: in our tests the starts and tank runs were identical and the room temperature differed by at most 0.01 °C. The calculation now also runs in a Python process of its own, so a busy Home Assistant no longer slows it down, nor the other way round. Where that isn't possible, HeishaOpt calculates inside Home Assistant as before and says so in the log. After you change a setting, the new plan starts after 2 seconds instead of 5.
- **Hot-water tank in the plan while Plan hot water is off** (reported by wouxy, #109): in mode `shadow` the plan always included the tank, even with *Plan hot water* off. That made it much slower. With *Plan hot water* off, the plan now leaves the tank out. If you want to see the planned tank runs in `shadow`, switch *Plan hot water* on; nothing is sent to the heat pump in that mode.
- **Plan hot water unavailable without a reason** (reported by rvdgaag, #108): Home Assistant hides why a switch is unavailable. With a hot-water tank the switch now stays available, and if HeishaOpt can't plan the hot water, switching it on says why, for example when the heat pump is set to *Heat only*. The reason is also in the Home Assistant log: as a warning if *Plan hot water* is on.

## [2026.12.0b42] - 2026-12-23

Fixes only. The main one is for heat pumps with a buffer tank. It also touches how every water target is sent, so please check that steering still works as usual. This is meant to be the last beta before the stable release. If you see anything odd, please report it.

### Fixed

- **Water too hot with a buffer tank:** a heat pump set up with a buffer tank adds its *buffer tank delta* to the water target it is given, and to its heating curve (found with the readings of eriktheuns-debug, #89). HeishaOpt did not take that into account, so a heat pump it steers was asked for water that much too hot. It now takes the delta off the water target, the heating curve and the fallback curve in HeishaMon's rules. If the delta can't be read, a repair message explains which entity to enable: the HeishaMon integration has it disabled by default. After this update HeishaOpt can ask you to install the HeishaMon rules again if you have a buffer tank with a delta. Without a buffer tank nothing changes.
- **False alarm "HeishaMon Installer settings topics missing"** (reported by rvdgaag and Dylantje2 on Tweakers): one command that was not confirmed in 24 hours was enough for this repair message, even with those settings on. It no longer appears while HeishaMon publishes the alternative outdoor sensor (TOP108). Without that entity, only commands that need these settings count.

### Changed

- **Setup screens and repair messages in Dutch, German, French, Polish and Danish** (asked by Dylantje2 on Tweakers): until now only the panel was translated. They follow Home Assistant's own language. Some details filled in by HeishaOpt, such as the reason in a warning, are still in English.
- **Frequency logs:** a second frequency report of the same split K 7 kW (#106, WH-UDZ07KE5) as round FR9 of the K log: 812 hours, with the same lowest and highest frequencies as the first (#20). Readings only: the limits are not changed.

## [2026.12.0b41] - 2026-12-23

One important fix: HeishaOpt did not remember the past sun, so the House model could not learn from it. This is meant to be the last beta before the stable release. If you see anything odd, please report it.

### Fixed

- **Past sun missing, on the graph and in the House model:** Open-Meteo's sun was not stored in HeishaOpt's weather history, in every 2026.12.0 beta. The *Weather* tab therefore showed no past sun, and the nightly fit learned nothing about how much the sun warms your house. HeishaOpt now stores it, and fetches the sun of the last 92 days once after this update. The House model includes the sun from the next nightly fit (03:35), so your plans can change a little on sunny days.

## [2026.12.0b40] - 2026-12-22

The last beta before the stable release: small fixes only. If you see anything odd, please report it.

### Fixed

- **Costs: the week and month buttons did nothing** (reported by Dylantje2 on Tweakers): they now switch the graphs at once.
- **Two texts that stayed in English:** the water sensors' calibration on *What it learned* and *No pump calibration yet*, now in every panel language.
- **Energy flows:** a December detail was cut off at the top of the drawing on a wide screen.
- **Water sensor correction wrongly not used** (#100, reported by rudibes): HeishaOpt checks its correction of the water sensors against the condensing temperature, but also did so during a start, a stop or just after a hot-water run, when the outlet says nothing about the sensors. It could then refuse a correct correction. The check now looks only at steady heating.

### Changed

- **Energy flows:** *Wind* and *Walls* stand next to the house, one below the other, instead of across its roof and wall (on a phone they stay inside).
- **Energy flows:** the heat exchanger's name and temperature stand above it instead of across its edge, and the evaporator has its name too.
- **Settings → Advanced → Pump:** *Calibrate the pump* shows when the last calibration was.
- **Pump on the H series** (#103, reported by Dylantje): *Calibrate the pump* and *Steer the pump duty* now explain that these heat pumps set the pump speed themselves, so the max pump duty is probably only an upper limit. A calibration that stops for this reason says so. The steering itself is not changed.
- **Frequency logs:** a split J 7 kW owner's frequency report (#102, WH-UD07JE5) as round FR2 of the JS log: 1167 hours with frost down to −12 °C. The minimum is 19.5 Hz from −3 °C up, 24.5 Hz at −4 to −6 °C and 33.5 Hz at −9 and −10 °C. Readings only: the limits are not changed.
- **Frequency logs:** a split J 9 kW owner's frequency report (#104, WH-UD09JE5) as round FR3 of the JS log: the highest frequency was 73.5 Hz at −9 to −4 °C, about 70 Hz up to +4 °C and 63.5 Hz above that, with two short readings of 97 to 98.5 Hz at −11 and −12 °C. Readings only: the limits are not changed.

## [2026.12.0b39] - 2026-12-22

One important fix: HeishaOpt could stop the heat pump 15 minutes after a start, again and again, mainly with underfloor heating. If you saw very short runs, please update and report whether they are gone. The first start after this update does one full fit.

### Fixed

- **Very short runs with underfloor heating** (#101, reported by PimButton): HeishaOpt started the heat pump for a run of hours and switched it off after 15 minutes, every hour again. After a start the water at the heat pump is hot long before the floor is, but the plan took the measured water as heat already stored in the whole floor: 3.8 kWh where the heat pump had delivered 1.1 kWh. So the next plan, a quarter of an hour later, stopped the run. The plan now follows the heat that was really delivered and moves only slowly to the measured water temperature. Systems with little water and mass, such as radiators, hardly change.

## [2026.12.0b38] - 2026-12-22

The last beta before the first stable version, 2026.12.0. Only two small display changes since b37. If you notice anything wrong, please report it on GitHub. The first start after this update does one full fit.

### Changed

- **Energy flows: heat, electricity and air with two decimals** (asked by ErikVers on Tweakers); one decimal looked like Panasonic's own estimate in steps of 200 W. The *Flow* box no longer covers the heat.
- **The heating curve graph scales by itself** (asked by TheAlBundy on Tweakers): the water axis follows the curves and points instead of always reaching 40 °C, so a low curve for underfloor heating is easier to read.
- **Frequency logs:** a second K 5 kW owner's frequency report (#98, WH-UDZ05KE5) as round FR8 of the K log: 182 hours with frost down to −12 °C. The minimum of 19.5 Hz is confirmed from −3 °C up; from −7 to −4 °C the unit stayed at 24.5 Hz or higher. Readings only: the limits are not changed.

## [2026.12.0b37] - 2026-12-22

Three fixes. The important one: with zone 1 on a room thermostat, HeishaOpt no longer sends its water target, which the heat pump would have read as the wanted room temperature. If yours is set that way, update before you switch the Mode to `on`. The first start after this update does one full fit.

### Fixed

- **False warning about the electricity sensor after hot water** (#91, reported by rudibes): the warning *the electricity sensor reads 0 W while the compressor runs* also counted hot-water runs, when a sensor for heating only (HeishaMon's *Heat power consumption*) rightly reads 0. Those minutes no longer count.
- **No water target to a room thermostat** (reported by rube on Tweakers): when zone 1 of the heat pump runs on its internal thermostat or a room thermistor, the value HeishaOpt sends is the wanted *room* temperature, so mode `on` could have asked for a room of 38 °C. HeishaOpt now reads the zone 1 sensor setting (HeishaMon's TOP111), does not send the water target then, does not install its HeishaMon rules, and shows a repair notice that says what to change.
- **Electricity missing in the overview with a kWh meter** (#92, reported by rvdgaag): the chip at the top and the live *Energy flows* diagram showed no electricity, outdoor air or COP when the electricity sensor counts kWh. They now show the power HeishaOpt works out from the meter. Only the display was wrong: the plan and the steering already used it.

### Changed

- **Frequency logs:** an L 7 kW owner's frequency report (#90, WH-WDG07LE5) as round FR3 of the L log: 760 hours from −10 to +18 °C. The minimum is 19.5 Hz from 0 to 13 °C, as the limits already say. Readings only: the limits are not changed.
- **Frequency logs:** the per-minute history of a T-CAP H 9 kW owner (#93, WH-UX09HE5) as round FR6 of the TCHS log: the same week as round FR4, checked from the raw data, with the same stable minimum of 22 Hz from 6 to 13 °C.
- **Frequency logs:** a second 5H owner's frequency report (#94, WH-MDC05H3E5) as round FR6 of the 5H log: 2520 hours that confirm the 17.5 Hz minimum above 5 °C and stay within the maxima. Readings only: the limits are not changed.

## [2026.12.0b36] - 2026-12-22

The panel speaks Danish. Nothing else changed since b35; the first start after this update does one full fit.

### Added

- **The panel in Danish:** it follows Home Assistant's language, or choose *Dansk* under Settings → Advanced → Panel → Language. The setup screens and entity names stay in English. Corrections from native speakers are welcome as a GitHub issue.

## [2026.12.0b35] - 2026-12-22

The panel speaks Polish, amounts in złoty and crowns are written the right way round, and the panel says so when it is waiting for Home Assistant instead of staying black. The first start after this update does one full fit.

### Added

- **The panel in Polish:** it follows Home Assistant's language, or choose *Polski* under Settings → Advanced → Panel → Language. As with the other languages, the setup screens and entity names stay in English. Corrections from native speakers are welcome as a GitHub issue.

### Fixed

- **Złoty and crowns after the amount:** with PLN, SEK, NOK, DKK or CZK as Home Assistant's currency the panel wrote *zł1.29*; it now writes *1.29 zł*, and *1.29 zł/kWh* for a price.
- **A black panel while Home Assistant is busy** (Dylantje2 on Tweakers): when Home Assistant did not answer, e.g. while HeishaOpt was reloading, the panel stayed empty or showed *([object Object])*. It now says that it is waiting and why, and fills in by itself once there is an answer.
- **Why this plan, while the room is still too cold** (seen in a screenshot by Dylantje2 on Tweakers): it called the lower edge of the free band the comfort target, and said *0.0 °C above its lower limit* when the room was below it. It now says that the room is below its free band and being warmed up, and by how much.
- **Installing HeishaOpt's rules on HeishaMon, in your language:** the confirmation and the result were always in English; they are now in Dutch, German and French too, and say to press *Install* when HeishaMon has no rules yet.

## [2026.12.0b34] - 2026-12-22

Much less load on Home Assistant while HeishaOpt learns your house, which should end the freezes on small hardware, and learning now happens at night. The first start after this update still does one full fit.

### Fixed

- **Home Assistant froze during a fit** (#80, reported by wouxy): on small hardware (a Home Assistant Green) Home Assistant could stop responding for minutes while HeishaOpt learned from the history. The history is now processed outside Home Assistant's main loop. Correcting the flow sensor's zero, by far the slowest part when the pump had stood still all summer, takes a fraction of the time (6 s → 0.1 s on a PC), with the same result.
- **No new fit at every restart or changed setting** (#80): each start and reload ran a full fit. HeishaOpt now keeps the last fit when it is less than 24 hours old and was made with the same sensors, heat pump, HeishaOpt version and fit settings, so the first plan is there sooner too. After an update it still fits once.
- **Energy flows after a restart or update:** the house could stay empty for minutes, because the panel fetched its data before the room temperature and the plan were in. It now fetches again every minute until they are, and says *Waiting for the first values after the restart…* meanwhile.

### Changed

- **The daily fit runs at night:** learning your house now happens every night at 03:35 instead of when the next day's prices come in. Home Assistant is quiet then and the past day is complete. New installs get their first applied fit the first night instead of the next afternoon. If the night was missed, it runs at the next start or once the last fit is 36 hours old. *Learn now* still does it at once.
- **Frequency logs:** the T-CAP H 9 kW report of #65 (round FR3): its flat 47.5 Hz maximum most likely comes from quiet mode, which the owner uses; noted so it is not taken for the unit's own maximum. The limits are not changed.
- **Frequency logs:** an H Series 3 kW split owner's hot-water run (#86, WH-UD03HE5) as round FR2 of the H split log: 41.5 to 53.5 Hz in steps that rise with the water temperature. Readings only: the limits are not changed.
- **Frequency logs:** a T-CAP H 9 kW owner's start measurement (Tweakers, WH-UX09HE5) as round FR5 of the T-CAP H split log: about 12 minutes at 33–34 Hz at 4 °C, 24 Hz from 5 °C. Readings only: the limits are not changed.

## [2026.12.0b33] - 2026-12-21

The safety net on HeishaMon sends the right water temperature again. **If you have HeishaOpt's rules on HeishaMon, install them once more after updating** (Settings → Advanced → HeishaMon rules).

### Fixed

- **The fallback on HeishaMon sent the wrong water temperature** (#52; mode `on` with HeishaOpt's rules on HeishaMon): when HeishaOpt or Home Assistant is silent for 3 hours, the rules follow a heating curve. They read it from the heat pump's four curve values, but in direct mode one of those is the water target itself, so every target the fallback sent changed its own curve. With *Set the heating curve* on, the water crept up to the coldest day's temperature within hours (e.g. 40 °C instead of 32 °C at +7 °C); with it off, it could stay far too low in frost. The rules now hold HeishaOpt's own curve as numbers, never above *Max flow temperature*. **If you have HeishaOpt's rules on HeishaMon, install them once more** (Settings → Advanced → HeishaMon rules); a repair notice tells you. After that it only asks again when the curve has moved 2 K or more. The defrost guard is the same, so the alternative-sensor boost stays on.
- **Energy tax default** (reported by Dylantje2 on Tweakers): the default was the Dutch energy tax of 2025, 0.1016 per kWh, labelled 2026; it is now 2026's 0.0916 per kWh (without VAT). Only new installs take the default: an existing install keeps its own value, so check *Energy tax* under *Settings → Devices & services → HeishaOpt → Reconfigure*. With a price that already includes tax and VAT it only counts in the hours after the known prices, with the Dutch price forecast.

### Changed

- **Frequency logs:** a T-CAP K 9 kW owner's frequency report (#84, WH-UXZ09KE8) as round FR2 of the T-CAP K log, the first readings of this Series. The minimum is 19.5 Hz from +5 to +9 °C and about 34.5 Hz from 0 to +2 °C. Readings only: the limits are not changed.
- **Frequency logs:** a T-CAP H 9 kW owner's frequency data (Tweakers, WH-UX09HE5) as round FR4 of the T-CAP H split log. The stable minimum is 22 Hz from 6 to 13 °C. Readings only: the limits are not changed.

## [2026.12.0b32] - 2026-12-21

The plan shows what the heat pump does while *Min on time* holds it on, and no COP while the compressor is off.

### Fixed

- **Plan shows off while the heat pump is held on** (#83, reported by rvdgaag): every new plan assumed a running compressor had already done its *Min on time*, so with 60 minutes min on the plan showed *off* from 15 minutes into a run while the steering kept the heat pump on at minimum load. The plan now starts from how long the current run (or stop) has lasted, so it shows what the heat pump does, and its room and cost predictions for those steps are right.
- **COP while the compressor is off** (#70, idea by tinustiet): *COP now* showed a value for up to 15 minutes after the compressor stopped, from the pump moving the remaining warm water. It now shows nothing while the compressor is off, so the COP chart has a gap there and the chip shows *COP –*; a new run starts a new 15-minute window.

### Changed

- **Frequency logs:** an M 9 kW owner's frequency report (#78, WH-WXG09ME8) as round FR1 of the M log. The minimum is about 16.5 Hz in mild weather. Readings only: the M Series is not supported yet.

## [2026.12.0b31] - 2026-12-21

No more Home Assistant freezes every 30 seconds on small hardware, and the heat pump's heating curve the right way round.

### Fixed

- **Home Assistant freezing every 30 seconds** (#80, found and analysed by wouxy): the heat balance on *What it learned* takes seconds to compute, and its 15-minute cache never matched, because it was keyed on a copy that is new with every update. So it ran with every update of the *Fit status* sensor, in Home Assistant's event loop: about 8 seconds every 30 seconds on a Home Assistant Green. The cache now goes by what the balance depends on, and the calculation runs in the background; the sensor shows the previous balance until the new one is ready.
- **Heating curve** (#52): HeishaMon's *Target_High* is the water at *Outside_Low* (the cold point), not at *Outside_High*. The panel drew a compensation curve upside down (48 °C at −11 °C shown as 35 °C), and in mode `on` with *Set the heating curve* HeishaOpt wrote it the wrong way round on a unit in compensation mode. The panel now draws the higher water temperature at the lower outdoor temperature whatever the names say, and writes the cold point to *Target_High* in compensation mode. In direct mode nothing changes: *Target_High* is the steering's water target, so the cold point's water stays in *Target_Low*, where the fallback rules find it. If you ran mode `on` on the compensation curve, check your curve on the remote.

## [2026.12.0b30] - 2026-12-21

A pump calibration that starts at once and takes about 15 minutes, HeishaMon's pump flow rate mode, an honest unit map comparison at the lowest frequency, a water sensor recalibration seen the same day, and smooth scrolling in Safari.

### Fixed

- **Panel in Safari (Mac, iPhone, iPad):** the page no longer jumps or bounces while scrolling: native scrolling, and the panel no longer rebuilds parts of the page on every update (#35; PR #68 by PimButton).
- **Pump calibration** (#72): it starts at once and takes about 15 minutes: HeishaOpt turns the compressor off itself (the panel asks first) instead of waiting for a long planned off block, and holds each duty about a minute instead of almost four. A chip shows its progress. It stops after 4 duties when the pump does not follow the duty, and says why. The power curve stays the one an earlier calibration measured, else the pump's electricity comes from the history fit. Every duty it sends is in the write log.
- **Unit map vs measured:** below the map's lowest frequency the comparison no longer extrapolates: a unit at its floor that gives less heat than the map is compared at that floor (#67: the panel showed 15.8 Hz on a 19.5 Hz map, and the model report −22 % electricity). The panel and the Model report now also give the map's heat at the measured frequency against the measured heat (`heat_mae_pct`, `heat_bias_pct`).
- **Water sensor correction:** after the water sensors were recalibrated on the heat pump, HeishaOpt kept correcting the old offset for days (#71). A change is now seen when a day's estimate is more than 0.4 K (was 0.7 K) from the median of the days before it, not only from the day before, so a recalibration late in a day is picked up the next day.

### Added

- **Pump flow rate mode** (#72): HeishaMon's TOP106 / SET42 (J series) is read. In *DeltaT* the unit runs the pump itself and the max pump duty only caps it; the panel then offers *Switch the pump to maximum duty mode* (one press after a confirmation, written to the write log).
- **Panel:** the HeishaOpt version next to the logo in the header, so you see at a glance which version runs.
- **Pump: maximum flow while heating** (Settings → Advanced → Pump, 0 by default: no limit). With *Steer the pump duty* on, the pump steering never sets a duty above this flow while heating, for example when a high flow makes radiators noisy (#66). The minimum flow wins if the two clash; hot water and defrost keep your own duty.

### Changed

- **Frequency logs:** a split K 7 kW owner's second frequency report (#22), now with the hot-water hours left out, as round FR7 of the K log. Readings only: the K limits are not changed.
- **Frequency logs:** a T-CAP H 9 kW split owner's frequency report (#65, WH-UX09HE8) as round FR3 of the TCHS log. The maximum is flat at 47.5 Hz from −4 to +4 °C, likely a capacity limit set on the unit (asked). Readings only: the limits are not changed.
- **Frequency logs:** an L 7 kW monoblock owner's frequency report (#69, WH-WDG07LE5) as round FR2 of the L log. The minimum is flat at 19.5 Hz from −2 to +11 °C. Readings only: the limits are not changed.

## [2026.12.0b29] - 2026-12-21

Underfloor heating that the Water loop model now accepts, Energy flows that no longer overstates the heat into the house before the emitters are learned, and the time at the cursor in the graphs.

### Fixed

- **Water loop model with underfloor heating:** the logical range for the emitters now starts at a mean water 2 K above the room at the design heat (was 5 K). A large underfloor heating gives its heat at a few kelvin, and its fitted emitter law was thrown out as "outside" the range, so the House model fell back on the measured heat (#64).
- **Energy flows, Emitters now:** until the Water loop model has learned the emitter law (or when its fit is not used), the arrow shows the measured house heat power, as the plan uses, instead of a default emitter law that could show several times the heat made.
- **Weather tab:** the zoom bar (4 h, 24 h, 48 h plan) shows there too, as on the other tabs with time graphs.

### Changed

- **Time graphs:** the time under the cursor now shows at the cursor itself, along the bottom of every time graph, not only at the top right (thanks for the tip on Tweakers).

## [2026.12.0b28] - 2026-12-21

A small fix to Energy flows' seasonal touches, spotted on Tweakers.

### Fixed

- **Energy flows' seasonal touches:** a drawing detail put the right way round (thanks for spotting it on Tweakers).

## [2026.12.0b27] - 2026-12-21

Resume steering after a pause, with the pause length as a setting (#60); the water loop in Energy flows as Panasonic pipes it, with the tank in the house; a hot-water tank only when HeishaMon says Installed (#39); new frequency limits for the J 9 kW (#53) and the split J 5 kW (#58, #62); fixes for #54 and #55; and a few seasonal touches.

### Changed

- **Split J 5 kW (WH-UD05JE5): a higher maximum in mild weather**, from a frequency report ([#58](https://github.com/Heronimonimo/HeishaOpt/issues/58), hot-water hours left out): 61.5 Hz from +5 to +9 °C and 57.5 Hz warmer (was 55 Hz above +4 °C). The colder maxima stay as the fit gives them until a report reaches them.
- **Split J 5 kW (WH-UD05JE5): a lower minimum, 13.5 Hz** instead of 15 Hz, from a second owner's frequency report ([#62](https://github.com/Heronimonimo/HeishaOpt/issues/62), round FR3 of the JS5 log: lowest hourly means 13.4-13.5 Hz from +8 to +20 °C over 1950 running hours), so the plan can run the unit lower in mild weather.
- **Energy flows: the water loop as Panasonic pipes it.** The pump sits on the return before the condenser, and the Flow, Return and Pump flow values are on the shared pipe where HeishaMon measures them. Only after that does the three-way valve split the water to the house or to the tank. The tank has its own flow and return pipes: they flow, and the house pipes stand still, while the valve is on the tank. The tank sits in the house with a coil through it, and the three-way valve is an arrow pointing to the house or to the tank. The tank temperature is always shown next to the tank, and the tank fills pink while it is heated (it stayed empty before).
- **J 9 kW: the maximum frequency from −3 to +4 °C is 76.5 Hz** (was 78.5 Hz): a frequency report ([#53](https://github.com/Heronimonimo/HeishaOpt/issues/53)) shows the unit holding 76.5 Hz at every outdoor reading from −4 to +3 °C, matching an older forum report of 77 Hz. The plan no longer counts on 2 Hz the unit does not give there; the steps colder (88.5 Hz from −4 °C, 98.5 Hz from −11 °C) and warmer are unchanged.

### Fixed

- **A hot-water tank only when HeishaMon says Installed** ([#39](https://github.com/Heronimonimo/HeishaOpt/issues/39)): HeishaOpt now sees a tank only when HeishaMon's *DHW installed* (TOP100) says *Installed*. Before, an unknown, disabled or missing TOP100 counted as "maybe a tank": the panel drew one and the setup kept filling in the tank sensors after they were cleared. Now those cases mean no tank, and the setup says why. **With a tank on the heat pump, enable the *DHW installed* entity in Home Assistant**, or the tank and Plan hot water stay hidden.
- **No deprecation warning in Home Assistant 2026.12+** ([#55](https://github.com/Heronimonimo/HeishaOpt/issues/55)): the HeishaMon device's entry is read the new way (a device has one entry); the old way, which stops working in Home Assistant 2027.10, only on older versions.
- **No more "changed by someone else" pause for our own water target** ([#54](https://github.com/Heronimonimo/HeishaOpt/issues/54)): when the heat pump showed an earlier target of ours (two writes seconds apart, the first landing late), HeishaOpt noted it as its own, but 15 minutes later compared it with the last value it had sent and paused steering for 2 hours. A target recognised as ours now stays ours.

### Added

- Energy flows gets a few seasonal touches, by the date of the hour shown: lights along the roof from 1 to 26 December (with Santa and his reindeer crossing the sky when Animate is on), fireworks on 31 December and 1 January, a heart-shaped room on 14 February, and Easter eggs from the Saturday before Easter to Easter Monday (with a hopping bunny when Animate is on).
- **Resume steering** ([#60](https://github.com/Heronimonimo/HeishaOpt/issues/60)): when someone else changes a value HeishaOpt steers, the pause can now be ended at once: a *Resume steering* chip next to the paused Steering chip, a row under Settings → Controller and a button entity. The pause length is a setting, *Pause after a change by someone else*, **1 hour by default** (was a fixed 2 hours).
- **Frequency logs:** a split J 5 kW owner's frequency report ([#58](https://github.com/Heronimonimo/HeishaOpt/issues/58)) as round FR1 of the JS5 log: lowest hourly means 15.5 Hz at +9 to +11 °C (the 15 Hz minimum assumed), highest 61.6 Hz at +7 °C, above the 55 Hz assumed warmer than +4 °C if those were heating hours (asked). The limits are not changed.
- **Frequency logs:** a J 9 kW owner's frequency report ([#53](https://github.com/Heronimonimo/HeishaOpt/issues/53)) as round FR6 of the J log: about 76.5 Hz held at outdoor readings of −4 to +3 °C, the basis for the 76.5 Hz maximum under Changed.

## [2026.12.0b26] - 2026-12-20

Fixes: no more scroll jump in Safari and the Home Assistant app on iPhone (#35), the past hours back in the sun, wind and humidity graphs, the flow sensor's zero only from a real stop (#50), and no repeated "an earlier value of ours" lines in the steering log.

### Fixed

- **The flow sensor's zero is only taken when the water has really stopped** ([#50](https://github.com/Heronimonimo/HeishaOpt/issues/50)): a zero was recorded whenever the pump speed and the compressor read 0, without looking at the flow itself. On one unit the pump speed read 0 while 20.8 l/min still flowed; that reading became the zero, and the corrected flow (and the heat from flow × ΔT) read 0 until the next pump stop. Now zero samples are taken only while the flow itself reads below 3 l/min (`flow_zero.max_lpm`), the minute's settle counts from the first such reading, and a zero of 3 l/min or more (live, from history or restored after a restart) is refused, keeping the last accepted one. Real sensor drift (the developer's crept to 1.56 l/min) is still corrected. Refused zeros are listed in the pump info and the diagnostics (`flow_sensor.rejected_zeros`).
- **The steering log no longer repeats "an earlier value of ours" at every check:** when the heat pump showed an earlier water target of HeishaOpt's that the plan wanted again, nothing was sent, but the same line was logged every few seconds (8 times in a minute on one unit), which looked like a burst of writes. It is now noted once per value, and no longer says "sent again" (nothing needs sending when the value is the one wanted).
- **The sun, wind and humidity graphs show the past hours again** (Weather tab and Explore): since the inputs became Open-Meteo only (2026.12.0b1, when the weather sensors went) they showed the forecast alone. The past hours now come from the Open-Meteo history HeishaOpt already keeps (grey), the forecast stays blue.
- **The panel no longer jumps up while scrolling in Safari** ([#35](https://github.com/Heronimonimo/HeishaOpt/issues/35)): on iOS (also in the Home Assistant app) the view kept jumping back, on Settings to *Comfort*, every few seconds. Safari keeps no scroll position when the content changes, as Chrome does, and the panel updates its values every few seconds. A jump up that no touch, wheel or key caused, just after such an update, is now put back.

### Added

- **Frequency logs:** an Aquarea EcoFleX owner's frequency report ([#49](https://github.com/Heronimonimo/HeishaOpt/issues/49)) in a log of its own (`frequency_log/EF.yaml`, round FR1): the EcoFleX shares one compressor between the hot-water unit and an air-to-air unit, so it is not a J. A unit without a Model yet can now have a log like this, with readings only.

## [2026.12.0b25] - 2026-12-20

Fixes: no 65 Hz spike when the outlet temperature moves fast (#47), Heater on outdoor temp no longer resent all day (#48), the error banner goes when the error is gone (#45), and a clear notice for sensors without statistics (#43).

### Fixed

- **No more 65 Hz spike when the outlet temperature moves fast** ([#47](https://github.com/Heronimonimo/HeishaOpt/issues/47)): a target aimed at the heat pump's once-a-minute check was chosen at one outlet temperature and kept until after the check. On an L 9 kW the outlet fell 0.75 K in 23 seconds, so +3.0 K became +3.75 K at the check: the heat pump took its fast route (a short jump to 65 Hz), HeishaOpt lost the timing of the checks and searched for it again with a write every 20-30 seconds, and the next push down ended 4 K below the outlet, which stopped the compressor. A target is now pulled back as soon as the outlet runs away from it: never 3.5 K or more above the lowest outlet of the last minute, and never more than 3.5 K below the highest.
- **"Heater on outdoor temp" is no longer resent all day** ([#48](https://github.com/Heronimonimo/HeishaOpt/issues/48)): while the backup heater is steered, HeishaOpt sets it to its highest (20 °C) so the heat pump's outdoor rule never blocks the heater. A unit that kept showing 19 got 20 resent every 5 minutes. A setting within 1 K of the highest (or of the entity's own maximum) is now left as it is, and a value the heat pump does not take is tried 3 times, then once a day.
- **The heat-pump error banner goes when the error is gone** ([#45](https://github.com/Heronimonimo/HeishaOpt/issues/45)): a new error showed for 24 hours, even after HeishaMon reported "No error" again. The banner and the Repair now go as soon as it does; the error stays in the history as cleared.
- **Sensors without statistics are now clear** ([#43](https://github.com/Heronimonimo/HeishaOpt/issues/43)): when a chosen sensor has no long-term statistics in Home Assistant (no `state_class`), the fits cannot read its history: without the room temperature the House model found "0 usable hours" and the plan kept its old values. The note on it stood at the end of the fit's message, where the panel cut it off. It is now first in the message, the panel shows a warning with the sensors under *What it learned*, and a Repair lists them with their role and how to fix it (an error when the room, outdoor or heat sensor is one of them). It goes away at the first fit that reads them all.

## [2026.12.0b24] - 2026-12-20

Weather in Energy flows (#32): clouds, rain, snow on the roof and the ground, fog and frost over the house, the moon at night, with a button to turn it off. And no double write just after a start or reload.

### Added

- **Weather in Energy flows** ([#32](https://github.com/Heronimonimo/HeishaOpt/issues/32)): each hour shows Open-Meteo's weather over the house: clouds, rain or snow slanted by the wind, the snow lying on the roof and the ground (by Open-Meteo's snow depth, so it stays after the snowfall until it melts), fog, a flash in a thunderstorm, and frost on the outdoor unit when the air is near 0 °C and wet (the weather of defrosts). Below the horizon the sun is gone and the moon shows. It moves with *Animate*, and stands still with reduced motion; the *Weather* button next to it turns it off (kept per browser). Open-Meteo is asked for six more hourly values in the same request (the weather code, rain, snowfall, cloud cover, visibility and snow depth); they are kept for 30 hours and used only for the drawing, not by the plan.

### Fixed

- Just after a start or reload, frequency steering no longer writes one flow target in between while the frequency reading is not there yet (a 5H wrote 30, 33, 30 within 3 seconds).

## [2026.12.0b23] - 2026-12-20

Diagnostics for an issue: one button in the panel (Contribute) saves the last 7 days, including every value HeishaOpt sent, to attach to a Bug report. Fewer writes while the check clock is unknown (after a reload, or hours at one speed), no false 2-hour pause for HeishaOpt's own earlier value, and the Glycol share only with glycol.

### Added

- **Diagnostics for an issue** (panel, Contribute): one button saves the last 7 days as one file (`.json.gz`) to attach to a Bug report: the 5-minute history of the sensors HeishaOpt reads (counters such as kWh meters and operating hours as their change per 5 minutes), the state changes of the sources without one (defrost, three-way valve, the water target on the heat pump, the switches), the prices HeishaOpt logged, the current plan, every water target and other value it sent (or would have sent, in shadow) with the second and the steering's reason, its starts, stops and pauses, and the diagnostics. It then opens a prefilled Bug report (version, Model, mode, health). GitHub takes no file through a link, so you attach it yourself; nothing is sent anywhere else. No location, no HeishaMon address, no entity names (each replaced by its role, such as `<room>`). The values sent are now kept for 7 days (in their own store file, through a restart), where the panel kept only the last 30 until the next reload.

### Fixed

- **Steering, writes while the check clock is unknown** (after a reload, or hours at one speed): the search for the heat pump's once-a-minute check sent its target and went back to the hold every 90 seconds for as long as no frequency step showed, and with a jumpy outlet reading even faster (a 5H after two reloads: 30 and 32 °C in and out five times in a minute). The clock is now learned when a move is needed: one target, kept until its step shows (up, clear of the fast route; down, within the stop rule). A down search that shows no step means the heat pump goes no lower now, and that frequency is held for 30 minutes. A reload or Reconfigure hands the learned clock straight to the restarted steering. Simulated with a heat pump that does not step: 40 writes in 30 minutes became 1 going up and 2 going down; the usual moves are unchanged.
- **Steering, a false "changed by someone else"**: the heat pump showing an earlier value of HeishaOpt's own (a write that landed late, or the last one lost) paused the steering for 2 hours. A value HeishaOpt sent in the last 15 minutes now counts as its own: it sends its current value again.
- **Panel, Glycol share:** the setting showed also with *Heating liquid* on water, where it does nothing. It now shows only with glycol (chosen, or *auto* with HeishaMon reporting glycol).

## [2026.12.0b22] - 2026-12-20

Fewer writes at minimum load (#29), and panel fixes: no more jump to the top, *Emitters* instead of radiators, an over-full heat store shown as such, the alternative outdoor sensor tile only with the sensor in use.

### Fixed

- **Fewer writes at minimum load** (#29): when the heat pump's own minimum frequency is above the model's (it varies with the conditions), HeishaOpt aimed lower at every check, wrote the target out and back each minute and raised the *many writes* warning (63 an hour at night on a 5H). Two aims without a step now take the frequency it holds as its minimum for half an hour: in the simulation ~50 writes an hour became ~3. On the way down to the minimum it holds one target that may stay between checks (the *edge hold*) instead of a deeper one written in and out around every check, and the minimum-load hold stays over a wider range: ~13 % fewer writes in the descent, about a minute slower to the minimum.
- **Panel:** it no longer jumps back to the top when a new plan or fit comes in. Its graphs were emptied before being redrawn, so the page got shorter for a moment and the scroll position went up with it; a graph now keeps its height while it is redrawn.
- **Panel, the house as a heat store:** when the walls and floors are warmer than the upper limit (after a warm spell, or a fit on unusual days), it showed a content above the store's size, such as "245 of 38 kWh". It now says *Over full* (or *Empty* below the lower limit), with a line on what that means.
- **Panel, alternative outdoor sensor:** without *Use the alternative outdoor sensor* switched on, *What the heat pump does now* showed a tile for it with "unknown · not used: switch on …" in English. That tile now only shows with the sensor in use, and the weather graph's *Heat pump outdoor sensor* no longer says it reads lower with the sensor on.
- **Panel, emitters instead of radiators:** the tile *Radiators max*, the chip *Radiator heat* and the texts around them said radiators, also for underfloor heating and fancoils. They now say *Emitters* (Dutch *Afgifte*, German *Heizflächen*, French *Émetteurs*), as the rest of the panel already did.
- **Panel, Why this plan:** the next *Off* reads "45 min off: the house runs on its stored heat." (the Dutch was clumsy).

## [2026.12.0b21] - 2026-12-19

The backup heater's power measured: with its own meter (a new optional source, such as HeishaMon's second S0), else with your electricity meter while the compressor stands still, else *~* the setting.

### Added

- **Backup heater power:** a new optional source for a meter on the backup heater alone (such as HeishaMon's second S0 meter). Without one, the heater is measured with your own electricity meter while the compressor stands still; otherwise it stays *~* the setting. A heater that HeishaMon reports on while the meter shows it draws nothing is no longer drawn. Energy flows says which it is; the backup heater steering checks the power limit with the measured value; and the live COP is the heat pump's own (a metered heater comes off; estimated-only minutes are left out).

## [2026.12.0b20] - 2026-12-19

Two fixes: sources found automatically are now ones that work (no disabled entities or leftovers of an old HeishaMon device, which kept the sensor status on *Limited*), and Energy flows marks the backup heater's power as an estimate from the settings.

### Fixed

- **Sources found automatically:** of several matching HeishaMon entities HeishaOpt now takes one that is enabled and has a value, not a leftover of an old HeishaMon device that has been unavailable since; an optional source that is disabled in Home Assistant is no longer filled in. Before, an empty field in Reconfigure kept picking them, and the sensor status stayed *Limited* naming them.
- **Energy flows:** the backup heater's power is marked as an estimate (*~3 kW*): it is the *Backup heater power* setting, not a measurement; the tooltip says your electricity meter shows what it really draws.

## [2026.12.0b19] - 2026-12-19

The panel now also speaks French, and the install steps follow Home Assistant 2026.11, where HACS is built in as the Marketplace. Also: the setup is clearer about a second heat source versus other heat sources, an EDF Tempo example for French users and a Feature request form on GitHub.

### Added

- **Panel in French:** *Français* as a fourth panel language next to English, Dutch and German, chosen by Home Assistant's own language or on the Settings tab. "5 min ago" and the like now follow each language's word order (*il y a 5 min*, *vor 5 min*).
- **Docs:** an example template sensor for EDF's Tempo tariff (France), built on the RTE Tempo integration's colours, in Setup → Sources.
- **Feature requests:** a *Feature request* form on GitHub's new-issue page, and a link to the open requests sorted by 👍, so anyone can add an idea or vote for one.

### Changed

- **Docs:** the install, beta, update and removal steps for the Marketplace, as HACS is built into Home Assistant from 2026.11 (Settings → Marketplace → *Add from link*); the HACS steps stay for 2026.10 and older.
- **Setup:** clearer about the two kinds of heat source: a *second heat source* is one HeishaOpt switches on and off (the plan chooses between it and the heat pump); a stove or fireplace you light yourself goes under *Other heat sources*, whose heat HeishaOpt only counts.
- **Frequency log:** a third J monobloc 5 kW report (#30) in the J frequency log as round FR5: a minimum of 19.0–19.5 Hz at every outdoor temperature, as the limits the 5 kW steers with, so they stay as they are.

## [2026.12.0b18] - 2026-12-19

The Now & plan tab opens with *Why this plan*, Energy flows shows much more of what is going on (the second heat source, other heat sources, the sun where it is, and animations), and HeishaOpt no longer pauses itself over and over when zone 1 follows the heat pump's own heating curve: it says so instead.

### Added

- **Why this plan:** the first card on *Now & plan* (above Energy flows), in three columns: what the plan does now and why, the house as a heat store, and the next change with the next hot water run; one line under them with the cheapest heating stretch, the most expensive hour and when the second heat source takes over. Prices per kWh.
- **Docs:** a Dutch glossary (*Woordenlijst*) and a German one (*Glossar*): the English terms of the docs and GitHub next to the panel's own words, each with a one-line meaning.
- **Energy flows:** more of what the heat pump and the house are doing, drawn as it happens:
  - the second heat source in its place: a gas boiler or electric element in the water loop, a pellet stove or airco straight into the room, coloured while on;
  - each other heat source with its own symbol and its heat into the room; one heating only its own room in a dashed box, without an arrow;
  - the tank's electric heater while it heats the tank, *Sterilising* during a sterilisation run, *Quiet* and *Powerful* mode (new optional HeishaMon sources TOP61, TOP69, TOP18, TOP17, found automatically);
  - the heat pump greyed while the compressor stands still;
  - the sun where it is in the sky for the hour shown (east left, west right, higher as it climbs), with its arrow into the room;
  - with *Animate* on: the fan and the pump turn with their speed, the refrigerant runs backwards in a defrost, a stove or boiler flame flickers, heaters glow and the wind's gusts move.

### Changed

- **Frequency log:** a second H monobloc 5 kW report (#27) in the 5H frequency log as round FR4: 92 Hz at −4 °C, 84.5–85 Hz from −3 to +4 °C, 63.6 Hz at +7 °C and a minimum of 17.3–17.4 Hz, the same as the limits the 5H steers with, so they stay as they are.
- **Frequency log:** a J monobloc 7 kW report (#26) in the J frequency log as round FR4: minimum 19.4 Hz, maximum at most about 50.5 Hz at every outdoor temperature, below the current limits, so the 7 kW's limits stay as they are.

### Fixed

- **Zone 1 on the heating curve:** HeishaOpt now reads HeishaMon's heating mode (TOP76). While zone 1 follows the heat pump's own curve (weather compensation), where the water temperature is a shift of the curve, it no longer sends a water temperature, the steering says *waiting (zone 1 not in direct mode)* and a repair notice explains it. Before, the value came back changed and the steering paused itself every 2 hours.

## [2026.12.0b17] - 2026-12-19

HeishaOpt now corrects for glycol in the heating loop (from HeishaMon's Liquid type), and the panel is tidier: fully translated, clearer about a limited sensor status or a paused steering, and without needless decimals.

### Added

- **Glycol in the heating loop.** HeishaOpt reads HeishaMon's *Liquid type* (TOP107) and, with glycol, corrects every heat it calculates from flow × ΔT for glycol's lower heat per litre (about 5 % at 30 %): the House model fit, the measured COP, the unit map's bias correction and the planned flow temperatures. Its own house heat recorded before is brought to the same factor in the fits. Settings → Advanced: *Heating liquid* (auto, water, glycol) and *Glycol share* (default 30 %). The Sensors info on the Heat pump tab says which liquid is used.

### Changed

- **Frequency log:** a J monobloc 5 kW report (#25, without a hot-water tank) in the J frequency log as round FR3: about 46.5 Hz maximum from −5 to +2 °C, about 34 Hz from +5 °C, minimum 19.4 Hz, in line with the forum readings.
- **Comfort target in steps of 0.1 °C** (was 0.01, so the field could show 21.19); a stored value is rounded to the step at the next start.

### Fixed

- **Panel: texts that stayed in English** in Dutch and German: tooltips and notes put together from parts were looked up as one (Energy flows and its house store and balance, the power limit, the pump calibration, the outdoor chart, other heat sources, the heat balance, the frequency check, the zoom hint).
- **Panel: "Sensor health: Reduced" without a reason.** When the only reason is a sensor that is unavailable, the notice now names it.
- **Energy flows: whole numbers without .0.** HeishaMon reads some sensors in whole degrees or Hz, so the diagram showed 41.0 °C; a whole number now shows as 41 °C, others keep their decimals.
- **Panel: why the steering is paused.** The Steering chip's hover says which value someone else changed, to what and when, and until when HeishaOpt waits.

## [2026.12.0b16] - 2026-12-18

The frequency report now leaves hot-water runs out by the 3-way valve and the tank temperature too, and says how it filtered them. If you shared a report before, please share it again.

### Fixed

- **Frequency report: hot-water hours could count as heating.** Hours were left out by the hot-water heat power only; without its history a hot-water run, which goes to the unit's top frequency in any weather, looked like a heating maximum (#20). The 3-way valve and the tank temperature now leave them out too, and the report says how hot water was filtered (`tank`, `hot_water`: by which signals, how many hours left out, how many none of them covered). The panel says so before you share when hours could not be checked.

## [2026.12.0b15] - 2026-12-18

Zonneplan's current electricity tariff sensor works now, the panel no longer jumps on iPhone, and HeishaOpt recognises one more split K 7 kW variant by itself.

### Added

- **A split K 7 kW variant recognised by itself** (WH-SDC0309K3E5 + WH-UDZ07KE5, model bytes `E2 D5 0B 08 95 02 D6 10 67 95`, not in HeishaMon's list yet; #20), and its owner's frequency report in the K frequency log (round FR5): about 80 Hz maximum from −1 to +4 °C, 19.5 Hz minimum from +8 °C. The K 7 kW still plans in `shadow`.

### Fixed

- **Zonneplan's current electricity tariff sensor** (`sensor.zonneplan_current_electricity_tariff`) gave no plan ("no price list found"): its prices are in `electricity_price`, which is read now (#24; fix by rvdgaag).
- **The panel kept jumping on iPhone** (Home Assistant app): the charts and the energy flows redrew on every height change, which changed the height again. They redraw on width changes only now.

### Changed

- **Frequency logs:** two more owners' frequency reports, a split K 7 kW (#22, round FR6) and a J 7 kW monobloc (#23, round FR2).

## [2026.12.0b14] - 2026-12-18

A stove (or other heat source) can now be set to heat only its own room: while it burns, the heat pump keeps heating the rest of the house instead of backing off because the living room is warm. After updating: set it per source under Reconfigure → More settings → Other heat sources → *Heats only its own room*.

### Added

- **A stove that heats only its own room** (Other heat sources → *Heats only its own room*, optionally below an outdoor temperature; ErikVers and phrancus on Tweakers). While it burns the plan leaves its heat out and starts from the lower of the room reading and the comfort target, so the heat pump keeps heating the rest of the house instead of backing off because the living room is warm. The building-mass estimate and the model bias hold, and the House model fit leaves those hours out. See [Using it → Other heat sources](https://heronimonimo.github.io/HeishaOpt/using-it/#other-heat-sources).

## [2026.12.0b13] - 2026-12-18

The K 5 kW (WH-UDZ05KE5, All-in-One and split) now steers: its frequency limits are set at every point, from an owner's report (#21) and Panasonic's step points. Every Model's maximum frequency now follows Panasonic's step pattern (changes at −4 and +4 °C), and the 5H's steps moved to those points. After updating: K 5 kW owners can switch Mode to *on* after a few days of sensible plans in *shadow* (zone 1 in direct mode).

### Changed

- **Panasonic's step pattern for the maximum frequency of every Model** (owner, 18 Dec 2026). The J, L and K units with known limits all change their maximum at an outdoor reading of −4 and +4 °C (and at −11 °C). A Model without steps of its own now uses that pattern from its grid values, instead of the warmer grid point's value between grid points: from −6 to −4 °C and at +3/+4 °C the plan counts on the higher maximum. This applies to the Models that plan in `shadow`; no new maps.
- **H monobloc 5 kW (WH-MDC05H3E5): its maximum steps at −4 and +4 °C** (were −3 and +6 °C), Panasonic's step points; the values stay 94 / 84.5 / 63.5 Hz and so do its grid points. At a reading of −3 and +5/+6 °C the maximum is now the lower one.
- **Every Model's steps at Panasonic's step points** (−11, −4, +4, +9 °C): the J 9 kW's step from 68.5 to 58.5 Hz moves from +10 to +9 °C, as on the L (only a reading of +10 °C changes: 58.5 Hz); the J 7/9 kW's −2 °C entries (the same value as the next step) are merged, and the split J's steps sit at −4 instead of −7 °C (the same values).
- **The K 5 kW (WH-UDZ05KE5, All-in-One and split) steers** (mode *on*): its frequency limits are set at every point (owner decision, 18 Dec 2026). Minimum 19.5 Hz; maximum 69.5 Hz up to −11 °C, 63.5 up to −4 °C, 53.5 up to +4 °C and 44.5 above, at Panasonic's step points as on the J and L. Measured by an owner ([#21](https://github.com/Heronimonimo/HeishaOpt/issues/21)): the minimum, the 53.5 Hz plateau and 63.5 Hz at −4 °C; 44.5 from another owner's 44 Hz at +8 °C; 69.5 is the fit's. The ones not measured are marked low confidence in the Model file; a report after a cold spell replaces them.

### Fixed

- **Model build: a Model's fitted cold maximum is capped only by its cold steps** (`fitted_max.known_cap`): with every step known, its warmest step (the mild-weather maximum) capped the cold band. The 5H's record in Fit round R1/B said 63.5 instead of its fitted 94 Hz (unused: its verified limits come first); the records are corrected.

## [2026.12.0b12] - 2026-12-18

For UK users: prices and costs in pounds, and Octopus Energy's half-hourly rates as the price source. Model *auto* now also recognises heat pumps that HeishaMon does not list yet, by reading their model bytes from MQTT (the K All-in-One 5 kW, the newer L All-in-One 9 kW and the revised split L 7 kW). The K 5 kW's frequency limits are verified in part from the first K frequency report, and a new docs page explains updating from 0.27. After updating: if you chose your Model by hand because it was not recognised, set it back to *auto*.

### Changed

- **K All-in-One / split 5 kW (WH-UDZ05KE5): frequency limits verified in part** from the first K frequency report ([#21](https://github.com/Heronimonimo/HeishaOpt/issues/21), 3703 running hours; Frequency log K, round FR4): the minimum 19.5 Hz at +2, +7 and +12 °C and the maximum 53.5 Hz at −2 and +2 °C (it was the fit's 54 Hz). The other grid points keep the proposed minimum and the fitted maximum, so the Model still runs in shadow mode; a report from a colder spell can complete it.

### Fixed

- **A Model that HeishaMon does not list yet is recognised by itself** (Model *auto*). The HeishaMon integration turns the 10 model bytes into a name from HeishaMon's own list, and for bytes not in that list its model sensor only reads *Unknown model for HeishaMon*: the bytes HeishaOpt's Model list knows (the K All-in-One 5 kW, the newer L All-in-One 9 kW and the revised split L 7 kW) never reached HeishaOpt (Tweakers, 18 Dec 2026). HeishaOpt now also listens to HeishaMon's model topic on MQTT (`<prefix>/main/Heat_Pump_Model`, the prefix from the HeishaMon integration's entry) and uses those bytes while the sensor says unknown; the sensor's name still wins whenever it has one (`heatpump/model_bytes.py`). Without MQTT in Home Assistant nothing changes. Choose *auto* again if you picked the Model by hand.

### Added

- **The pound and other currencies in the panel and the entities.** HeishaOpt shows prices and costs in Home Assistant's own currency (Settings → System → General → Currency; € when not set): the panel's texts, units and price axis (£ with pence for GBP), the cost and saving sensors and the price settings. Nothing is converted: the price sensor and the tariff are in that currency already. The setup's forms already did this. A price sensor in p/kWh is read as pence. The Dutch price forecast (stroomvoorspeller.nl) is used only with the euro.
- **Octopus Energy (UK) as the price source** (HACS [Octopus Energy](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy)): choose the import meter's *Current Rate* sensor; HeishaOpt reads the half-hourly rates from the same meter's *Current Day Rates* and *Next Day Rates* event entities (found by the meter, so a renamed entity still works), with VAT included. Agile, Go, Cosy, Flux and Tracker all plan on their real rates. Setup finds the sensor by itself (`ha/price_source.py`, `ha/discovery.py`).
- **Docs: Updating from 0.27**, a page for installs still on 0.27.0: the backup, refreshing HACS, what the update converts by itself, the repair issues to work through, and how to go back.
- **A revised split L 7 kW is recognised** (indoor unit WH-SDC0509L3E5, outdoor unit WH-WDG07LE5, model bytes `E2 D5 0B 34 99 83 92 0D 28 98`, proposed for HeishaMon's list in heishamon/HeishaMon#1162). It steers like every L.

## [2026.12.0b11] - 2026-12-18

Two heat pumps that HeishaMon does not list yet are in HeishaOpt's Model list: a K All-in-One 5 kW and a newer L All-in-One 9 kW. **Correction:** with this release they are not recognised by themselves yet, because the HeishaMon integration passes only "Unknown model for HeishaMon" on for them, not their model bytes; choose the Model by hand. The next beta reads the bytes from MQTT (see *Unreleased*). Updating from b10 needs no action.

### Added

- **A K All-in-One 5 kW that HeishaMon does not list yet is recognised** ([#17](https://github.com/Heronimonimo/HeishaOpt/issues/17): indoor unit WH-ADC0309K3E5, outdoor unit WH-UDZ05KE5, model bytes `E2 D5 0D 99 94 02 D6 0F 66 95`). Chosen by hand until the next beta (see the correction above).
- **A newer L All-in-One 9 kW is recognised** (indoor unit WH-ADC0509L3E5, outdoor unit WH-WDG09LE5, model bytes `E2 D5 0C 29 99 83 92 0D 29 98`: one byte differs from the one HeishaMon lists). It steers like every L. Chosen by hand until the next beta (see the correction above).

## [2026.12.0b10] - 2026-12-18

The 5 kW H monobloc (WH-MDC05H3E5) can now be steered, a warning tells you when your electricity sensor reads 0 W while the heat pump runs, and without hot water on your heat pump the panel no longer shows any. Updating from b9 needs no action; a 5H downloads its new map by itself.

### Added

- **The WH-MDC05H3E5 (5 kW H, monobloc) is steerable.** Its frequency limits are verified from a user's frequency report ([#16](https://github.com/Heronimonimo/HeishaOpt/issues/16): 17.5 Hz minimum; 94 Hz at −7 °C and colder, 84.5 Hz around 0 °C, 63.5 Hz from +7 °C), and its model is refitted on them (fit round R1, variant B2) with a new map, 2026.12.18-1.
- **A warning when the electricity sensor reads 0 W while the compressor runs.** HeishaMon's own consumption (*Heat Power Consumed*) is Panasonic's estimate in 200 W steps and reads 0 W at low load (an S0 meter beside it measured 215 W at 18 Hz), so the COP, the costs and the Model report came out wrong. When over the last 6 hours at least half of 30 or more running minutes read 0 W, the panel says so and points to an S0 or kWh meter in Reconfigure.
- **Graph legends show the values without hovering:** with the cursor off a graph, its legend shows the values now (the newest bar in the Costs graphs).
- **The Contribute tab and the README have a Ko-fi button** (no obligation; FUNDING.yml gives the repository its Sponsor button).

### Changed

- **No hot water on the heat pump: no hot water in the panel.** When HeishaMon's *DHW installed* (TOP100) says no, the hot-water graph, tile and Costs bars are hidden, as the Energy flows already did.
- **Clearer settings:** the alternative outdoor sensor's learned offset and slope, its steering switch and the defrost guard's status show only with that sensor on; better explanations of the flow temperature limits (your own, not from the heating curve), the heating curve (the fallback while HeishaOpt steers), the backup heater and the water temperature correction.

### Fixed

- **A heat pump whose Model HeishaOpt could not read was told it is not supported** ([#16](https://github.com/Heronimonimo/HeishaOpt/issues/16): a supported 5H whose HeishaMon model sensor gave nothing; no plan, and a frequency report without a Model). The panel's notice now says *HeishaOpt does not know which heat pump you have*, why (the model sensor is not in the setup, reports nothing, or reports a string no Model matches) and how to choose the Model by hand (Reconfigure → *Model*). The frequency report carries that reason as `model_status` (no sensor name) and the notice asks to add the Model in the issue's Notes.
- **Status messages in English in the Dutch and German panel:** the *Sensor health* chip and its warning (*no plan*, *plan stale or missing: …*, *no price list found in the attributes of …*, start-up, weather and Model messages) are now translated; names, times and numbers in them stay as they are. A message the panel does not know yet stays English. The plan note for a two-rate tariff now reads *tariff with two rates*.

## [2026.12.0b9] - 2026-12-18

Zonneplan prices work, the device page shows the HeishaOpt version, and with *Night reduction* at 0 the day and night times are hidden. Updating from 2026.12.0b8 needs no other steps; after updating reload the panel (Ctrl+F5) once.

### Added

- **Zonneplan prices** (HACS `zonneplan_one`): its *Current hourly* and *Current quarter hourly electricity tariff* now give the plan its price list (its `forecast`: `start_date` and the price with tax in 0.0000001 €/kWh). Before, the plan stopped with *no price list found in the attributes of …*. HeishaOpt takes the price with tax, as the sensor shows it: if that is the all-in price on your bill, turn on *Price already includes tax and VAT* ([Setup → Sources](docs/setup.md#sources)).
- **The version on the device page**: Settings → Devices & services → HeishaOpt shows the HeishaOpt version (manufacturer *HeishaOpt*).

### Changed

- **Comfort settings:** with *Night reduction* at 0 the day start, night start and day/night transition are hidden; they have no effect then.

### Fixed

- **The notice for a Model that is not supported** showed its paragraph about *Share frequency data* in English in the Dutch and German panel.

## [2026.12.0b8] - 2026-12-18

Setup and Reconfigure no longer get stuck at the tariff with a dynamic tariff whose prices exclude tax and VAT (#14). Updating from 2026.12.0b7 needs no other steps.

### Fixed

- **Setup and Reconfigure stuck at the tariff** with a dynamic tariff whose prices exclude tax and VAT ([#14](https://github.com/Heronimonimo/HeishaOpt/issues/14)): the *Price parts* step failed with a bare *400: Bad Request*. Its fields (energy tax and the other price parts) asked Home Assistant for steps of 0.0001 €/kWh, finer than its number field takes; they now take any decimal. The tests check every setting's form field against Home Assistant's rule.

## [2026.12.0b7] - 2026-12-18

Tank preloading: with *Plan hot water* on, a cheap run may heat the tank above the Normal tank target before expensive hours. Also *Copy report* next to *Share frequency data*, and copy buttons that work over plain http. Updating from 2026.12.0b6 needs no other steps; after updating reload the panel (Ctrl+F5) once. With a tank, set the *Maximum tank target* equal to the Normal tank target to keep the runs as before; preloading above the normal target is not yet measured on a unit, please report what you see.

### Added

- **Tank preloading** (with *Plan hot water*; [ADR-0012](docs/adr/0012-planned-tank-runs.md) decision 11): the plan treats the tank as a store up to the new *Maximum tank target* (default 53 °C, at most 55 °C; under *Advanced* → *Hot-water tank*). Before dearer hours a planned run may heat the tank above the *Normal tank target* and the dear hours then need fewer runs; the plan does it only where it pays, counting the lower COP and the larger standing loss of a hotter tank, and only for hot water used within the plan. *Plan hot water* gives such a run its planned end as the Tank target; the tank graph shows it. Above the Normal tank target nothing is learned yet, so the loss and the electricity there are estimates; the tank card shows up to which temperature runs were learned. Set it equal to the Normal tank target for no preloading. A hotter tank gives hotter tap water: a thermostatic mixing valve is advised.

### Fixed

- **Share frequency data** opened an empty form when the GitHub app caught the link (the app ignores the filled-in report). The panel now has **Copy report** next to the button and says so; the form's Report field says it too.
- **Copy buttons did nothing over plain http** (Copy report, the rules' Copy, the Explore view's Copy link): browsers give scripts the clipboard only on https. They now fall back to the older copy route, and when the browser refuses that too, Copy report shows the report selected in a box to copy by hand (in the notice at the top, a message says copying is blocked).

## [2026.12.0b6] - 2026-12-18

*Share frequency data* now opens its GitHub form with your data filled in. Updating from 2026.12.0b5 needs no other steps; after updating reload the panel (Ctrl+F5) once.

### Fixed

- **Share frequency data** and **Report model accuracy** could open their GitHub form without your data: the form's own example text was in the field the link fills, and GitHub can show that instead. The forms no longer have it. Until the frequency report is ready, the *Contribute* button is greyed out and the note under it says why (it used to open the empty form).

## [2026.12.0b5] - 2026-12-18

Planned hot-water tank runs (ADR-0012), a planner about ten times and the daily fit about six times faster, and HeishaMon setup and rules install working again. Updating from 2026.12.0b4 needs no other steps; after updating reload the panel (Ctrl+F5) once. With a tank, *Plan hot water* is off until you switch it on; without a tank nothing changes in what HeishaOpt plans or steers. Not yet confirmed on a unit: whether *Force DHW* resets itself and whether the Tank floor ends a run at once; please report what you see.

### Added

- **Hot-water tank model** (the first step of planned Tank runs, [ADR-0012](docs/adr/0012-planned-tank-runs.md)): new optional sources found in HeishaMon: the tank temperature (TOP10), the Tank target (SET11, TOP9), the reheat delta (TOP22), the hot water electricity (TOP41), the run mode (TOP145 / TOP140, read only) and *Force DHW* (SET10). With a tank, the daily fit learns how fast the tank cools (standing loss), how much hot water is used per hour of the day, the tank's heat capacity, and a Tank run's heat, electricity, compressor frequency and length as measured, per run mode and outdoor temperature; shown under *What it learned*. The Energy flows card shows the tank temperature and the run mode. Nothing changes without a tank.
- **The plan schedules Tank runs** ([ADR-0012](docs/adr/0012-planned-tank-runs.md) stage 2): with a tank and its model learned, the plan decides per quarter hour whether the heat pump heats the house or the tank, in one optimisation: it puts the runs in cheap or mild hours, warms the house before a run where that pays, keeps the tank above the new *Tank floor* (40 °C) and heats it to the *Normal tank target* (48 °C), each run at least the *Minimum run time* (30 min); the three settings are under *Advanced* (only with a tank). The plan's cost includes the runs, with the tank's share in the cost attributes; *Now & plan* shows the planned runs and tank temperature in a new graph. In mode *on* the plan includes the tank only while *Plan hot water* (below) steers it; in the other modes it is shown only. Nothing changes without a tank.
- **Hot water in the costs and the savings** ([ADR-0012](docs/adr/0012-planned-tank-runs.md) stage 3): with a tank and its model learned, the *Measured saving* counts the Tank runs' electricity, and its plain-thermostat baseline gets the heat pump's own reheat (a run whenever the tank falls the reheat delta below the *Normal tank target*, at that hour's price and the learned run's electricity); the tank's end-of-day difference is credited like the room's. The plan's thermostat comparison includes the same reheat, and the *Costs* tab shows *Hot water per day (plan)*. Without a learned Tank model both stay as before.
- **Plan hot water** (opt-in, mode *on*; [ADR-0012](docs/adr/0012-planned-tank-runs.md) stage 4): a new switch (off by default, under *Advanced* → *Hot-water tank*) lets HeishaOpt start the planned Tank runs: the Tank target (SET11) is the *Tank floor* between runs and the *Normal tank target* at a run, followed once by *Force DHW* (SET10); a run ends early with the floor (paused by the plan after the *Minimum run time*, at once below the room's hard minimum or when *Power limit now* falls below the run's electricity). It never changes the operating mode and is offered only when that includes hot water, with the new operating-mode source (TOP4); runs the heat pump starts itself are never blocked. Runs that do not start are counted, and after three in a day the day's runs stop. The Normal tank target is put back when switched off or unloaded, and by HeishaOpt's HeishaMon rules (a new tank step, timer 96) when HeishaOpt falls silent; rules of your own that write the tank are reported as a conflict. On an L all-in-one the panel warns about *Smart DHW*'s night block. Not yet confirmed on a unit: whether *Force DHW* resets itself, and whether the floor ends a run at once; please report. The Explore tab's *Hot-water tank* chip shows only with a tank.

### Changed

- **The daily fit's Water loop model about six times faster** (a week of history some 0.7 s instead of 4 s, 30 days 4 s instead of 18 s): the rows are prepared once for its some 350 simulations, with the same result.
- **The planner computes about ten times faster** (a replan some 0.3 s instead of 3.5 s, with a second heat source 0.5 s instead of 5 s): its backward pass runs in numpy, with the same plans.

### Fixed

- **HeishaMon setup and rules install** (Settings → Advanced): saving HeishaMon's settings and installing HeishaOpt's rules failed with `ServerDisconnectedError` / `HmError`. Cause: Home Assistant's HTTP client reused the connection of the read just before for the save, while HeishaMon closes every connection after its reply (it announces keep-alive, but does not keep it). Every request to HeishaMon now gets a connection of its own. A save HeishaMon still drops is also no longer the verdict: HeishaOpt reads the settings back after 3 s and, while a switch is still off, posts once more.

## [2026.12.0b4] - 2026-12-17

The H generation monobloc 5, 7 and 9 kW in shadow mode, and *Share frequency data* for every Model. Updating from 2026.12.0b3 needs no other steps; the new maps download by themselves, and after updating reload the panel (Ctrl+F5) once.

### Added

- **H generation monobloc 5, 7 and 9 kW** (WH-MDC05/07/09H3E5): supported in shadow mode. No Heat Pump KEYMARK certificate ever listed them, so their unit maps are fitted on the tested EN 14511 points of Panasonic's catalogue (in the BAFA list) and the Panasonic tables, with the H generation's 12 W standby as a low-confidence stand-in (ADR-0010 amendment). Their maximum frequency is fitted, the minimum from forum reports; frequency reports from owners make them steerable.
- **Frequency log:** research round FR2 for the H and K (39 forum readings).

### Fixed

- **Share frequency data** opened an empty form for a Steerable Model (the J monobloc and the L): HeishaOpt now reads the history and fills in the report for every Model, so owners of a Steerable Model can check its verified limits. Until the report is ready, *Contribute* says why (sensors missing, reading the history, not enough running hours yet). The *Frequency report* form explains the panel button and what happens after a report (ADR-0011).
- **Panel translations:** the last English labels in Dutch and German: *DHW* on the tank, *now* in the graphs, the flow-return *spread*, the *PLAN* stamp, *VAT* in the settings and the defrost tooltip.

## [2026.12.0b3] - 2026-12-17

The panel in Dutch and German. Updating from 2026.12.0b2 needs no other steps; after updating, reload the panel (Ctrl+F5) once.

### Added

- **The panel in Dutch and German.** It follows Home Assistant's language (your profile); *Settings → Advanced → Panel → Language* picks English, Nederlands or Deutsch for this browser. Messages from the integration itself (notifications, repairs, the fit's notes) stay in English. The translations live in `frontend/i18n/`; `python tools/i18n_extract.py` lists the texts still to translate.

## [2026.12.0b2] - 2026-12-17

Fixes and small additions on top of 2026.12.0b1: the fit survives a partly damaged Recorder database (issue #8), and the Energy flows diagram gets the expansion valve, the COP in the live view and working hover inside the house. Updating from 2026.12.0b1 needs no other steps.

### Added

- **Energy flows: the expansion valve's position** (HeishaMon TOP142, in steps; found automatically, diagnostics only): the % open under the valve, its tooltip the opening in steps and as % of the most open it was in the last 30 days (the range differs per Model; HeishaMon gives none), and a click opens the sensor (it opened the compressor's before).

### Changed

- **Docs:** *Using it → Energy flows* describes the expansion valve and the COP; *Troubleshooting → The fits* explains the Recorder messages.
- **Energy flows: the COP live too**, in the middle of the refrigerant loop (it showed only for a past or planned hour, beside the expansion valve).

### Fixed

- **Energy flows: hover and click inside the house.** The house outline lay over the arrows, pills and boxes inside it and took the mouse; the stored-heat bar now answers over its whole height.
- **A damaged part of the Recorder database no longer stops the fit** (issue #8). When the statistics read fails with a database error (e.g. *database disk image is malformed*), each sensor is read on its own; a sensor whose older statistics cannot be read is read over shorter recent stretches, and the fit then uses only the period where every sensor reads, so a missing boiler activity is never taken as *off*. The fit's message (and `sensor.wpo_health`) names the sensor and the date the history starts, and such a fit is not applied automatically: check it and use it with *Use the learned values* (Settings tab). If no recent stretch reads either, the fit stops with a clear message naming the sensor and the window, and the last applied model stays. Repairing the database itself stays with Home Assistant.

## [2026.12.0b1] - 2026-12-17

The first calendar-versioned release (beta), with everything since 0.27.0 (the 0.28.0 betas included). Versions are now `YYYY.M.P` like Home Assistant (betas `YYYY.M.PbN`, development builds `YYYY.M.P.devN`).

**Highlights**
- **The HeishaOpt panel** in the sidebar, served by the integration, replaces the YAML dashboard: status chips, one zoomable time axis, tabs *Now & plan*, *Heat pump*, *Costs*, *Weather*, *What it learned*, *Explore*, *Settings* (every setting editable) and *Contribute*.
- **Maps only:** the heat pump's heat and electricity come only from the Model's unit map, built from public data and downloaded once (this release: maps 2026.12.16-1, Fit round R1/B). 36 Models have a map: HeishaOpt plans for all of them and steers the 6 whose frequency limits are verified, the J monobloc and the L monobloc 5, 7 and 9 kW (WH-MDC05/07/09J3E5, WH-WDG05/07/09LE5); the others run in shadow mode until their limits are reported. A Model without a unit map gets no plan and no steering.
- **A simpler setup:** four questions on the first screen (HeishaMon, Model, room, tariff), *More settings* as extra steps, **Reconfigure** for the same questions later; every other setting on the panel's *Settings* tab. Four inputs: the price, HeishaMon, Open-Meteo and a room sensor (a heat meter and a second heat source optional).
- **Fixed and two-rate tariffs** besides dynamic prices, a **Measured saving** per day against a plain thermostat (in € and kWh), **Other heat sources**, **Power limit schedules**, backup-heater steering, the heat pump's **heating curve written from the House model**, and HeishaMon setup and rules install from Home Assistant.
- **Energy flows** at the top of *Now & plan*: the heat pump, the water loop, the house and its heat store as one drawing, live or for any past or planned hour.

**After updating** (see *Breaking*): entity IDs are renamed automatically (history kept) and most setting entities are removed (their values move into the settings; a repair issue lists automations and scripts that still use one); the YAML dashboard is gone (use the panel); test mode is the service `wp_optimizer.test_run`; with a Model that is not supported, HeishaOpt does not plan or steer. The weather entity and the separate outdoor sensor are no longer used (Open-Meteo and HeishaMon's own outdoor sensor instead). The settings are migrated once and an older HeishaOpt cannot read them afterwards: **take a Home Assistant backup before updating**. Check the panel's Settings tab once.

### Breaking

- **Unit maps format 2** (ADR-0010): a map's electricity is the Map electricity, the refrigerant cycle alone (compressor with its inverter, outdoor fan, defrosts on average). Its header declares the Auxiliary loads (`aux_loads`: the Electronics, the pump's data, the Unit heaters) and the column rules (`column_end`), and the integration adds the Electronics from the header. Format-1 maps (2026.12.11-3 and older, the electronics in their values) are refused: the maps are rebuilt for the release that brings this.
- **Steering only with verified frequency limits** (ADR-0011 decisions 1, 11-14): a Model is *Unsupported* (no map), *Supported* (a map: HeishaOpt plans and shows what it would send, shadow mode) or *Steerable* (its minimum and maximum frequency verified at every grid point: mode on). The manifest carries each Model's `state`; the owner verified the limits of the J monobloc (MDC05/07/09J3E5) and the L (WDG05/07/09LE5) on 16 Dec 2026, so all six shipped Models stay Steerable. For a Supported Model *on* is not offered and a chosen *on* runs as shadow with a repair issue (*frequency limits not verified*) that points to the panel's frequency report; a manifest entry without a state counts as Supported. Model build: a Model file now holds Verified limits only, every limit row and step with `verified: <date>` (`hardware_config.validate` refuses one without); every other Model's limits moved unchanged into its Series' Frequency log as a Proposal (`proposals`, new logs for H, H5, HS, JS5, M, TCH16, TCHS16). One function, `tools/modelbuild/limits.py`, gives the limits a Unit uses with their origins (maximum: verified, else the current round's Fitted maximum, else the Proposal; minimum: verified, else the Proposal) for the build, the manifest, `check_model`, `support_table` and the dashboard data; the fit reads only verified and proposed values. The map header carries every limit with its origin (verified with its date, proposal with its date and log, fitted with its round) and `publish_maps` checks each against its source. `fitted_max.py` no longer writes into the Model files. The limits, fits and map axes are the same as before for every Model (checked against `dev` for all 51); `docs/supported-models.md` gains a *Steerable* column.
- **No on-site learning of frequency limits** (owner, 16 Dec 2026; ADR-0011 decision 11, ADR-0004 amended): the plan's and the steering's frequency limits (maximum steps, minimum, Minimum stable frequency) come only from the table shipped with HeishaOpt (the manifest: verified, proposed or fitted; a blank from the Series' row or interpolated). The integration no longer learns them from the unit's hourly statistics, no learned value overrules a table value (the `confidence` / running-hours rule is gone), and the Local fit's lowest steady frequency is no longer a fallback for the steering's minimum (it stays a diagnostic). Removed: the **Export hardware data** button (`button.wpo_export_hardware_data`, removed from the entity registry on update) and the service `wp_optimizer.export_hardware_data`; the settings `fit.freq_learn_days` and the learning part of `frequency_limits` in `settings.yaml`; the *learned here* origin in the panel's Frequency limits graph; the learned rows in the Model report (`frequency_limits`). `sensor.wpo_model`'s attribute `frequency_limits_estimated_locally_c` is now `frequency_limits_interpolated_c`, and `frequency_limits` rows carry no `confidence`. The unit's own history (the highest and lowest hourly frequency per 1 °C of its outdoor reading) now feeds only the **Frequency report** and the panel's graph: to get your Model's limits into the table, and your Model steered, send a frequency report (the panel's *Contribute* tab). Learned limits were never stored, so nothing is migrated; an old store loads as before.
- **HeishaOpt's inputs are the price, HeishaMon, Open-Meteo and the room sensor** (owner, 16 Dec 2026). Removed as sources: the **weather entity** (the forecast is Open-Meteo's only), the user-chosen **outdoor temperature** sensor (KNMI; the outdoor history under Open-Meteo's is now always HeishaMon's own outdoor sensor, which becomes a required source) and the **wind, irradiance and humidity** sensors (KNMI, Buienradar: wind, sun and humidity come from Open-Meteo for the fits and the plan). Discovery no longer looks for KNMI or Buienradar. The config entry goes to version 2: on update the migration drops those keys from the options by itself (no repair issue; nothing to do). Kept as optional non-HeishaMon inputs: an external electricity meter for *Electrical power consumption*, the hybrid's *Second heat source active* and *Other heat sources*. **When Open-Meteo cannot be reached** the plan keeps using the last forecast it fetched (now stored, so also after a restart) while it covers the planning horizon (48 h; was: 6 h, then the weather entity); after that it holds HeishaMon's outdoor reading flat, `sensor.wpo_health` says so and the new repair issue *No weather forecast* is raised until the next forecast. The live outdoor air (*Outdoor air at the unit*) has Open-Meteo as its only base (no station or weather entity); the measured saving takes its weather from the local Open-Meteo history. Removed setting: `forecast.open_meteo_keep_h`. The panel's sun, wind and humidity graphs show Open-Meteo's forecast only, and the outdoor graph has no station series.

- **Maps only** (ADR-0009): the heat pump's numbers come only from the Model's downloaded unit map. The reference tables, the table COP, the capacity learning (`learn_steps`, `fit_capacity`) and the built-in default unit are gone. A Model **without a unit map is not supported**: no plan and no steering, and the panel says so. Supported now: the J monobloc 5, 7 and 9 kW (WH-MDC05J3E5, MDC07J3E5, MDC09J3E5).
  - **The manifest is the Model catalogue** (`maps/manifest.json`, format 2): per Model the HeishaMon names it matches, its unit map (version, URL, hash), the frequency limits and steps, the operating range, the deice condition for the rules, the refrigerant (the water-sensor check's saturation curve; it was always R32 before) and the labels `oem_validated` / `user_validated`. Not in the manifest means not supported. The Model list in setup comes from the manifest.
  - The steering gate: mode *on* only for a Model in the manifest (states `supported` / `unsupported`); the manifest build refuses a Model without its frequency limits.
  - Removed settings: `capacity_fetch_days`, `rh_rated`, `series_merge_kw`, `frost_zone`, `cop_anchor` / `cop_slope*`, the capacity learn / fit / slope values, the unit-map grid values, `table_flow_max_c`, `unit_defaults`, `steering_min_points`, and the internal `series_shadow` / `simple_model`.
  - The unit's stored state is under the key `unit` (`unit.py`; the development builds' `unit_factors` key still loads).
  - *Heat pump Model* (`sensor.wpo_model`) and *Unit map: power now* (`sensor.wpo_unit_map`) replace the table sensors (see *Entity IDs renamed*); `sensor.wpo_capacity_fit` is gone.
- **Entity IDs renamed** to the glossary's terms, automatically at the first start with their history and statistics (an ID you chose yourself stays as it is; skipped when the new ID already exists); a repair issue lists what was renamed. Update your own cards, automations and scripts:
  - `sensor.wpo_series_model` / `sensor.wpo_fitted_model` → `sensor.wpo_unit_map` (*Unit map: power now*; its attribute `unit_model` is now `unit_map`);
  - `sensor.wpo_capacity_table` / `sensor.wpo_reference_table` → `sensor.wpo_model` (*Heat pump Model*);
  - `sensor.wpo_net_heat_power` → `sensor.wpo_house_heat_power` (*House heat power*: the heat into the house only, its meaning; see *Heat power now includes hot water*);
  - `sensor.wpo_hydraulic_model` → `sensor.wpo_water_loop_model`;
  - `sensor.wpo_boiler`, `sensor.wpo_boiler_water_temperature`, `sensor.wpo_boiler_heat` → `sensor.wpo_second_heat_source`, `sensor.wpo_second_heat_source_water_temperature`, `sensor.wpo_second_heat_source_heat`.
- **Settings moved out of the entities** (refactor step 8, [docs/settings-placement.md](docs/settings-placement.md)): only the 17 settings of daily use stay entities (`switch.wpo_control_curve`, `switch.wpo_control_heater`, `switch.wpo_control_hp_off`, `switch.wpo_control_pump`, `switch.wpo_control_target`, `time.wpo_day_start`, `number.wpo_hard_band`, `switch.wpo_hybrid_available`, `number.wpo_hybrid_gas_price`, `select.wpo_mode`, `number.wpo_night_reduction`, `time.wpo_night_start`, `number.wpo_night_transition_min`, `number.wpo_power_limit`, `number.wpo_power_limit_plan`, `number.wpo_soft_band`, `number.wpo_target_temp`). At the first start after the update the values of the others move once into the config entry (and the learned values into the store), nothing you set is lost, and their entities are removed from the entity registry; a repair issue lists every automation or script that still uses one, with its new place. Update dashboards that show them (the HeishaOpt panel already shows them read-only).
  - **Setup questions → Reconfigure** (Settings → Devices & services → HeishaOpt → ⋮ → Reconfigure): `number.wpo_hybrid_gas_kwh_m3`, `number.wpo_hybrid_boiler_eff`, `number.wpo_hybrid_boiler_min_kw`, `number.wpo_hybrid_boiler_max_kw`, `number.wpo_hybrid_boiler_flow_max`, `number.wpo_hybrid_cop_7`, `number.wpo_hybrid_cop_m7`, `number.wpo_hybrid_min_on`, `number.wpo_hybrid_min_off`, `number.wpo_markup`, `number.wpo_energy_tax`, `number.wpo_vat`, `select.wpo_hp_model`, `select.wpo_hybrid_source`, `switch.wpo_price_incl`, `switch.wpo_price_forecast`, `switch.wpo_hybrid`, `switch.wpo_hybrid_parallel`, `switch.wpo_hybrid_modulating`.
  - **Expert settings → Configure → Expert settings**: `number.wpo_flow_min`, `number.wpo_flow_max`, `number.wpo_pump_min_flow`, `number.wpo_pump_dt_k`, `number.wpo_heater_kw`, `number.wpo_fallback_target`, `number.wpo_alt_offset_k`, `number.wpo_alt_slope`, `number.wpo_min_on`, `number.wpo_min_off`, `number.wpo_target_low`, `number.wpo_fit_days`, `switch.wpo_fit_auto_apply`, `switch.wpo_use_alt`, `switch.wpo_control_alt`, `switch.wpo_correct_water_temps`.
  - **Learned values → read-only in the panel**, a manual override under **Configure → Learned values**: the `number.wpo_p_*` entities `p_heat_loss`, `p_heat_loss_wind`, `p_thermal_mass`, `p_sun_gain`, `p_sun_gain_slow`, `p_mass_coupling`, `p_gain_c1`, `p_gain_s1`, `p_gain_c2`, `p_gain_s2`, `p_water_mass`, `p_off_drop`, `p_internal_gain`, `p_air_offset`, `p_air_sun`, `p_air_wind`, `p_emitter_u`, `p_emitter_n`.
  - The options flow's source fields moved into Reconfigure (*More settings*); *Hide the HeishaOpt panel* is under Configure → *Sidebar panel*.
- **Fewer settings** (refactor step 7): settings that hardly anyone should change are fixed, and their entities are removed (taken out of the entity registry at start-up). A value you had changed returns to the fixed one below; a repair issue lists every automation or script that still uses a removed entity (checked after Home Assistant has started).
  - *Forecast source* (`select.wpo_forecast_source`): always Open-Meteo for the home location; the weather entity only when Open-Meteo fails (or Home Assistant has no home location). The fits use the local weather history whenever it holds hours.
  - *Step size* (`select.wpo_step_min`): 15 minutes. *Low-load mode* (`switch.wpo_lowload`): on.
  - *Heat measurement for the fit* (`select.wpo_heat_source`): the corrected measured heat (the former `auto`). *Emitter type* (`select.wpo_emitter_type`): fitted (the former `auto`; a pinned type is no longer possible).
  - Tuning values, now constants in `settings.yaml` (`internal_settings`) with the former defaults: `number.wpo_horizon_h` (48 h), `replan_min` (15 min), `plan_stale_min` (60 min), `room_filter` (0.5), `below_min_penalty` (5 €/K·h), `terminal_below` (0 K), `start_ramp_min` (10 min), `start_boost` (5 K), `soft_below` (1.5 K), `step_down` (3 K), `soft_freq` (0: the learned minimum), `minload_margin` (0.2 kW), `bias_gain` (0.05), `bias_max` (1 kW), `bias_window_min` (120 min), `fit_max_rmse` (0.4 K). The dashboard loses the fold-out *Start, minimum load and water temperature mode* and these rows.
- **Test mode is a service** (refactor step 7): `wp_optimizer.test_run` with `target` (20–55 °C), `hz` (0, or within the Model's frequency range, with frequency control) and `minutes` (5–240, default 60; `0` stops a running test) replaces `switch.wpo_test_mode`, `number.wpo_test_target`, `number.wpo_test_max_min` and `number.wpo_test_freq`. The safety rules are the same (time limit, room range, compressor not running, pulses below the outlet, maximum water temperature); a test never survives a restart. `sensor.wpo_water_target` shows the test (`test`: on, target, freq, minutes, max_minutes, last_stop). The identification scripts in `tools/identification` call the service.
- **No defrost steering** (refactor step 7): *Steer defrosts* (`switch.wpo_control_defrost`) and *Defrost (deice rule)* (`sensor.wpo_defrost_advice`) are removed (taken out of the entity registry at start-up), and the integration never sends the Defrost routine command. The service manual's deice condition is in the Series files of the model build (`tools/modelbuild/hw/hardware/series/{J,TC,L}.yaml`, `deice`: the pipe line per outdoor temperature read visually from each manual's judging chart, 35 min heating, 3 min below the line, the auto force defrost after 3 h below 5 °C where stated; unknowns `null` with a note; validated by the hardware test) and reaches the HeishaMon fallback rules through the manifest; the rules force defrosts with it at the real temperature while the alternative sensor is on.
- **Alternative outdoor sensor is an expert feature:** *Use the alternative outdoor sensor* and *Steer the alternative outdoor sensor* are expert settings, both off by default for new installations (existing ones keep their values). Without HeishaOpt the heat pump's own defrosts come too late with the sensor on; see README.
- **Local heat-pump fits removed** (refactor step 7): the nightly fit is one House model fit (with the Water loop model before it); the local COP fit, the table COP / heat-per-Hz fit, the Q_min fit, the power model (electricity per Hz and high pressure) and the fitted alternative-sensor reading are gone: the heat pump's side comes from the unit map. The parameter entities `number.wpo_p_alt_offset`, `number.wpo_p_alt_sun` and `number.wpo_p_alt_wind` are removed from the entity registry at start-up; `sensor.wpo_fit_status` loses `cop_r2`, `hours_cop`, `cop_points`, `cop_table_fit` and `power_model`; the dashboard's "COP by outdoor temperature" graph is gone. The minimum compressor frequency is still observed.
- **The heat pump's numbers from one source** (refactor step 7, `unitmap.py`): heat per Hz, the electricity (COP), the minimum and the maximum output now come from the Model's unit map (see *Maps only*), at the forecast or measured humidity. The minimum output is the heat at the Model's minimum stable frequency, the maximum the heat at the frequency limit for the reading (with the alternative sensor its colder value). The parameters `number.wpo_p_cop_k`, `p_cop_defrost`, `p_cop_m`, `p_cop_part`, `p_hz_kw0`, `p_hz_kw1`, `p_hz_c`, `p_qmin`, `p_qmin_out`, `p_qmax0` and `p_qmax1` are removed from the entity registry at start-up. The power-limit trim stays; the live heat-per-Hz correction of the frequency steering is removed (`heat_per_hz_correction`, `hz_corr_*`): the steering turns the planned heat into Hz with the map alone. `sensor.wpo_unit_map` (*Unit map: power now*) shows `unit_map` (the source in use) and compares the map with the measured electricity. The panel's *What it learned* shows it (and no longer the removed *Lowest heat pump output* parameter or the defrost-advice tile).
- **One weather source:** Open-Meteo for the home location is the only forecast source (the setting *Forecast source* is gone, see *Fewer settings*), and the fit takes its outdoor temperature, wind and sun from the local weather history (Open-Meteo's past days, see Added) wherever it covers the hours; the configured outdoor / wind / sun sensors and the weather entity remain for diagnostics and as the fallback. The air at the outdoor unit (`p_air_*`) is learned only from hours with the alternative sensor off.
- **Heat power now includes hot water:** `sensor.wpo_heat_power` (*Heat power*) is all heat into the water, the hot-water tank included (signed: negative in a defrost or cooling). The heat into the house alone is the new `sensor.wpo_house_heat_power` (*House heat power*, 0 while heating the tank), the tank's `sensor.wpo_hot_water_heat_power` (*Hot water heat power*). On a development build where `sensor.wpo_heat_power` already existed, its history before the update keeps the old meaning (house only) and a repair issue says so; the fits read the house heat from it for that time and from the House heat power after (`measured_history.house_heat_stats`). The House model (emitter fit, fallback heat, heating-day selection) uses the House heat power; the unit map's live comparison uses the Heat power.
- **No history file of its own:** HeishaOpt no longer keeps its 5-minute history (`.storage/wp_optimizer.<entry>.history`) or the forecast log (`wp_optimizer/forecast_log_<entry>.jsonl`); both files are deleted at the first start. Everything reads the recorder's statistics:
  - the **Water loop model** and the off-drop fit: the last **7 days** of 5-minute statistics (`fit.water_loop_days`); the House model stays on the hourly statistics of the last *Fit window* heating days (40);
  - the **frequency limits** (the Model file's blanks) and the hardware-data export: a year of hourly statistics (`fit.freq_learn_days`);
  - the **measured saving**: per day from the 5-minute statistics, the last 10 days;
  - the pump's usual flow (the unit map's flow when it is not steered): from the Water loop fit's rows.
  - **Removed: `sensor.wpo_unit_outdoor_offset`** (the plan never used it: the reading with the alternative sensor comes from its settings), taken out of the entity registry at start-up.
- **Pump flow in the plan** (replaces `best_duty`): with *Steer the pump duty* on and a calibrated pump curve, the plan picks per heating step the pump flow with the least heat pump + pump electricity (the unit map has the flow as an axis; the pump's watts from its curve, at a higher flow the outlet sits closer to the radiators' mean water). The plan rows carry it (`pump_lpm_plan`) and the steering sets the lowest duty giving that flow. Without a power curve the map's generic pump is used.
- **Generic Models: no values of one unit as defaults** (11 Dec decisions 1–4):
  - **Pump power** without pump constants: with *Steer the pump duty* on, the installation's calibrated pump curve (its power at each flow); off, the power at the user's own duty; without a calibration the Model's KEYMARK declaration (thermostat-off − standby, the pump as tested). *Steer the pump duty* can only be switched on once the pump is calibrated. The developer's pump curve and the J's internal pressure drop are gone from the integration.
  - **Off-step power from KEYMARK:** the Model's declared standby P_SB (EN 14825; J 10 W) with the heat pump switched off, standby + the pump at the off step's duty with the compressor stopped; the settings' `off_kw` / `off_kw_stopped` only for a Model without them. The Model files' KEYMARK source now carries `p_sb_w`, `p_to_w`, `p_off_w`, `p_ck_w` (`table_points.py`), the manifest a `standby` block per Model.
  - **Alternative-sensor reading learned:** offset + slope of the reading with the sensor on, from the hours it was on (≥ 24 h over ≥ 4 K of outdoor temperature, `altoffset.py`, settings `alt_learn`); a new line replaces the one in use only when it moved > 0.5 K, as HeishaMon's defrost-guard rules carry it (they then show as outdated). Until then the expert settings' values.
  - **Frequencies from the Model's range** (unit map / manifest): the test-run range, the running threshold (0.8 × the lowest frequency; settings `unit_map.run_share`), the power limit's top, *heat per Hz* (mid-range), the frequency report's warm edge, the panel's colour scales; the jitter values to settings (`frequency_limits`). `frequency_report.min_run_hz` is gone; the hardware-data export needs a supported Model.
- **One Water loop model fit** (`fit.fit_water_loop`, glossary *Water loop model*): the water's heat capacity, the emitter law's U and its exponent n are fitted together, by one simulation of the water node, on the integration's own 5-minute history over the House model's window, and the daily fit runs it first; the House model then takes the emitter law and the water's capacity only from it (no more separate capacity fit `fit_water_mass`, no hourly emitter fit in the house fit). n is fitted over 1.0–1.6 and used only when certain to ±0.1 by its leave-one-day-out spread and not at the range's edge (and only on corrected water temperatures), else the last certain fit or, until there is one, a neutral start value 1.2 (the emitter type is fitted, not asked; on the developer's house the best n sat at 1.4, the old upper edge, in every walk-forward window), and U and the capacity are fitted again at that n (the range check for U uses it too). The advanced setting *Emitter type* (default *auto*) only overrides: radiators 1.3, underfloor 1.1 or fancoil 1.0 pins n. U is used only within a logical range for the house (between Q_design / 40^n and Q_design / 5^n, Q_design the heat loss at −10 °C; without a house model yet 2–60 kW at 50 K, EN 442) and certain to ±10 %; until then the House model takes the measured house heat (bootstrap). Heating hours without a flow reading are gaps (skipped), not filled with the measured heat. `sensor.wpo_hydraulic_model` is renamed `sensor.wpo_water_loop_model` (automatically at startup, history kept; its attributes: U, its uncertainty and range, in use or why not, where n came from, `n_scores`); the stored state moves from `hydraulic` to `water_loop` on loading; `sensor.wpo_fit_status` attribute `water` / `emitters` → `water_loop`. The settings `emitter_min_hours` and `emitter_min_dt_k` are gone.
- **The House model fit's input changed:** the room heat now comes from the Water loop model's water node in every hour, heating or not (`fit.room_heat_series`: the measured house heat into the water, `model.water_step`, the emitters' output to the room; per 5 minutes within an hour where the 5-minute statistics have it), so after a stop the cooling water keeps warming the room, exactly as the plan's simulation and the live node do. Before, the emitter law on the measured flow while heating and the measured heat otherwise. The water node always has a capacity now: the fitted one, else the default 0.16 kWh/K (`model.water_mass`; before, without a fit the water followed at once), in the fit, the plan and the live node alike. Expect the house parameters to shift a little at the first fit after the update.

### Added

- **Panel: Energy flows**, a schematic at the top of *Now & plan*: the heat pump (energy from the outdoor air + electricity = heat into the water, compressor frequency, COP), the water loop (flow and return coloured cold to warm, spread, flow rate, animated at the flow's pace; the hot-water tank on its three-way valve when DHW is installed; the second heat source when set up) and the house's energy balance from the fitted House model: emitters, sun, internal heat gains and other heat sources in, transmission and wind loss out, and the **stored heat** in the room air and the walls and floors (the rest, so each hour closes), drawn as one heat store with one arrow in or out: empty at the lower hard limit, full at the upper one, the free band marked on it. The outdoor pipe temperature (defrost) next to the outdoor coil; the outdoor humidity next to the weather; the power limit at the electricity while one is in force; the backup heater as an electricity arrow into the water while it is on; the high pressure with the hot gas and the liquid line on the refrigerant circuit. A measured value opens its entity. Arrows on one kW scale; model estimates dashed, measured values solid; a tooltip on every part. A time strip picks *Now*, an hour of the last 24 h (measured, from the recorder) or of the plan. Before the first fit only the heat pump side is drawn. New: `energy_flow` in `wp_optimizer/panel_data` (`ha/energy_flow.py`, `models/energy_balance.py`).
- **Heat meter (optional):** a box *I have a heat meter* on the setup's first screen, then a step for the meter's water flow (l/min, l/h or m³/h, converted), outlet and inlet temperature and, if it gives one, its heat power. Its readings replace HeishaMon's corrected ones as the measured truth (the *Corrected* sensors and the heat power show them; no flow-zero or offset correction on them); the heat pump keeps controlling on its raw sensors, so the offset of HeishaMon's outlet against the meter's is learned in parallel (median of up to 48 h, stored) and added to every water temperature sent (`coordinator.water_off`). The fits take the meter's statistics where it has them, HeishaMon's corrected values before (`history/heat_meter.py`). Unticked, nothing changes and nothing is asked.
- **Settings → Costs and tariff: the all-in price now and how it is built** (issue #10): the base price (*from* the price sensor, or the fixed / two-rate setting) + markup + energy tax, × (1 + VAT), with the VAT amount, read-only (`price_now` in `wp_optimizer/panel_data`; `plan/inputs.price_breakdown`), to compare with the price per kWh on the bill and spot a wrong VAT or tax setting. No new settings.
- **Getting started and Setup** (issue #10): which HeishaMon integration HeishaOpt needs (kamaradclimber/heishamon-homeassistant, platform `aquarea`) and that *Heishamon by Lutarym* (HTTP, platform `heishamon_lutarym`) and *home-assistant-aquarea* (cloud) are not supported; combining several room sensors in a *Combine the state of several sensors* (mean) helper, and not relying on a thermostat in a poor spot.
- **Newcomer help** (a first-time user's review): a **First days, going live and going back** page (what happens in the first hours and days, what to check in `shadow`, a *ready for on* checklist, how to go back and how to remove HeishaOpt cleanly); **Getting started** as a prerequisites checklist (required / optional, each with a *check before you start*) with a *Words used here* box; **Troubleshooting** with a section by symptom (no plan, Model not supported, mode `on` missing, map download failed, HeishaMon entities not found, the repair issues); the README's *Works with* line (kept in sync with the manifest by `tests/test_readme.py`) and *Safe by default* note.
- **Setup: a clear warning for a Model HeishaOpt does not steer** (not supported, shadow only, or none reported yet): *Continue anyway* (e.g. to share frequency data) or *Back*; and a **notification at the end of a new setup**: shadow mode (nothing is sent), the panel, the first plan within minutes, the daily fit, a link to the First days page.
- **Panel: a *Learning your house* notice** from the first start until the first applied fit and at least 3 days (`notices` in `wp_optimizer/panel_data`; *Hide* for 3 days in that browser).
- **Mode `on` for a Model not yet tried on a real install** (a Steerable Model without user validation in the manifest: today the L Series): the panel asks for a confirmation before it selects `on`, and a fixable repair issue warns once per Model (confirming it is stored).
- **Download diagnostics** (Settings → Devices & services → HeishaOpt → ⋮): version, Model and support, mode, health, plan and fit messages, sources and settings (HeishaMon's address redacted).
- **Issue forms:** a *Bug report* form (version, Model, mode, `sensor.wpo_health`, diagnostics, what happened and what was expected) and the new-issue chooser's links to the documentation and Troubleshooting (`.github/ISSUE_TEMPLATE/config.yml`; GitHub reads them from `main`).

- **Docs: schematics and shorter pages** (a first-time user's review): nine drawings in the site's style that follow its light/dark toggle (`docs/images/diagrams/`, included inline with `pymdownx.snippets`): how HeishaOpt fits in, what it does with your Model, the first days, the comfort band, the safety net, learn-plan-steer, the House model, the Panasonic's minute check and the hybrid. *How it works* leads with a short version per section and keeps the detail and test evidence in closed boxes; the frequency-control detail moves to *How the Panasonic decides*. *Getting started*, *Setup*, *Using it* and *Where each setting lives* are shorter (the approved settings record moves to its own Reference page), and outdated passages are fixed (Configure menus, the removed heat-per-Hz and COP fits, the old own 5-minute history, the hybrid's 0.26 test install).
- **Documentation site** at https://heronimonimo.github.io/HeishaOpt/ (MkDocs with the Material theme: `mkdocs.yml`, pinned in `requirements-docs.txt`), built from `docs/` and published by `pages.yml` together with the demo at `/demo/`; organised for users first (Home, Getting started, Using it, Supported heat pumps, How it works, Troubleshooting, Reference). The README is shortened to the essentials (description, tariffs, install, disclaimer) with quicklinks to the site; its sections moved to the site's Home, Getting started, The panel, Using it and Supported Models and unit maps pages. The Tests workflow checks `mkdocs build --strict`.
- **Live demo and README quicklinks:** the panel with synthetic data is published at https://heronimonimo.github.io/HeishaOpt/demo/ (workflow `pages.yml`, on every push to `dev` that changes the panel or its synthetic data); the README opens with quicklinks (demo, getting started, supported heat pumps, how it works, using it, troubleshooting, issues) and a screenshot of the panel.
- **Unit maps per Model in the docs** (ADR-0011 decision 16, amended): a section of the documentation site with the current Fit round's scores per Model (KEYMARK, Panasonic, climate-weighted; the change against the previous round) and a page per Model, all 51: its state (Unsupported, Supported or Steerable) in plain words and how to get it steered, its frequency limits with each value's origin, map slices (COP and heat at the maximum and minimum frequency at 35/45/55 °C flow), its public points against the model with the score, and the fitted values. Interactive charts (Plotly, served by the site itself). *Supported Models* links each Model to its page. Generated by the Pages and Tests workflows (`python -m tools.modelbuild.unit_pages`), not committed.
- **The unit model and its fit** (docs page `unit-model.md`): the formulas the unit maps are solved from, every fitted parameter with its unit, range and scope, and how the fit and its score work.
- Model build: `python -m tools.modelbuild.unit_pages --set <study set> | --maps <dir> | --compare A B` writes the same pages for fitting work as a local site in `tools/modelbuild/.cache/unit-pages/` (open `site/models/index.html`).

- **Unit maps 2026.12.13-3** for the J monobloc (WH-MDC05/07/09J3E5) and, new, the L Series (WDG05/07/09LE5: the L split and All-In-One names in HeishaMon): built from the SVP3 parameter sets on CoolProp states, with the current limit from each Model file, a COP cap of 20 and the at-limit values above the current limit. Downloaded once at start-up (size and SHA-256 checked). The L maps are new and not yet checked on an L install: reports welcome.
- **HeishaOpt panel** (`panel.py`, `frontend/`): a sidebar entry *HeishaOpt* (mdi:heat-pump) served by the integration itself, for every user (admin not required), on every install type, without pasting a dashboard or HACS cards and without internet (the chart library uPlot 1.6.31, MIT, is vendored in `frontend/vendor/`; plain JavaScript, no build step). One zoomable time axis for all time graphs (presets 4 h / 24 h / 48 h plan / 7 d / 30 d, drag-select, Ctrl/⌘ + wheel, pinch, double-click resets; remembered per browser) with a shared crosshair; the resolution follows the zoom (1 or 5 minutes from history, 15 minutes from the 5-minute statistics, hourly statistics beyond 10 days) and more data is fetched when zoomed out. The short and long graphs of the YAML dashboard are merged: the top timeline and *When it heats* into *Heat, electricity and price*, *Frequency control, last 2 hours* and *Frequency moves* into *Compressor frequency*, *Water target sent and outlet* into *Water temperatures*. New: the plan explained in the graphs (cheap and dear hours, planned starts, hot water and defrosts, COP and cost at the cursor), the heating curve against the needed flow temperature with measured points, the Water loop model's emitter law with measured points, Frequency limits per outdoor temperature (origin of each value, measured maximum per hour), COP per outdoor temperature coloured by frequency, energy and cost per day / week / month, a ± error band on the model check, and *Explore*: any series combined in one graph (two units at most, presets, a choice of your own, a shareable link). Settings are placed next to their graphs and in groups; learned values read-only. Websocket command `wp_optimizer/panel_data` (the sources in use, this entry's entity IDs by key, the attributes the panel draws). Option *Hide the HeishaOpt panel in the sidebar* (Configure). Tests: `tests/test_panel.py`; CI runs a jsdom smoke test of the panel on synthetic data (`tests/js/`) and uploads a preview page as an artifact.
- **A simpler setup, also as Reconfigure** (refactor step 8): the first screen asks the HeishaMon device, confirms the Model HeishaMon reports and shows whether HeishaOpt supports it (with a link to docs/supported-models.md), the room sensor and the **tariff kind**: dynamic (the price sensor, *Price already includes tax and VAT*, the price forecast; the price parts follow only when the price excludes them), fixed (one all-in price per kWh) or two-rate (peak and off-peak price, off-peak hours, weekends); the price sensor is only asked for a dynamic tariff (existing installations are dynamic); the sources and a second heat source only under *More settings* (or when a required source is not found). The same flow is the integration's **Reconfigure** for an existing installation (its values filled in; entities and history kept). Discovery takes the heat pump's entities from the HeishaMon picked (one HeishaMon integration entry), so a second HeishaMon no longer mixes in.
- **Configure** is a menu: *Expert settings* (water limits, controller, pump, backup heater, alternative outdoor sensor, fitting; in collapsible groups), *Learned values* (a manual override, stored at once without a reload), *HeishaMon setup* and *Sidebar panel*.
- **Fixed and two-rate tariffs** (`tariff.py`): HeishaOpt now also works without a dynamic price. The setup (and *Reconfigure*) asks the *Tariff*: **dynamic** (a price sensor, as before; existing installations stay dynamic, nothing to do), **fixed** (one price per kWh) or **two-rate** (a normal/peak and an off-peak price, the off-peak hours in local time — crossing midnight is fine, an optional second window — and whether weekends and public holidays are off-peak all day; NL normaal/dal: 23:00–07:00 plus weekends). Fixed and two-rate need no price sensor (one that exists is ignored), plan the full 48 h, and *Plan past the last known price with a price forecast* is unavailable for them. The prices are on the same basis as a price sensor: with *Price already includes tax and VAT* off, markup, energy tax and VAT are added — for an all-in contract price switch it on and set the markup to 0. With a fixed price the plan minimises electricity for your comfort band: more heat in the mild hours (higher COP), the lowest water temperature, few starts and the house's thermal mass. The settings (`tariff`, `tariff_price`, `tariff_offpeak_price`, `tariff_offpeak_start`/`_end`, `tariff_offpeak2_start`/`_end`, `tariff_offpeak_weekend`, `tariff_offpeak_holidays`) live in the config entry, not in entities.
- **kWh saved:** the Measured saving per day is also counted in kWh of electricity (`saving_kwh`); the *Costs* tab shows it next to the €, and first with a fixed tariff. With a fixed or two-rate tariff the measured price and cost in the panel come from the tariff.
- **Measured saving** (`saving.py`; GLOSSARY *Measured saving*, *Plain-thermostat baseline*, *Model factor*; docs/how-it-works.md *Measured saving*): every night each finished day is compared with a plain thermostat on the same day: a weather-compensated heating curve without optimisation (the water temperature that holds the comfort reference, the soft minimum of the comfort band, in steady state without sun; 2 K of room influence per K below it; off above the soft maximum; the heat pump's own limits and COP), simulated with the House model on the day's measured weather (the own 5-minute history) and all-in prices (logged every hour; older days from the recorder's hourly statistics of the price sensor), from the measured room at midnight. Saving = the baseline's cost × the day's Model factor (measured ÷ modelled electricity for the heat actually delivered) − the measured cost of the electricity outside hot water + the value of the heat the house ends with above the baseline. Days with < 90 % data, the hybrid's second heat source running, a missing price or a Model factor outside 0.6–1.6 are stored as not compared, with the reason. Runs in the executor; the first run fills every day of the own history. Kept per day (400 days, own store) and sent with `wp_optimizer/panel_data` (`saving`). In the panel: *Cost and saving* has the measured saving as bars per day / week / month, its running total and red dots for the days not compared (hover: the reason) instead of the plans' expected saving; tiles for the last 30 days and all days. Reads the coordinator only (no change to the control). Test `tests/test_saving.py`.
- **Automatic heating curve** (switch *Set the heat pump's heating curve from the House model after each fit*, on by default, mode `on` only): after each accepted nightly fit the curve the House model needs (room target, heat loss, internal gains, the emitter law, the pump's flow and Heat_Delta) is computed from the coldest hour in the weather history to the warm end, and the four HeishaMon `z1_heat_curve_*` numbers are written only for points that move 0.5 K or more (counted as writes). Sensor *Heating curve (for the heat pump)* (`sensor.wpo_heat_curve`) shows the curve, the current one and what was written. The curve is what the heat pump runs when HeishaOpt is not steering (the fallback rules, an outage).
- **Heat pump writes (last hour)** (`sensor.wpo_hp_writes`): HeishaOpt's commands and the HeishaMon integration's resends (`retry_total_retries` deltas on the entities written) per item, the 24-hour total; a repair issue above 20 writes in a rolling hour that clears after an hour under 20 (no throttling). A repair issue when HeishaMon's *Installer settings* topics look off (TOP108 not published, or commands the heat pump did not confirm).
- **Heartbeat for the HeishaMon fallback rules:** in mode `on` with a valid plan the water target changes at least every 120 minutes (±1 K inside the dead band, down while stopped), so the rules (180 minutes) stay quiet while HeishaOpt runs. What the rules do when they take over (alternative sensor off, heat pump on, pump duty back to yours, their curve target after 170 minutes without a write from HeishaOpt) is not "changed by someone else": no 2-hour pause, HeishaOpt takes control again.
- **Alternative sensor fail-safe:** HeishaOpt switches the alternative sensor off when it unloads, when Home Assistant stops, and at start-up when it had left it on itself (not when the user switched it).
- **Alternative sensor: offset + slope** (expert settings *Alternative sensor: reading offset at 0 °C*, default −6.0 K, and *slope*, default −0.16 K/K): the reading with the sensor on is T + offset + slope × T, for the plan's capacity with the sensor and the steering advice (replacing the fitted `alt_*` reading offsets there). Its state from HeishaMon's TOP108 when published (the switch's read-only twin), else from the 6-7 K jump of the unit's reading when it switches (a stuck switch state is no longer believed). **Fail-safe:** a sensor HeishaOpt switched on is switched off on unload, when Home Assistant stops and at start-up.
- **Defrost guard check for the alternative-sensor boost:** *Use the alternative outdoor sensor* (Configure → Expert settings → Alternative outdoor sensor; refused there with the reason) can only be switched on while HeishaMon's rules hold HeishaOpt's defrost guard for your Model and the current offset and slope. HeishaOpt generates the rules (the Model's deice condition from the manifest on the real outdoor temperature, `@SetForceDefrost`, plus the dead-man fallback; a version block `heishaopt_r<n>_<hash>`, timers 91–95) and checks them read-only on HeishaMon (`GET /rules`) when you switch the boost on, after a start, daily and after a change of the offset or slope. Missing, outdated, unreachable or a Model without a known defrost condition: the switch stays off with the reason, and the repair issue *Alternative-sensor boost: no matching defrost guard on HeishaMon* shows the rules to paste (also in the panel, Settings → advanced). While on: switched off (with HeishaMon's alternative sensor back to normal) when the guard is gone or outdated, or after 3 failed checks in a row. The status is in `sensor.wpo_alt_sensor` (attribute `defrost_guard`) and the panel. New option *HeishaMon address* (Configure) when the HeishaMon device in Home Assistant has no address. **After updating with the boost on:** paste the rules into HeishaMon (web page → Rules → Save Rules) before the start-up check, or switch the boost on again afterwards; see the README.
- **HeishaMon rules delivery** (`rules_delivery.py`, on the rules from `heishamon_rules.py`): Configure → *HeishaMon rules* shows HeishaOpt's rules filled in with your values (version block `heishaopt_r<n>_<hash>`, timers 91–95) to copy; the service `wp_optimizer.heishamon_rules` returns them; [docs/heishamon-rules.md](docs/heishamon-rules.md) explains the template. *Install on HeishaMon* (opt-in, mode on only, never automatic): reads `/rules`; none or only HeishaOpt's own older rules: replaced after a confirmation; rules of your own: *back up and overwrite* (a timestamped backup in the HA config folder, no merging) or *do nothing*; then `POST /saverules` and a read-back (and `rules/state` over MQTT when available). A read-only check after every start and daily (04:23) raises repairs for HeishaOpt's rules out of date and for rule blocks of your own that write commands HeishaOpt steers.
- **HeishaMon setup** (Configure → HeishaMon setup, and the fix of the repair issue *HeishaMon Installer settings topics missing*): reads HeishaMon's settings (`/getsettings`), shows whether *Installer settings* and *Publish rule executions to MQTT* are on and, only after you confirm, turns the ones that are off on: it posts all of HeishaMon's current settings fields back unchanged (HeishaMon resets every checkbox not sent; masked passwords stay unchanged), only those two keys on, and reads the settings back to verify. Passwords are never logged. HeishaMon's address comes from the HeishaMon integration's device, or you enter it.
- **Heat-pump errors** (`sensor.wpo_heat_pump_error`, `errors.py`): HeishaOpt watches HeishaMon's error topic (TOP44, the HeishaMon integration's *Error* sensor, found automatically: source `error`). A new code shows for 24 hours at the top of the panel and as a repair issue: the code, its meaning from one error-code list for every Series (`error_codes.yaml`, beside `errors.py`; checked against 12 service manuals: J, T-CAP J, H, T-CAP H, L, K; monoblocs, splits, All-in-Ones), first and last seen. TOP44 keeps the last error after it is gone, so a code already there at the first start is only kept in the history (attribute `history`), and the same code after a restart is not new. HeishaOpt does not change its steering because of an error.
- **Report model accuracy** (button `button.wpo_report_model_accuracy`, and a link under *What it learned → Your Model*): opens / offers a prefilled GitHub *Model report* issue (label `model-report`, format in [docs/model-reports.md](docs/model-reports.md)) with only the local accuracy numbers (the unit map's electricity error and bias over the last day of the live comparison, the learned frequency limits), the Model, the unit map's version (`map_version`) and the HeishaOpt version; no location, no entity names, no raw data. You review and submit it yourself.
- **Steering gate and frequency reports** (ADR-0009): mode *on* is offered only for a Model in the manifest, and the manifest build refuses a Model without its compressor frequency limits. For any other Model the mode offers only off and shadow (a stored *on* shows as shadow), and the panel shows a box at the top explaining why and asking for the unit's frequency data. **Share frequency data** opens a prefilled GitHub issue (new *Frequency report* form) with only aggregates from the recorder's hourly long-term statistics: per 1 °C of the unit's own outdoor reading the lowest and highest hourly mean frequency over whole running heating hours (hot water, backup heater and outdoor-sensor switches left out) and the hours behind each value, the Model, HeishaMon's model string and the HeishaOpt version; the user reviews and submits it, nothing is sent automatically. *Not now* hides the box for 30 days. The *Steering* sensor shows the gate in its attributes.
- **Unit maps per Model, downloaded** (ADR-0009, step 0): the heat pump's heat and electricity come from a map built in the model build (heat and the refrigerant cycle's electricity over outdoor air, return water, compressor frequency, outdoor humidity and pump flow; the defrosts on average), one file per Model on the repository's `maps` branch (no shared history with the code; the download URL is pinned to a commit). HeishaOpt downloads only its own Model's map once per version, accepts it only with the size and SHA-256 in `maps/manifest.json`, and caches it in `.storage/wp_optimizer_maps/`; the pump (from its flow) and the electronics are added. No grid is built in Home Assistant; a Model without a map is not supported (see *Breaking*). The pump flow is a lookup axis, so the pump steering's flows are looked up as they are. Status in the `unit_model` attributes (`map_file`). The J monobloc maps (from KEYMARK, SVA19 A) are the first.
- **Its own icon and logo.** The wave-H badge is the integration's icon in *Settings → Devices & services* (Home Assistant 2026.3 or later shows it from the integration's `brand/` folder, light and dark) and the icon of the *HeishaOpt* sidebar entry (`heishaopt:logo`, loaded with the panel; if it can't load, the sidebar falls back to `mdi:heat-pump`). The H's wave is tilted 12° (right side up), so it reads as an H rather than an N. The README and the top of the HeishaOpt panel show the new logo (the panel's in the header's text colour, so light and dark themes alike).
- **Other heat sources** (observed, not steered): link a wood stove, fireplace, airco / split unit or electric heater in Reconfigure → *More settings* → *Other heat sources*: a name, the entity that says when it is on (switch, binary sensor, climate while heating, or a power / temperature sensor above a threshold), its kind and optionally its electricity sensor. With an electricity sensor its heat is measured (× COP 1, or an airco's default COP curve refined by a fitted scale); without one the House model fit learns its heat while on (kW ± its uncertainty, in `sensor.wpo_fit_status` → `other_heat`), or, with fewer than 12 on-hours, leaves those hours out and says so. Live its heat goes into the room model with the heat pump's (the model-bias correction no longer learns a stove as a bias); the plan counts the heat now and lets it fade out (no forecast of use). New `sensor.wpo_other_heat`; plan rows carry `q_other`; the panel's heat graph shows each source's heat and the plan's fading assumption, *What it learned* the learned kW.
- **Power limit schedules:** link one or more Home Assistant *schedule* helpers, each with a kW limit (e.g. `schedule.cooking_hours` → 1.5 kW), in Settings → Devices & services → HeishaOpt → Configure (*Power limit schedules*). While a schedule is on, the heat pump's electricity stays under its limit, live (the lowest of *Power limit now*, *Power limit for the plan* and the schedules that are on) and in the plan: each plan step's limit is the lowest of *Power limit for the plan* and every schedule on at any moment of that step, read from the helper's weekly blocks (the service `schedule.get_schedule`), so the plan heats ahead of the blocks. When the blocks cannot be read, the helper's state holds until its `next_event`. A missing or unavailable helper is ignored, with a note in `sensor.wpo_power_limit_hz` (attribute `schedules`). Plan rows carry `p_limit` (kW) and `limit_by`; the panel's electricity graph shows the per-step limit (thick purple) and the limits text lists the schedules.
- **Power limit for the plan** (`number.wpo_power_limit_plan`, W; 0 = none), next to *Power limit now*: it constrains the whole planning horizon. Each step may only plan heat whose expected electricity (the plan's own model, at the warmest room of the comfort band) fits under it; a step where not even the minimum load fits stays off. Live, the lower of the two limits is in force (the frequency limit, going off below the minimum load, the backup heater). Dashboard: the chip shows the limit in force (and the plan's when both are set); the electricity graph shows the plan's limit as an orange dashed line over the whole horizon; the setting under *What it may steer*. The limits also show in the heat and frequency graphs: per plan step the heat and frequency *Power limit for the plan* allows (orange dashed), and the live frequency cap of the limit in force with its heat (red dashed; `sensor.wpo_power_limit_hz`, attribute `heat_kw`). In the heat, electricity and frequency graphs: grey the maximum under the weather and capacity, orange under the plan limit, red the live cap; legends on all three. Two chips at the top, each on its own setting: *Live ≤ … kW* (with the frequency cap now, or *off*; shown while *Power limit now* is set) and *Plan ≤ … kW* (orange with the hours the limit binds the plan, grey when it does not bind).
- **Load balancing: *Power limit now*** (`number.wpo_power_limit`, W; 0 = none). A live cap on the heat pump's electricity, for an automation to set from the house's load. It is a frequency limit under the current conditions, next to the heat pump's own: the highest frequency whose expected electricity fits, corrected by measured ÷ expected at the frequency it runs (learned while running steadily). Expected: the plan's model (the unit map's electricity at that frequency). The plan is not touched; the wanted frequency is half the controller's dead band (1 Hz) below that limit (live: aimed at the limit itself it settled 1-2 Hz above it, 3-14 % over; a whole band below, 6-18 % under it; the model's expected power was within ~5 % throughout). It keeps running down to the minimum load's electricity (learned at the minimum frequency, about 500-580 W here; until then from the model) and only below that goes off (overriding *Min on time*), restarting as soon as the limit allows the minimum load and *Min off time* has passed; no margin (set the limit lower for one). Status in `sensor.wpo_water_target` (`power_limit`). Dashboard: in *Settings → What it may steer*; a chip at the top while a limit is set (with the frequency limit); in the electricity graph the limit as a red dashed line, its history and the limit now as a horizontal line to the end of the plan.
- **Steer the backup heater** (switch, mode on; sources *Backup heater blocked / free*: HeishaMon SET45 `SetRoomHeaterState`, and *Backup heater on*: TOP60, both found automatically). The heater stays `blocked` and is set `free` only when the heat pump cannot keep up (at its step's maximum output with the room 0.1 K below the comfort band), within *Power limit now* (heat pump + heater must fit; blocked at once when not), at most one change per 10 minutes. To make the heat pump really start it: *Heater on outdoor temp* to 20 °C while steered (yours put back after), the water target outlet + 6 K while it is wanted but off, and a warning when it has not started after 45 minutes. The heater's power from *Backup heater power*, HeishaMon TOP147 (installer setting) or the model code (digit before E5/E8). Status in `sensor.wpo_water_target` (`backup_heater`); a dashboard chip while it is free / on. An unavailable heater capacity (TOP147 is in HeishaMon's installer group, off by default) does not degrade health.
- **Hybrid: a second heat source, generalised.** Besides the gas boiler: an electric element in the water circuit (each step's electricity price, COP 1; always alongside the heat pump, so it covers what the heat pump cannot), a pellet stove (fuel per kg) or an airco (electricity ÷ its COP at +7 / −7 °C) in the room (heat straight into the room, no water temperature, always alongside the heat pump). New settings: *Hybrid: the second heat source*, *COP of an electric source at +7 °C / −7 °C*, the source's own *minimum on / off time*, and *Hybrid: second source available now* (a switch for an automation, e.g. a stove only when someone is home: off, the plan leaves it off). The settings' names are generic now; the entity ids stay. `sensor.wpo_boiler` shows `kind`, `in`, `available`, `level` and the cost per kWh of heat. Only sources Home Assistant can control. Dashboard: the *Second heat source* settings (kind, available now, output, own minimum on / off time, fuel, COP, water circuit) and the plan / cost text name the source.
- **Frequency limits per Model, with the blanks filled and shared** (`frequency_limits.py`): the Model file's minimum, maximum and (new) minimum stable frequency per outdoor point (the unit's own reading, an alternative sensor included) are used where known; a blank takes the Series file's value, then what the integration learned from the unit's own history (now a year of hourly statistics, `fit.freq_learn_days`) (the highest and lowest frequency held for 30 minutes, the lowest held 15 minutes without a stop or a step; starts, stops, defrosts, hot water and cooling left out; at least 3 running hours per point), then interpolation between known points; the maximum is never lower when colder. A Model without known frequency steps now plans with these limits (the 5 kW J keeps its confirmed steps). `sensor.wpo_reference_table` shows the limits in use with each value's origin and which points were estimated locally. **Export hardware data** (button, and the service `wp_optimizer.export_hardware_data` returning the YAML): a draft for the Model file with these values per outdoor point and a source naming the export, aggregated only (no time series, no location, no entity names), to paste into the *Hardware data* issue form ([#9](https://github.com/Heronimonimo/HeishaOpt/issues/9)). The model build writes no estimates: the public monitoring data has no compressor frequency.
- **Hardware-data export: the hourly maximum frequency per 1 °C** of the unit's own outdoor reading (`hourly_max_hz`: the highest hourly mean frequency of whole steady heating hours, no defrost or hot water, with the hours and how many sat at that level) and the **maximum-frequency steps drafted from it** (`frequency_max_steps`), ready for the Model file (issue #9).
- **Heat delivered to house / to hot water** (`sensor.wpo_heat_delivered_house`, `sensor.wpo_heat_delivered_hot_water`; kWh, only increasing, kept over restarts): Heat delivered = house + hot water (both start at 0 with this version).
- **Corrected water sensors and heat counters** (`measured_history.py`): *Corrected flow temperature*, *Corrected return temperature* and *Corrected flow rate* (`sensor.wpo_corrected_flow_temperature`, `…_return_temperature`, `…_flow_rate`): the readings with the correction in force now (the water sensors' offset, the flow sensor's zero; both as attributes, with the flow factor). Three energy counters for the Energy dashboard (kWh, only increasing, kept over restarts): *Heat delivered* (`sensor.wpo_heat_delivered`: the positive part of flow × ΔT, heating and hot water), *Heat removed by cooling* and *Heat removed by defrost* (`sensor.wpo_heat_removed_cooling`, `…_defrost`: the negative part, split by the defrost state; negative heat with the compressor off counts in neither). The integration's own 5-minute history also keeps the corrected outlet, inlet and flow per row.
- **Water sensor calibration** (`watercal.py`, like the flow sensor's zero): the inlet and outlet sensors' absolute offset (an installer's *Sensor setup* in the heat pump's menu, −2…+2 °C, or a sensor's own error) is estimated from circulation with the compressor off (against the exchanger sensor, TOP49) and checked against the condensing temperature (the plate condenser cannot leave the water above it). Every model then takes the corrected water temperatures (*Correct the water temperatures*, expert switch, on by default; nothing changes without an estimate); the steering keeps the heat pump's own readings (the plan's water aim is converted back). With the correction the house fit takes the emitter exponent the hydraulic part fits on the true water (radiators plus a fancoil: about 1.1 instead of 1.3-1.4). Advice on the dashboard: how much to lower both offsets in the menu (keeping ΔT). On the developer's unit (inlet +1.5, outlet +2.0 set in the menu) the readings were 2.2 K high; the outlet then read above the condensing temperature at low output and the emitter exponent came out 1.4.
- **Water loop model, the second part of the three-part setup:** the circuit as flow per 1000 pump rpm (a shift of more than 10 % now: the circuit changed, e.g. a valve, a fancoil or a bypass) and the range the Water loop model was fitted on (`sensor.wpo_water_loop_model`, with its fit: see *One Water loop model fit* above). The house fit reports its own range too (`sensor.wpo_fit_status`, `house_envelope`).
- **New optional sources, found automatically:** *Water after the plate exchanger* (TOP49), *Discharge* (TOP50), *Liquid line* (TOP51), *Coil outlet* (TOP53), *Inverter temperature* (TOP55), *Fan speed* (TOP62).
- **The flow sensor's zero is measured and corrected.** HeishaMon's flow sensor can drift: on the developer's unit it read 0.13 l/min with the pump off for years, crept to 1.56 l/min over Dec 2023 – Mar 2024 (reset on 13 March) and again from July 2026 (0.85-0.95 l/min now), so flow and heat read 5-8 % high (a test with another pump switched off ruled out real flow). The zero is now measured at every pump stop (pump and compressor off, after a minute), interpolated in time and held after the last stop, and every model uses the corrected flow: the net heat, the water and ΔT tracking, the defrost idle check, the pump steering (its minimum flow is then on the safe side of the heat pump's own check) and the pump calibration; the fits correct the history (HeishaMon's heat, and the net heat recorded before this version). Pump info: `flow_now` (corrected), `flow_raw`, `flow_sensor` (offset, last zero, stale, `check_sensor` above 0.4 l/min: worth checking the sensor's plug and the filter).
- **What it is busy with:** `sensor.wpo_activity` (*fitting*, *planning*, *calibrating the pump*, *pump calibration requested*, *idle*) changes the moment a fit, a plan or a pump calibration starts; its attributes give per job the start, end, duration and result. A second press of *Fit now* while a fit runs, of *Replan now* while one plan runs and one more is already queued, or of *Calibrate the pump* while a calibration is requested or running is refused with a message in the frontend instead of starting it twice. Dashboard: *Busy with* in the *Learning* and planning settings, a status line under *Learning* (last fit, pump calibration), and the *Calibrate the pump* button ([#6](https://github.com/Heronimonimo/HeishaOpt/issues/6)).
- **Pump calibration records the water temperatures:** per duty step the inlet, outlet, exchanger and outdoor temperatures are averaged, and `sensor.wpo_pump` shows the water's drop over the unit per flow, split into a constant part (a sensor difference) and a part that grows with (water − air) / flow (a heat loss in the outdoor unit, W/K). On the developer's unit the drop with the compressor off is ~0.5 K at the usual flow and the two could not be told apart from normal running.
- **Local weather history** (`weather_history.py`, its own store file): the Open-Meteo fetch asks 92 days back the first time (and after a gap of 36 h), one day afterwards, and keeps 400 days of hourly temperature, wind, sun and humidity for the home's rounded location; used for the heating curve's cold point and the fits' weather.
- **Fewer starts in the plan:** a compressor start costs 0.02 kWh in the plan (`plan.start_tie_kwh`), so a plan that only differs by an extra stop and restart keeps running (with a flat price the model otherwise planned a 15-minute stop every ~2 h at minimum load on a cold night).
- **Every HeishaMon model recognised, splits included:** the model build's HeishaMon Model list (`tools/modelbuild/hw/hardware/heishamon_models.yaml`: all 91 models in HeishaMon's HeatPumpType.md; identifiers only: signature, label, indoor / outdoor / kit code, Series, kW, phase, HP KEYMARK certificate numbers, gaps) gives each Model in the manifest its HeishaMon signatures and labels, so the integration finds the outdoor unit from the TOP92 model string, splits, all-in-ones and hydraulic splits included (before, a split's label named its indoor unit and was not recognised). The list notes HeishaMon's own errors (#25 listed as T-CAP but the STD WH-UD12HE5, #55 "2ph" for the 3-phase WXG09ME8, #66 kit code typo).
- **Supported Models and user model reports** (model build): [Supported Models](docs/supported-models.md) is one table of every Model HeishaMon supports, the Models HeishaOpt steers first, with a checkmark each for HeishaOpt support, Panasonic data, KEYMARK data, frequency limits, OEM validation and user validation (`tools/modelbuild/support_table.py`; the Tests workflow fails while it is stale). **User model reports:** issue form *Model report* (label `model-report`, one YAML block, format in [docs/model-reports.md](docs/model-reports.md)), accepted with the label `accepted`; the workflow *User model reports* parses them into `tools/modelbuild/config/user_reports.yaml` (anonymised: issue number, Model, version, numbers) and regenerates the docs; seeded with the developer's own WH-MDC05J3E5. An accepted report that agrees with the map gives the *User validated* checkmark.
- **Issue forms for hardware data** and a pull-request template that asks for sources.
- Docs: the ESPHome OpenTherm example has two estimated boiler-output sensors (space heating and hot water, kW from the modulation level during a burn, split by `ch_active` / `dhw_active`), with a *Monitoring the boiler's output* section in `docs/hybrid.md` ([#1](https://github.com/Heronimonimo/HeishaOpt/issues/1)).
- **Panel:** the hybrid's second heat source is named by its kind (glossary: *Hybrid boiler*, *Electric element*, *Pellet stove*, *Airco*) in the plan graph and its legend, the Explore chip, the settings and a new status chip while it runs (with its own icon); the kind choice lists those names. A plain mouse wheel over a graph scrolls the page as before; the first time, a short hint says how to zoom (Ctrl/⌘ + wheel or pinch, drag, double-click), once per browser.
- Panel, *What it learned*: a graph of the warmest room temperature the heat pump can hold as a 24 h average per outdoor temperature (−10…15 °C), as a band from a windy grey day to a calm sunny day with the typical day in the middle, against the comfort target. Fit status `heat_balance` has a new `max_room` list for it.
- Panel: the same graph shows, on a second axis, how many days a year each daily mean outdoor temperature occurs at the home location (last 30 winters of Open-Meteo's historical weather, ERA5; fetched once a year with the location rounded like the forecast); the text says how many days a year it cannot hold the setting. `heat_balance` has `climate` ([°C, days per year, share of winters with a day that cold or colder]) and `climate_years`.
- Panel, status row: two chips with when the last fit and the last plan were made (today: the time, earlier: the day and time; red when the fit is older than 8 days or the plan older than 30 minutes).

### Changed

- **Unit maps come from Fit round R1 (variant B), the owner's choice of 16 Dec 2026** (`tools/modelbuild/config/current_round.yaml`): R0's per-Series recipes refitted on today's points and limits. The J and L sets are unchanged; TC is refitted under its known maximum steps (Panasonic MAPE 15.9 → 10.5 %), K includes UDZ09KE5's KEYMARK listing 7183. The L override (condenser split and evaporator gap fitted, `R1/tilt-bsplitcoil`) is under review.

- Model build: the **Simple model is now called the Cycle model** (owner, 16 Dec 2026; the first cycle model, v9, was never released). The package moves from `tools/modelbuild/simple/` to `tools/modelbuild/cycle_model/`: run `python -m tools.modelbuild.cycle_model.model` (and `cycle_model.defrost_eplus`); rounds that name `simple.model` still resolve. Nothing changes in the fit or the maps.
- **Panel: one time format everywhere** (issue #10: the power and cost graphs showed AM/PM while the rest used 24 h): every graph's time axis and every time label follows Home Assistant's own setting (Profile → Time format: 12 h, 24 h, or the language's custom; `hour12()` / `timeVals` in the panel), instead of uPlot's built-in 12-hour labels and a fixed 24 h elsewhere. The smoke test checks that every time graph uses the one formatter.
- **Setup: the hybrid by its own box.** *I have a second heat source* on the first screen opens the hybrid step (before: only through *More settings*), like the heat meter's box; *More settings* keeps the sources and other heat sources. The hybrid step now stores *Second heat source active* (it was shown but not saved).
- **Setup:** *Price already includes tax and VAT* defaults to on for a fixed or two-rate tariff (a contract price is usually all-in; dynamic stays off); the price parts' defaults are labelled *Dutch values (2026)*, change them for your country; price units show the currency set in Home Assistant; the hybrid step links the Hybrid page; Configure is titled *Show or hide the panel*; the *Sources* step's *Found* list shows what will be used (the chosen HeishaMon device and sources), not discovery alone.
- **Links to the documentation site:** the setup, the repair issues, the panel, the fit's messages and the integration's *Documentation* link point to https://heronimonimo.github.io/HeishaOpt/ instead of `blob/main/docs/...` (those files are not on `main`).
- **Docs fixed against the code:** a repair issue for writes appears above 60 an hour (not 20); mode `on` is offered only for a Steerable Model (not every supported one); the daily fit runs when the next day's prices come in (not at night); Tibber's own integration has no price list (dropped from the price label; use Nord Pool or ENTSO-e); the HeishaMon fallback rules are recommended for every install in mode `on`, not only for the alternative-sensor boost.

- **Panel: graph axes** show the decimals their tick step needs on every axis (the room temperature 22.5, 22, 21.5 instead of 23, 22, 22), the prices included.
- **Panel: light / dark button** next to the Mode in the bar: the panel follows Home Assistant's light or dark theme until you click it; the choice is kept in this browser only, and clicking back to Home Assistant's own scheme follows it again. The demo opens in dark; its own bar keeps only the title and the hint (the light / dark and phone-width buttons are gone), and the docs screenshot is cut from the panel itself, whatever the bar's height.
- **Panel: pump graph:** *What it learned* shows **Pump: flow against power**: the pump calibration's points (coloured by duty) and its fitted curve, the hours the pump ran with the compressor off, and a pointer to *Calibrate the pump* when there is no calibration yet; `sensor.wpo_pump` gains `curve_line` (the fitted curve as flow and power pairs) and `aux_w`.
- **Panel actions on the Settings tab:** the *Learning* card leaves *What it learned* (which keeps its tiles and graphs, with a pointer): *Busy with*, *Learn now* and *Use the learned values* are under Settings → Learned values, *Calibrate the pump* under Advanced → Pump, *Plan again now* under Mode; each with an (i), pressing the same buttons as before.
- **The documentation site and the demo are published from releases**, not from `dev` (`pages.yml`, on a full release; by hand for any tag): the site, the demo and its screenshot (now made in the same run from the demo, `tools/docs_screenshot.py`) always show the version HACS installs; the version is in the demo's bar and the site's footer. The README has no screenshot (the site has it).
- **The documentation site and the demo are published from releases**, not from `dev` (`pages.yml`, on a full release; by hand for any tag): the site, the demo and its screenshot (now made in the same run from the demo, `tools/docs_screenshot.py`) always show the version HACS installs; the version is in the demo's bar and the site's footer. The README shows the same screenshot, loaded from the site, so it follows each release.
- Panel: axis labels get the decimals their tick step needs (the room axis showed 22, 22, 21, 21 for steps of 0.5 °C).
- **All 40 Panasonic air-to-water HP KEYMARK subtypes** are in `tools/modelbuild/hw/data/keymark/` (fetched 16 Dec 2026): the 14 new ones (tank, AiO and HRS combinations; second listings of the K 3-9 kW with the new indoor unit WH-ADC0309K0E5A) have `models: []`, so no Model reads them and no fit changes. Their space-heating rows equal the subtype the Models use, except the second K listings (7205, 7183): the new indoor unit differs, and 7183 gives other colder-climate values for the UDZ09KE5 than 4685 (16 rows), noted for review.
- **All 40 Panasonic air-to-water HP KEYMARK subtypes** are in `tools/modelbuild/hw/data/keymark/` (fetched 16 Dec 2026): the 14 new ones (tank, AiO and HRS combinations; second listings of the K 3-9 kW with the new indoor unit WH-ADC0309K0E5A) have `models: []`, so no Model reads them and no fit changes. Their space-heating rows equal the subtype the Models use, except the second K listings (7205, 7183): the new indoor unit differs, and 7183 gives other average-climate W55 values for the UDZ09KE5 than 4685 (16 rows).
- **Table points as public data, out of the Model files** (ADR-0011, supersedes ADR-0006): the raw HP KEYMARK CSV export of each of the 26 Panasonic subtypes is committed in `tools/modelbuild/hw/data/keymark/` (fetched 16 Dec 2026; an attribution README: not under the repository's licence), mapped to its Models by `subtypes.yaml` there, which also holds the 9J exclusion and the 5J correction (were `keymark_exclusions` / `keymark_corrections` in the Model files). The Panasonic table points are `hw/data/panasonic/<code>.csv` with their sources in `sources.yaml`. Nothing derived is stored: `hardware_config.load_models` attaches each Model's `table_points` (KEYMARK points computed from the CSVs by `hw/keymark_data.py`), so the fits, checks and manifest read the same points as before (checked for all 51 Models). The Model files lose about 600 lines each; `validate` refuses table points in them. `python -m tools.modelbuild.keymark --refresh` re-fetches the CSVs; the build workflow no longer fetches KEYMARK.
- **Settings on the panel, Configure trimmed:** every setting is edited on the panel's *Settings* tab except the setup's choices (Model, sources, HeishaMon device and address, tariff and prices, second heat source, other heat sources), which it shows read-only with a pointer to *Reconfigure*; the advanced settings, learned-value overrides, Power limit schedules, the HeishaMon setup and installing HeishaOpt's rules (new admin-only websocket command `wp_optimizer/heishamon`, after a confirmation) are there, a change shows *reloading…* until HeishaOpt is back, and *Configure* keeps only *Hide the HeishaOpt panel in the sidebar*; `wp_optimizer/set_source` is gone and `set_setting` refuses setup values. Stored options keep working.
- **Panel preview data:** the synthetic data of the preview and the smoke test come from one small seeded model of a Dutch winter (a 0.23 kW/K house, a 9 kW split heat pump, day-ahead prices): the plan heats more in cheap hours, the room stays in its comfort band, and COP, flow and return, frequency, costs and the x-y graphs agree with each other; history and plan meet at now.
- **Panel, settings and explanations:** every setting is on the *Settings* tab only (the Power limits, Steering and second-heat-source-now settings between the Heat pump graphs and the pointers to the settings are gone). The Settings tab is a column of fold-outs in the order Mode, Comfort (both open), Costs and tariff, Power limits, Steering, Second heat source, Sources and sensors, Learned values, Advanced (the *Show the advanced settings* switch is gone); which are open is kept for the browser session. Explanations move behind an (i) tooltip (hover, tap on a phone, keyboard focus; Escape or a tap elsewhere closes it): one per graph in its title row, per setting and per fold-out, replacing the paragraphs under the graphs and in the settings. *What it learned* shows its key figures as tiles (heat loss, stored warmth, people and appliances, falls short below, radiators' maximum, after a start, heat pump data, other heat sources), each explained behind its (i), instead of the summary paragraphs. No setting, entity or service is removed.
- **Panel:** the *Comfort* settings card moves from *Now & plan* (next to the room graph) to the *Settings* tab, where it is the first card; the zoom presets *7 d* and *30 d* are gone (zoom out instead). The price and cost-per-hour graphs move from *Now & plan* to the top of *Costs* (with the zoom row); the price text card (cheapest / most expensive hours) is gone. Legends: no *Time* row, and no *(plan)*, *(measured)* or *(corrected)* in the series names; the raw HeishaMon heat, flow and water temperatures are no longer drawn (nor offered in Explore) where HeishaOpt's corrected value exists.
- **HeishaMon identity in one file** (ADR-0011): the Model files' `heishamon_codes` move to `hw/hardware/heishamon_models.yaml` as `aliases` (model, codes, source; `validate` checks that each code is claimed once), and their `top92_labels` are dropped: a Model's labels are its entries in that file (`hardware_config.top92_labels`). The manifest's aliases and the map header's name are unchanged.
- **Fit rounds and the current round** (ADR-0011, first step of the layout): the current fit is one Fit round, named in `tools/modelbuild/config/current_round.yaml`; `tools/modelbuild/rounds/R0/` is the baseline, assembled without refitting from the 13 parameter sets current before (one `params/<SERIES>.json` per Series, each with the study it came from, and the round's fitted maxima in `round.yaml`). The earlier CI rounds and parameter sets move unchanged to `tools/modelbuild/studies/rounds/` and `studies/params/` (paths inside them updated); `params_set` leaves the Series files. `check_model` scores a Model with the current round's set; `python -m tools.modelbuild.current [--check | --fitted-max R]` shows and checks the rounds.
- **Model build** (ADR-0010):
  - The fit takes the Auxiliary loads off every KEYMARK point before comparing: the Electronics (P_SB), the Internal pump share (EN 14511-3 Annex F at the rated flow) and the expansion vessel heater below 3 °C on the J and the T-CAP (`tools/modelbuild/aux_loads.py`, `config/aux_loads.yaml`).
  - The 9J's average-climate W55 KEYMARK rows are left out by its Model file (`keymark_exclusions`).
  - The current limit applies to the Map electricity less the Electronics.
  - `publish_maps` refuses a map whose frequency limits differ from its Model file.
  - OEM validation adds the Electronics explicitly.
  - No fitted flow scale (`hzs`, owner 15 Dec 2026): the refrigerant flow is displacement × the Series' rps per Hz (1.0); `--free hzs` and `--ds-flow` are gone and `build_maps` refuses a set fitted with an `hzs` other than 1.
  - `--defrost-heat`: defrosts cost heat (the unit runs at q / (1 − L)) instead of electricity; the map heat is net of defrosts. Round NH1 refits every Series this way, the defrost size set from the OEM units (J 0.2045, L 0.230; the other R32 Series the J's).
  - The H generation (R410A) Series with HP KEYMARK certificates are fitted (round H1): HS12 (WH-UD12/16HE5/E8),
    TCH (T-CAP monobloc WH-MXC09H3E8 / MXC12H9E8), TCHS (T-CAP split WH-UX09/12HE5/E8, UQ09/12HE8) and TCHS16
    (WH-UX16HE8 / UQ16HE8); whole unit KEYMARK 2.7-10.0 %, Panasonic 6.2-9.1 %. Their operating range, maximum
    current and pump data are from Panasonic manuals; the minimum is the T-CAPs' (19.5 / 35 Hz), the T-CAP H maximum
    the T-CAP J's by analogy and HS12's from its fit (cold and mid bands), all low confidence. The other H Models
    gain their maximum current.
  - Every fitted Series file names its current parameter set (`params_set`); `check_model` reports and scores a
    Model with it instead of the alphabetically first set that includes the Model (an older set for the J, K, K3
    and T-CAP J), and adds a Model to it (`--base`). `hardware_config.validate()` checks the set exists and covers
    only the Series' Models.
  - The K3 (WH-UDZ03KE5) has a maximum frequency: no owner reading or manual gives one, so it is fitted as the K's
    (round K3M1): 58.5 / 53 / 37 Hz at outdoor <= -7 / -7..5 / >= 5 C, low confidence; its heating current limit
    (11.0 A), maximum current (12.0 A) and input (2.59 kW) from service manual PAPAMY2306062CE. Its set nh1_k3 is
    unchanged (a refit under the maxima gives the same errors). The K3 is now ready to build. An owner's minimum
    table (32 Hz to about -2 C, 24 / 20 / 15 Hz warmer; frequency log round FR2) is logged, not applied: with it the
    fit worsens (Panasonic 6.0 -> 8.6 %) and the fitted maximum moves to about 67 / 67 / 41 Hz.
  - The split H generation service manual (PAPAMY1707075CE rev. 9) has no compressor frequencies in Hz; its heating
    current limit (Total Running Current Control X) is now in the Model files of WH-UD12HE5 / UD16HE5 / UX09HE5 /
    UX12HE5 (24.1 / 26.1 / 24.1 / 28.1 A) with their maximum input power; the UX09HE5's maximum current is 29.0 A
    (was 25.0 from the planning manual). The limit does not bind at any fit point: the H1 sets are unchanged.
  - The T-CAP K split (WH-UXZ09/12KE5/KE8, Series TCK) is fitted (round TCK1, the T-CAP J recipe; whole unit
    KEYMARK 10.7 %, Panasonic 7.1 %). No T-CAP K frequency reading exists: its minimum is the other T-CAPs' (19.5 Hz,
    35 Hz at and below +2 C) and its maximum the T-CAP J 12 kW's (82 / 68 / 46 Hz, the 9 kW x 9/12), low confidence;
    a fitted maximum was not identified (25-120 Hz across starts). UXZ09KE5 has no HeishaMon model entry.
  - Frequency research round FR1 in the log (J, JS, K, K3, L, TC, TC16: 205 readings; quiet and Powerful-mode caps
    logged apart). The T-CAP J 12 kW maximum is now 82 / 68 / 46 Hz (below -4 / to +5 / above +5 C, one snippet,
    replacing 81 / 67 / 42) and the 16 kW's scaled maximum follows it; the L 9 kW's -11 C step (94 Hz) is now high
    confidence (three owners). No reading exists for the T-CAP K; the L, J and JS steps were confirmed, not changed.
  - The frequency log (`hw/hardware/frequency_log/<SERIES>.yaml`, `frequency_log.py`): every compressor-frequency
    reading per Series with its source and status, appended per research round; FR0 holds the 79 readings behind
    the frequency chart.
  - Known maximum steps are an upper bound in the fit as in the integration (`step_cap`): always a hard ceiling,
    never a value cells are pinned at. The split J 7 / 9 kW get the owners' step below -10 C (86 / 95 Hz); round UB1
    refits them (table electricity 5.45 -> 4.51 %), fitted maxima above the step 63.5 / 72.5 Hz.
  - T-CAP J (WH-MXC09J3E5/J3E8, MXC12J6E5/J9E8, MXC16J9E8) ready to build: the 9 kW gets maximum steps 69 / 60 / 49 /
    36 Hz (forum snippets, low confidence), the 16 kW the 12 kW's maximum scaled by heat over displacement (70 / 57.5 /
    36 Hz, low); the 9 kW E8 and 16 kW get their service manuals' current limits (9.4 A, 15.4 A).
  - Fitted maxima follow every fit round (`fitted_max.py`, owner 15 Dec 2026): the split J and K Models' estimated
    maxima now come from round NH1 (higher than FM1's: without the flow scale the fit needs more Hz).
  - Series K3: the 3 kW split K (WH-UDZ03KE5) on its own hardware, first fit K3F1. Pump duty floor 80 for the J and L (the pump calibration starts there).
- **Auxiliary loads in the plan** (ADR-0010):
  - The Electronics come from the unit map's header.
  - The pump's electricity comes from your pump calibration, else from a daily fit on your own 5-minute history (pump running, compressor off), else it is not counted: no KEYMARK default any more.
  - The expansion vessel heater (30 W below 3 °C, J and T-CAP) counts per plan step while HeishaMon's anti-freeze mode is on.
  - The plan sensor's `not_counted` lists what it leaves out: the base-pan and crankcase heaters (power unknown), and the pump before a calibration or the history fit. *Unit map: power now* shows the Auxiliary loads.
  - New optional sources: anti-freeze mode (HeishaMon TOP109) and external pad heater (TOP114), found automatically.
- **Hardware files**:
  - Per Model: rated flow and internal pressure drop.
  - Per Series: pump motor input and Unit heaters (expansion vessel, base pan, T-CAP crankcase), checked by the validator.
  - T-CAP: heating operating range (flow 5–41 l/min).

- Plan: every frequency limit per step goes by the heat pump's own outdoor reading expected in that step (forecast + learned local shift; with the alternative sensor T + offset + slope × T), now also the minimum stable frequency (minimum output) and the maximum where no learned steps are used; the map's heat stays at the forecast air. The steps carry `t_reading` / `t_reading_alt`. Identical without a learned shift.
- Plan: the unit map is read at the air at the outdoor unit (forecast + learned local shift; `t_air_unit` in the steps) for every lookup of a step (maximum and minimum output, electricity and COP, frequency, pump choice, the power limit), and so are the heat balance and the measured saving's baseline (not when the outdoor source is the heat pump's own sensor); the house keeps the forecast. Before, the plan read the map at the forecast itself. Identical without a learned shift; +1 K at the unit gives about +3 % heat at a frequency and +2 to +8 % COP on the J 5 kW map.
- Plan: one rule for every frequency-limit lookup (`capacity.plan_reading`: the reading + 0.5 K, whole degrees), now also for the fallback on the Model's rows and steps (`unit_view.min_hz` / `max_hz`).
- Writes to the heat pump: the repair issue now appears above 60 writes in a rolling hour (was 20; `writes.limit_per_hour`), for now. Steering in direct mode can reach about 40 an hour (step-down pulses, two writes per frequency move, hold refinements); nothing is throttled.

- Panel: every setting can be changed in the *Settings* tab, no Reconfigure / Configure needed: the setup and expert
  values (tariff included), the sources and the HeishaMon device, the Power limit schedules, the Other heat sources,
  the learned values and hiding the panel. The same checks as the flows (admin only; websocket commands
  `wp_optimizer/set_setting`, `set_source`, `set_list`); a setup or expert change reloads HeishaOpt for a few seconds.
  HeishaMon's address, login and rules stay under Configure → HeishaMon (the panel never handles passwords).
- Panel: the status chips, Sensor health and Steering included, sit right below the title, above the tabs.
- Panel: a *Weather* tab with the outdoor temperature, sun, wind and humidity graphs (from *Now & plan*) and the learned
  air at the outdoor unit; a *Contribute* tab (model accuracy report, frequency data, hardware data, a Model that is
  not supported yet, report a problem), with the Model report card moved from *What it learned*.
- Panel: going through a graph shows the time under the cursor next to the shown window's time.
- **The panel shows HeishaOpt's own corrected values** where it has them, labelled as such, with the raw readings as optional series (in the graphs' legend, off until clicked; in *Explore* as *(raw)* quantities) and in the chips' tooltips: flow and return temperature from *Corrected flow temperature* / *Corrected return temperature* (raw HeishaMon outlet / inlet before), pump flow from *Corrected flow rate*, the house heat from *House heat power* (corrected flow × corrected ΔT), the outdoor temperature from the new *Outdoor air at the unit* with its forecast likewise shifted (the station before, or the heat pump's own reading when the outdoor source was HeishaMon). With *Correct the water temperatures* off or no offset estimate yet the labels say *uncorrected* and why; without the corrected sensors the panel falls back to the raw reading and labels it *raw HeishaMon*. The heating-curve, COP and frequency-limit graphs take the corrected flow temperature and never the heat pump's outdoor reading. The room graph keeps the room sensor and adds HeishaOpt's room estimate (the plan's start) as an optional series. `wp_optimizer/panel_data` returns the local air shift's parameters (`air`).
- **New sensor *Outdoor air at the unit*** (`sensor.wpo_outdoor_air`, °C): Open-Meteo's temperature now (with its wind and radiation) + the learned local shift for sun and wind (`p_air_offset`, `p_air_sun`, `p_air_wind`), like the fits and the plan; the outdoor source only when Open-Meteo is unavailable. Attributes `base` ("Open-Meteo", or the fallback), `base_c`, `offset_k`. Never the heat pump's own outdoor reading (about 5 K low with the alternative sensor on).
- **Fewer writes to the heat pump:** a move keeps its aimed target between checks (safe for the stop rule and the fast route); frequency bands 2.5 Hz up and down (were 1.5 / 2.0); the hold kept while the outlet is within −1.15..+0.9 K of it (were −1.0..+0.5 with wider edges); the start target kept while the outlet moves ≤ 1.5 K, a start / warm-up target re-set only when the outlet is more than 3 K above it. In the closed-loop simulation 43 instead of 46 target changes over three 45-minute move sequences with the same end frequencies, no stop, no fast route.
- The plan is computed about 1.4× faster with exactly the same result (47 test plans replayed identical): the
  stage results at one room/water/drop point are shared by every target state, with their interpolation
  weights; the COP tables are computed once per plan (also for the first plan with the building mass); the
  outlet rise, the comfort penalty and the start-up fractions without per-call overhead.
- ***Control by* removed:** always frequency control. When HeishaMon drops out, the frequency and the water temperatures go together, so water-temperature control was no fallback; only an install without a compressor-frequency source still sends the planned water temperature. The entity `select.wpo_control_by` is removed at start-up.
- **Fit window 40 heating days (was 60)** for new installs: retested walk-forward on four periods with the current house model and complete data, the room forecast 24 h ahead came out 9 % better on average and better in every period; a higher heating-day threshold (6–12 h) did not help once days without data no longer fill the window. Existing installs keep their *Fit window* setting (set it to 40 to follow).
- **The fit uses only days with complete data.** A heating day counts (for the fit window and the house fit) only when every hour has the room, outdoor temperature and heat, and wind, sun and flow where those sources have data. Before, days with heating but missing room data took places in the window and contributed nothing: with the room statistics missing for half a year, a 60-day window at the start of this season held 6 days of data and fitted a heat loss of 1.25 kW/K. Today's unfinished day no longer counts either.
- **Day/night transition: warm by the day start, cooling from the night start.** The rise towards the day now ends at *Day start* and the drop towards the night begins at *Night start*; until now the transition was centred on the start times, so with 07:00 and 120 min the room was only warm at 08:00. Stored times are moved once at the first start (day start later, night start earlier by half the transition), so nothing changes until you set new times; the log line "Day/night start times moved once" shows the conversion. The transition is capped at half the shortest period.
- **The heating water is the loop's mean temperature, not the outlet.** While the heat pump heats, the outlet reads half its ΔT above the water in the loop; when the compressor stops it falls to about the loop's mean within a minute (measured: 2.1 K at a ΔT of 3.2 K), while the radiators notice no step. The water node, the emitter fit (radiator law on the water's mean), the water-capacity fit and the live water state now use the mean of outlet and inlet; the plan's flow is the outlet: the water's mean + half the ΔT at the pump flow the heat pump runs at for that heat (the duty the pump steering chooses, else the user's duty on the calibrated curve, else the pump flow last measured while heating, else *Pump: ΔT to aim for*). Before, the plan put the water 1.6-1.7 K too warm in the minutes after a stop and the outlet 0.3-0.5 K too warm in the first half hour after a start. The water capacity is fitted against the measured mean (so the pump flow of the time counts). The integration's fit on the last 60 heating days and 10 days of 5-minute data here: water capacity 0.11 → 0.175 kWh/K (error 0.70 K on the outlet → 0.48 K on the mean), radiator coefficient 0.109 → 0.130 (the same heat at a lower mean), the house model's room error 24 h ahead 0.140 → 0.139 K and over the last 7 days 0.144 → 0.138 K (bias +0.064 → +0.049 K; the hourly heat into the rooms no longer counts the half ΔT in the minutes the compressor is off), the drop after the heat stops 0.187 → 0.196 K (error after stops 0.090 → 0.092 K). The next fit refits them; without an inlet reading nothing changes.
- **Steer the pump duty is off by default** on a new install: it needs a pump calibration first (the switch already refused to turn on without one, but showed on). An existing install keeps its switch state.
- **Backup heater power from the Model file:** without the setting or the installer menu's value (TOP147), the heater's power was read from the digit in the model code; it now comes from the Model file (`backup_heater.stages_kw`) through the manifest (`backup_heater_kw`), like every other hardware value.
- **No fixed frequency in the water-sensor check:** the physics bound of the water sensors' offset (WaterCal) took "low output" as 15-27 Hz, the 5J's numbers; it now runs from the Model's running threshold up to 1.4 × its lowest frequency (J: 15.6-27.3 Hz). Its other thresholds moved to `settings.yaml` (`water_cal`).
- **The maximum frequency is a step function, flat between its steps.** A Model file can give it directly (`frequency_max_steps`: up to which outdoor reading which maximum; the grid rows must match it, checked by the hardware validation); blank grid points of the maximum are filled with the warmer neighbour's value instead of a slope.
- **Pump steering corrects its curve while the compressor runs.** The calibration runs with the compressor off; running, the same duty gave another speed (8 Dec, compressor on: duty 94 1888 rpm against 1955 calibrated, about −70 rpm over the range) and the speed stopped at a ceiling (duty 130: 3100 rpm where the line said 3276). Per duty the speed measured while it stands 3 minutes with the compressor running is kept (10-minute average, 14 days), unmeasured duties take the calibrated line moved by the median offset, a duty well below that offset marks a ceiling (no more flow above it), and the flow per speed (the circuit: valves, a bypass) follows measured ÷ calibrated (0.8-1.25). The steering, the minimum-flow guard, the plan's pump flow and the ΔT table use that curve. `sensor.wpo_pump`: `live_correction` (offset, ceiling, flow per speed, the duties seen); `flow_at_duty_now` from it. A new calibration resets the flow per speed.
- Glossary checked against the code: new terms (Mode, Water target, Plan step, Comfort target, Free band, Model bias,
  Room estimate, Start-up profile, Model file, Simple model, Frost term, Plan saving, …), unused ones moved under Model
  build, entries shortened. Labels follow it: "House model: …" and "Water loop model: …" instead of "Model …",
  "second heat source", "Second heat source active", "defrost guard" in the alternative-sensor switch, fit window
  "(house and water loop)", refrigerant sources "diagnostics only". Panel: "Model bias" in kW (was shown as K). Entity
  IDs, settings keys and stored values are unchanged.
- **One rounding rule**: every value HeishaOpt shows or stores is rounded by its kind of quantity, with the decimals of one table (`settings.yaml` `rounding`: temperature 2, power_kw 3, energy_kwh 4, frequency_hz 1, flow_lpm 2, cop 2, ratio 3, money and price 4, …) through one function (`models/rounding.py` `rnd`). Before, about 260 places chose their own decimals: a heat in kW was shown with 1, 2 or 3. Some attributes therefore show one decimal more or less than before (e.g. the plan's heat with 3 decimals, the reason text's planned flow with 2). A test keeps it that way.
- **Unit maps 2026.12.11-3:** the unit's electronics are in the map's values (the header says so; older maps still get the manifest's `electronics_kw` added) and the header carries the frequency steps.
- **Calendar versioning like Home Assistant:** releases are numbered `YYYY.M.P` (betas `YYYY.M.PbN`), starting after 0.28.0-beta.2; the *Release check* workflow accepts the new tags. Breaking changes are listed under *Breaking* in the changelog, not signalled by the number.
- Panel, the top graph: the electricity is drawn in front of the heat, both from zero, in a dark shade of the heat's own colour (grey measured behind *now*; orange at minimum load and blue heating in the plan), so the heat above the electricity is what the outdoor air gave.
- Panel, hybrid: the second-source line says what the plan means instead of a bare `on` / `off`: *heat is planned for this interval* (water temperature, output, until when), *no heat is planned for this interval* (marked not available, next planned time or none in the rest of the plan), or *no current recommendation* with the reason (hybrid off, no valid plan); still labelled *recommendation (shadow mode)* in shadow ([#5](https://github.com/Heronimonimo/HeishaOpt/issues/5)).

### Fixed

- Model build: the fit and the scores lost the EN 14511 rated points (A7/W35, A7/W55) and the nominal capacity when the table points left the Model files (16 Dec 2026): `simple.model` read them with a regex on the file's text. It now reads them from the Model's KEYMARK source (`rated_values`, computed from the CSV), so the rated Panasonic cells, the cells pinned at the maximum (`--pin-max below`) and the KEYMARK points' return temperatures (5 or 8 K x heat / rated heat) are as before. `tests/test_rated_values.py` freezes them for a J, L and K Model.
- **Frequency report** (panel box for an unsupported Model): the *Share frequency data* button never showed (it was hidden for exactly the Models the box is for); it now shows once the history gives the link (`min_hours` whole running hours). A report from an unsupported Model no longer names the Model "unknown": `model` is null and the unit is named by HeishaMon's model string (`top92`, its label or the 10 bytes) and the unit codes in it (new field `unit_codes`; a hand-chosen Model goes along as `hp_model_setting`); the issue title uses the first unit code, and the box names the unit the same way. The link is capped at 8000 characters (bins with the fewest hours dropped first; one line per 1 °C stays far below it).

- Panel texts: the *Water loop model* graph no longer promises a dashed *House model fit* line (that fit is gone); the HeishaMon note no longer mentions a login (there is none); the Weather note no longer speaks of a forecast source choice (Open-Meteo is the only one); the *Backup heater power* label says where 0 takes the power from (the capacity set on the heat pump, else the Model's).
- README: zone 1 direct mode has to be set on the heat pump by you; the setup asks for a weather entity, used only when Open-Meteo fails.
- Unit map lookup (`models/unit_map.py`): with maps whose columns hold the at-limit values above the current limit (from map version 2026.12.13-3; heat flat there), *Hz for a heat* searches only the part where heat rises and stops at the current-limit crossing; before, a heat at or above that plateau divided by ~0 and gave an absurd frequency (the electricity was already the limit). Maps without flat parts (2026.12.11-3 and older) give exactly the same results (test on the published 5J map).

- Logo: the H's wave is level again (one sine wave meeting both posts at the same height), so it reads as an H, not an N; sidebar icon, brand images, panel header and README logos. The 12 Dec tilted H also showed as a blank square in the sidebar: it was drawn in the same direction as the square, so with Home Assistant's nonzero fill rule it was filled instead of cut out; the H now winds the other way (test added).
- *Set the heating curve* no longer pauses the steering: in direct mode the heat pump's curve high point
  (Z1_Heat_Curve_Target_High_Temp) is the direct water target, so the curve writer now leaves it to the steering
  instead of writing the curve's floor there, which the steering took as a change by someone else (paused 2 h).
- **Heating curve written ~2.3 K too cold, plan water target on the wrong scale** (*Correct the water temperatures* on): the House model gives the true water temperature, but the heat pump holds its curve by its own raw outlet reading, which reads the water sensors' offset (`water_offset_k`, e.g. 2.29 K) above the true water. *Set the heating curve* wrote the true values, so the heat pump would deliver water the offset colder than the House model needs (cold point e.g. 41 °C instead of 43 °C, floor 27 °C instead of 29 °C). Both water points are now written + the offset, as the direct water target already was; the outdoor points are unchanged, `sensor.wpo_heat_curve` shows `water_offset_k`. The plan's `water_target` (panel: *Water target (plan, for the raw reading)*) is now the target the plan would send (from the planned flow + the offset), so it lines up with *Water target sent* instead of sitting the offset below it.
- The heating curve no longer fails when the pump is stopped (or has no reading) after a running sample: the last
  flow rate is kept.
- The panel, its icons and the logo load anew after every update: the files' URLs carry a hash of their contents
  instead of the version (which stays the same on dev builds, so the browser kept the old panel).
- No errors just after a start: the live control waits until the unit map is loaded (no decision, no command; the
  water target sensor shows `waiting`), instead of a burst of "no unit map" errors.
- The setup's labels (translations) are read off the event loop (a blocking-call warning in the log).
- The Fit status sensor no longer recomputes the heat balance with every update (every few seconds, 3–4 s each on
  the event loop): it is kept 15 minutes, and computed again after a fit or a new comfort target, unit map or climate.
- **One maximum frequency everywhere**: the unit map's maximum output (the saving baseline, the heat balance, plan steps without a capacity) now takes the compressor's frequency steps, as the live steering and the plan capacity already did, instead of the nearest warmer grid row. The loaded map is no longer changed on every lookup: each caller gets its own view with the limits, steps and usual flow in force (a plan in the executor keeps the view it was given).
- **Blocking call in the event loop**: the panel and the model report read `manifest.json` for the version on every request (Home Assistant warned "Detected blocking call to open"); the version is now read once at import.
- **The plan's maximum heat follows the frequency limit:** each step's maximum heat was the unit map's heat at the frequency limit with the outlet at *Maximum flow temperature*; at the cooler outlet the radiators actually need, the plan then reached that heat below the limit (e.g. 4.47 kW at 32 Hz with a 34 Hz limit). The maximum is now the heat at the limit with the outlet the emitters need for it at the room the plan aims for (between the minimum and maximum flow temperature): about 4.7 instead of 4.5 kW at 7 °C outside (new setting `capacity.max_heat_iter`).
- **Configure → Settings, alternative-sensor boost:** the offset and slope just entered were put into the running settings for the defrost-guard check and stayed there when the check refused or the form was left; they are now only checked, and come into use when the form is saved.
- **Planning took ~10 min with pump steering on** (the plan's pump flow compared 8 flows in every evaluation: 8× the map lookups). The best flow is now chosen once per rounded condition (heat 0.1 kW, water / outdoor 0.5 K, humidity 5 %) per plan and the electricity looked up at it: about as fast as without pump steering.
- **Mode: "on" could not be chosen, and a chosen "on" turned into shadow after a restart.** Before the Model is known the Mode select shows "shadow" and offers only off / shadow; it was not redrawn once the Model was found (it is now), and a restart restored the shown "shadow" instead of the chosen mode (now kept in the attribute `chosen`). Until that restart HeishaOpt kept steering (pump duty included) while the select showed "shadow".
- **HeishaMon setup / rules: `POST /savesettings: ServerDisconnectedError`.** HeishaMon drops a connection after answering without saying so; Home Assistant's shared session reused it for the next request. Every request to HeishaMon now asks for the connection to be closed (`Connection: close`), so each one gets a fresh connection.
- Panel: badges for the corrected return temperature and the corrected pump flow next to the corrected flow temperature; a click opens the corrected entity (the raw HeishaMon reading in the tooltip).
- **Panel: the measured electricity price is all-in again.** The price and cost graphs read the supplier markup, energy tax and VAT from entities, which these setup settings no longer have since step 8, so they showed the price without them (the plan itself was priced right).
- **Panel: the corrected values everywhere:** the planned flow and return in *Water temperatures* were drawn on the heat pump's raw scale (the sensors' offset, e.g. 2.3 K, above the corrected measured lines); they are now on the corrected scale. The COP per outdoor temperature, Heating curve and Water loop graphs use the air at the outdoor unit (the plan's COP points at the forecast air at the unit), the Hot water heat power and COP are labelled as corrected, the heat-power and COP chips say so (raw HeishaMon heat in the tooltip), new tiles show the corrected flow / return and pump flow, the frequency-control text shows the corrected flow (the raw outlet named as what the steering compares), the water-target lines say they are for the heat pump's raw reading, and *Water sensors* points to Configure instead of a removed switch. A step-8 leftover entity (an unavailable `switch.wpo_correct_water_temps` or `switch.wpo_use_alt`) no longer overrides the Configure value in the panel.
- **Defrost guard could not read HeishaMon's rules:** its web read was shadowed by the forecast's method of the same name (`_http_get`), so every check failed with "takes 1 positional argument but 2 were given" and the guard showed *unreachable*. Renamed; a new test fails on any method name defined in two coordinator mixins. Its own reader of the page also stopped after the first network chunk (HeishaMon's /rules page is 41 kB, the editor near the end), so even then it reported *no rules editor*; the guard now reads `GET /rules` through the same HeishaMon client as the rules install (`hmweb`), so there is one reader and one writer (`POST /saverules`).
- **Frequency limits with the alternative outdoor sensor** (panel, *What it learned*): the graph drew the frequency steps and the Reference table (which go by the unit's own outdoor reading) and the measured hourly maxima (by the real air) on one axis, so the higher maxima with the sensor on did not fit the steps. It is now drawn against the real air at the unit: the steps without the sensor and, dashed, with it on (the air where the shifted reading T + offset + slope·T crosses each step), and the measured hours split into sensor off and on (judged per hour from the unit's reading against the air). The plan's *Max frequency* is now exactly the unit's step at the reading it will see (with the sensor's lower reading when that gives more) instead of the frequency back-computed from the maximum heat (could be 1-2 Hz off); the plan rows add `hz_max_off` (the limit without the sensor), shown in the frequency graph as *Max frequency without the alternative sensor*. `sensor.wpo_reference_table` adds `alt_reading` (offset, slope, the reading offset with the sensor off, available / in use / state).
- **Reload failed:** reloading the integration (or removing it) failed with "a coroutine was expected" from the measured-saving tracker's unload callback, which left HeishaOpt stopped until a Home Assistant restart.
- **Heat pump model found after the start:** when HeishaMon's model sensor loads later than HeishaOpt, the unit map is now loaded as soon as the Model is known, instead of after the next daily update.
- **One correction of the measured history for every path:** every reader of the history gets the same rows as the fits: the flow sensor's zero, and the offset of each row's own day on the outlet, the inlet and the lowest outlet. `hydraulics.py`, `watercal.py`, `history.py` and `modelhist.py` are merged into `measured_history.py`.
- **Steering stayed paused after someone else's change:** a value changed by someone else paused that item for 2 h, but at the end of the pause it was compared with HeishaOpt's own last command again and counted as a new change, so the pause re-armed itself every 2 hours and the steering never came back (7-8 Dec: pump duty 80 set after a pump calibration, 83 sent before it; pump steering paused at 23:19, 01:19, 03:19, ...). Their value is now the reference; at the end of the pause HeishaOpt steers again.
- **Frequency hunting under a power limit:** with *Power limit for the plan* at 1200 W the compressor bounced between 33 and 44 Hz at every check for half an hour (8 Dec, the average at the limit, peaks 1365 W). Two causes, both fixed: (1) the heat pump's steps at 33-44 Hz were 2-4x the step table measured at low load (−1.5 K: −8 Hz, +2.0 K: +11 Hz), so every correction overshot; the controller now learns the steps it sees ÷ the table per direction (0.5-3x) and picks targets with it (a simulation with 3x steps: 31-47 Hz and 20 jumps in 20 minutes before, steady at 37-38 Hz after; `step_gain` in the check clock info). (2) The frequency limit took the high pressure now for every frequency, so it moved against the compressor (40.6 Hz while at 33 Hz, 38.9 at 44 Hz); it now moves the pressure with the frequency (+7.3 kPa/Hz, fitted on 2440 5-minute periods), and while the heat pump is off the plan's model is used (the standstill pressure says nothing about running).
- **A stale max pump duty from HeishaMon is no longer a change by someone else.** After a reconnect HeishaMon can republish an old duty (seen: 96 while the pump ran at the 83 sent, pausing the pump steering for 2 h several times on 5–6 Dec). A reading that differs from what HeishaOpt sent is now judged after 90 s by the pump itself: if the measured flow fits the sent duty better on the pump curve, it is stale and HeishaOpt keeps steering; if the flow follows the new duty, it is a real change and the steering pauses as before.
- **No false "changed by someone else" just after a restart.** In the first 5 minutes after Home Assistant or the integration starts, a value that differs from what HeishaOpt last sent may be stale (an MQTT retained state: the max pump duty showed an old value after a restart, 6 Dec) and no longer pauses the steering for 2 hours; HeishaOpt sends its own value again.
- **No false "changed by someone else" after an on/off switch.** In the 5 minutes after the integration switches the heat pump on or off, values the heat pump changes itself (the water target, the pump duty) no longer pause the steering for 2 hours (seen 6 Dec 00:20: the target and the pump paused after a planned off).
- **The early ramp before a quarter hour skipped the guards:** in the last minutes before a step the controller steers toward the next step, which it read straight from the plan, so the power limit (and *Min on / off time*) did not hold there (live test: under an 800 W limit 46 Hz was wanted ahead of 12:30). The next step now goes through the same guards.
- **One-time setting conversions read the restore data again.** Home Assistant (2024 and later; 2026.11 here) no longer has the restore data's `last_states`; reading it failed silently, so the day/night start-time conversion of this release (and the v0.24 comfort conversion) did nothing. They now use `async_get_stored_state()`, with the old dict as a fallback.

### Removed

- **The YAML dashboard** (`dashboards/wp_optimizer_dashboard.yaml`): replaced by the **HeishaOpt panel** in the sidebar (see *Added*). A copy you pasted keeps working until an entity it shows is renamed; delete it, and the HACS cards it needed (apexcharts-card, expander-card, Mushroom) if nothing else uses them.

### Internal (no change for users)

- **Cleanup, unused code** (11 Dec 2026): the integration modules nothing imports any more (`unit_model.py`, `reference_tables.py`, `heishamon_models.py`; the Model comes from the manifest) and small unused helpers; in the model-build tools the finished studies (ADR-5, baseline, defrost, ML, diagnostics and others), their results and rounds, 69 old parameter sets and stray result files. The build keeps the rounds SVA19 (the fit), SVA19V (its validation) and MAPS3 (the shipped maps); `run.yaml` points at MAPS3. Git history keeps everything.
- **Cleanup, build-only files out of the integration** (11 Dec 2026): the hardware files (`hardware/`: Series, Models, refrigerants, the HeishaMon Model list) and the modules only the model build uses (`cycle_model`, `hardware_config`, `reference_tables_data`, `reference_tables_catalogue`, `defrost_plan`) moved to `tools/modelbuild/hw/`. The installed integration is about 1.3 MB smaller; it runs on the unit maps and their manifest only. Hardware-data contributions now go to `tools/modelbuild/hw/hardware/`.
- The heating curve is its own part (`coord.heat_curve`: heatpump/heat_curve_live.py); the HeishaMon link keeps the
  writes, the fail-safe and the Installer-settings check, with plain names (`to_dict`, `load`, `tick`, `entity`).
- The coordinator is composed of parts instead of eleven mixins: `coord.forecast`, `coord.planner`, `coord.local_fit`,
  `coord.live`, `coord.test_mode`, `coord.pump`, `coord.unit_map`, `coord.heishamon`, `coord.defrost_guard`,
  `coord.frequency_report` (part.py); the Model report is a function. Each part owns its state; the stored data and
  the entities are unchanged.
- The HeishaMon rules check is a coordinator part (`coord.rules`: state, client, check, start) instead of a mixin;
  the dead band is defined once (`check_control`).
- The plan's optimiser (`_optimise`, 400 lines) split into its parts: the state space, the timers, the value
  interpolation, the water table, the per-step preparation, the actions, the backward and forward pass and the plan
  rows; the same plans (47 test plans replayed exactly) at the same speed. The Local fit (`_async_fit`) split into
  its steps: history, hourly rows, Water loop model, House model, drop after the heat stops, finish.
- The remaining tunables moved from the code into settings.yaml (values unchanged): the module-level ones
  (Newton and bisection steps, the ΔT table, the rules' tick, the panel's source slots, the hourly steady rows, the
  pump's reference speed, the mass warm-up) and the thresholds inside functions (house-fit hint, drop-fit periods,
  the Water loop fit's search, pump running speed and duty range, flow-zero uncertainty, water-calibration filters,
  climate statistics, map download timeout, heat-curve flow smoothing, rules tolerances, power-limit learning,
  test-mode range, outlet-rate window, saving thresholds and schedule). The heartbeat uses the check-control dead
  band instead of its own copy; the water capacity default is defined once.
- **Code layout** (internal; no entity, setting or stored value changes): the integration's modules moved into folders by what they do: `models/` (pure Python: physics, house and unit models, the fitting maths), `plan/`, `heatpump/`, `history/` and `ha/`; the files Home Assistant loads by name and the coordinator stay at the root. Confusing pairs got names that say the difference (`fit.py`/`fitting.py` → `models/fit.py`/`history/fit_run.py`, `pumpctl.py`/`pumping.py` → `models/pump_model.py`/`heatpump/pump_live.py`, `mapfile.py`/`unitmap.py`/`unit.py` → `models/unit_map.py`/`models/unit_view.py`/`heatpump/unit_live.py`, `hplink.py`/`hmweb.py` → `heatpump/heishamon_link.py`/`heishamon_web.py`, …). `docs/modules.md` lists every module in one line (generated; checked by the tests).
- **Physical constants in one file** (`physics.yaml`, read by `physics.py`; the integration and the model build both use it): the water's specific heat, air pressure, the moist-air constants, the saturation-pressure (Magnus) coefficients and 0 °C in kelvin, plus the one copy of the moist-air formulas. Before, they were written in a dozen places with small differences: water 4.186 in two places and 4.18 in four, the Magnus coefficients 17.62/243.12 next to 17.625/243.04, and the standard atmosphere 0.101325 MPa next to 0.101. The values are the ones the Simple model and its maps use, so the maps do not change; the old Cycle model, two build helpers and one pump diagnostic (the water's heat loss in W/K) move by about 0.1 %.
- **The fit's history: one correction, one order** (architecture #5): every row set the fit reads (house heat, hourly, 5-minute, water loop) goes through the one correction (`correct_history_rows`), and the flow sensor's zero events are taken from all of them before any is corrected. Before, each set was seeded and corrected in turn, so a pump stop seen only in the 5-minute data did not correct the hourly rows read before it.
- **Coordinator parts** (internal, architecture #2): the heat-pump errors (`HeatPumpErrors`) and the Other heat sources (`OtherHeat`) are parts the coordinator owns, each with its own state, instead of mixins sharing the coordinator's attributes. The repair "HeishaMon Installer settings topics missing" shows its explanation in the fix dialog (Home Assistant allows no separate description on a fixable issue).
- **CI** (internal): the tests run on Python 3.14 (as Home Assistant); a new Validate workflow runs hassfest, the HACS check and ruff (pyflakes errors) on every push; the user-reports aggregation no longer runs on an edited issue (an accepted report changes only when a maintainer labels it again).
- **Dead and double code removed** (internal): unused functions (`capacity.alt_real`, `model.wet_bulb`, `tariff.with_values`, `pumping.plan_return`; in the model build `core.save_model`/`load_model`, `registry.holdouts`, `hardware_config.deice_line`, `cycle_model.set_group` with its parameter groups and `hz_for_heat`, the `defrost_plan` module of the clean-coil Cycle model, two unused helpers in a study) and unused imports; one copy of each double helper (`_ok`, `_num`, `_iso`, the observers' heat window) and constant (`OPT_SETTINGS`, `MASS_INIT_H`, `BOILER_ACTIVE_MIN`, `WATER_PUMP_MIN`, `RUN_HZ_DEFAULT`, `ROW_S`, `REPO`).
- **Steering in its own module** (internal): the water-target steering's state (frequency estimate, check clock, moves, pulses, the decision in progress, the outlet window, the target) is one object (`steering.py`) with its own persistence, and its bookkeeping (estimate, outlet window, start-ramp latch, settling a decision) is tested without Home Assistant. No change in behaviour.
- **Names follow the glossary**: "heat gain" in full (`sun_heat_gain`, `sun_heat_gain_slow`, `internal_heat_gain` and its daily profile `internal_heat_gain_c1/s1/c2/s2`, setting `house.fit_internal_heat_gain_profile`; labels "Model sun heat gain", "Model internal heat gain"); the learned values stored under the old names are read once and kept under the new ones. The check controller's learned step gain is the "frequency step ratio" (`step_ratio_up/down`, settings `step_ratio_range`/`step_ratio_rate`, attribute `step_ratio`). "Net heat" in code and texts is the heat power or the house heat power (`heat_power_kw`, `q_house`); the unit map's live comparison is `unit_map_track`/`unit_map_info`. Entity IDs unchanged.
- **Tunable values in `settings.yaml`** (CONTRIBUTING, "Tunable values"): 48 thresholds, time limits and windows that were still constants in the code moved to `settings.yaml`, same values: the unit map's update and live comparison (`unit_map`), learning the frequency limits (`frequency_limits`, incl. how many local hours overrule a file value per confidence), the measured saving (`saving`), the emitter fit (`emitters`), the flow sensor's zero (`flow_zero`), the pump and control settle times (`pump`, `control`), HeishaMon web access and rules delivery (`heishamon_web`), the test mode's ranges (`test_mode`) and the hot-water and other-heat thresholds. Physics and unit constants, formats and numerical guards stay in code; the water's heat capacity is now one constant (`unitmap.CW`) instead of five.
- **The Model file is the single source of the frequency steps.** The hardcoded WH-MDC05J3E5 step list in `capacity.py` is gone; the plan's limits and the alternative-sensor steering use the `frequency_max_steps` of the selected Model's Model file (through the manifest). The 5J steps keep their thresholds (−11 / −4 / +4 °C reading) at the measured levels **68.5 / 58.5 / 46.5 / 33.5 Hz** (HeishaMon reports whole Hz and alternates between x and x+1 at a limit: flat hours average x.5). WH-MDC07J3E5: 78.5 Hz (≤ −4 °C), 68.5 Hz (≤ −2 °C), warmer unknown; WH-MDC09J3E5: 88.5 Hz (≤ −10 °C), 78.5 Hz (≤ −2 °C), warmer unknown (single reports read as the J family's 10 Hz pattern, confidence low). The steps may end in an unknown maximum (`max_hz: null`).
- **Tests on competing merges:** a push to `dev` or `main` no longer cancels the running *Tests* (it waits), and *Tests* skips the suite when the same file tree already passed (a fast-forward of a green branch), so merging several branches no longer reruns the suite a few times. Merge procedure in CONTRIBUTING.

### Model build (tools/modelbuild, not shipped in the integration)

- **Model build: the Simple-model fit is Series-generic** (`tools/modelbuild`, no change to the integration). The fit reads each Series' refrigerant, compressor displacement, rps per Hz, compressor datasheet point and (optionally) fan curve from its Series file; per-Model start values come from the Model files (fan scale from the rated fan speed relative to the first Model of `--models`). New options `--fan-tie-models A,B` and `--base <params.json>` (one Model added to a fitted Series: only its own parameters fitted). `check_model <code> --round NAME` prints the round to write (new Series or one Model added; templates in `config/round_templates/`); README: "How to add a Model" and "How to add a Series". The J values moved into `series/J.yaml` (`compressor_rps_per_hz`, `compressor_datasheet`); the L Model files got their maximum input, current limit and cooling fan speed (service manual PAPAMY2303060CE). Round SVL2: the J check plus the L fit. The L Series file has a fan curve (an estimate: the J curve's shape at the L rated fan speeds; the service manual gives none) and `--model-airflow` uses each Model's coil air flow per rpm from the Model files (the L 9 moves 28 % more air per rpm); round SVL3. The L minimum frequencies are 16.5 Hz (WDG05LE5) and 19.5 Hz (WDG07LE5, as the WDG09LE5), the owner's decision: the steps are x.5 Hz as the J; KEYMARK min-load points confirm the 05's lower minimum. The fit treats each Model's minimum frequency as a hard floor (owner's rule, every Series): a table point that solves below it is computed at the minimum, heat and electricity compared as for the min-load points (`--no-min-floor`: the old rule, for SVA19's record). The maximum frequency is a hard ceiling the same way: a point that solves above its Model's maximum (the Model file's, or the fitted one) is computed at it (`--no-max-ceiling`: the old rule; `--skip-low-maxhz` still leaves a low-confidence maximum unbounded). `--fit-max-models M,M` fits those Models' maximum frequency (per outdoor band) instead of taking it from the Model file. Round SVL4: J and L, A and B, with cv 0.01-0.05 and the 7's or every Model's maximum fitted. The J variant with the 7J's maximum fitted passed the plausibility check: its sets are in `simple/params/svl4_jm7_kmA.json` / `_kmB.json` (for comparison; the J keeps `sva19_km*.json`), validated in round SVL4V. `--free fan_sc` scales a Series' whole fan curve (round SVL5: why the L's cv sits at its bound). The L Series file names the compressor from the service manual's wiring diagram (9KD420XAD21, 42 cm³) instead of an untraceable part number, and notes its bypass circuit. The L is judged by validation (owner, 13 Dec): candidate `simple/params/svl4_l_cv1_kmB.json` (cv at its 0.01 bound, accepted for validation), round SVL4LV on the public L units; `validate_oem` also reports the bias by outdoor and outlet temperature band. New fit options `--sources keymark-only` (no Panasonic cell at all) and `--no-max-penalty`; the output lists the frequency each KEYMARK at-capacity point solves to against the Model file's maximum (`atcap_hz`) and the points above the current limit; round SVK1 (KEYMARK only, hzs = 1, no maximum), its sets `simple/params/svk1_j_A.json` / `svk1_l_A.json` (for comparison) validated in round SVK1V.
- WH-MDC09J3E5 Model file: the 88.5 Hz maximum step now applies up to -4 °C (was -10 °C), as the 7J's (owner, 13 Dec 2026): in the SVK1 fit (KEYMARK only, no maximum) the 9J's -7 °C full-load points solve to 88.5-92 Hz. The integration's map manifest keeps the old step until the next map publish.
- Model build: `validate_oem` adds a frequency × outlet-temperature cross table (bias raw and with the unit factor, rows and energy share per cell; pooled and steady); round SVK1X. `--trends`: the electricity bias along flow, dT, outlet, outdoor, heat and Hz (bins, slopes with a unit-block bootstrap, within-unit and joint with unit fixed effects); `--unit-models` for several Models in one job; round SVK1T.
- Model build: `validate_oem` sanity filters: 1-minute heat (−20..40 kW) and flow-rate (0..100 l/min) glitch samples are left out of the 5-minute means; a unit whose running flow median is below 3 reports m³/h and is scaled to l/min; a running row below 3 l/min gets no flow value; a solved frequency outside 0..150 Hz gets no Hz value. Counts per unit under `sanity`. Round SVK1S (SVK1T again with the filters).
- Model build: `--free kleak`, a compressor leakage term: internal leak discharge → suction, independent of speed, orifice form (ṁ_leak ∝ √(ρ_dis·Δp), kleak = share of the 50 Hz swept mass flow at Te 0 / Tc 40 °C); capacity on the net flow, power on the gross flow. Default 0: existing sets unchanged. Round SVK2 (SVK1 + kleak, J and L). The SVK2 sets saved as `simple/params/svk2_{j,l}_A.json` (comparison only); round SVK2V validates them with the cross table and trends.
- Hardware: the L compressor is most likely Panasonic's R290 twin rotary H420D7KZ* (42 cm³, 15–110 rps); the 9KD420XAD21 in the service manual's wiring diagram is an R32 part on a borrowed drawing (WH-UXZ09KE5/12KE5). Its catalogue rating (ET 7.2 / CT 54.4 °C, 60 Hz: 10285 W heating, 2210 W input) is the L compressor datasheet point, a check value (not fit data under KEYMARK-only).
- Model build: fit limits for every Series: cv 0.01–0.045 (the `--cv-range` default); the leak (`kleak`) at most 15 % of the gross flow at 30 Hz, pressure ratio 7. A check of the fitted volumetric efficiency against the GMCC KTN150D42UFZ R32 map (Te −10 / Tc 60 °C, ratio ≈ 6.7: 0.87 / 0.85 / 0.87 at 30 / 60 / 90 Hz) in the fit summary (`vol_eff_check`) and in check_model.
- Model build: `--free r0`, the pressure ratio at which the compressor efficiency peaks (η_is = e0 − e1·(ln r − ln r0)²; until now fixed at 3; bounds 2.0–4.5; default 3: existing sets unchanged). Round SVK3 (SVK1 + r0, cv 0.01–0.045, J and L). The SVK3 sets saved as `simple/params/svk3_{j,l}_A.json` (comparison only); round SVK3V validates them with the cross table and trends.
- Model build: the table electricity error weighted by the EN 14825 average climate next to the plain MAPE (`climate_scores` in the fit summary, and in check_model): hour-weighted (bin hours at the point's outdoor temperature, shared by the points of one Model and source group at that temperature; outside −10..+15 °C: weight 0) and energy-weighted (× the load line (16 − Tj) / 26); per Model and pooled, KEYMARK / Panasonic / all. `--score-only PARAMS` scores a set without fitting, with its own stored options (checks that the plain score reproduces). Round SVKW: the scores of the SVK1/2/3, SVA19 A and SVL4 cv1 kmB sets.
- Model build: fit options for round SVK4 (defaults leave existing sets unchanged): `--free ua` (the condenser as a plate exchanger with the water's LMTD), `--free r0k` / `--fix r0k=` (the peak ratio moving with speed, r0·(f/60)^k), `--fix khr=` (peak efficiency falling above 60 Hz), `--e1-rel LO,HI` (curvature relative to the peak), `--w-voleff W` (the GMCC η_vol as a soft anchor), `--sources keymark-cert` (KEYMARK + Panasonic's EN 14511 A2/W35 declaration). Round SVK4: the variants on the SVK3 base, J and L, scored on the tables only. The SVK4 sets saved as `simple/params/svk4_{j,l}_<variant>.json` (comparison only). Round SVK5: combinations of the variants that helped. The SVK5 sets saved as `simple/params/svk5_*.json`.
- Model build: fit terms for round SVK6 (default 0: existing sets unchanged): `--free kcu` (motor/inverter copper loss ∝ torque²), `--free ts0` (frost ramp position; `fw` its width), `--free ksc` (subcooling shrinking with the condensing temperature), `--free ush` (compressor shell heat loss to the outdoor air ∝ discharge − outdoor temperature). Round SVK6: these on the SVK4 4b (J) / SVK5 5a (L) base, tables only. The SVK6 sets saved as `simple/params/svk6_*.json`.
- Model build: `--fix kcut=1` (copper loss × winding resistance at the discharge temperature), `--pf-range` (bounds of the iron/friction loss), `frte` (frost keyed to the fin surface Te + δ). Round SVK7: these on the same base, tables only. The SVK7 sets saved as `simple/params/svk7_*.json` (comparison only).
- Model build: `--score-opt k=v,...` (with `--score-only`: option overrides after the set's own, e.g. `pan_nofrost=1`). Round SVKC: six sets scored with the Panasonic cells as fitted and as clean coil.
- Model build: the speed-dependent peak ratio option r0k removed (owner, 13 Dec 2026); `--fix`/`--free r0k` now stops with an error, so old rounds that set it no longer run. Comparison sets that used it no longer reproduce and are deleted (git history keeps them): svk4_j_3a_r0k03, svk4_j_3b_r0k, svk4_l_3a_r0k03, svk4_l_3b_r0k, svk5_j_5a_khr_r0k, svk5_j_5b_khr_r0k_voleff, svk5_l_5a_khr_r0k, svk6_l_1a_kcu, svk6_l_1b_kcu_ks, svk6_l_1c_kcu_pf, svk6_l_2a_ts0, svk6_l_2b_fw, svk6_l_2c_ts0_fw, svk6_l_3a_ksc, svk6_l_3b_ush, svk6_l_3c_ksc_ush, svk7_l_7a_kcu_rho, svk7_l_7b_kcu_pf, svk7_l_7c_frost_te3, svk7_l_7d_frost_te, svk7_l_7e_kcu_rho_te3, svk7_l_7f_kcu_rho_pf_te3. Round SVK8: SVK6 1a for L without r0k, tables only; saved as `svk8_l_1a_kcu` (the L candidate "SVK8 L 1a").
- L Series (WDG05/07/09LE5): the operating range in `series/L.yaml` from Panasonic service manual PAPAMY2303060CE
  (heating: outdoor -22 … 35 °C, outlet 20 … 75 °C (55 °C below -20 °C), flow 7 … 31 l/min); only the fit is left. The
  L Model files have Panasonic's EN 14511 A2/W35 declarations; round SVL1 fits the three L Models as SVA19 (A and B).
- **Operating ranges** in the Series file (`operating_range.heating` / `.cooling`: outdoor air, water outlet, pump flow, with sources); they set the unit map's grid range. J: heating −20…35 °C air, outlet 20…60 °C (55 °C below −15 °C), flow 7…31 l/min (minimum from the manual; the manual gives no maximum).
- **Capacity tables from the Panasonic Aquarea 2025/2026 catalogue** (model build, `tools/modelbuild/hw/reference_tables_catalogue.py`, generated by `tools/extract_catalogue_tables.py`): T-CAP M WXG09/12/16ME8 and WXG20/25/30ME8, T-CAP J MXC09J3E5, MXC12J6E5 and MXC16J9E8 (identical to its service manual PAPAMY2112029CE p.201), T-CAP K UXZ09/12KE5, UXZ09/12/16KE8 and K UDZ12KE5. Where the catalogue and the service-manual tables overlap (L, J monobloc, T-CAP J E8, K, UQ H) they agree point for point. The MXC09J3E5 table equals the MXC09J3E8's; the MXC12J6E5 differs from the MXC12J9E8 in the cold at 45-55 °C, so each keeps its own. In the model build the M Models now get these full tables instead of `tables.SUPPLEMENT` (still used for the ME5).
- **Hardware files for more Models (table data)**: Series `K` (split STD WH-UDZ03/05/07/09KE5, R32, 1.30 kg; the 3 kW 0.90 kg), `TCK` (T-CAP K split UXZ09/12KE5/KE8, 1.60 kg), `JS` (J split UD07/09JE5, 1.27 kg) and `JS5` (UD03/05JE5, 0.90 kg; a smaller unit), `TC16` (T-CAP J 16 kW WH-MXC16J9E8 from its service manual PAPAMY2112029CE: 9JD650XAA22 65 cm³, 1.80 kg, 56-plate exchanger, fans 630/670 rpm) and the 1-phase T-CAP J MXC09J3E5 / MXC12J6E5 in Series `TC` (as the E8: same charge, KEYMARK subtype and catalogue figures; no E5 service manual found). The H generation splits (R410A, beside the H monobloc Series): `HS5` (UD03/05HE5, 1.20 kg), `HS` (UD07/09HE5, 1.45 kg), `HS12` (UD09/12/16HE8, UD12/16HE5, 2.55 kg), `TCHS` (T-CAP UX09/12HE5/HE8, UQ09/12HE8, 2.85 kg) and `TCHS16` (UX16HE8, UQ16HE8), each Model with its service-manual table. Unknown values (compressor of K, T-CAP K and J split; deice rule) are null with a note. Model files carry their HeishaMon labels (`top92_labels`) and HP KEYMARK certificate numbers. `docs/supported-models.md` regenerated (a table's own source shown).
- **Owner-reported frequency limits in the Model files** (J monobloc and split, T-CAP J incl. E5 and 16 kW, L, K, M, H: the older H 16-18 Hz and the T-CAP H 9 kW 34-35 Hz at 8-10 °C as low): minimum and maximum per grid point from owner reports (no Panasonic document gives Hz values), each row with its source and a **confidence** (`confidence`, or `min_hz_confidence` / `max_hz_confidence` for one value: high, medium or low; single, second-hand or disputed reports are low). Locally learned values now overrule a file value once the grid point has `frequency_limits.YIELD_HOURS` running hours: 3 for low, 12 for medium, 48 for high (a value without a confidence counts as high; before, a file value was never overruled). The resolved limits carry `confidence` and `overruled` (attribute `frequency_limits` of `sensor.wpo_reference_table`). docs/how-it-works.md: *Frequency limits*.
- **H generation (R410A) hardware files** (model build only; the integration does not support H units yet): `hardware/refrigerants/R410A.yaml` (CoolProp 8.1.0, fitted −45..65 °C, fit round HP), Series `H` (monobloc WH-MDC07/09H3E5, 5KD240XCC21 24 cm³, the J monobloc's circuit), `H5` (MDC05H3E5, 5RD132XBE21), `TCH` (T-CAP monobloc MXC09H3E8 / MXC12H9E8, 5JD420XBA22, subcooler and receiver) and `TCH16` (MXC16H9E8, 5JD650XBA22, 52 plates), with charge, fans, airflow, plate exchanger and the deice condition (the J's line) from the service manuals PAPAMY1709003CE and PAPAMY1803051CE. No public heatpumpmonitor.org unit is an H unit (searched 9 Dec 2026, noted in the unit registry), so fit round H1 fits them on the capacity tables only (`start_values --anchored`: the shipped physics, per-hardware efficiency, coil and plate free; or the classic stage 1 from `<label>_prior.json`): lower confidence. J, T-CAP J, L and M results unchanged (tests/test_h_series.py).
- **Model files' `heishamon_codes`**: the codes HeishaMon may report for a Model; the table choice falls back to them when a code has no table of its own (WH-MXC09H3E5 → MXC09H3E8, WH-MXC12H6E5 → MXC12H9E8: the 1-phase T-CAP H taken as the 3-phase).
- **Residual analysis in the model build** (`tools/modelbuild/resid.py`, `joint_fit --resid`, `--table-holdout k`, `--eval FILE`): per Series and unit bias / MAPE, binned residuals and day-clustered slopes (with 95 % CI) against outdoor, water temperatures, Hz, lift, humidity / frost drive, run time, flow, defrost proximity and date, flagged tilts and units deviating from their Series; table fits scored on held-out table points by outdoor × water cell. Aggregates only in the artifacts. Also `--startup-rel` / `--startup-clock` (start-up deficit forms) and `--table-defrost lo:hi` (a defrost loss share in the rated table points); rounds RES, REST, R1A–Q3J test the options.
- **joint_fit --max-unit-rows** (every k-th steady row per unit after loading; the unified fit with the M units ran out of runner memory) and fit round M2 (M on current code, unified with and without M).
- **M Series hardware files and a scroll compressor with vapour injection in the Cycle model** (model build only for now): `hardware/series/M.yaml` (T-CAP M generation, R290, involute scroll with an economiser and vapour injection, 2 fans, 36-plate exchanger; every value with its service-manual source, the unpublished displacement as a marked estimate, no deice line: not readable in the manual) and Model files WXG09ME5, WXG12ME5, WXG09ME8, WXG12ME8, WXG16ME8. The Cycle model takes the Series constants `scroll_compressor` (no clearance re-expansion, the efficiency centred on the built-in pressure ratio `scroll_builtin_ratio`) and `injection_present` (part of the liquid expands to an intermediate pressure `injection_pressure_factor` × √(p_evap·p_cond), cools the main liquid in the economiser (`economiser_effectiveness`) and enters the scroll: more mass flow through the condenser; on below `injection_on_below_air_c` or above `injection_on_above_ratio`, both fitted because the control law is not published). Off for every other Series: J, T-CAP J and L give the same results as before (test_scroll_injection). Model build: the M units 441, 605, 1461 as build label `M`, `joint_fit --hw-set` (override hardware constants for one fit, e.g. the M as a rotary baseline), per-unit test MAPE by outdoor bin and month (`by_out_mean`, `by_month_mean`, `mape_pct`), fit round M1.
- **T-CAP subcooler in the cycle model** (model build): the T-CAP J's bypass EEV feeds a liquid subcooler whose gas returns to the suction (service manual PAPAMY2110029CE). New Series constant `subcooler_present` (1 in `series/TC.yaml`) and fitted parameters `subcooler_bypass_share` (0–0.3 of the compressor flow), `subcooler_bypass_cold_rise` (more per 10 K below 7 °C) and `subcooler_effectiveness`; the bypass gas mixes into the suction (wetter suction, cooler discharge). Off by default: the J and the L compute exactly as before. Test `tests/test_subcooler.py`.
- **Compressor mass flow pinned to its datasheet** (ADR-0002, model build option): Series constant `rated_volumetric_efficiency` (J 9KD240XCA21 0.857, T-CAP 9JD420XBA22 0.89, from the Panasonic datasheets at P-JIS 7/55 °C, 57.5 rps) and switch `pin_volumetric_to_rated`: the leak share follows from the rated value, the shape over pressure ratio and speed stays fitted. Off in the current fitted model. `joint_fit --set name=value` fixes parameters. Fit round `V`.
- **Model build default: every winter** (`config/base.yaml` data from October 2023, heating months only; was October 2025). Round VW against V on the same test set (from 2026-10-01): mean test error 3.68 against 3.75 % (T-CAP 4.72 against 5.20 %, J 3.18 against 3.04 %). Stratified fit rows (`--stratify`, round VWS) stay off: with the same row budget they were worse (T-CAP 6.34 %, L 6.82 %), the mild bins where most test hours fall get too few rows.
- **Discharge pressure drop per Series, physical form** (cycle model + model build): the drop between the compressor and the condenser is now Δp = k·ṁ²/ρ_d (turbulent line flow; ρ_d the discharge gas density, `cycle_model.discharge_drop`), with `discharge_pressure_drop_coefficient` k quoted at 66 kg/m³ (about the J's discharge, so the shipped value keeps its meaning there). The refrigerant enters through ṁ and ρ, the line geometry through k, a hardware parameter per Series: `joint_fit --dpd-per-series SD` fits each Series its own k (soft prior around the base Series' k × (V_base/V_hw)²), `start_values --tables --dpd-sd SD [--dpd-from model.json]` fits a table-only Series' k with a prior around the hardware-scaled live-data k's (falls back to that prior where the tables cannot tell). Fits now report Gauss–Newton standard errors (`param_se`); the table-only prior weighs each live-data k by 1/se². Round DP (live data, J/TC/L/M; J/TC/L accuracy unchanged, M 5.1 → 4.7 %), `tools/modelbuild/dpd_live.json` (its k's for the table-only Series), rounds U2 (the unified jobs again with fewer workers), TI2 (the independent table fits on this code, for the gate) and HT3 (the H family). The WXG12ME5 takes the catalogue table of the WXG12ME8.
- **Refrigerant property fits cover real operation**: R410A, R32 and R290 refitted with CoolProp (round HP2) up to 68 / 72 / 90 °C saturation and 4.8 / 5.0 / 3.9 MPa on the superheated (discharge) side, enough for condensing at the units' highest water temperatures plus the discharge drop (R410A stopped at 3.835 MPa, R290 at 2.9 MPa). Max errors 0.2–0.9 kJ/kg and 0.2–0.6 K; the build fails without writing files above 1.5 kJ/kg or 1.5 K. R32 now comes from the same generator (within 0.01 % / 0.08 kJ/kg of the earlier NIST fits).
- **Table-only fits with held-out table points** (model build): `start_values --tables panasonic[,keymark] --holdout N [--set ...] [--start-file ...]` fits a label on its manufacturer tables (each Model with its own hardware), holds out every N-th point per Model and source and scores fitted, held-out and every source (`table_scores*`, parameters at bounds). Round HT: every label incl. H, H5, T-CAP H and T-CAP H 16. Found: the T-CAP H could not reproduce its tables because the shared discharge pressure-drop coefficient (fitted on the R32 J) lifts the R410A discharge pressure above the R410A property fit's range (3.835 MPa) at 55 °C water, where the extrapolated properties give negative power; with the drop at 0 every T-CAP H point solves and the errors look like the T-CAP J's. HT tests the drop at 0 (`-d0`) and fitted (`-dfree`); at 0 the T-CAP H reaches 6–8 % and the T-CAP J improves too. Round HT2: points at or below 2 °C (with defrosts) bound the fit instead of pulling it, the Silver bar is on the warm held-out points, and the KEYMARK fetch retries and fails the job when a requested source is missing. A table point whose cycle gives no positive power now counts as unsolved.
- **Manufacturer tables in the model build**: `joint_fit --tables panasonic[,keymark]` adds the manufacturer's points as residuals (each source weighs `--table-weight` against the OEM rows), `--no-oem` fits on the tables only (still scored on the OEM test set). Every result now scores the fit on every table source, fitted or not (`table_scores`: mean abs and bias per Series). `tools/modelbuild/tables.py` gathers the points per Model with its hardware; T-CAP M tables added from the ME5 service manual and the T-CAP M sheet's EN 14511 points (`SUPPLEMENT`, sources noted). HP KEYMARK data (`keymark.py`): the EN 14825 part-load bins (average and colder climate, 35 and 55 °C, water-out by the EN 14825 schedule at the design flow) and the EN 14511 A7 points per Model, fetched at build time from heatpumpkeymark.com (never committed; certificate, date and URL in the result's `keymark_provenance`). Rounds TP (Panasonic tables only), TK (Keymark only), TPK (both), TI (the same, per Series, started from a fit that never saw that Series' live data: `start_noJ.json` / `start_onlyJ.json`; the gate uses these) and TOP (OEM + Panasonic tables, with OEM-only controls incl. M).
- **Unit registry** (model build): `tools/modelbuild/config/units.yaml` lists every public Panasonic system looked at, with Series and Model, heat and electricity meter class, status (in / partial / holdout / out), reason, decision date, an optional data window (from / until) and an optional `revisit` condition. `units.py` builds its unit lists from it, `joint_fit` takes the windows and held-out units from it and refuses a unit that is out (a round overrides with `--include-out`). Every fit run writes a units report (job summary and `<name>_units.md` in the artifact): per unit status, reason, window, rows before and after cleaning and per temperature bin, coverage, the exclusions found in the run (backup heater, other load on the meter, idle heat, hot water) and the conditions to revisit. `docs/units.md` is generated from the registry (`python -m tools.modelbuild.registry --docs`). Decided 9 Dec 2026: 375 (L) out (COP drop from 2026-01-04, earlier data not trusted either); 441, 605, 1461 (M) out until the M Series is modelled.
- **Stratified fit rows** (model build, `joint_fit --stratify temp[,hz]`): per Series the outdoor bins <−7, −7..−2, −2..2, 2..7, 7..12, >12 °C each get an equal share of the row budget; a sparse bin keeps all its rows and passes the rest on, and inside a dense bin the same over the power terciles (the frequency's proxy). Rows per bin before/after in the log and the result (`strata`). `--unit-until sid:date` keeps a unit's rows before a date only (overrides the registry's window). Fit round `VWS`. `--stratify temp:soft[,hz]`: shares ∝ the square root of each bin's rows (round `VBWS`, with rounds `VBW` as control).
- **Parameter groups** (model build): `--hw-group JD:TC+L:eta+e1+…` fits these parameters once for a group of Series (`name@JD`, e.g. one compressor family) below the Series' own values (`cycle_model.set_group`). Fit rounds `B-family` (the 42 cm³ JD compressor map shared by T-CAP and L, the J's 24 cm³ KD apart) and `A-subcooler` (the T-CAP with its subcooler fitted).
- **Fit rounds in YAML** (model build): `tools/modelbuild/config/base.yaml` holds the defaults, `config/rounds/<name>.yaml` one fit round with only what differs (jobs, units by id, label or unit set, flags, parameter bounds with readable names), `config/run.yaml` the round a push to `modelbuild` runs (`rounds.py`). Replaces `tools/modelbuild/ci_run.json` (removed); the past rounds G1 … P1 are kept as historical round files. The workflow also takes a `round` input when run by hand.
- **Hardware files** (model build, `tools/modelbuild/hw/hardware/`): one file per Series (`series/J.yaml`, `TC.yaml`, `L.yaml`: refrigerant, displacement, fan, coil airflow, plate exchanger with plate count and size) and per Model (`models/MDC05J3E5.yaml`, …, `WDG09LE5.yaml`: capacity, rated fan speed, charge, backup-heater stages, pump, frequency limits on the Series grid −20 … 20 °C, Keymark reference points); a Model overrides its Series one level deep. Every value has a source, or is `null` with a note. The refrigerant property files (`refrigerants/R32.yaml`, `R290.yaml`) are generated by `tools/modelbuild/refrigerant_props.py`. A test validates every file (schema, sources, grid, maximum frequency never lower when colder, NIST reference points). The integration reads none of them: what it needs comes through the manifest.
- **Defrost cost for the clean-coil models** (model build, `tools/modelbuild/hw/defrost_plan.py`): what defrosts add per running hour for a model that predicts the clean coil (the series / refrigerant model; the COP tables already contain them). Defrosts per running hour by air (2 K bands) and humidity (< 80, 80-90, ≥ 90 %) per series (J, T-CAP J, L, M) from 17 public MID-metered units (1-minute data; J ≈ 1 per hour around 0 °C in humid air, ≈ 0.3 at 2-4 °C), the heat pump's part per defrost (clean-coil cost with the heat taken back, plus the ice penalty before it: J 0.23 kWh), and a backup-heater part only when the heater is enabled, the air is below its switch-on temperature and the service manual's deice-heater condition holds (J: inlet < 27 °C, outlet < 10 °C or outdoor < −10 °C).
- **Refrigerant model for other hardware** (Cycle model, model build only): a property set per refrigerant (R32, and R290 fitted with CoolProp for the propane L/M series), chosen per parameter set and restored after each call; the refrigerant-side scales (suction pressure drop, the plate exchanger's refrigerant film) follow the compressor's displacement, so a bigger machine no longer collapses at high speed (the J is unchanged).
- **Offline model building** (`tools/modelbuild/`, no Home Assistant needed): series models of the refrigerant cycle. Stage 1 fits one hardware model per series on the service-manual capacity tables (J: WH-MDC05/07/09J3E5 together; mean power error on the +7 °C table points 2.9 / 1.8 / 3.7 %; `models/J_stage1.json`). Stage 2 refines it on public heat-pump monitoring data with class-2 heat meters (heatpumpmonitor.org, CC BY 4.0; the compressor frequency is inferred from the electricity), pooled and per unit for the unit-to-unit spread. Research parameters in `refrigerant.py` (all off by default): load-dependent inverter loss, exchanger-sensor coupling, water-side flow exponent, fan airflow offset, per-row heat-measurement uncertainty.
- The Cycle model solver (tools/modelbuild/hw/cycle_model.py) and its tests: the Simple model builds the Unit maps; the
  refrigerant properties it needs are in tools/modelbuild/hw/refrigerant.py. The identification scripts
  (tools/identification): the test mode remains.
- **Cleanup, the Cycle-model pipeline** (11 Dec 2026): the model build no longer has the start values, the joint fit, `ship_fit`, the selection gate and their helpers (`cycle_fit`, `tables`, `physplan`, `resid`), the prior/start-value files, `hardware/fitted_model.yaml`, `hardware/simple_model.yaml` and `simple_model.py` (the integration runs on the unit maps since ADR-0009); `hardware_config` keeps only the hardware files. The *Model build* workflow runs the round's build jobs directly (no start-value job); a manual run takes a round. `tools/modelbuild/README.md` describes the map build.
- Model build: the maps workflow streamlined (tools/modelbuild/README.md "How to update the maps", "How to add a
  Model"). A maps round is a short `maps:` block (version, parameter set, Models: a list, "supported" or "ready")
  instead of one job per Model; `python -m tools.modelbuild.check_model <code>` (or `--series J`) lists what a Model
  still needs; the workflow *Model build* has a publish mode (`publish_run: <run id>`) that puts a reviewed run's
  maps on the `maps` branch (`publish_maps.py`: manifest entries from the map headers, README row, a version already
  published with other bytes refused) and opens the manifest pull request into `dev`. The Simple model moved out of
  `studies/` into `tools/modelbuild/simple/` (`cycle.py`, `fan_curve.py`, `model.py`, `params/`); `build_maps.py` and
  `validate_oem.py` are top-level build modules. Map values unchanged.
- **Removed** (no longer used): the LightGBM power study of the model build (`ml_power.py`; its two defrost thresholds moved to the one study that used them) and `models/J_stage1.json` (a stage-1 output of the old Cycle model fit, read by nothing).
- **One map format and interpolation** (model build, architecture #4; ADR-0009 "what is validated is what ships"): the build writes its unit maps with the integration's `mapfile.write` and reports the interpolation error of the integration's own lookup (`MapUnit.at_return`) instead of a second interpolation of its own, which differed at column ends (it skipped a point with a NaN corner where the integration renormalises) and in Hz (it clamped where the integration extrapolates). The next map build's error report can therefore differ from MAPS3's. A rebuilt map with the same header now gives the same file bytes (no gzip time stamp).
- **Model build runs from dev**: the unit maps are built with dev's code (a push to dev that changes `tools/modelbuild/config/run.yaml`, or a manual run); the separate `modelbuild` code branch and the `code:` side-branch option are retired. Only the built maps live on the orphan branch `maps`.
- **Model build: hardware values only in the Model files.** The J values the fit and the map build kept in code (the current limit, maximum input, cooling capacity table and cooling fan speed, the EN 14511 A2/W35 declaration, the KEYMARK data-entry correction of the 5J) are now sourced entries in the J Model files (`current_limit_a`, `max_input_kw`, `cooling_table`, `fan_cooling_rpm`, `en14511_a2w35_*`, `keymark_corrections`); the maps' electronics level is the Model's KEYMARK P_SB. The legacy pump formula (`oem_pump.py`) and its only user, the retired joint fit's frequency inference, are gone. Same fit input and maps (checked point for point).
- **J Model files: the heating current limit** from the service manual (`current_limit_heating_a`: 5J 11 A / stop 14 A, 7J and 9J 15 A / 17 A), the protection that lowers the maximum frequency at high water temperature in the cold.
- **Manufacturer table points in the Model files** ([ADR-0006](docs/adr/0006-table-points-in-the-model-files.md)): every Model file (`tools/modelbuild/hw/hardware/models/<code>.yaml`) has a `table_points` section with the Panasonic capacity table (service manual, catalogue or product sheet) and the HP KEYMARK declared points (EN 14825, all three climates, W35 and W55, every bin incl. Tbiv, TOL and +12 °C; certificate, subtype, date and URL), every point with its source. KEYMARK points where the unit cannot modulate down to the building load (Pdh > 1.02 × Prated·(Tj−16)/(Tdesign−16)) are the unit running steadily at its lowest setting: they are marked `min_load: true` with the reason and fitted like the others (COPd is the COP measured there; the cycling loss Cdh enters only the SCOP, EN 14825:2016, DTI test report 300-KLAB-17-039); the EN 14511 rated points are kept once (they equal the table point). `reference_tables_data.py`'s generated tables, the model build's `SUPPLEMENT` and the hplib `reference_points` are gone. `python -m tools.modelbuild.table_points` regenerates the KEYMARK part; the extractors write the Panasonic part.
- **Split Series hardware** from the public service manuals: compressor and displacement (HS5 5RD132 13.2 cm³, HS 5KD240 24 cm³, HS12 / TCHS 5JD420 42 cm³, TCHS16 5JD650 65 cm³, JS5 9RD138 13.8 cm³, JS 9KD240 24 cm³, K 9RD220 22 cm³ with the UDZ03KE5's own 9RD138 and 0.90 kg, TCK 9KD420 42 cm³), fan power and per-Model fan speed and airflow. The 3-phase UXZ09/12KE8 have no public document and are taken as the KE5 (noted in the file).
- Model build: the weather of the public monitoring data now comes from Open-Meteo's Historical Forecast API (the forecast models, best match, the same kind of weather the integration's forecast uses) instead of the ERA5 reanalysis (`--weather hist-forecast`, the new default; `--weather era5` reproduces earlier fit rounds). The forecast models' weather is cached apart per system and month (`wx_hf_best_match_<id>_<yyyy-mm>`) and laid over the rows on load; ERA5 stays in the month files. New study `studies/weather_compare.py` (the two sources per unit: temperature, humidity and wind differences, overall, below 0 °C and in fog-like hours) and fit round U2H (U1's unified + per-Series pair on the forecast models' weather).
- J Series file (model build): the compressor data now follow the J's own compressor 9KD240XBD21 (Panasonic Industry model page: 24.00 cm³, P-JIS 6855 W cooling / 2515 W input) instead of the variant XCA21; the P-JIS suction is 18 °C (superheat 11 K, not 8 K); rated volumetric efficiency 0.88 (was 0.857); `compressor_rps_per_hz` 1.0 as documented (Panasonic's compressor "Hz" is mechanical rps; HeishaMon passes it through), the fitted 1.044152 had no source.
- **Model build: every run shares one data cache:** caches are branch-scoped, so `modelbuild-*` side runs started cold and fetched all public data again (the full ADR-5 round spent over 20 min on it), and every run saved its own 450 MB copy until the 10 GB limit evicted caches. All runs are now on `modelbuild` (a side run names its code branch in `run.yaml` `code:`), the data job saves only when it fetched something new and keeps one cache per branch.
- **Model build: parameter groups fitted nothing for a parameter that was also per hardware** (`joint_fit --hw-group` with the same parameter in `--hw-free`, e.g. `compressor_efficiency` in `--hw-free uac,eta` and `--hw-group JD:TC+L:eta+…`): the member Series kept their own start value (`name@TC`, `name@L`), which overrides the group's value (`cycle_model.for_hw`), so T-CAP and L stayed at their prior compressor efficiency (0.845) and `name@JD` had no effect. The group now takes over the members' own entries (start value and registration; it starts from their prior). Rounds before RC2 (DP, M2, Q5U, Q6U, …) ran with the old behaviour; RC1's unified jobs pinned T-CAP and L at the default 0.75 (half-done fix) and were cancelled.
- **Model build: HP KEYMARK fetched once per run and cached** (Actions cache, never committed or uploaded as an artifact): the data job fetches every subtype one at a time (refresh after 30 days; an outage keeps the cached file and does not stop the run), the fit jobs only restore it. Parallel fetches had failed in about a quarter of the table-fit jobs.
- Model build (CI cross-checks, no candidate changes): `simple/prop_check.py` (removed again the same day, see below) compared the property shortcuts of the Simple model's cycle() (suction density and enthalpy, isentropic Δh, liquid enthalpy) with CoolProp at the same states and per Hz at the table points; `--props exact` scored a set with CoolProp at each state; `--comp moli` puts the rolling-piston compressor of Molinaroli et al. 2017 (`simple/molinaroli.py`, reimplemented from the paper as coded in VCLibPy, BSD-3) in the cycle in place of η_vol / η_is. The build job installs CoolProp for these. Round SVM1 runs them; SVM1L reruns the L exact scores with the exact path on CoolProp's equation of state and lists the outlying points: CoolProp's bicubic tables gave wrong R290 (p, T) states, so (p, T) inputs now always use the equation of state; SVM2 refits the L Molinaroli compressor on that.
- Model build: **refrigerant states from CoolProp only** (owner, 13 Dec 2026). The Simple model (`simple/props.py`), the Molinaroli compressor and every round compute each state with CoolProp's equation of state (HEOS, never its bicubic tables), interpolated on a fine grid of exact nodes (0.05 K / 0.1 K / 0.2 kJ/kg; `WPO_PROPS_EXACT=1` skips the grid; each fit reports `props_cache_check`, limit 0.01 points). The shortcuts are gone (constant vapour cp 1.1 — the R32 value, wrong for R290 —, ideal-gas superheat density, s_v + cp·ln, liquid at saturation), and so are the polynomial property fits the build used: the refrigerant files keep only the saturation temperature by pressure, the one fit the integration uses (maps manifest → water-sensor check); `refrigerant_props.py` generates only that. Without CoolProp the build stops with a message; the build and Tests jobs install it. Rounds from before (no `props: "coolprop"`) stop instead of giving other results; sets fitted on the polynomial fits still score, with a note. Round SVP1 refits J SVK7 7a, J SVK6 1a and L SVK8 1a on CoolProp states as comparison sets `svp1_j_7a_kcu_rho`, `svp1_j_1a_kcu`, `svp1_l_1a_kcu` (scores within ~0.1 point of the shipped sets; grid vs exact ≤ 0.01); the old sets stay. Round SVP1V validates them on the OEM units (as SVK3V / SVK1S) with the references sva19_kmA and svk3_j_A / svk3_l_A on CoolProp states; `validate_oem` adds the < 25 Hz band (`by_hz25`, raw and with the unit factor). Round SVP2 refits svk3_j_A and svk3_l_A with their SVK3 flags on CoolProp states (`svp2_j_3`, `svp2_l_3`: the candidates for now); SVP2V validates them on the units. Round SVP3 pins the datasheet point on that base (capacity and input, `--w-datasheet 2000`), with hzs fixed or free and with a flat η_vol form (`--etav-form lin`: 1 − cv0 − cv·(r − 1), `--free cv0`; default off, existing sets unchanged); fits report η_vol / η_is at the datasheet point and η_vol at ratio 6.75 (`datasheet`). Sets `svp3_j_a`, `svp3_j_c`, `svp3_l_a`, `svp3_l_d` (comparison); round SVP3V validates them on the units. **Maps built, not published:** round MAPS4 builds unit maps 2026.12.13-1 from `svp3_j_a` (J: 5J, 7J, 9J) and `svp3_l_a` (L: 05, 07, 09; the first L maps) on CoolProp states, same format as 2026.12.11-3; nothing goes to the maps branch or the manifest until the owner's review. Fixed: `build_maps` set the Model's Series only in its worker processes, so the interpolation check in the main process had no displacement since the Series-generic model (no module default any more). **Current limit in the maps from the Model files** (owner, 13 Dec 2026): `build_maps` cuts a frequency column where the electricity passes X (`current_limit_a`, the Total Running Current Control threshold in heating) × the service manual's kW per A (`max_input_kw` / `max_current_a`, the same specification line); no fitted `pfac` any more (the SVK/SVP sets have none, so MAPS4's maps had no cut). New Model field `max_current_a` (value + source) for the J and L Models; the map header carries the limit, its parts and sources (`current_limit`), and a warning instead of a cut when a value is missing. Round MAPS5 rebuilds the six maps as 2026.12.13-2: built, not published. Integration behaviour unchanged.

## [0.27.0] - 2026-12-04

### Added

- **Dashboard, room graph: the comfort band and hard limits for the past 6 hours too**, as they were then (the history of `sensor.wpo_comfort_target`), joined to the plan's band.
- **Heat into the house** (`sensor.wpo_radiator_heat`): what the radiators give the rooms now, from the radiator law on the heating water's temperature over the room (measured while the pump runs, carried on by the water model when it stands still). It differs from the heat pump's output after a start (the water warms first) and after a stop (the radiators keep giving while the water cools). The dashboard's heat chip shows it.
- **Hybrid docs: the extended ESPHome OpenTherm example** (by vajpeters, #1) as `docs/examples/esphome-opentherm-remeha.yaml` (mode mirror, the CH setpoint actually sent, PID diagnostics, separate hot-water and maximum-CH settings), and a Home Assistant automation that renews the request every minute.
- **Release check** (GitHub Actions): on every version tag and pull request, `manifest.json` must be valid JSON with the tag's version, and all tests must pass (suggested in #4, after 0.26.1 shipped an empty manifest).
- **Heat demand per day against the most the heat pump can give** (dashboard, *Advanced → What it learned*): per outdoor temperature the house model's steady heat to hold the comfort target over a day, as a band from a calm sunny day (80 W/m² daily mean sun) to a windy grey day (30 km/h, no sun), with the typical day (15 km/h, no sun) as a line, the heat pump's maximum without and with the alternative outdoor sensor (the learned capacity at the frequency limit of its expected reading, scaled down by the capacity table's ratio when the radiators need a warmer flow than the hours it was learned from; else the capacity table or the min/max settings), and what the radiators give at the maximum water temperature. A line above it says below which outdoor temperature the heat pump falls short over a day; in the graph three shades of blue mark where it falls short: on any day (darkest), on a typical day, and only on a windy grey day (lightest), on whole degrees. The maximum, the marks and the text follow whether *Use the alternative outdoor sensor* is on; with it on, the maximum without it is shown as a grey reference. New attribute `heat_balance` of `sensor.wpo_fit_status`.
- **Dashboard: fold-outs.** *House* (the room temperature, open by default) comes first; the other graphs are grouped in fold-outs, closed by default: *Weather*, *Price and cost*, *Heat pump*; *Costs & savings* is a fold-out inside *Price and cost*, *What the heat pump does now* one inside *Heat pump*; *Settings* and *Advanced* (what it learned, the model checks) are fold-outs below. All settings, the fine-tuning included, are in one *Settings* fold-out with a fold-out per group (comfort, what it may steer, electricity price, heat pump, second heat source, start and minimum load, planning). Each browser remembers which ones you opened. The tiles at the top became small chips on the right of the titles: room temperature and minimum on *House*, outdoor temperature on *Weather*, cost and saving per day on *Price and cost*, planned heat, water target and COP on *Heat pump*, and one key value on each lower fold-out. At the top, a row of chips (Mushroom) and a timeline instead of a paragraph: what the heat pump does now (frequency, electricity in, heat out, COP, heat into the house, flow, room and outdoor temperature), and a timeline from an hour back to 4 hours ahead (grey: measured heat and price; orange blocks: minimum load, blue: more heat, gaps: off, grey line: the price; kW on the left, ct on the right). The cheapest and dearest hours moved into *Price and cost*. The colour key and the forecast credits sit at the bottom of the fold-out they belong to. The table of the last frequency moves is a graph (*Frequency moves*: each move as a line from its start to its end frequency, blue down, orange up, the wanted frequency as a grey dash). Price axes in round steps (the timeline: three ticks on a 10-20 ct grid for the price and 0, half and a whole even number of kW for the heat; 0.20 €/kWh on the price graphs). Needs **expander-card** and **Mushroom** (HACS → Frontend).
- **Dashboard: pump flow graph** (l/min), below the flow temperature: measured, and what the pump steering is expected to set per quarter (`pump_lpm` in each plan step: the duty it would choose while heating, the lowest duty in an off step, 0 when the heat pump and its pump are stopped in off steps). The pump speed is not drawn separately: on the calibrated curve the flow follows it linearly.

## [0.26.2] - 2026-12-04

### Fixed

- **Hybrid in parallel mode never ran both:** with a boiler alongside, the heat pump was planned at its maximum output, which the warmer water made infeasible, so no step ever had both. The heat pump now gets its best output alongside the source.

- **0.26.1 did not load:** its `manifest.json` was empty (a release-script error), so Home Assistant skipped the integration. Update to 0.26.2 and restart.

### Added

- **A planned return temperature.** Each plan step has `ret`, the expected return over the step: its mean flow minus the heat pump's heat over the expected pump flow (the duty the pump steering would choose, else your duty on the calibrated curve, else the pump flow measured now). For the dashboard only; the plan doesn't use it.

### Changed

- **Dashboard, flow graph: one planned water line and a planned return.** *Flow (plan)* and *Radiator water (plan)* were the same quantity (the model's loop water) at two moments; they are now one line, *Flow (plan)*, the mean over each quarter like the measured 15-minute averages, which goes on through off steps as the water cools. *Return (plan)* is new, next to the measured return.
- **Dashboard: taller graphs on a phone.** Below 700 px wide every graph is 1.4× as tall (ApexCharts `responsive`), so the narrow charts are easier to read; on a wider screen nothing changes. The flow graph's legend no longer lists the running bands (explained in the note above the graphs) and uses a smaller font on a phone, so it no longer squeezes the graph.

## [0.26.1] - 2026-12-04

### Changed

- **Frequency control is the default** (*Control by* = `frequency`) for new installs. With the water target alone the heat pump chose its own power and delivered 5–8 % more than planned above minimum load; frequency control holds the planned frequency. An existing install keeps the choice it has (the setting is restored), so nothing changes on update; switch *Control by* to `frequency` to use it.
- **New defaults from the developer's running setup**, also for new installs only (existing installs keep their values): *Max planning horizon* 48 h (was 24; without a price forecast the plan still ends at the last known price), *Apply fit automatically* on (a fit is applied only when its 24-hour simulation error is at most *Max fit error*), *Min on time* 15 min (was 30; with the start-ramp hold and the live min on/off guard shorter runs no longer cause false starts; *Min off time* stays 15), *Room temperature filter* 0.5 (was 0.25).

## [0.26.0] - 2026-12-04

### Changed

- **The house model: the radiators' heat and a daily profile.** The house fit now gives the room, while heating, the radiators' output from the measured flow (the emitter law) instead of the heat pump's heat, which goes into the water first; this matches the plan's water node. And the internal gains get a daily profile (24 and 12 h harmonics, four new fitted parameters *Model internal gains, daily profile*): here about +0.7 kW around 15:00 and −0.7 kW around 03:00. Walk-forward on five periods (60 heating days, a forecast from every hour of each test day) the room error 3/6/24 h ahead went from 0.114/0.140/0.197 to 0.112/0.130/0.177 K; this season at 24 h from 0.255 to 0.220. Tested and not used: a smoothed outdoor temperature (worse at 24 h), wind² (worse), a fixed running overhead in the electricity (worse).
- **The COP no longer counts the sun at the outdoor unit.** The sun warms the heat pump's own outdoor sensor, not the air through its coil: the frequency limit (which goes by that reading) keeps the sun shift, the COP uses the spot and the wind only. On sunny hours the electricity came out 3-6 % above the model with the sun shift and 1-4 % without; the daily error 2.63 → 2.60 % (winter 24/25) and 3.16 → 3.10 % (this season).
- **Capacity tables for 39 outdoor units** (was 7): besides the J series now the H generation (monobloc MDC, split UD..HE5/HE8, T-CAP UX/UQ, T-CAP monobloc MXC..H), the J T-CAP monobloc (MXC09J3E8, MXC12J9E8), the K split (UDZ03/05/07/09KE5) and the L split with R290 (WDG05/07/09LE5), extracted from the service manuals by `tools/extract_capacity_tables.py` (the 7 J tables came out identical). Models that are physically the same machine share one COP curve over the output: same refrigerant charge and compressor, and tables that agree.
- **No start or stop in a step that has already begun.** A plan made during a step (the first plan after a restart, a catch-up) keeps the heat pump on or off in that step; it starts or stops only on a quarter hour. On 3 December the first plan after a restart arrived at 22:49 with "on" for the step from 22:45: the compressor ran 4 minutes.
- **Split J heat pumps get the series COP curve too:** WH-UD03JE5 and UD05JE5 are one machine (0.9 kg R32), UD07JE5 and UD09JE5 another (1.27 kg), as the monobloc MDC05/07/09 are (1.3 kg each). Per condition their table points now form one COP curve over the output, as for the monoblocs.
- **The COP always comes from the table when the heat pump has one**, with the corrections the fits add (low-output gain, the measured slope above 3 °C, the air at the unit, humidity). The setting *COP source* is removed (the entity is cleaned up): its default was the fitted Carnot model, which predicted the daily electricity worse in every tested period. The fitted model stays as the fallback for heat pumps without a table.
- **Hybrid: the source *Boiler active*** (optional): a sensor that shows when the boiler really heats (OpenTherm flame or modulation, boiler power, or a 0/1 template sensor with a state class). Hours with it above 0 are left out of every fit, and the live bias correction and room filter pause while the boiler heats without a plan for it. In `shadow` mode, or with the boiler on its own thermostat, the house fit could otherwise find no physical solution (issue #2).
- **A rejected house fit says why**: which coefficient failed and its value, the hours used and how many had heat, the ranges of room, outdoor and heat, and a hint when another heat source is likely (also as `house_diag` on `sensor.wpo_fit_status`). New: [docs/troubleshooting.md](docs/troubleshooting.md).
- **Dashboard:** a chart of the flow temperature (measured flow and return, the planned flow and the water in the radiators) below the compressor frequency. With *Hybrid* on (and only then): a chart of the planned heat by source, the boiler's recommendation now with its water temperature, the planned cost per day split into electricity and gas with m³, and the boiler settings (issue #1).
- **The heating water in the model.** The water in the heating loop and the radiators is a node with its own heat capacity (*Model heating water heat capacity*, about 0.2 kWh/K here), learned from all 5-minute data: the water is simulated along the whole series with the measured heat and the capacity chosen that fits the flow temperature best (here 0.115 kWh/K; the flow error over a week of heating 1.28 → 0.67 K, the electricity in the first hour after a start +5.3 → +1.5 %). The heat pump heats the water; the radiators give the room heat by the emitter law; the COP is read at the actual flow temperature. So the cheaper electricity of a warm-up from a cooled loop (measured: 7 % less than the old model in the first hour after a start), the heat the radiators still give after a stop (most of it within about 40 minutes) and the slower flow after a change of output all follow from the physics. The plan carries the water as a state; live it is the measured outlet − room while the pump runs, and carried on by the model while it stands still. The drop after the heat stops is fitted with the water node (here 0.34 K).
- **Continuous heat in the plan.** Per state the plan searches the best heat between minimum load and maximum instead of choosing from fixed levels, so it no longer alternates neighbouring levels and needs no averaging afterwards: the calm step and the setting *Heat output levels* are gone (the entity is cleaned up). On a 48-hour case the plan was faster than with 16 levels.
- **A slow plan starts earlier.** A scheduled replan that took longer than 45 s starts a tick (5 minutes) earlier the next time, so it is ready on the quarter hour; until then the previous plan's step stays in force. On 3 December a plan of about 3 minutes arrived at 20:17:46 for the step from 20:15, which shortened that off step to about 10 minutes.
- **The drop after the heat stops.** The room reading falls faster in the first hour after the heat stops than the house model says (about 0.2-0.3 K here) and comes back over hours. The drop is now a fitted parameter (*Model drop after the heat stops*), learned from all 5-minute data in the fit window: net heat where recorded, HeishaMon × ratio before; every off block of at least *Min off time* after at least *Min on time*, followed for 3 hours past the restart; at least 3 blocks; below 0.05 K it is 0 (a house without the effect: the plan skips the state). The plan carries it as a third state, and the bias correction and the room filter no longer take it for bias. Starts showed no effect of their own. Room forecast from the start of an off block (2-3 December): 0.16 → 0.04 K after 3 h.
- **No more cost per compressor start.** The setting *Cost per compressor start* is removed (its entity is cleaned up); *Min on time* and *Min off time* are what limit the switching.

- **Building mass in the house model.** The room air and furnishings (*thermal mass*, now about 20 kWh/K instead of 33) exchange heat with the structure through a new fitted *building-mass coupling* (`number.wpo_p_mass_coupling`, about 3 kW/K); the structure's temperature is the room temperature smoothed over 12 hours, from the statistics at start-up and the readings after. It replaces the previous hour's heat in the fit. Walk-forward the room error 24 h ahead fell 0.30 → 0.19, 0.34 → 0.17 and 0.28 → 0.23 K (autumn 2024, February–April 2025, this season), and at 3 and 6 h too. The plan simulates the structure exactly along the chosen steps (`t_mass` per plan step); its backward pass reads it along the previous plan's room path. After updating, run *Fit now* and apply it: the thermal mass changes meaning.
- **COP above 3 °C:** the table's 7 and 25 °C rows (rating and summer full-load points) are replaced by the measured 4.6 % per K from the 3 °C row (up to 16 °C). Daily electricity error 3.9 → 3.1 % and 4.6 → 3.9 % in two winters, hour-to-hour 9–15 % better.
- **The air at the outdoor unit:** the COP table is now read at the temperature of the air the unit draws in, not the weather station's: station + offset + a sun shift + a wind shift, learned on the same 60-day window from the heat pump's own outdoor reading against the station, over every hour (about 1100-1300 per window; hours with the alternative sensor fully on and hours with a jump inside them are left out). Measured here: +0.3-0.8 K, +0.2-0.4 K per 100 W/m² sun, −0.5-0.8 K per 10 km/h wind. Walk-forward the daily electricity error was 2.91 / 3.64 / 3.42 % and the hour-to-hour 5.44 / 4.69 / 5.79 % (two winters and this season), as good as or better than a fitted sun / wind COP factor, which needed many sunny running hours and fell back to fixed values at the start of a season. The forecast carries sun and wind. The hours with the alternative sensor on fit its own reading the same way (about −5 K here): the plan predicts the heat pump's reading, and so its frequency limit, from the two, instead of a live 6-hour average. New fitted parameters `number.wpo_p_air_*` and `number.wpo_p_alt_*`; `p_cop_sun` / `p_cop_wind` are gone. The 5-minute research history also records the heat pump's outdoor reading and the alternative sensor's judged state (for later study; the fits use the hourly statistics).
- **Off steps cost the water pump's 28 W** (`off_kw` in `settings.yaml`), so the plan's electricity totals are right.

### Added

- **Forecast log.** Once an hour a snapshot of the weather forecast (48 h ahead: temperature, wind, sun, humidity) next to the measured outdoor weather goes into `wp_optimizer/forecast_log_<entry>.jsonl` in the config folder, kept 90 days. It is the data for a correction of the forecast from the latest measurement that fades with lead time (how fast, and any lasting offset of the forecast against your station, are to be fitted from it). Local only.
- **Dashboard: when it runs, behind the price, outdoor temperature, COP and flow graphs.** Shaded bands: grey where the compressor ran (measured, per 15 min), blue where the plan runs it, orange where at minimum load; the same colours as the heat graph.
- **Dashboard: cost per hour, below the price.** Blue: the plan's cost per step in € per hour (electricity, and gas with a boiler), so you can see where the money goes and why it runs when it does. Grey: the measured electricity cost of the last 6 hours, the electricity meter (*sensor.panasonic_heat_pump_s0_watt_1*) times the all-in price, per 15 minutes.
- **Day/night transition.** A new setting *Day/night transition* (minutes, 0 by default: the old step) lets the night reduction set in and wear off gradually: linearly over that many minutes, centred on the night and day start times. The hard minimum follows; the maximum is unchanged.
- **Hybrid: a gas boiler as a second heat source (test version, [docs/hybrid.md](docs/hybrid.md)).** Switch *Hybrid: a gas boiler as a second heat source* (off by default), with gas price (€/m³), boiler efficiency, minimum and maximum output, highest boiler water temperature, calorific value (expert), *may run at the same time* (off: one at a time) and *takes a water temperature* (off: an on/off boiler at its maximum). The plan chooses per step between heat pump, boiler, both or neither over the whole horizon, with the boiler held to the same minimum on and off times as the heat pump; boiler heat costs gas price / (calorific value × efficiency) per kWh. Outputs to wire to your own boiler controller: `sensor.wpo_boiler` (on/off, unknown without a plan), `sensor.wpo_boiler_water_temperature` (from the emitter model for the planned heat), `sensor.wpo_boiler_heat`; gas m³ and cost per day on `sensor.wpo_plan_cost`. The boiler's heat is not measured: the live bias correction adds its planned heat, and hours with it on are left out of the fits. Requested in issue #1.
- **Stop in off steps** (*Stop the heat pump and its pump in planned off steps*, on by default, mode on): the Panasonic keeps its circulation pump running while it is switched on, also with the compressor stopped, and that water loses heat in the outdoor unit and the outside pipes. In a planned off step, once the compressor has stopped, the heat pump is switched off (new source *Heat pump on/off switch*, HeishaMon SET1, found automatically), and on again 3 minutes before the next heating step or earlier for test mode, a pump calibration or the switch turned off; without a valid plan only after 15 minutes without one (after a restart the first plan takes a few minutes). Only what it switched off itself is switched on again, and never with a hot-water tank (new source *Hot-water tank installed*, TOP100). Off steps are then priced at the idle unit's 7 W instead of 28 W.
- **Pump duty: calibration and steering.** New sources *Max pump duty* (HeishaMon SET15) and *Pump speed* (TOP65), found automatically. The button *Calibrate the pump* measures, during the next planned off block long enough for it (mode on, about 37 minutes), what the max pump duty does on your heat pump: 10 duties around yours, speed, flow and electricity each, then your duty again (it stops and sets yours back when the compressor starts, hot water or a defrost begins, and after a restart in between). The switch *Steer the pump duty* (on by default; nothing happens before a calibration) then sets the lowest duty during planned off steps and, while heating, the duty with the least pump plus compressor electricity for the planned heat (the compressor's extra watts per K warmer water from the COP table); without an electricity meter with watt resolution, the duty for a fixed ΔT (*Pump: ΔT to aim for*, 3.2 K). Never below *Pump: minimum flow while running* (10 l/min); hot water, defrost and test mode keep your duty. On the developer's WH-MDC05J3E5 the pump follows the affinity laws (flow ∝ speed, watts ∝ speed³ + 5 W): 12 W less during off blocks, 1–8 W while heating. New sensor `sensor.wpo_pump` with the curve and the calibration. See [docs/pump-duty.md](docs/pump-duty.md).

- **The alternative outdoor sensor is switched by the wanted frequency** instead of per plan step at 4 kW or more: on only when the wanted frequency (now, or in the plan's next 15 minutes) is above the limit the heat pump applies at its reading without the sensor (judged 1 K warmer near a step), and only when the sensor reaches a higher step; once on, it stays on while needed within the next hour and at least an hour. Before, 23 of 32 on-periods in a week were shorter than 30 minutes; replayed on the last days the new rule gave 6 periods of 61-93 minutes. The setting *Alternative outdoor sensor on above* (`number.wpo_alt_above_kw`) is removed.

- Service **`wp_optimizer.set_pump_curve`**: the pump curve from points measured by hand (duty, rpm, l/min, W), instead of the automatic calibration.

### Fixed

- **The price forecast with *Price already includes tax and VAT* on.** The stroomvoorspeller.nl forecast is a spot price without taxes; it was only shifted to the level of the known prices by the hours both cover, and in the morning (known prices end at midnight, the forecast starts there) there are none: the forecast hours went into the plan without taxes, far too cheap. With that switch on it now gets the markup, energy tax and VAT settings, as the known prices do with the switch off. And it is an absolute forecast: the level shift against the known prices is gone (with the setting `forecast.price_min_overlap`).
- **Dashboard: room, water and comfort band at the end of each step.** They are states at the step's end (the band is checked there), but were drawn from the step's start, so a night start at 21:30 showed at 21:15. Now drawn one step later, by the plan's own step length (the water line had a fixed 15 min).
- **A reconnecting HeishaMon no longer counts as a stop.** At an HA restart the compressor reading was briefly unavailable; that counted as a stop, the min off guard sent *off* for a moment and the Panasonic really stopped (4 Dec 11:00). A missing reading now leaves the running state as it was, and stops seen in the first 2 minutes after the integration starts don't arm the min off time (as starts already didn't arm the min on time).
- **After a restart the last plan keeps steering until the first new plan.** The fit and the first plan take about 10 minutes after a restart (the room average settles first). Until now the heat pump kept its last target that whole time, without control: on 4 December it ran 4 minutes on an old target and stopped itself. Each new plan is now stored, and after a restart it is restored if it is not stale (*Plan counts as stale after*) and covers the current quarter hour. The plan status says so ("restored plan from 08:58 in use; ...").
- **Min on time and min off time are hard limits on the heat pump itself.** A compressor that started less than *Min on time* ago keeps running at minimum load, and one that stopped less than *Min off time* ago stays off, whatever the plan says. The plan respected them already, but from the heat pump's state when it started computing, minutes before it arrived: on 4 December at 08:26 and 08:30 a plan begun with the compressor still off stopped it 46-55 seconds after a start the previous plan had ordered. The target's reason and the attribute `guard` of `sensor.wpo_water_target` say when the limit holds. A compressor already running when the integration starts, and hot-water runs, do not count.
- **During the first plan after a restart the status says it is computing** ("start-up: computing the first plan (2-5 min)"), instead of an old "the room temperature settles (1 min)" for minutes.
- **No more false starts during the heat pump's start ramp.** After a start the Panasonic ramps to about 35 Hz on its own, and the outlet rises about 4 K a minute. The frequency control aimed the target below the outlet to bring the frequency down to minimum load, so the outlet ran 5 K above the target and the heat pump stopped itself after 55 seconds, again after every 3-minute restart delay (4 December from 08:00, with the water still at 26 °C after a short stop). During the ramp the target now stays at the hold of the current outlet, at most *Hold: target below outlet* under it. The ramp counts at least 1.5 minutes, then as long as the outlet rises at least 0.5 K a minute, at most 5 minutes; once over it stays over until the next start (the outlet reads in 0.25-0.5 K steps), and the frequency control takes over.
- **The house fit no longer fails without wind history.** A wind source without hourly statistics (newly set up, or a sensor without `state_class`) made every wind reading 0, so the wind column of the regression was all zero and the fit reported "no unique solution (an input does not vary)". An input with no history is now left out (its coefficient 0) with a note in the fit status. Reported in #2.
- **Replans no longer pile up after a restart.** Until the first plan, every change of the room temperature queued a replan (the room listener meant for a room sensor coming back). A restart (12 minutes without a plan) queued dozens, which then ran back to back for hours, about every 4 minutes; successive plans could contradict each other on the next step (3 December 23:12-23:18 the heat pump was switched on, off and on). Now the listener only replans after a plan failed for want of the room temperature, and while a plan runs at most one more waits.
- The plan status during start-up says what it waits for (the room temperature settling, then the first fit) instead of a minute count that stood still for several minutes.
- **Warm-up after a start.** With the heat pump and its pump stopped in an off step the loop cools (to about 23 °C); after the start the minimum-load / frequency control aimed below the outlet during the compressor's start ramp, and the heat pump stopped after a minute (three times on 3 December). Now, for 15 minutes after a start, the target is at least 25 °C (the higher of 25 °C and the normal target).
- **The plan's maximum output no longer jumps near a frequency step.** The heat pump limits its frequency by its outdoor reading in whole degrees; near a step a forecast 0.1 K warmer or colder swung the plan's limit between 35 and 47 Hz (4.6 and 6.3 kW, seen on 3 December 15:00-16:00 with the alternative sensor's expected reading at 4.5 °C). The plan now counts on a step only half a degree inside it.
- **The fit uses one heat scale for the whole window.** With *Heat measurement for the fit* on `auto` it used HeishaMon's own heat until the integration's net heat (flow × ΔT, what it sees live) had 120 hours, and then only those hours. HeishaMon's heat reads 3-6 % lower here, so the plan expected about 5 % less heat per Hz and at minimum load than measured (2.92 against about 3.1 kW). Now: the net heat where recorded, and before that HeishaMon's heat × the ratio of the two over the hours with both (here about 1.05; at least 24 hours, else × 1).
- **Much less load on the recorder and on open dashboards.** The water target sensor wrote a new state with every heat-pump reading (about 1400 an hour, 1.7 KB each), because its diagnostics (frequency estimate, check clock, minutes since start…) changed every time; the sensor-health and defrost sensors did the same for a minute counter and the deice rule's live values. The 54-hour frequency chart read the wanted frequency from that sensor's history: about 110 MB per page load for one line, and the browser could grow to many GB. Entities now write a changed state at once, but changed attributes only every 30 seconds; the fast diagnostics are no longer recorded; and the charts use two new small sensors, `sensor.wpo_freq_wanted` and `sensor.wpo_freq_estimate` (to 0.5 Hz).

## [0.25.0] - 2026-12-03

### Changed

- **One COP table for the J monobloc series and a low-output gain on heat output.** The WH-MDC05/07/09 J3E5 are one machine with a different maximum frequency, so their three tables are combined into one COP curve over the heat output per outdoor and water temperature (above about 5 kW the 07/09 points: about −3 % per kW in mild weather, flat in the cold). Below the smallest point the fitted gain is now 1 + a·(1 − q / q_ref) on the planned output instead of a bonus on (45 − Hz)/45, fitted with each hour's output from its measured frequency. One model for owners of all three variants; the variant only sets the maximum output. On the developer's data the gain (0.14) gives the same slope below 5 kW as the tables above it. After updating, run *Fit now* and apply it: the gain is fitted anew (its meaning changed).
- All tunable values (thresholds, time limits, windows, fit and control settings) and the definitions of the settings (name, range, step, unit, default, icon) are now in one file, `custom_components/wp_optimizer/settings.yaml`, each with a short explanation. Behaviour is unchanged. The file is replaced on every update, so personal values belong in the setting entities in Home Assistant, not in this file.
- **Humidity in the COP.** The service-manual COP table is now read at an *effective* outdoor temperature: the real one plus the wet-bulb temperature at the actual humidity minus the wet-bulb at the table's rating humidity (85 %). Humid air gives the evaporator latent heat, so the heat pump does better in humid than in dry air at the same temperature (on the developer's heat pump the outdoor pipe ran 1.5–2 K warmer in humid air at the same temperature and frequency). It applies at every temperature, also when the moisture freezes on the coil: a fade-out below a frost line predicted worse in every test. No fitted parameter. Walk-forward on two winters and this season it predicted the hour-to-hour electricity 3–6 % better, at the same daily accuracy. The low-speed bonus is fitted against the table at the same effective temperature.
- `sensor.wpo_defrost_advice` (*Defrost (deice rule)*) now only shows the service manual's deice rule at the real outdoor temperature (`defrosting`, `now`, `not needed`), which *Steer defrosts* enforces. That is what matters with the alternative outdoor sensor: the heat pump judges the rule at its lowered reading and would defrost too late.
- **Defrosts are no longer priced in the plan.** Tested on three winters of daily electricity, the COP model without any defrost cost was within ±1.5 % on days with 3 or more defrost hours; adding the defrost cost made those days 10–11 % too expensive, because the humidity gain while running cancels it. Defrost hours stay out of the COP fit and the start-up profile (now from the hourly statistics only).
- Code split into smaller modules (forecast, planning, fitting, live control, test mode, fit, linear algebra); no change in behaviour.

### Added

- **More price sources:** ENTSO-e (`prices_today`/`prices_tomorrow`), GE-Spot (`today_interval_prices`/`tomorrow_interval_prices`), EPEX Spot (`data`, already worked) and Energi Data Service (`raw_today`/`raw_tomorrow` with `hour`), as in the Tessera electricity price plugin. They are found automatically. A slot in more than one list counts once, and the last slot of a 15-minute list now ends after 15 minutes instead of an hour. Energi Data Service's Carnot forecast is not read as a price.
- New optional source **Outdoor relative humidity** (history and now). Found automatically with a KNMI or Buienradar integration (an enabled sensor is preferred over a disabled one); without it the weather entity's humidity is used live.
- The Open-Meteo forecast includes relative humidity; plan steps carry `rh`.
- Dashboard: a **Humidity** chart (measured and forecast) below the wind chart.
- Entities a newer version no longer provides are removed from the entity registry at start-up (now: `sensor.wpo_next_defrost`, `sensor.wpo_defrost_model`, `sensor.wpo_defrost_rate`, `number.wpo_frost_cop_loss`), instead of staying as "no longer provided".
- The integration's own 5-minute research history also records outdoor humidity, compressor frequency, outdoor pipe temperature and defrosts (kept 180 days). Older rows stay readable.

### Removed

- The defrost model and everything around it: the expected defrosts and their cost in the plan, the planned (early) defrost advice, the defrost recording and replay, `sensor.wpo_defrost_model`, the setting *COP loss per hour since the last defrost* (`number.wpo_frost_cop_loss`), the optional *Separate force-defrost control* source, and the dashboard's defrost tiles, text and defrosts-per-outdoor-temperature bars.
- `sensor.wpo_next_defrost` (the estimated minutes to the next defrost) and its dashboard tile. It extrapolated the outdoor pipe temperature in a straight line, but the pipe stays flat for about 70 % of an interval and drops almost entirely at the end, so the estimate was off by hours.

### Fixed

- Dashboard: the wanted frequency in the 54-hour frequency chart is drawn as it changed, like in the 2-hour chart, instead of as a 15-minute average drawn from the start of each quarter (which showed its steps up to 15 minutes early and smaller, so the two charts did not align).
- Dashboard: the measured lines of the 54-hour charts (outdoor, sun, wind, humidity, heat, electricity, compressor, room) are 15-minute averages drawn as steps, so each quarter's average covers the same 15 minutes as the plan step beside it. Drawn as a sloping line through the start of each quarter, they ran about 7.5 minutes ahead of the plan.
- **Frequency control: no more small bumps before a rise.** (1) An aimed target, or a search for the heat pump's check moment, is kept while the frequency still to go is more than 0.5 Hz: the 1 Hz jitter of the frequency reading made the controller drop and re-send it (after a restart on 3 December the target toggled 32 ↔ 34 six times in 100 s, and the toggle that met a check gave +3.5 Hz instead of +1). A small search push up (under 1.75 K) is held instead of switched on and off. (2) A rise of at most 2 Hz is pushed at most +1.5 K: measured, +1.5 K gave 0 to +2 Hz, while +1.75 K gave anything from 0 to +5 Hz (on 3 December +5 Hz, then a correction of −5 Hz). Without a close enough target the normal choice follows after 3 minutes. (3) The learned check clock is stored and restored after a restart of Home Assistant. (From 0.25.0.dev14 it survives the first seconds after the restart, when the frequency reading is still unknown: that was taken for a stopped compressor and forgot the restored clock.)
- **Frequency control: the check clock is no longer thrown off by the tail of a slow step.** A step comes in one reading at a time over up to 30 s; on 3 December the last reading of a step, 31 s after its start, counted as a new step and moved the clock by half a minute. The next two aims missed their checks, the clock was forgotten, and the search that followed overshot by 3 Hz (26 → 20 Hz, 23.6 wanted). Readings within 45 s of a step's start now belong to it, and an unaimed step far off a known clock only moves it when the next one agrees. An aimed target dropped just after its check (the wanted frequency changed) still counts as a move when its step shows, so it is not chased straight back (that morning 27 → 31 → 27 Hz within a minute).
- While the defrost state is unknown (the HeishaMon switch unavailable), the ΔT sensor offset, the check clock and the heat-per-Hz correction no longer learn, as the water target already held still. Before, they treated an unknown state as "no defrost".

## [0.24.7] - 2026-12-02

- **One fit window** for the house and the heat pump: the last 60 **heating days** (*Fit window*, now counted in heating days). At the start of a season it reaches back to last spring's heating days without the summer; mid-season it is the recent weeks. In walk-forward tests with 30–180 heating days the house model was the same for 30–120, the heat pump best at 60–90; a year predicted this season's electricity 3–7 % high.
- The minimum output must agree with the heat per Hz at the minimum frequency; an implausible fit (it came out 0.5 kW too low, shown as 16 Hz) is replaced by that line. Plan steps at minimum load show the minimum frequency.
- Includes v0.24.6 (defrosts below the coldest recorded temperature).
- After updating: set *Fit window* to 60 if you had changed it (it is now counted in heating days).

## [0.24.6] - 2026-12-02

- Fix: below the coldest recorded outdoor band (here −6 °C) the defrost models predicted no defrosts at all, so the plan counted no defrost costs in real frost. The coldest known rate is now kept; warmer than any recorded band there are still none.

## [0.24.5] - 2026-12-02

- The house model is fitted on a year of **heating days** (days with at least 1 hour of heating; *Fit window* default 365 days). A summer without heating behaves like a different house: plain 28/56-day windows predicted the room more than 1 K off a day ahead at the start of the season. Tested walk-forward over the season start and the last 4 weeks: as good as the best window mid-season, good from the first day of the season, steadiest parameters.
- Applying a fit no longer resets the model bias (in a replay, keeping it cut the 6-hour room forecast error from 0.138 to 0.123 K).
- The defrost history replay uses at most 30 days.

## [0.24.4] - 2026-12-02

- Test mode can now test the frequency control itself: set *Test mode: frequency to steer to* (`number.wpo_test_freq`) above 0 and the integration steers to that frequency, ignoring the plan's heat, with test mode's safety (time limit, room range, stop rule). 0 keeps the old behaviour (send the test water target).

## [0.24.3] - 2026-12-02

- Frequency control: aimed targets are judged by their worst case over the outlet readings of the last minute. At low load the reading jumps by 0.5 K, and an aimed +1.75 K could become +2.25 K at the heat pump's check (+6–8 Hz instead of +2). A target that can end up more than 1 Hz worse than not moving is not sent.
- After a step, a move the other way needs the frequency 4 Hz off for 3 minutes: no more 19 ↔ 27 Hz zigzag every minute.
- The search target (clock unknown) no longer flickers with each outlet reading.
- Simulator scenario with a jumpy outlet sensor.

## [0.24.2] - 2026-12-02

- The live models (bias correction, room filter, heat-per-Hz correction) use the calculated heat (pump flow × ΔT), with HeishaMon's heat sensor only as fallback. HeishaMon's sensor reports a defrost's reversed run as positive heat, about 0.7 kWh of phantom heat per defrost.
- Whether the heat pump is on at the start of a plan comes from the compressor frequency.
- The check clock learns from steps 5 minutes after a compressor start instead of 10 (the start ramp ends within 2–4 minutes). A defrost stops the compressor twice, so its restart counts as a start too.
- Docs: the defrost sequence and the heat sources.

## [0.24.1] - 2026-12-02

- Comfort target, free band and hard limits can be set in steps of 0.01 (e.g. target 21.25 with free band ±0.25 for 21.0–21.5).

## [0.24.0] - 2026-12-02

**Comfort band and room filter** (includes v0.23.0's heat-per-Hz fit)

- Comfort is now a **target** with a **free band** (± 0.3 K, no penalty) and **hard limits** (± 0.5 K). Between them the penalty grows smoothly to its full slope at the hard limit, so small deviations are corrected slowly at a cheap level instead of with a burst at full power. At night only the lower side drops by the **night reduction**, so the free band widens downwards and pre-heating stays possible.
- Settings from before (day/night minimum, maximum) are converted once: the old band becomes the hard limits (21.0–22.0 → target 21.5, free 21.2–21.8, hard 21.0–22.0; night hard minimum 20.5). *Planning margin* and *Comfort cost* are removed.
- The plan starts from a **filtered room temperature**: a model prediction with the delivered heat, moved 25 % of the way to the reading per 15 minutes (*Room filter*, 1 = raw). `sensor.wpo_comfort_target` shows `room_reading` and `room_estimate`.
- Dashboard: free band green, soft zones orange, hard limits as red lines; new settings in the Comfort card.
- Closed-loop simulation on real prices and measured sensor noise: 4 instead of 8–12 jumps of more than 1 kW a day, no 6 kW bursts, about 5 % less electricity.

## [0.23.0] - 2026-12-02

- Heat per Hz fitted with an offset: heat = hz_c + Hz·(hz_kw0 + hz_kw1·T_out). Heat per Hz now falls as the speed rises, which removes most of the speed-dependent error (Hz bias at 19–24 Hz +0.45 → +0.06, above 38 Hz −1.6 → −0.3 on 562 hours). Falls back to a line through zero when the hours span less than 8 Hz.
- New fitted parameter `p_hz_c`; the wanted frequency, the planner's Hz estimate and the low-load COP bonus use the same curve.
- The three heat-per-Hz correction bands are replaced by one slow drift correction, which restarts at 1 when the fitted line changes.
- target.py docstring describes the check-aware controller; unused push-controller settings removed.

## [0.22.1] - 2026-12-02

- With the check moment unknown and the outlet at x.25, the search could find no target below the outlet and held instead of lowering (seen live: 35 Hz while the plan asked for minimum load). The search may now go 2.25 K below the outlet (still well inside the 3-minute stop rule).
- Steps of a compressor that was already running when the integration started now date the check at once, not after 10 minutes.

## [0.22.0] - 2026-12-02

**Frequency control timed to the Panasonic's own controller.** Identified with the test mode: the heat pump looks at water target − outlet once per ~59.9 s and only then changes its frequency (dead band −1.25…+1.0 K; about +3 Hz at +2 K, +6…8 Hz at +2.25…3.5 K, −2…4 Hz at −1.5…−2 K, −6…8 Hz at −2.5 K).

- Between checks the target stays inside the dead band; for a move, one aimed target from 14 s before a check until 12 s after it, chosen from the measured step table. One step per minute, up to ~7 Hz; never the fast route (≥ ~4 K, which restarts the heat pump's clock); a target below the outlet lasts under 30 s, so the stop rule never completes.
- The check moment is learned from the heat pump's own steps (`check_clock` on `sensor.wpo_water_target`); timers fire exactly when the aimed target is due and ends.
- Replaces the continuous-model controller (its learned scales are no longer used).
- Test mode: the more-than-2-K-below safety is latched until the gap is back within 1.5 K (the outlet's 0.25 K steps flipped the target).
- Dashboard: the frequency-control card shows the check clock.

Checked in closed loop against a simulated Panasonic (`tests/test_checkctl.py`).

## [0.21.4] - 2026-12-01

- Test mode now simply sends the water target you set (number.wpo_test_target), at once and without a new plan, so controllers can be tried from outside; the safety limits and automatic switch-off stay in the integration. Replaces the test frequency / gap of v0.21.3.

## [0.21.3] - 2026-12-01

- Test mode for identifying the heat pump's response: steer to a set frequency, or hold a fixed target relative to the outlet as a step input, with safety limits and automatic switch-off.

## [0.21.2] - 2026-12-01

- The heat-per-Hz correction of frequency control is learned per frequency range (around 22, 31 and 42 Hz, interpolated in between), so a correction learned at full power no longer shifts the wanted frequency at low power.

## [0.21.1] - 2026-12-01

- A refinement of the water target while holding is sent at most every 15 seconds instead of every minute, so the hold keeps up with a fast-rising outlet after a climb.

## [0.21.0] - 2026-12-01

- Model-based frequency control. The Panasonic's own frequency controller was identified from a week of 5-second data: a dead band of −1.25…+1.0 K around the outlet, outside it a steady frequency change proportional to the gap, no delay. The integration now estimates the real frequency with a Kalman filter (no averaging lag), plans each move from the model to take about a minute, stops it on time, and learns the model's speed from every move. Tested in closed loop against a simulated heat pump, including one 0.6× and 1.5× as fast as the model.

## [0.20.3] - 2026-12-01

- Frequency control, after a live test: one 30-second frequency mean; the controller keeps its own state (moves and pulses survive a postponed change); the one-change-a-minute limit only for refinements while holding; a push that grows with the distance to go (2–5 K, stronger above 30 Hz) and steps down as it gets closer; stopping on a 30-second-ahead projection; lowering pulses of 2 or 3 K; and a move log (recent_moves) to tune it.

## [0.20.2] - 2026-12-01

- Frequency control lands within about 1 Hz of the wanted frequency: it starts moving on the 1-minute mean (more than 2 Hz off) and stops on the 20-second mean (within 1 Hz). Stopping a move is not delayed by the one-change-a-minute limit.

## [0.20.1] - 2026-12-01

- Frequency control: a change to the next plan step's frequency starts half the ramp time before the step (at most 3 minutes), so the ramp is centred on the quarter hour and each quarter gets about its planned energy.

## [0.20.0] - 2026-12-01

- New setting *Control by*: `water_temperature` (default, as before) or `frequency`. With frequency control the planned heat becomes a wanted compressor frequency (fitted heat per Hz, slowly corrected by measured heat), and the water target steers to it using the Panasonic's dead band: outlet + 2 K to speed up, the 2-minute step-down pulses to slow down, the outlet in whole degrees to hold. At most one target change a minute. Both modes now decide on the one-minute mean frequency, so a reading alternating between two values no longer flips the target.

## [0.19.6] - 2026-12-01

- Learning runs once a day when the next day's prices arrive (and at start-up), or after 36 hours without new prices. The *Fit day* and *Fit time* settings are removed.

## [0.19.5] - 2026-12-01

- Minimum load: from 2 Hz above the learned minimum frequency the water target steps down to 3 K below the outlet in pulses of at most 2 minutes, with 1 minute at the hold in between, so the heat pump reaches its minimum frequency quickly without the 3-minute stop rule completing.

## [0.19.4] - 2026-12-01

- Keeps its own 5-minute history for model research (up to 180 days, ~10 KB a day, in .storage), independent of the recorder's retention. `sensor.wpo_fit_status` shows how many days it holds.

## [0.19.3] - 2026-12-01

- The plan is made 30 s before each quarter hour (xx:14:30, ...) and starts at the next step; its first water target goes out exactly on the quarter hour.
- Open-Meteo and the price forecast are fetched as part of every plan (the price forecast with a conditional request, so it is only downloaded when it changed).

## [0.19.2] - 2026-12-01

- Open-Meteo and the stroomvoorspeller.nl price forecast are fetched once an hour at xx:59, just before the plan at xx:00:30 (24 calls a day each, well within their limits).
- Attribution for both data sources in the README and dashboard.

## [0.19.1] - 2026-12-01

- Comfort is set with three values: *Day minimum*, *Night minimum* and *Maximum* (defaults 21.0 / 20.5 / 22.0 °C). The old *Day target*, *Night target* and *Comfort band* entities become unavailable and can be removed.
- The target-weight setting (*Comfort cost below target*) is now an expert setting.
- Includes 0.18.4 (replans on the quarter hour).

## [0.19.0] - 2026-12-01

- Comfort is now one *Target temperature* and *Comfort band*. At night only the band minimum drops, by the new *Night: lower the band minimum by* (default 0.5 K); the maximum stays. *Night target* is gone (its entity will show as unavailable and can be removed).
- Includes 0.18.4: replans aligned to the quarter hour.

## [0.18.4] - 2026-12-01

- The plan is renewed on the clock, 30 s after each quarter hour (or each multiple of the replan interval), instead of every 15 minutes counted from start-up.

## [0.18.3] - 2026-12-01

- Plan steps within the minimum-load margin of the lowest level are marked `low` (block averaging had hidden them).
- Dashboard: minimum load also shown in the compressor frequency chart.

## [0.18.2] - 2026-12-01

- `sensor.wpo_plan_cost` / `plan_saving` (and their kWh attributes) are now per 24 h, whatever the plan length.
- Dashboard: summary marks forecast prices and says how far the plan looks ahead; per-day tiles; measured COP tile; price forecast and forecast source in the settings.

## [0.18.1] - 2026-12-01

- After a restart the first plan waits 3 minutes, so a room average that reads low while its sensors come back no longer makes the plan run at full power.

## [0.18.0] - 2026-11-30

- New switch *Plan past the last known price with a price forecast*: continues the plan with the hourly NL day-ahead forecast from stroomvoorspeller.nl, shifted to the level of your known prices. Raise *Max planning horizon* (e.g. 36 h) to use it.
- Plan steps carry `price_est`; the dashboard draws forecast prices dashed.

## [0.17.0] - 2026-11-30

- New *Forecast source* setting: `open_meteo` fetches 3 days of hourly temperature (0.1 °C), wind (km/h) and solar radiation from Open-Meteo for your home location (rounded to ~10 km). Falls back to the weather entity if it fails.
- Dashboard: comfort band shaded, target as a solid line; measured COP from 5-minute statistics.
- Includes 0.16.5 (15-minute measured COP, realised price fix).

## [0.16.5] - 2026-11-30

- Measured COP (`sensor.wpo_cop_now`) is now a 15-minute average, to 0.1, instead of a noisy value every few seconds.
- Dashboard: the realised all-in price line was empty (the price was added to the markup as text).

## [0.16.4] - 2026-11-30

- Measured COP sensor (sensor.wpo_cop_now), planned compressor frequency per step; dashboard COP and compressor panels.

## [0.16.3] - 2026-11-30

- Plan steps carry the forecast wind (and since 0.16.2 the irradiance); dashboard shows measured vs forecast outdoor temperature, sun and wind.

## [0.16.2] - 2026-11-30

- Dashboard: planning charts as stacked panels (price, outdoor, sun, heat, room) like the README chart; plan steps carry the forecast irradiance.

## [0.16.1] - 2026-11-30

- Softer penalty inside the planning margin: a room reading just below the planning floor (e.g. after a restart) no longer triggers a burst at full power.
- README: a simulated sunny winter day chart.

## [0.16.0] - 2026-11-30

First public release.

- Plans heating every 15 min against dynamic prices and the weather forecast, with house and heat pump models learned from your Home Assistant history.
- Modes: shadow (advice + dry run) and on (steers the water target, alternative outdoor sensor and defrosts through HeishaMon).
- Panasonic Aquarea J-series: capacity tables for MDC05/07/09J3E5 and UD03-09JE5; compressor frequency steps learned from history.
- Optional alternative outdoor sensor (NTC 3950 trick), off by default.
- Use at your own risk: see the disclaimer in the README.

Versions before 0.16.0 were not published as releases; see the git history.

[Unreleased]: https://github.com/Heronimonimo/HeishaOpt/compare/v2026.12.0b1...dev
[2026.12.0b1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.27.0...v2026.12.0b1
[0.27.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.26.2...v0.27.0
[0.26.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.26.1...v0.26.2
[0.26.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.26.0...v0.26.1
[0.26.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.7...v0.25.0
[0.24.7]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.6...v0.24.7
[0.24.6]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.5...v0.24.6
[0.24.5]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.4...v0.24.5
[0.24.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.3...v0.24.4
[0.24.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.2...v0.24.3
[0.24.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.1...v0.24.2
[0.24.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.24.0...v0.24.1
[0.24.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.22.1...v0.23.0
[0.22.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.22.0...v0.22.1
[0.22.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.4...v0.22.0
[0.21.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.3...v0.21.4
[0.21.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.2...v0.21.3
[0.21.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.1...v0.21.2
[0.21.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.21.0...v0.21.1
[0.21.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.3...v0.21.0
[0.20.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.2...v0.20.3
[0.20.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.1...v0.20.2
[0.20.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.20.0...v0.20.1
[0.20.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.6...v0.20.0
[0.19.6]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.5...v0.19.6
[0.19.5]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.4...v0.19.5
[0.19.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.3...v0.19.4
[0.19.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.2...v0.19.3
[0.19.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.1...v0.19.2
[0.19.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.19.0...v0.19.1
[0.19.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.4...v0.19.0
[0.18.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.3...v0.18.4
[0.18.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.2...v0.18.3
[0.18.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.5...v0.17.0
[0.16.5]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.4...v0.16.5
[0.16.4]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.3...v0.16.4
[0.16.3]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.2...v0.16.3
[0.16.2]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.1...v0.16.2
[0.16.1]: https://github.com/Heronimonimo/HeishaOpt/compare/v0.16.0...v0.16.1
[0.16.0]: https://github.com/Heronimonimo/HeishaOpt/releases/tag/v0.16.0
