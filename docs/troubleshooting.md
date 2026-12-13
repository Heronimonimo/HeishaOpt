# Troubleshooting the fits

The fits run on the history in Home Assistant's recorder: hourly statistics for the House model (the last *Fit window*
heating days), the last 7 days of 5-minute statistics for the Water loop model and the short-term effects (the drop
after the heat stops, the start-up profile). The heat pump itself is not fitted: its numbers come from the Model's unit
map. `sensor.wpo_fit_status` says what was fitted and what was not; its
attributes hold the details.

## *house: no physical solution*

The house fit found a heat or loss coefficient of zero or below: the history does not show the room warming with
the measured heat and cooling with the outdoor temperature. The message says which coefficient failed, how many
hours were used, how many of them had heat, and the ranges of room, outdoor and heat
(`sensor.wpo_fit_status` → `house_diag`). Check, in this order:

1. **Another heat source.** A gas boiler on its own thermostat (hybrid, or `shadow` mode), a stove, an electric
   heater: the room stays warm with little measured heat. With a boiler set the source *Second heat source active* (see
   [hybrid.md](hybrid.md)) so its hours are left out. The message hints at this when fewer than 30 % of the hours had
   heat.
2. **The heat measurement.** `heat_power` must be the heat into the house in kW (HeishaMon's heat production, or the
   integration's own `sensor.wpo_house_heat_power`), with statistics. Hot water must not count as house heat: set the
   three-way valve or `dhw_power` so tank hours are left out.
3. **The room temperature.** One sensor, or an average of several, that follows the whole house. A sensor in a
   room the heating barely reaches, or one in the sun, gives a room that does not respond to the heat.
4. **Too little variation.** In mild weather with steady heating every hour looks the same; a longer *Fit window*
   or a colder period helps.

## *too few* (heating water, drop after the heat stops, start-up profile)

These use the 5-minute statistics, which Home Assistant keeps for `purge_keep_days` (default 10). The value in use
stays until there is enough: 24 hours of heating for the heating water, 3 off blocks for the drop, 3 clean starts
for the start-up profile.
