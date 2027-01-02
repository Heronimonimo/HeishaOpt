# Using HeishaOpt: the features in detail

The details behind the [overview](index.md) and [the panel](panel.md). How the models and the plan work inside:
[How it works](how-it-works.md). Where each setting lives: [settings placement](settings-placement.md).

## Mode and steering

- **Mode** (`select.wpo_mode`): `off` does nothing; `shadow` (the default) plans, advises and shows a dry run of what
  it *would* send (`sensor.wpo_steering`); `on` steers the heat pump. Mode `on` is offered only for a **Steerable**
  Model, one whose compressor frequency limits are verified; other Supported Models run in `shadow`
  ([Troubleshooting](troubleshooting.md#mode-on-is-missing-from-the-list)). For a Steerable Model not yet tried on a
  user's own unit (today the L Series), `on` asks you to confirm first ([First days](first-days.md#ready-for-on)).
- **How it steers:** only through the HeishaMon integration's entities, with zone 1 in **direct mode**: the water
  target is HeishaMon's `SetZ1HeatRequestTemperature`. Each item has its own switch (the panel's *Settings →
  Steering*, mode `on`):
  - *Steer the water target* (on by default);
  - *Set the heating curve from the House model after each fit* (on; see *Heating curve* below);
  - *Stop the heat pump and its pump in planned off steps* (on; see [Pump](#pump));
  - *Steer the pump duty* (off; needs a pump calibration first; see [Pump duty](pump-duty.md));
  - *Steer the backup heater* (off; see [Backup heater](#backup-heater));
  - *Steer the alternative outdoor sensor* (expert, off; see [below](#alternative-outdoor-sensor-expert)).

  Defrosts are not steered.
- **Frequency control:** HeishaOpt steers the compressor to the planned frequency through the water target. The heat
  pump looks at its target once a minute; HeishaOpt learns that moment and sends each change just before it, so the
  frequency moves in one step ([how the Panasonic decides](panasonic-direct-mode.md)).
- **Heating curve** (`sensor.wpo_heat_curve`): after each applied daily fit (mode `on`) HeishaOpt writes the heat
  pump's own zone 1 curve from the House model: the curve the heat pump runs when the fallback rules take over or
  HeishaOpt is gone. In direct mode the curve's high point is the water target itself, so that point is left to the
  steering.
- **Safety net:** HeishaOpt's [rules on HeishaMon](heishamon-rules.md) take over with the heating curve after 3 hours
  without a new water target. In mode `on` the target changes at least every 2 hours (±1 K inside the heat pump's
  dead band) so they stay quiet while HeishaOpt runs.
- **Someone else changes a value:** turn off any other controller of the same values (an automation, Node-RED,
  HeishaMon rules of your own), or they will fight. When a value changes that HeishaOpt did not send, it pauses that
  item for 2 hours.
- **Writes to the heat pump** (`sensor.wpo_hp_writes`): per item, over the last hour and 24 hours. Above 60 in an
  hour a repair issue appears; nothing is throttled. Turn on HeishaMon's *Installer settings* topics
  ([setup](setup.md#heishamon-setup)) or every command is sent three times.
- **Status:** `sensor.wpo_health` (`ok`, `degraded` or `no plan`, with the reasons), `sensor.wpo_activity` (*fitting*,
  *planning*, *calibrating the pump*, *idle*, …), `sensor.wpo_heat_pump_error` (HeishaMon's error code with its meaning;
  a new code shows as a banner in the panel for 24 hours). Without a valid plan, steering sends the *Fallback water
  target* once and then waits.

### Get a message when something is wrong

Home Assistant shows HeishaOpt's notices under Settings → System → Repairs, but doesn't send them to your phone. This
automation does, when `sensor.wpo_health` has not been `ok` for 10 minutes. Replace `notify.mobile_app_your_phone` with
your own phone.

```yaml
alias: HeishaOpt needs attention
triggers:
  - trigger: state
    entity_id: sensor.wpo_health
    to:
      - degraded
      - no plan
    for: "00:10:00"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "HeishaOpt: {{ states('sensor.wpo_health') }}"
      message: >-
        {{ (state_attr('sensor.wpo_health', 'reduced') or []) | join('; ')
           or 'Open the HeishaOpt panel to see what is wrong.' }}
```

This also reports smaller problems, such as a sensor that is unavailable. For a message only when the house is too cold
and isn't heated, add this below the triggers:

```yaml
conditions:
  - condition: template
    value_template: >-
      {{ 'room too cold' in ((state_attr('sensor.wpo_health', 'reduced') or []) | join) }}
```

## Comfort

The panel's **Settings** tab, fold-out *Comfort*:

<figure class="hd">
--8<-- "images/diagrams/comfort-styles.svg"
</figure>

- **Comfort target:** the room temperature you want, day and night. The setup fills it in with your room sensor's
  average of the past week.
- **Comfort style:** how far the plan may let the room move from the target. The further away, the more it has to save.
- **The band:** below the style you see between which temperatures the plan aims to stay 90% of the time, and between
  which your room really stayed in the last two weeks. Sun, visitors or very cold weather can make the real band wider.
  The graph *Room temperature* shows the band in light green.
- **What it saves:** in calculations with ten real houses, winter weather and dynamic prices, *Comfort* cost about 1.5%
  less than staying exactly on the target, *Balanced* 3% and *Flexible* 6%. It differs a lot per house.

| Comfort style | Aims to stay within | What it does |
|---|---|---|
| *Comfort* | ± 0.2 °C | Stays as close to the target as it can. |
| *Balanced* (default) | ± 0.3 °C | Shifts a little heating to cheaper hours. You will hardly notice the differences. |
| *Flexible* | ± 0.5 °C | Uses your house more as storage: a bit warmer in cheap hours, a bit cooler in dear ones. |

Under **Advanced**: the *lowest room temperature* (1 °C below the target; the plan never lets the room get cooler) and,
with the style *Own value*, how far the *temperature may vary* (± 0.1 to 1.0 °C). The lowest room temperature is always
at least 0.5 °C further from the target than that.

**Comfort hours** (also under Advanced, off by default): with *Comfort hours from* 17:00 *until* 23:00 the target counts
only in the evening. The rest of the day the room may cool down to the lowest room temperature, and the plan itself
chooses when to warm it up again: in cheap or mild hours, and early enough. There is no jump in the target, but on cold days
the heat pump does run harder in the hours before. The band in the graphs shows only in these hours.

- **What it saves:** in calculations for six real houses, with 17:00 to 23:00, about 4% compared with *Balanced* all day
  (4 to 5% at 10 °C outside, 2 to 4% at 0 °C). It differs a lot: houses that cool down quickly saved 5 to 12%, others
  nothing.
- **More freedom:** the lowest room temperature decides how far the room may cool down.

There is no fixed night reduction: with a heat pump it hardly saves anything in most houses, because the heat pump has to run
harder in the morning ([why](how-it-works.md#plan)).

The plan starts from a filtered room temperature (the heat stored in the house), so a fast room sensor does not make
it chase noise.

## Tariff, prices and forecast

- **Tariff:** *dynamic*, *fixed* or *two-rate*, chosen in the setup ([setup](setup.md#the-setup-and-reconfigure)). With
  a fixed tariff the plan uses as little electricity as your comfort target allows, and the Costs tab shows the measured
  saving in kWh first.
- **Dynamic prices:** HeishaOpt fetches the market prices of your price zone (NL, DE, AT, BE, FR, ES, PT, DK1, DK2,
  SE1-SE4) from [EpexPredictor](https://github.com/b3nn0/EpexPredictor), an open-source project with a free server. It adds your
  supplier's markup, the energy tax and the VAT. The prices for tomorrow are published around 13:00; until then, and for
  the days after, it uses EpexPredictor's forecast, so the plan always looks 48 hours ahead. Forecast prices are dashed in
  the panel.
    - They are fetched every 3 hours, and more often from 13:00 until tomorrow's prices are in. Prices in euros are
      converted to your currency with the European Central Bank's daily rate.
    - When EpexPredictor cannot be reached or gives old prices, HeishaOpt goes on with the last prices and forecast it
      fetched, which reach about a week ahead. After that it estimates the prices: the average of those last prices at
      the same hour of the day. After a day without new prices you get a notice under Repairs.
    - `sensor.wpo_market_price` is the market price now, without tax.
- **Your own price sensor:** you can use one instead (*Reconfigure* → *Use my own price sensor instead*). The plan then
  reaches to the last price in the sensor, or 48 hours with *Plan past the last known price with a price forecast* on. A
  setup from before 2027.1.0b1 keeps its price sensor until you change it.
- **Weather:** [Open-Meteo](https://open-meteo.com) for your home location (free, no key): 4 days of hourly
  temperature, wind, sun and humidity, fetched at every plan. HeishaOpt also keeps a local history of Open-Meteo's
  past days for the fits. When Open-Meteo cannot be reached: [Troubleshooting](troubleshooting.md#no-weather-forecast).
  Weather data by [Open-Meteo.com](https://open-meteo.com), licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Power limits

- **Power limit now** (`number.wpo_power_limit`, W; 0 = none) caps the heat pump's electricity live, e.g. set by your
  own automation from the house's total load or a charger. It works as a frequency limit: the highest frequency whose
  expected electricity fits. Below the minimum load's electricity the heat pump goes off, and starts again as soon as
  the limit allows it and *Min off time* has passed. Hot water and defrosts are not limited (a run *Plan hot water*
  started ends when the limit falls below its electricity); the heat pump's own start
  ramp can exceed the limit for a few minutes. Needs the compressor-frequency source.
- **Power limit for the plan** (`number.wpo_power_limit_plan`, W; 0 = none): a lasting cap, e.g. a grid-connection
  limit, that the plan knows about, so it shifts heat to other hours. Live, the lower of the two limits is in force.
- **Power limit schedules** (the panel's *Settings → Power limits*): link a Home Assistant *schedule* helper with a kW
  limit, e.g. `schedule.cooking_hours` → 1.5 kW. The plan takes each schedule into account per 15-minute step, so it
  heats ahead of a block.

The graphs show per step the maximum under the weather and capacity (grey), under the plan limit (orange) and the live
cap of the limit in force (red; `sensor.wpo_power_limit_hz`).

![Power limit for the plan on a live plan: grey the maximum under the weather, orange under the limit, blue the plan](images/power-limits.svg)

## Backup heater

*Steer the backup heater* (mode `on`; needs HeishaMon 4.2+ with `SetRoomHeaterState`, found automatically) makes the
heat pump's electric backup heater a second heat source in the plan. 1 kWh of electricity gives 1 kWh of heat in it,
much less than from the heat pump, so the plan uses it only when that heat is worth its price:

- the heat pump can't keep the house at its target at its maximum output: in the cheapest hours, before the room gets
  too cold;
- the electricity price is below zero.

Once it starts, it runs for at least an hour, always next to the heat pump. HeishaOpt sets it `free` in those steps
and keeps it `blocked` the rest of the time, also during hot water; a defrost leaves it as it is. Steps in which the
heat pump and the heater don't fit under the power limit are left out, and it is blocked at once when they no longer
fit under *Power limit now*. At most one change per 10 minutes. While steered, *Heater on outdoor temp* (SET46) is set
to 20 °C so its own outdoor rule never blocks (your value is put back when steering stops).

The heater's power is the capacity set on the heat pump (TOP147), else the Model's, else 3 kW. With a *Second heat
source* switched on, that source has the place in the plan: the backup heater is then free only when the heat pump is
at its maximum and the room is below its lowest temperature.

![Backup heater steering: blocked unless the plan uses it](images/backup-heater.svg)

## Hot water (Plan hot water)

With a hot-water tank and its Tank model learned, the plan decides when to heat the tank (a *Tank run*, see
[How it works](how-it-works.md)). For that, switch on **Plan hot water**
(`switch.wpo_plan_hot_water`, off by default; Settings → Advanced → *Hot-water tank*). In mode `on` HeishaOpt then
starts the runs; in mode `shadow` they are shown only. Off, the plan leaves the hot water out. With the tank a plan
takes several times longer to calculate, which you notice most on a slow machine such as a Home Assistant Green.
It can be switched on only with the tank sources found in HeishaMon (the tank temperature TOP10, the Tank target SET11, *Force
DHW* SET10, the operating mode TOP4), with *DHW installed* (TOP100) on, a learned Tank model and an operating mode that
includes hot water; otherwise the switch refuses with the reason, which is also on the tank card on *Now & plan* and in the Home Assistant log. *Plan hot water* never changes the
operating mode.

What it writes (only on a change, in whole degrees):

- **Between planned runs** the Tank target (SET11) is the *Tank floor* (40 °C by default), so the heat pump's own
  reheat only starts when the tank falls the reheat delta (TOP22) below the floor.
- **A lower *Tank floor*** (down to 30 °C) saves electricity and gives fewer runs outside your hot-water hours, with more
  chance of lukewarm water. The heat pump takes no Tank target below 40 °C, so it still starts by itself at 40 °C less
  its reheat delta: 32 °C with a delta of 8. You can't set the *Tank floor* lower than that. If the
  delta gets smaller later, the plan keeps to the new limit and the hot-water card says so.
- **A planned run starts calmly:** the Tank target goes up for a moment, to a little more than the tank plus the reheat
  delta (TOP22) and at most 55 °C. The heat pump then starts the run by itself, at its normal compressor speed. Two
  minutes after the three-way valve moved to the tank, the target goes down to the run's planned end: the *Normal tank
  target* (48 °C), or higher up to the *Maximum tank target* (53 °C) where the plan stores heat for dearer hours (*Tank
  preloading*). Neither goes higher than the heat pump reaches by itself, at most 60 °C:
  51 °C for the H, 52 °C for the J, K and T-CAP J (from the service manuals; for some series it is not known).
- **Only when that does not work, *Force DHW*** (SET10), with which some heat pumps run at full speed: when the tank is
  too warm to start by itself (with a reheat delta of 8 K: above about 46 °C), or when the run has not started within
  10 minutes. After two such runs in a row HeishaOpt uses *Force DHW* at once for the rest of the day. It is sent once,
  when the heat pump shows the run's target (at the latest a minute later). If the unit keeps *Force DHW* set after the
  run started or ended, HeishaOpt resets it once.
- **The run ends** when the heat pump reaches that target, or earlier with the *Tank floor*: when the plan pauses it or
  the room falls below its lowest temperature (both only after the *Minimum run time*, which counts from when the tank really heats), when the compressor has been off for 5 minutes with the valve still on the tank (the heat pump
  is at its maximum, only an electric heater would go on), and at once when *Power limit now* falls
  below the run's electricity.
- **A cold room goes first:** while the room is below its lowest temperature no run starts. The plan heats the house first
  and then the tank.
- **Only at certain hours:** set *Hot water from* and *Hot water until* (Settings → Advanced → *Hot-water tank*), for
  example 12:00 and 16:00, and the plan holds runs only between them, at the best moment there. Hours across midnight
  (22:00 to 06:00) work too; the same time in both (the default) means any hour. Outside them the plan holds a run only
  when the tank would fall below the *Tank floor*, and then a short one; the hot-water card on *Now & plan* then says
  when. If that happens often, raise the *Maximum tank target* or choose longer hours. Hours in which no full quarter
  hour fits are refused. Short hours can cost more: cheap hours outside them no longer count. The hours are for
  the runs HeishaOpt plans: a sterilisation run follows the heat pump's own schedule, and so does its own reheat (far
  below the *Tank floor*, or when HeishaOpt hands the hot water back).
- **A run that does not start** (the three-way valve not on the tank 10 minutes after *Force DHW*) is logged and
  counted on the tank card; after three in a day no more runs are planned that day and the *Normal tank target* is put
  back, so the heat pump reheats by itself.
- **Switched off, mode no longer `on`, or HeishaOpt unloaded:** the *Normal tank target* is put back at once. HeishaOpt's
  HeishaMon rules (Settings → Advanced → *HeishaMon*) also set it back when HeishaOpt falls silent; with Plan hot water
  on, a repair issue says when the installed rules lack that step, and rules of your own that write `SetDHWTemp` or
  `SetForceDHW` are reported as a conflict.

### Stop the water pump between runs (DHW only)

Without a hot-water tank HeishaOpt switches the heat pump off in planned off steps, and its water pump with it. With a
tank it cannot: the tank would not be heated any more, so the water pump runs on. For that there is *Stop the water pump
between runs (DHW only)* (Settings → Advanced → *Hot-water tank*, off by default, mode `on`).

**We recommend switching it on**, because it saves the electricity of a pump that otherwise runs on in every stop: often
20–40 W, and well over 100 W when your pump keeps its full speed. That is about 0.5 to 3 kWh for every 24 hours of
standing still.

!!! warning "Frost valves and long pipes outside: also switch on the frost valve guard"
    With the pump stopped, the water in the outside pipes stands still and cools down. Frost valves can then open and let
    the water run out, before the heat pump's own frost protection steps in
    ([#143](https://github.com/Heronimonimo/HeishaOpt/issues/143)). The [frost valve guard](#frost-valve-guard) prevents
    that. With short pipes this is usually fine without it.

How it works:

- In every planned stop HeishaOpt sets the operating mode (SET9) to *DHW only*. How short those stops get is your
  *Min off time* (Settings → Advanced → *Controller*, 15 minutes by default): each stop is two mode changes, so a longer
  time, such as 60 minutes, gives fewer of them.
  The heat pump keeps the tank warm by itself and stops its water pump once the tank is warm. A few minutes before the
  next heating the mode goes back to your own, *Heat+DHW* or *Auto(Heat)+DHW*. Any other mode is left alone.
- **When something else sets *DHW only***, for example you or an automation, HeishaOpt leaves it for the length of the
  pause after a manual change (1 hour by default). After that it turns the heating back on as soon as the plan needs it.
  When the room is below its lowest temperature it does so at once, at most once per pause. Without heat in the plan, as in
  summer, *DHW only* stays. To keep the heating off yourself, set HeishaOpt's mode to `shadow` or switch this setting
  off.
- It goes back at once when the room falls below its lowest temperature, when you switch the setting or mode `on` off, and
  when HeishaOpt unloads; and after 15 minutes without a plan.
- **It needs HeishaOpt's rules on HeishaMon**, with the step that puts the mode back when Home Assistant stops (after 3
  hours without a new water target, and only below 15 °C outdoors). Switch the setting on first, then install the rules
  (Settings → Advanced → *HeishaMon*); until they are there a repair issue says so and nothing changes. When HeishaMon
  itself fails, nobody puts the mode back: the tank stays warm, but the house is not heated.
- The hot-water card on *Now & plan* says what it does now, or why it can't.

!!! warning "New: please watch it"
    Not tested on a heat pump yet. Look the first days whether the heating comes back after each stop, and whether the
    heat pump heats the tank at every change of mode. Please report what you see, with your Model, in an issue on GitHub.

### Frost valve guard

Frost valves (antifreeze valves) open when the water in the pipe gets close to freezing, so the pipe can't burst. When
the water pump stands still in a stop, they can open while your house is still warm. The *Frost valve guard* (Settings →
Advanced → *HeishaMon*, off by default) prevents that: it lets warm water from the house flow through the outside pipes
now and then, with the compressor off.

- **A round starts** when the compressor is off, there is no flow, the three-way valve is on the house and the water in
  the unit (TOP49) is at 10 °C or colder. That is well above freezing on purpose: the pipe near the valves can be some
  degrees colder than TOP49 shows.
- **It ends** after at least 2 minutes, once TOP49 is back at 15 °C, or after 5 minutes at most.
- **When a round doesn't help** (TOP49 stays below 15 °C), the next one comes 30 minutes later at the earliest.
- **It runs on HeishaMon itself**, as part of [HeishaOpt's rules](heishamon-rules.md), so it keeps working when Home
  Assistant or your network is down. Install the rules again after switching it on or off; until they are there, a
  repair issue says so.
- It also works without a hot-water tank, when HeishaOpt switches the whole heat pump off in a stop.
- It uses HeishaMon's `SetPump`, which puts the pump in its service mode. The heat pump's control panel can show the
  service menu for a while; that does no harm.

Do you already have an automation or rule of your own that starts the pump for this? Switch it off, so the two don't
get in each other's way.

!!! warning "It does not replace the frost valves"
    In a power cut, or when HeishaMon or the pump fails, nothing runs. Keep your frost valves or glycol. The guard is new:
    look the first cold days whether the rounds come (the flow and TOP49 in Home Assistant), and please report what you
    see in [#143](https://github.com/Heronimonimo/HeishaOpt/issues/143).

### Runs the heat pump starts by itself

Runs the heat pump starts by itself are never blocked, and the house steering steps aside during a run (the pump keeps
your duty). On an **L all-in-one**, its *Smart DHW* setting (customer menu; HeishaOpt cannot read it) blocks tank
heating from 20:00 to 05:00: turn it off, or planned runs at night will not start.

!!! warning "First tests: please report"
    Three things are not confirmed on a unit with HeishaOpt yet: whether the calm start works on every Model, whether
    *Force DHW* resets itself when the run ends (HeishaOpt resets it once if not), and whether writing the *Tank floor* ends a running Tank run at once. If you try Plan hot water,
    please report what your heat pump did (the *Heat pump* tab lists every command sent), with your Model, in an issue
    on GitHub.

## Pump

- **Pump in off steps:** *Stop the heat pump and its pump in planned off steps* (on by default, mode `on`) switches the
  heat pump off (HeishaMon SET1) in a planned off step once the compressor has stopped, and on again 3 minutes before
  the next heating step. It only switches on what it switched off itself, and never stops a heat pump with a
  hot-water tank. That saves the pump's 10–22 W and the heat the circulating water loses outside.
- **Pump duty:** press *Calibrate the pump* once (Settings → Advanced → Pump; mode `on`): HeishaOpt turns the
  compressor off and measures what HeishaMon's *Max pump duty* does on your heat pump (about 15 minutes; a chip at the
  top shows the progress), then sets your duty back. On a J, HeishaMon's pump flow rate mode must be *Maximum flow*;
  in *DeltaT* the panel offers to switch it. Then *Steer the pump duty* can be switched on. See [Pump duty](pump-duty.md).
- **Flow sensor zero:** HeishaMon's flow sensor can drift and read flow with the pump off, which makes flow and heat
  read high. HeishaOpt measures the zero at every pump stop (pump and compressor off, and the flow itself below
  3 l/min) and corrects the flow. An offset above 0.4 l/min is reported (check the sensor's plug and the filter); a
  reading of 3 l/min or more is water still flowing, not a zero, and is ignored.

  ![The flow sensor's zero reading with the pump off, 2023-2026](images/flow-zero.svg)

## Measured values

- **Corrected water side:** the flow sensor's zero and the water sensors' offset are corrected. The corrected values
  are sensors: *Corrected flow temperature*, *Corrected return temperature*, *Corrected flow rate*. With a heat meter
  ([Setup → Heat meter](setup.md#heat-meter)) they show the meter's readings instead.
- **Heat power:** `sensor.wpo_heat_power` is all heat into the water (the hot-water tank included; negative in a
  defrost or cooling), `sensor.wpo_house_heat_power` the house's part and `sensor.wpo_hot_water_heat_power` the
  tank's.
- **Energy counters** for the Energy dashboard (kWh): *Heat delivered* (`sensor.wpo_heat_delivered`) = *Heat delivered
  to house* + *Heat delivered to hot water*, *Heat removed by cooling*, *Heat removed by defrost*.
- **Outdoor air at the unit** (`sensor.wpo_outdoor_air`): Open-Meteo's temperature + the learned local shift for sun
  and wind.

## Why this plan

The first card on *Now & plan*, under the chips, in three columns read from the plan itself:

- **Now:** what the heat pump does (heating with its power, minimum load, off, hot water or the second heat source) at
  the all-in price now, and why in one sentence: heating ahead of dearer hours, or off on the heat stored in the house.
- **House as heat store:** the stored heat (0 kWh at the target) with the band the plan aims for, and how far
  the room is above or below its target.
- **Next:** the next change in the plan, when it comes and what it costs, and the next hot water run.

One line under them gives the cheapest heating stretch ahead, the most expensive hour and when the second heat source
takes over; a part only shows when it says something. Prices are all-in, per kWh of electricity. On a phone the
columns stack.

## Planned electricity for other planners

`sensor.wpo_plan_power` shows how much electricity HeishaOpt plans to use, for example for a battery planner:

- **State:** the planned electric power now, in kW.
- **Attribute `plan`:** every quarter hour from now to the end of the plan, usually 24 to 48 hours ahead. `start` is when
  the quarter begins (in UTC), `power_kw` the average power in that quarter.

```yaml
plan:
  - start: "2027-01-02T14:15:00+00:00"
    power_kw: 1.12
  - start: "2027-01-02T14:30:00+00:00"
    power_kw: 0.95
```

It includes planned hot-water runs, and the backup heater or another electric second heat source when HeishaOpt plans
with it. It is a plan, not a measurement: HeishaOpt plans again every 15 minutes, and in `shadow` mode the heat pump does
not follow it. `start` and `power_kw` keep their names and meaning, so you can build on them. The list is not stored in
Home Assistant's history.

## Energy flows

The first card on the panel's *Now & plan* tab is a schematic of where the heat comes from and where it goes. Try it in
the [live demo](https://heronimonimo.github.io/HeishaOpt/demo/).

- **Heat pump:** the energy from the outdoor air plus the electricity make the heat into the water, as arrows whose
  widths add up; the COP in the middle of the refrigerant loop, small arrows for the refrigerant's direction, the
  compressor with its frequency, the refrigerant's temperatures on their pipes when HeishaMon has them, *Defrost* while
  it defrosts, a power limit in force, and the backup heater. The fan turns with its speed (stopped in a defrost) and
  the whole unit is greyed while the compressor stands still. In a defrost the refrigerant dots and arrows run
  backwards: the unit reverses its cycle and takes heat from the water to melt the frost. *Quiet* (with its level)
  under the fan and *Powerful* above the compressor when HeishaMon reports them (TOP18, TOP17).
- **Expansion valve:** when HeishaMon reports its position (TOP142, in steps of the valve's motor; 0 is closed), the
  diagram shows how far it is open as a % of the most open it was in the last 30 days. The range differs per Model
  (for example 0–120 steps), so HeishaOpt takes it from your own history; hover for the steps.
- **Water loop:** flow and return (coloured cold to warm) and the flow rate (the dots move faster with more flow, the
  pump's impeller turns with it); the hot-water tank when you have one, with a heater mark while an electric heater
  heats it (the external heater, TOP61, or the backup heater with the valve on the tank) and *Sterilising* during a
  sterilisation run (TOP69).
- **Second heat source:** a gas boiler or electric element in the water loop, feeding the flow; a pellet stove or airco
  straight into the room. Coloured while on (its activity sensor when you set one, else the plan), grey while off.
- **Sun:** drawn where it is in the sky for the hour shown, over the roof: east on the left, west on the right,
  higher as it climbs, dimmed below the horizon (from your Home Assistant location). Its arrow into the room is the
  House model's solar gain.
- **House:** heat in (the radiators, the sun, people and appliances, other heat sources), heat out (through the walls
  and by wind), and the rest **stored** in the house. The house is drawn as one heat store, from the lowest
  room temperature to 1 °C above the target: 0 kWh is the house at the target. The green shading on it and on the
  room's bar is the band the plan aims to stay within 90 % of the time. Live, each other heat source has its own symbol
  under the roof (a flame for a stove, an element for an electric heater, an airco) with its heat into the room; one
  set to heat only its own room sits in a dashed box without an arrow, as the plan leaves it out. For the hours shown
  they are one arrow, their total.
- **Weather:** Open-Meteo's weather of the hour over the house: clouds, rain or snow (slanted by the wind), the snow
  lying on the roof and the ground (thicker with Open-Meteo's snow depth, so it stays after it stops snowing), fog, a flash in a thunderstorm, and frost on the outdoor unit when the air is near 0 °C and wet, the
  weather that brings defrosts. The sun follows its direction across the sky; below the horizon it is gone and the
  moon shows. The weather is only drawn: the plan uses the temperature, wind, sun and humidity. The *Weather* button
  next to *Animate* turns it off or on (kept in this browser).

All arrows are on one kW scale. Solid outlines are measured values; **dashed outlines are estimates from the House
model** (before the first applied fit only the heat pump and the water loop are drawn). The time strip above it picks
an hour: *Now*, the last 24 h (measured) or the plan's next 24 h (marked *PLAN*). Tap any part for its value and where
it comes from; *Animate* turns the movement on or off: the dots, the fan and pump, a flickering flame, a glowing
heater, the wind, the clouds, rain and snow. It starts from your system's animation setting, so with reduced motion nothing moves.

## Models and learning

- **Fitted model:** the heat pump's heat and electricity come from [one model](heat-pump-model.md) fitted on public data
  that ships with HeishaOpt; it is not refitted locally. `sensor.wpo_model` shows the Model in use.
- **House and Water loop models:** learned once a day from your own history and applied when the fit is good
  ([First days](first-days.md#the-first-days)). `sensor.wpo_fit_status` and `sensor.wpo_water_loop_model` show the
  results. How they work: [How it works](how-it-works.md).
- **Measured saving:** every night HeishaOpt compares the day before with a plain thermostat simulated on the same day,
  in € and in kWh ([how](how-it-works.md#measured-saving)).
- **Tunable values:** thresholds and time limits are in `custom_components/wp_optimizer/tuning.yaml`. The file is
  replaced on every update: personal values belong in the settings.

## Other heat sources

Heat in the house that is not on the heat pump's water loop and that HeishaOpt only observes: a wood stove, a
fireplace, an airco, an electric heater (setup or Reconfigure → *More settings* → *Other heat sources*). Per source: a
name, the entity that says when it is on (a switch or binary sensor; a climate entity while heating; a power sensor
on it; or a temperature sensor on a stove), its kind (*electric heater*: COP 1; *airco*: COP from a default
curve; *stove / fuel*: unknown) and optionally its electricity sensor. With an electricity sensor its heat is measured;
without one the House model fit learns it. The plan counts the heat a source gives now and lets it fade out; it does
not forecast what you do. `sensor.wpo_other_heat` shows each source. Different from [Hybrid](hybrid.md): that is a
source the plan steers.

**For a stove, use a temperature sensor.** Choose it as the entity that says when the stove is on. HeishaOpt then sees
more than on or off: the heat follows how much warmer the stove is than the room, so the heat that still comes out
after the fire is out counts too, and the plan lets it fade as fast as your stove really cools. The past weeks also
count, from the sensor's long-term statistics. Put the sensor on or right next to the stove itself, where it stays
within the range it can take; a flue pipe cools much faster than the stove. HeishaOpt learns what is cold and what is
hot by itself (after 72 hours of history). The stove counts as on when the sensor is 3 °C or more above its usual
level next to the room sensor; until HeishaOpt knows that level, when it is 3 °C above the room.

**With a power sensor**, for example a smart plug on a pellet stove, HeishaOpt learns from its history how much the
device uses on standby, and counts it as on when it clearly uses more. That takes two days of history.

Without a temperature sensor a stove counts as fully on or off, with a fixed fade-out of about 1.5 hours. HeishaOpt
leaves hours in which it doesn't know whether a source was on out of the house model, once it knows enough days (at least five).

**A stove that heats only its own room.** By default a burning stove's heat counts for the whole house: the living
room gets warm, the plan sees free heat and the heat pump backs off or stops, and with the doors shut the rest of the
house cools down. Tick *Heats only its own room* for that source. While it is on:

- the plan leaves its heat out and starts from the lower of the room reading and your comfort target: a cold room
  still gets heated, a room above the target is planned as if it were at the target. The heat pump gives what the house
  needs at this outdoor temperature, as a well-set heating curve would; it does not stop because the living room is warm;
- the building-mass estimate and the model-bias correction hold where they were before the stove, and the House model
  fit leaves those hours (and the fade-out after them) out, so the house model is not taught the stove;
- the plan status says so (*Stove heats only its own room: planned from 21.5 °C*).

When it goes off the plan works from the measured room again: the warm room cools back and the heat pump picks up when
the room nears the bottom of your band. What it misses: the stove's free heat is not used to save electricity
elsewhere (with the doors open you heat a little too much: leave the option off then); HeishaOpt sees only the
reference room; it does not know when you will light the stove or how long it will burn.

## Alternative outdoor sensor (expert)

The compressor's maximum frequency depends on the heat pump's own outdoor reading, in steps. A known trick unlocks a
higher step when more heat is needed: an **NTC 3950 thermistor** on the heat pump's alternative outdoor sensor input,
next to its own sensor, reads about 4–5 K colder; HeishaMon's *Alt external sensor* switch chooses between the two.
The cost: a somewhat lower COP at the higher frequency, faster frosting, and everything the heat pump decides from its
outdoor reading sees the colder value, including its own defrost rule.

HeishaOpt ignores the sensor until you switch on *Use the alternative outdoor sensor* (Settings → Advanced; off by
default). Until it sees an offset, the sensor counts as a **normal outdoor sensor**: nothing is switched and no
defrost guard is needed. For a boost, switch the sensor on yourself once: HeishaOpt sees the reading drop (3 °C or more)
within minutes. Or fill in the offset (Settings → Advanced). A sensor that was on already is recognised when its last 3
to 6 hours read 3.5 °C or more below the real outdoor temperature. From then on the defrost guard below is required, and without
it HeishaOpt switches the boost and the sensor off. HeishaOpt learns the reading (T + offset + slope × T) from the hours
the sensor was on, judges which sensor is active, and advises when to switch; with *Steer the alternative outdoor
sensor* on (expert, mode `on`) it also switches.

**Risk: late defrosts.** With the sensor on, the heat pump judges its defrosts at the lowered reading and defrosts too
late. A sensor HeishaOpt switched on is switched off when the integration unloads, when Home Assistant stops, and at
start-up if it is still on. **Use it at your own risk.**

**The defrost guard on HeishaMon (required).** Once an offset is known, the boost can only be on while HeishaMon holds HeishaOpt's
*defrost guard*: rules that evaluate your Model's deice condition at the real outdoor temperature and force the
defrost, plus the dead-man fallback. HeishaOpt generates them with your Model's values and your offset and slope:

1. Get the rules: Settings → Advanced → *HeishaMon rules to paste*, or the service `wp_optimizer.heishamon_rules`.
2. Paste them into HeishaMon's web page → *Rules* → *Save Rules*, or press *Install HeishaOpt's rules on HeishaMon*
   (Settings → Advanced → *HeishaMon*, mode `on`; see [Rules for HeishaMon](heishamon-rules.md)).
3. Switch *Use the alternative outdoor sensor* on. HeishaOpt reads HeishaMon's rules and refuses when the guard is
   missing or made for other values, HeishaMon cannot be reached, or your Model has no known defrost condition.

While the boost is on, the guard is checked after every start, daily and after you change the offset or slope; when it
is gone or outdated the boost is switched off at once with a repair issue. The status is in `sensor.wpo_alt_sensor`
(`defrost_guard`).

## Sharing your heat pump's frequency limits

HeishaOpt does not learn the compressor's frequency limits from your history: it uses the table it ships with, and
steers a Model only once its limits there are verified. To get your Model's limits in, send a **Heat pump report**:
*Share heat pump data* on the panel's *Contribute* tab opens a prefilled GitHub issue with only the lowest and highest
hourly frequency per 1 °C of your unit's own outdoor reading and how far the fitted model is off for your unit (no time series,
no location, no entity names); you review and submit it ([Model reports](model-reports.md)).
