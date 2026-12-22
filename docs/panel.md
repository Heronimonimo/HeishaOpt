# The HeishaOpt panel

A sidebar entry **HeishaOpt**, served by the integration itself: nothing to paste, no HACS cards, on a phone too. It follows your Home Assistant light or dark theme; the button next to the Mode switches this browser to the other one. It speaks English, Dutch or German: Home Assistant's language (your profile) by default, other languages show English; *Settings → Advanced → Panel → Language* picks one for this browser. Messages from the integration itself (notifications, repairs, the fit's notes) stay in English. Try it with simulated data in the [live demo](https://heronimonimo.github.io/HeishaOpt/demo/).

[![The HeishaOpt panel with simulated data](images/panel-demo.png)](https://heronimonimo.github.io/HeishaOpt/demo/)

- **At the top:** the Mode, *Sensor health* and *Steering*; chips with what the heat pump does now, the power limits, the backup heater and the second heat source, and when the last fit and plan were made (red when old); banners when something needs a look (a heat-pump error, a Model that is not supported). Choosing `on` for a Model not yet tried on a real install (today the L Series) asks you to confirm first.
- **Day 1:** a calm *Learning your house* notice shows from the first start until the first applied fit and at least 3 days: the first plans use default house values, the house is fitted every night, and it is time to watch in `shadow` ([First days](first-days.md)). *Hide* keeps it away in that browser for 3 days.
- **One zoomable time axis** for every graph: presets 4 h, 24 h and 48 h plan (further back: zoom out); drag to zoom, Ctrl/⌘ + wheel or pinch, a double-click resets. Grey is measured, blue the plan, orange minimum load; the *now* line splits history from the plan, so the legends name a series once ("Room", not "Room (measured)" and "Room (plan)"). What a graph shows is explained behind the (i) in its title row (hover, or tap on a phone); settings have the same (i).
- **HeishaOpt's own corrected values** are shown (water sensors' offset, flow sensor's zero, the house heat, the air at the outdoor unit); the raw HeishaMon flow, water temperatures and heat are not drawn where a corrected value exists (their values are in the chips' tooltips). The outdoor graph keeps the station and the heat pump's own sensor in its legend, off until clicked.

## Tabs

- *Now & plan*: the *Energy flows* schematic ([details](using-it.md#energy-flows)); heat, electricity and price; the room temperature with the comfort band.
- *Heat pump*: heat, the hybrid, electricity with the power limits, COP, compressor frequency with the frequency control's moves, water temperatures, pump flow, and what the heat pump does now.
- *Costs*: the electricity price and the cost per hour (on the shared time axis), the plan's cost and saving, and per day, week or month from the long-term statistics: heat, electricity, COP, cost and the **Measured saving** against a plain thermostat simulated on the same day ([how](how-it-works.md#measured-saving)).
- *Weather*: outdoor temperature, sun, wind and humidity, measured and forecast, and the learned air at the outdoor unit.
- *What it learned*: key figures as tiles (last fit, model error and bias, heat loss, stored warmth, people and appliances, where it falls short, the emitters' maximum (radiators, underfloor heating or fancoils); with a hot-water tank its standing loss, daily use and heat capacity); heat demand against the most it can give, the warmest room it can hold, the heating curve, the Water loop model's emitter law, frequency limits and COP per outdoor temperature, the model checks, and the pump's flow against its power (below). The actions (*Learn now* and the others) are on the Settings tab.
    - **Pump: flow against power** shows the pump calibration (*Calibrate the pump*, Settings → Advanced → Pump):
      the measured points (pump flow against the unit's electricity with the compressor off), coloured by the pump
      duty, and the curve fitted to them; grey are hours of the last 30 days with the pump running and the compressor
      off. The (i) says when it was calibrated and where the pump's share of the electricity comes from. Without a
      calibration the graph says so and points to the button.
- *Explore*: combine any series in one graph; presets, your own choice kept in the browser, a link to share it.
- *Settings*: every setting, and only here: fold-outs in the order Mode, Comfort (both open), Costs and tariff, Power limits, Steering, Second heat source, Sources and sensors, Learned values, Advanced. The actions sit next to what they change: *Plan again now* under Mode; *Busy with*, *Learn now* and *Use the learned values* under Learned values; *Calibrate the pump* under Advanced → Pump. Where each one lives: [settings placement](settings-placement.md).
- *Contribute*: report your Model's accuracy, share frequency data (the way to get your Model's limits into the table) or a hardware-data correction, ask for a Model, report a problem ([Model reports](model-reports.md)), and *Download diagnostics for an issue*: the last 7 days in one file to attach to a Bug report ([Troubleshooting](troubleshooting.md)).
