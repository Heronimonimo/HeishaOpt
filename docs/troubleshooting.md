# Troubleshooting

Common problems by what you see, then the fits' messages. Where to look first: `sensor.wpo_health` (`ok`, `degraded` or
`no plan`, with the reasons in its attributes), `sensor.wpo_plan_status` (why there is no plan), `sensor.wpo_sources`
(which entity each source uses) and Settings → Repairs. Still stuck: open a *Bug report* issue with the diagnostics
(Settings → Devices & services → HeishaOpt → ⋮ → Download diagnostics). For a problem with the steering or the plan, the
panel's Contribute → *Download diagnostics for an issue* is better: one file (`.json.gz`) with the last 60 days per hour and, of the last 7 days, the
5-minute history of the sensors HeishaOpt reads, the state changes of defrost, the three-way valve, the water target
and the switches, the prices it logged, with a buffer tank also its temperature, its delta and whether it is switched on, the current plan, and every value it sent (or would have sent, in shadow) with
the second and the reason, its starts and pauses. The 60 days hold what the House model learns
from: room temperature, heat (also a heat meter's, if you have one), electricity, the heat pump's own outdoor reading, and the weather from Open-Meteo (temperature, sun and wind, rounded). The button then opens a prefilled *Bug report*; drag the file into *Diagnostics
and log*. No location, no HeishaMon address, no entity names (each replaced by its role, such as `<room>`); GitHub issues are public, and the room temperature and
energy use show when people are home, so look at the file first if that matters to you.

## By symptom

### No plan in the panel

*Sensor health* says `no plan`; `sensor.wpo_plan_status` says why:

- **"start-up: fitting the models (1-3 min), then the first plan"**: wait a few minutes after a start.
- **"not supported: …"**: HeishaOpt does not know your Model yet (below).
- **"the fitted model of … is not loaded yet (…)"**: only for a moment after a start; if it stays, the text in brackets
  says why (please open an issue).
- **"room temperature unavailable (…)"**: the room sensor has no value; fix the sensor or pick another under
  Reconfigure.
- **"no price list found in the attributes of …"** or **"no price sensor (dynamic tariff)…"**: the price sensor has no
  price list HeishaOpt reads ([Setup → Sources](setup.md#sources)); pick another one, or a fixed or two-rate tariff
  under Reconfigure.
- **"no prices from EpexPredictor yet"**: the first fetch failed; HeishaOpt tries again every half hour. Check that Home
  Assistant can reach the internet, or use your own price sensor (Reconfigure).
- **"only N steps with a known price"**: the price list ends too soon; it fills when the next day's prices come.
- **"mode is off"**: switch the Mode to `shadow` or `on`.
- **"no outdoor temperature: Open-Meteo unreachable and the heat pump's outdoor sensor unavailable"**: no weather
  forecast and no HeishaMon outdoor reading ([No weather forecast](#no-weather-forecast)).

### Model not detected or not supported

The setup said *not supported* or *reports no Model yet*, and the panel shows a box *HeishaOpt does not know which heat
pump you have* or *HeishaOpt does not support … yet*.

- **No Model reported** (*does not know which heat pump you have*; the box says why): the HeishaMon integration's
  *heat pump model* sensor (TOP92, *Aquarea Heatpump model*) is not in the setup, reports nothing, or reports a string
  that matches no Model. Check that HeishaMon is connected to the heat pump and the sensor has a value (Developer tools →
  States). HeishaOpt picks the Model up as soon as it is reported. Your Model may well be supported: if it is in the
  [Supported Models](supported-models.md), choose it by hand under Reconfigure → *Model* and you get a plan at once.
- **Not supported:** this Model is not in the catalogue yet, so there is no plan and no steering
  ([Supported Models](supported-models.md)). The panel's *Share heat pump data* (once your history holds enough running
  hours) is how a Model gets supported ([how to help](model-reports.md)).
- **Supported, shadow only:** a Model without verified frequency limits plans in `shadow`; `on` is
  not offered (next).

### Mode `on` is missing from the list

`on` is offered only for a **Steerable** Model (its minimum and maximum compressor frequency verified). It is missing
while the Model is not known yet (right after a start, until the Model sensor has a value) and for a Model that is
Supported but not Steerable. A Mode `on` chosen earlier then shows as `shadow`, and the repair issue *HeishaOpt runs in
shadow mode: frequency limits not verified* says why and how a frequency report helps.

### HeishaMon entities not found

With a PanaProxy instead of HeishaMon: see [PanaProxy](panaproxy.md).

The setup shows the *Sources* step with *Still missing: …*, or `sensor.wpo_sources` says *not found in HeishaMon* or
*(disabled: enable it in HA)*.

- HeishaOpt looks for the HeishaMon integration's entities (platform `aquarea`) on the HeishaMon device picked on the
  setup's first screen: check that device under Reconfigure.
- A disabled HeishaMon entity: enable it (Settings → Entities), then wait up to 5 minutes (sources are refreshed every
  5 minutes) or reload HeishaOpt.
- Renamed entities are still found by their HeishaMon topic; an entity of another integration can be picked by hand in
  the *Sources* step (Reconfigure → More settings).

### No weather forecast

The repair issue *HeishaOpt has no weather forecast* and `sensor.wpo_health` *degraded* ("no weather forecast:
outdoor from …, held flat"). Open-Meteo (api.open-meteo.com) is HeishaOpt's only weather source. When it cannot be
reached, the plan first keeps using the last forecast it fetched (stored, so also after a restart; the health
sensor then says "Open-Meteo unreachable: planning on its forecast of …") while that still covers the planning
horizon of 48 h. After that the plan holds HeishaMon's own outdoor reading flat: it still keeps the room in its band,
but cannot heat ahead of a cold spell or move heat to a mild afternoon.

- Check that Home Assistant reaches the internet (other cloud integrations, updates) and that its **home location**
  is set: Settings → System → General. Without a location Open-Meteo is never asked.
- A firewall or DNS filter (Pi-hole, AdGuard) may block `api.open-meteo.com`.
- Open-Meteo itself may be down for a while: the issue goes away by itself with the first forecast fetched.

### *The house is too cold and the heat pump isn't heating it*

In mode `on`, HeishaOpt shows this notice under Settings → System → Repairs when the room has been below its lowest temperature
for an hour and the house wasn't heated in that time. `sensor.wpo_health` is then *degraded*. The notice gives the
reason when HeishaOpt can find it:

- **The heat pump is switched off, on DHW only or set to cooling:** put it back to *Heat+DHW* or *Heat only*.
- **Steering is paused after a change by someone else:** press *Resume steering* on the panel, or wait until the pause
  ends.
- **The heat pump reports an error:** see its remote control.
- **There is no valid plan:** see [No plan in the panel](#no-plan-in-the-panel).
- **The power limit leaves too little:** the limit is below what the heat pump needs at its lowest speed.

Both go away by themselves once the house is heated again or the room is warm enough. To get a message on your phone:
[Get a message when something is wrong](using-it.md#get-a-message-when-something-is-wrong).

### Other repair issues

- *HeishaMon Installer settings topics missing*: HeishaOpt can switch them on for you (the repair's *Submit*);
  [Setup → HeishaMon setup](setup.md#heishamon-setup).
- *HeishaOpt: many writes to the heat pump*: more than 60 writes in an hour, usually resends; turn on the Installer
  settings topics.
- *HeishaMon rules write what HeishaOpt steers*: rules of your own fight HeishaOpt; remove those commands, or stay in
  `shadow`.
- *HeishaOpt steers …, a Model not yet tried on a real install*: read it and confirm ([First days](first-days.md#ready-for-on)).

## The fits

The fits run on the history in Home Assistant's recorder: hourly statistics for the House model (the last *Fit window*
heating days), the last 7 days of 5-minute statistics for the Water loop model and the short-term effects (the drop
after the heat stops, the start-up profile). The heat pump itself is not fitted: its numbers come from the fitted
heat pump model. `sensor.wpo_fit_status` says what was fitted and what was not; its
attributes hold the details.

### *Recorder database partly unreadable* or *the Recorder database cannot be read*

A part of Home Assistant's Recorder database is damaged (the log shows e.g. *database disk image is malformed*).
HeishaOpt then reads each sensor on its own:

- If a sensor's older statistics can't be read but recent ones can, the fit uses only the period where **every**
  sensor reads, and says from which date and for which sensor. Such a fit is **not applied automatically**: check
  it in *What it learned* and use it with *Use the learned values* on the Settings tab if it looks right.
- If nothing recent reads either, the fit stops with *the Recorder database cannot be read for …*; the last applied
  model stays.

The cause is the database itself: see Home Assistant's
[Recorder documentation](https://www.home-assistant.io/integrations/recorder/) on repairing or replacing a damaged
database. `sensor.wpo_health` shows the problem under *reduced* until a fit reads everything again.

### *house: no physical solution*

The history does not look like a house warmed by the measured heat: there is little of it and it does not explain the
room temperature, or the heat loss came out far outside what a house can have. HeishaOpt then keeps the values it had.
The message says why, how many hours were used, how many of them had heat, and the ranges of room, outdoor and heat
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

### *too few* (heating water, drop after the heat stops, start-up profile)

These use the 5-minute statistics, which Home Assistant keeps for `purge_keep_days` (default 10). The value in use
stays until there is enough: 24 hours of heating for the heating water, 3 off blocks for the drop, 3 clean starts
for the start-up profile.

## Steering says "waiting (zone 1 on a room thermostat)"

Zone 1 of the heat pump can work with a water temperature or with a room temperature (the remote's internal thermostat
or a room thermistor). With a room temperature, the value HeishaOpt sends would become the wanted **room** temperature,
so HeishaOpt does not send it and Home Assistant shows a repair notice. Set zone 1 to **water temperature** and **direct**
mode in the heat pump's own settings; HeishaOpt starts steering by itself within a minute. An external thermostat is
fine: the water temperature stays a water temperature. *Check:* the HeishaMon integration's *Zone 1 sensor setting*.

## Steering says "waiting (zone 1 not in direct mode)"

HeishaOpt steers only when zone 1 is in **direct** mode. On the heat pump's own heating curve (weather compensation)
the water temperature is a shift of the curve, a few degrees up or down, so an absolute water temperature written
there comes back as another value. Before this check that looked like someone else changing it, and the steering
paused itself every 2 hours. Now HeishaOpt reads HeishaMon's heating mode, does not send the water temperature while
zone 1 follows its curve, and Home Assistant shows a repair notice. Set zone 1 to direct mode in the heat pump's own
settings; HeishaOpt starts steering by itself within a minute. You never need to switch back: when HeishaOpt stops,
its [rules for HeishaMon](heishamon-rules.md) follow the heating curve in direct mode.
